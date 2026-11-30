"""Google Earth ``.kmz`` export for georeferenced models.

A KMZ is a zip holding a KML document plus the model it places: here a
COLLADA model (see :mod:`openskp.export.dae`) and its textures, positioned on
the globe from the model's SketchUp *Geo-location*.

SketchUp stores that location in the model's ``GeoReference`` attribute
dictionary (``Latitude``/``Longitude`` of the model origin and
``GeoReferenceNorthAngle``), which :func:`location_from_model` reads; a model
that was never geo-located can still be placed by passing a
:class:`GeoLocation` explicitly.

By default the export leaves out the ground SketchUp imports with a location
(its *Location Terrain* / *Location Snapshot* tags, called *Google Earth
Terrain* / *Google Earth Snapshot* in older files) - Google Earth has its own
ground - and anything on a hidden tag.

Example::

    from openskp import SkpFile
    from openskp.export import kmz

    kmz.export(SkpFile.open("building.skp"), "building.kmz")
    # Not geo-located in SketchUp? Place it yourself:
    kmz.export(SkpFile.open("house.skp"), "house.kmz",
               location=kmz.GeoLocation(latitude=48.8584, longitude=2.2945))
"""

from __future__ import annotations

import io
import pathlib
import re
import zipfile
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Mapping, Optional, Union

from ..scene import GlbPrimitive, MeshMetadata, Scene
from . import dae

if TYPE_CHECKING:  # pragma: no cover
    from ..model import SkpFile, SkpModel

#: Tags SketchUp creates for the ground it imports with a geo-location.
LOCATION_TAGS = re.compile(r"^(Location|Google Earth) (Terrain|Snapshot)$")
ALTITUDE_MODES = ("relativeToGround", "absolute", "clampToGround")


@dataclass(frozen=True)
class GeoLocation:
    """Where a model's origin sits on the globe.

    Attributes:
        latitude: Degrees, WGS84.
        longitude: Degrees, WGS84.
        heading: Degrees clockwise from true north that the model's green
            (+Y) axis points to. SketchUp models geo-located from Google
            Earth are aligned to the UTM grid, so this is usually the small
            grid convergence (e.g. ``0.75`` in northern China), not ``0``.
    """

    latitude: float
    longitude: float
    heading: float = 0.0

    def __post_init__(self) -> None:
        if not -90.0 <= self.latitude <= 90.0:
            raise ValueError(f"latitude must be within [-90, 90], not {self.latitude}")
        if not -180.0 <= self.longitude <= 180.0:
            raise ValueError(f"longitude must be within [-180, 180], not {self.longitude}")


