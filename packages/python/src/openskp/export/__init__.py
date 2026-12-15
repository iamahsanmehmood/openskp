"""Export sub-package for OpenSKP.

Provides exporters for converting a parsed :class:`~openskp.model.SkpModel`
into various output formats:

* :mod:`openskp.export.glb` — GLB / glTF 2.0 binary.
* :mod:`openskp.export.obj` — Wavefront OBJ text.
* :mod:`openskp.export.json_export` — Full metadata JSON.
* :mod:`openskp.export.dae` — COLLADA 1.4.1 (``.dae``) plus texture images.
* :mod:`openskp.export.kmz` — Google Earth KMZ placed by the model's geo-location.
* :mod:`openskp.export.usd` — OpenUSD ASCII (``.usda``) with ``UsdPreviewSurface`` materials and instanced references.

Example::

    from openskp import SkpFile
    from openskp.export import glb, obj, json_export

    skp = SkpFile.open("model.skp")
    model = skp.parse()
    scene = skp.build_scene()

    glb.export(skp, "output.glb")
    obj.export(scene, "output.obj")
    json_export.export(model, "output.json", scene=scene)
"""

from __future__ import annotations

from . import dae, dxf, glb, ifc, json_export, kmz, obj, ply, stl, usd

__all__ = ["dae", "dxf", "glb", "ifc", "json_export", "kmz", "obj", "ply", "stl", "usd"]