def _truthy(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes")
    return bool(value)


def location_from_attributes(attribute_dictionaries: Mapping[str, Mapping[str, Any]]) -> Optional[GeoLocation]:
    """Read a :class:`GeoLocation` from a model's attribute dictionaries.

    Returns ``None`` unless the ``GeoReference`` dictionary says the model
    is actually geo-located (``UsesGeoReferencing``): every SketchUp
    template carries a default location (Boulder, Colorado) that is not one.
    """
    geo = attribute_dictionaries.get("GeoReference") or {}
    if not _truthy(geo.get("UsesGeoReferencing")):
        return None
    try:
        latitude = float(geo["Latitude"])
        longitude = float(geo["Longitude"])
    except (KeyError, TypeError, ValueError):
        return None
    # GeoReferenceNorthAngle: where true north points, clockwise from the
    # model's +Y axis - so +Y itself points the opposite way from north.
    north = float(geo.get("GeoReferenceNorthAngle") or 0.0)
    heading = (360.0 - north) % 360.0
    if heading > 180.0:
        heading -= 360.0
    return GeoLocation(latitude=latitude, longitude=longitude, heading=heading)


def location_from_model(model: "SkpModel") -> Optional[GeoLocation]:
    """The model's own geo-location, or ``None`` if it has none.

    See :func:`location_from_attributes`.
    """
    return location_from_attributes(model.attribute_dictionaries)


def default_include(scene: Scene) -> dae.PrimitiveFilter:
    """The filter :func:`export` uses unless given one: skip SketchUp's
    imported location ground and anything on a hidden tag."""
    hidden = {name for name, is_hidden in scene.layer_hidden.items() if is_hidden}

    def include(prim: GlbPrimitive, meta: Optional[MeshMetadata]) -> bool:
        layer = meta.layer if meta is not None else ""
        return not (LOCATION_TAGS.match(layer or "") or layer in hidden)

    return include


def _xml(value: object) -> str:
    return dae._xml_attr(value)


def to_kml(
    name: str,
    location: GeoLocation,
    model_href: str,
    *,
    altitude: float = 0.0,
    altitude_mode: str = "relativeToGround",
    height: float = 0.0,
) -> str:
    """The KML document placing one COLLADA model at *location*.

    Args:
        name: Placemark name.
        location: Where the model origin goes.
        model_href: Path of the ``.dae`` inside the KMZ.
        altitude: Metres, interpreted per *altitude_mode*.
        altitude_mode: ``relativeToGround`` (default: the origin sits on
            Google Earth's terrain), ``absolute`` or ``clampToGround``.
        height: Model height in metres, used only to frame the camera.
    """
    if altitude_mode not in ALTITUDE_MODES:
        raise ValueError(f"altitude_mode must be one of {ALTITUDE_MODES}, not {altitude_mode!r}")
    lat, lon = f"{location.latitude:.8f}", f"{location.longitude:.8f}"
    view_range = max(200.0, 4.0 * height)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<kml xmlns="http://www.opengis.net/kml/2.2"><Document>'
        f"<name>{_xml(name)}</name><Placemark><name>{_xml(name)}</name>"
        f"<LookAt><longitude>{lon}</longitude><latitude>{lat}</latitude>"
        "<altitude>0</altitude><heading>0</heading><tilt>60</tilt>"
        f"<range>{view_range:.0f}</range><altitudeMode>relativeToGround</altitudeMode></LookAt>"
        f"<Model><altitudeMode>{altitude_mode}</altitudeMode>"
        f"<Location><longitude>{lon}</longitude><latitude>{lat}</latitude>"
        f"<altitude>{altitude:g}</altitude></Location>"
        f"<Orientation><heading>{location.heading:.6f}</heading><tilt>0</tilt><roll>0</roll></Orientation>"
        "<Scale><x>1</x><y>1</y><z>1</z></Scale>"
        f"<Link><href>{_xml(model_href)}</href></Link></Model></Placemark></Document></kml>\n"
    )


def to_kmz_bytes(
    skp: "SkpFile",
    *,
    location: Optional[GeoLocation] = None,
    altitude: float = 0.0,
    altitude_mode: str = "relativeToGround",
    include: Optional[dae.PrimitiveFilter] = None,
    scene: Optional[Scene] = None,
    name: Optional[str] = None,
) -> bytes:
    """Build a KMZ archive for a model.

    Args:
        skp: The opened file.
        location: Where to place the model; read from the model's own
            geo-location when omitted.
        altitude: See :func:`to_kml`.
        altitude_mode: See :func:`to_kml`.
        include: Primitive filter; :func:`default_include` when omitted.
        scene: An already-built scene to reuse instead of building one.
        name: Placemark name; the file's stem when omitted.

    Raises:
        ValueError: The model is not geo-located and no *location* was
            given.
    """
    if location is None:
        location = location_from_model(skp.parse())
        if location is None:
            raise ValueError(
                f"{skp.path} is not geo-located in SketchUp; pass location=GeoLocation(latitude, longitude)"
            )
    if scene is None:
        scene = skp.build_scene()
    label = name or pathlib.Path(str(skp.path)).stem
    doc = dae.to_dae(
        scene, texture_dir="textures",
        include=include if include is not None else default_include(scene), name=label,
    )
    height = doc.bounds[1][2] if doc.bounds else 0.0
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        # Google Earth opens the first .kml in the archive, so it goes first.
        archive.writestr(
            "doc.kml",
            to_kml(label, location, "models/model.dae", altitude=altitude,
                   altitude_mode=altitude_mode, height=height),
        )
        archive.writestr("models/model.dae", doc.xml)
        for rel, data in doc.textures.items():
            archive.writestr(f"models/{rel}", data)
    return buffer.getvalue()


def export(
    skp: "SkpFile",
    output_path: Union[str, pathlib.Path],
    **kwargs: Any,
) -> None:
    """Write a Google Earth ``.kmz`` for a model.

    Takes the same keyword arguments as :func:`to_kmz_bytes`.
    """
    out = pathlib.Path(output_path)
    data = to_kmz_bytes(skp, **kwargs)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(data)


__all__ = [
    "ALTITUDE_MODES", "LOCATION_TAGS", "GeoLocation", "default_include", "export",
    "location_from_attributes", "location_from_model", "to_kml", "to_kmz_bytes",
]
