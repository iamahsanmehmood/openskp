//! Google Earth `.kmz` export (`kmz_export.hpp` / `kmz_export.cpp`).

use std::collections::BTreeSet;
use std::fmt;
use std::io;
use std::path::Path;

use crate::dae_export::{dae_xml_attr, to_dae, BoxedPrimitiveFilter, DaeOptions, PrimitiveFilter};
use crate::errors::SkpParseError;
use crate::model::{ByteBuffer, ParsedAttrDictionaries, ParsedAttribute, SkpModel};
use crate::observability::ParseOptions;
use crate::parser::SkpFile;
use crate::scene::Scene;
use crate::zip::write_zip;

/// Supported KML `<altitudeMode>` values.
pub const ALTITUDE_MODES: [&str; 3] = ["relativeToGround", "absolute", "clampToGround"];

/// Errors returned by [`GeoLocation::new`], [`to_kml`], [`to_kmz_bytes`], and [`export_kmz`].
#[derive(Debug)]
pub enum KmzError {
    /// Latitude outside `[-90, 90]`.
    InvalidLatitude(f64),
    /// Longitude outside `[-180, 180]`.
    InvalidLongitude(f64),
    /// Unknown KML `<altitudeMode>`.
    InvalidAltitudeMode(String),
    /// Model is not geo-located in SketchUp and no explicit [`GeoLocation`] was supplied.
    NotGeoLocated(String),
    /// Underlying `.skp` parse or scene-build failure.
    Parse(SkpParseError),
    /// File output error.
    Io(io::Error),
}

impl fmt::Display for KmzError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            KmzError::InvalidLatitude(lat) => {
                write!(f, "latitude must be within [-90, 90], not {lat}")
            }
            KmzError::InvalidLongitude(lon) => {
                write!(f, "longitude must be within [-180, 180], not {lon}")
            }
            KmzError::InvalidAltitudeMode(mode) => write!(
                f,
                "altitude_mode must be one of {ALTITUDE_MODES:?}, not {mode:?}"
            ),
            KmzError::NotGeoLocated(target) => write!(
                f,
                "{target} is not geo-located in SketchUp; pass location=GeoLocation::new(latitude, longitude, 0.0)"
            ),
            KmzError::Parse(err) => err.fmt(f),
            KmzError::Io(err) => err.fmt(f),
        }
    }
}

impl std::error::Error for KmzError {}

impl From<SkpParseError> for KmzError {
    fn from(err: SkpParseError) -> Self {
        KmzError::Parse(err)
    }
}

impl From<io::Error> for KmzError {
    fn from(err: io::Error) -> Self {
        KmzError::Io(err)
    }
}

/// Geographic origin placement (WGS84 latitude, longitude, and clockwise north heading).
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct GeoLocation {
    pub latitude: f64,
    pub longitude: f64,
    pub heading: f64,
}

impl GeoLocation {
    /// Creates a validated [`GeoLocation`].
    pub fn new(latitude: f64, longitude: f64, heading: f64) -> Result<Self, KmzError> {
        if !latitude.is_finite() || !(-90.0..=90.0).contains(&latitude) {
            return Err(KmzError::InvalidLatitude(latitude));
        }
        if !longitude.is_finite() || !(-180.0..=180.0).contains(&longitude) {
            return Err(KmzError::InvalidLongitude(longitude));
        }
        Ok(Self {
            latitude,
            longitude,
            heading,
        })
    }
}

/// True if `layer_name` is one of SketchUp's imported location terrain/snapshot tags.
pub fn is_kmz_location_tag(layer_name: &str) -> bool {
    matches!(
        layer_name,
        "Location Terrain" | "Location Snapshot" | "Google Earth Terrain" | "Google Earth Snapshot"
    )
}

fn attr_is_truthy(v: &ParsedAttribute) -> bool {
    match v {
        ParsedAttribute::Null => false,
        ParsedAttribute::Boolean(b) => *b,
        ParsedAttribute::Integer(n) | ParsedAttribute::Time(n) => *n != 0,
        ParsedAttribute::Float(n) | ParsedAttribute::Length(n) => *n != 0.0 && !n.is_nan(),
        ParsedAttribute::String(s) => {
            matches!(s.trim().to_ascii_lowercase().as_str(), "1" | "true" | "yes")
        }
        ParsedAttribute::Array(items) => !items.is_empty(),
        ParsedAttribute::Point3d(_) | ParsedAttribute::Vector3d(_) => true,
    }
}

fn attr_to_f64(v: &ParsedAttribute) -> Option<f64> {
    match v {
        ParsedAttribute::Float(n) | ParsedAttribute::Length(n) if n.is_finite() => Some(*n),
        ParsedAttribute::Integer(n) | ParsedAttribute::Time(n) => Some(*n as f64),
        ParsedAttribute::Boolean(b) => Some(if *b { 1.0 } else { 0.0 }),
        ParsedAttribute::String(s) => {
            let trimmed = s.trim();
            if trimmed.is_empty() {
                None
            } else {
                trimmed.parse::<f64>().ok().filter(|n| n.is_finite())
            }
        }
        _ => None,
    }
}

/// Reads a [`GeoLocation`] from a model's attribute dictionaries, returning `None`
/// unless `GeoReference.UsesGeoReferencing` is truthy.
pub fn location_from_attributes(
    attribute_dictionaries: &ParsedAttrDictionaries,
) -> Option<GeoLocation> {
    let geo = attribute_dictionaries.get("GeoReference")?;
    if !geo.get("UsesGeoReferencing").is_some_and(attr_is_truthy) {
        return None;
    }
    let latitude = attr_to_f64(geo.get("Latitude")?)?;
    let longitude = attr_to_f64(geo.get("Longitude")?)?;
    let north = geo
        .get("GeoReferenceNorthAngle")
        .filter(|v| attr_is_truthy(v))
        .and_then(attr_to_f64)
        .unwrap_or(0.0);
    let mut heading = (360.0 - north).rem_euclid(360.0);
    if heading > 180.0 {
        heading -= 360.0;
    }
    GeoLocation::new(latitude, longitude, heading).ok()
}

/// Reads the model's own geo-location, or `None` if it is not geo-located.
pub fn location_from_model(model: &SkpModel) -> Option<GeoLocation> {
    location_from_attributes(&model.attribute_dictionaries)
}

/// Default KMZ primitive filter: skips SketchUp's imported location ground and hidden tags.
pub fn default_kmz_include(scene: &Scene) -> BoxedPrimitiveFilter {
    let hidden: BTreeSet<String> = scene
        .layer_hidden
        .iter()
        .filter_map(|(k, &v)| if v { Some(k.clone()) } else { None })
        .collect();
    Box::new(move |_prim, meta| {
        let layer = meta.map(|m| m.layer.as_str()).unwrap_or("");
        !(is_kmz_location_tag(layer) || hidden.contains(layer))
    })
}

fn format_general(v: f64) -> String {
    if v == 0.0 {
        return "0".to_string();
    }
    if !v.is_finite() {
        return v.to_string();
    }
    let abs = v.abs();
    let exp = abs.log10().floor() as i32;
    if (-4..6).contains(&exp) {
        let decimals = (5 - exp).max(0) as usize;
        let mut s = format!("{v:.decimals$}");
        if decimals > 0 {
            while s.ends_with('0') {
                s.pop();
            }
            if s.ends_with('.') {
                s.pop();
            }
        }
        return s;
    }
    let sci = format!("{v:.5e}");
    let e_pos = sci.find('e').unwrap_or(sci.len());
    let mut mant = sci[..e_pos].to_string();
    while mant.ends_with('0') {
        mant.pop();
    }
    if mant.ends_with('.') {
        mant.pop();
    }
    let exp_num: i32 = sci[e_pos + 1..].parse().unwrap_or(0);
    if exp_num < 0 {
        format!("{mant}e-{:02}", -exp_num)
    } else {
        format!("{mant}e+{exp_num:02}")
    }
}

/// Options for [`to_kml`].
#[derive(Debug, Clone)]
pub struct KmlOptions {
    pub altitude: f64,
    pub altitude_mode: String,
    pub height: f64,
}

impl Default for KmlOptions {
    fn default() -> Self {
        Self {
            altitude: 0.0,
            altitude_mode: "relativeToGround".to_string(),
            height: 0.0,
        }
    }
}

/// Builds the KML 2.2 document placing one COLLADA model at `location`.
pub fn to_kml(
    name: &str,
    location: GeoLocation,
    model_href: &str,
    options: &KmlOptions,
) -> Result<String, KmzError> {
    if !ALTITUDE_MODES.contains(&options.altitude_mode.as_str()) {
        return Err(KmzError::InvalidAltitudeMode(options.altitude_mode.clone()));
    }
    let lat = format!(
        "{:.8}",
        if location.latitude == 0.0 {
            0.0
        } else {
            location.latitude
        }
    );
    let lon = format!(
        "{:.8}",
        if location.longitude == 0.0 {
            0.0
        } else {
            location.longitude
        }
    );
    let view_range = format!("{:.0}", (4.0 * options.height).max(200.0));
    let heading = format!(
        "{:.6}",
        if location.heading == 0.0 {
            0.0
        } else {
            location.heading
        }
    );
    let escaped_name = dae_xml_attr(name);
    let escaped_href = dae_xml_attr(model_href);
    let alt_str = format_general(options.altitude);
    let mode = &options.altitude_mode;

    Ok(format!(
        "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n<kml xmlns=\"http://www.opengis.net/kml/2.2\"><Document><name>{escaped_name}</name><Placemark><name>{escaped_name}</name><LookAt><longitude>{lon}</longitude><latitude>{lat}</latitude><altitude>0</altitude><heading>0</heading><tilt>60</tilt><range>{view_range}</range><altitudeMode>relativeToGround</altitudeMode></LookAt><Model><altitudeMode>{mode}</altitudeMode><Location><longitude>{lon}</longitude><latitude>{lat}</latitude><altitude>{alt_str}</altitude></Location><Orientation><heading>{heading}</heading><tilt>0</tilt><roll>0</roll></Orientation><Scale><x>1</x><y>1</y><z>1</z></Scale><Link><href>{escaped_href}</href></Link></Model></Placemark></Document></kml>\n"
    ))
}

/// Options for [`to_kmz_bytes`] and [`export_kmz`].
pub struct KmzOptions<'a> {
    pub location: Option<GeoLocation>,
    pub altitude: f64,
    pub altitude_mode: String,
    pub include: Option<PrimitiveFilter<'a>>,
    pub scene: Option<&'a Scene>,
    pub name: Option<String>,
    pub parse_options: ParseOptions,
}

impl Default for KmzOptions<'_> {
    fn default() -> Self {
        Self {
            location: None,
            altitude: 0.0,
            altitude_mode: "relativeToGround".to_string(),
            include: None,
            scene: None,
            name: None,
            parse_options: ParseOptions::default(),
        }
    }
}

/// Builds a KMZ archive (ZIP bytes) for an [`SkpFile`].
pub fn to_kmz_bytes(skp: &SkpFile, options: &KmzOptions<'_>) -> Result<ByteBuffer, KmzError> {
    let location = match options.location {
        Some(loc) => loc,
        None => {
            let model = skp.parse(&options.parse_options)?;
            location_from_model(&model).ok_or_else(|| {
                let target = skp
                    .path()
                    .map(|p| p.display().to_string())
                    .unwrap_or_else(|| "<buffer>".to_string());
                KmzError::NotGeoLocated(target)
            })?
        }
    };

    let owned_scene;
    let scene_ref = match options.scene {
        Some(s) => s,
        None => {
            owned_scene = skp.build_scene(&options.parse_options)?;
            &owned_scene
        }
    };

    let label = options
        .name
        .as_deref()
        .filter(|s| !s.is_empty())
        .map(String::from)
        .unwrap_or_else(|| {
            skp.path()
                .and_then(|p| p.file_stem())
                .and_then(|s| s.to_str())
                .filter(|s| !s.is_empty())
                .unwrap_or("model")
                .to_string()
        });

    let default_inc = default_kmz_include(scene_ref);
    let include_fn: PrimitiveFilter<'_> = options.include.unwrap_or(&*default_inc);
    let dae_opts = DaeOptions {
        texture_dir: "textures".to_string(),
        include: Some(include_fn),
        name: label.clone(),
    };
    let doc = to_dae(scene_ref, &dae_opts);
    let height = doc.bounds.map(|(_, hi)| hi[2]).unwrap_or(0.0);
    let kml_opts = KmlOptions {
        altitude: options.altitude,
        altitude_mode: options.altitude_mode.clone(),
        height,
    };
    let kml = to_kml(&label, location, "models/model.dae", &kml_opts)?;

    let mut entries: Vec<(String, &[u8])> = Vec::with_capacity(2 + doc.textures.len());
    // Google Earth opens the first .kml in the archive, so it goes first.
    entries.push(("doc.kml".to_string(), kml.as_bytes()));
    entries.push(("models/model.dae".to_string(), doc.xml.as_bytes()));
    for (rel, data) in &doc.textures {
        entries.push((format!("models/{rel}"), data.as_slice()));
    }
    let refs: Vec<(&str, &[u8])> = entries.iter().map(|(k, v)| (k.as_str(), *v)).collect();
    Ok(write_zip(&refs))
}

/// Writes a Google Earth `.kmz` file for an [`SkpFile`].
pub fn export_kmz(
    skp: &SkpFile,
    output_path: impl AsRef<Path>,
    options: &KmzOptions<'_>,
) -> Result<(), KmzError> {
    let out = output_path.as_ref();
    let bytes = to_kmz_bytes(skp, options)?;
    if let Some(parent) = out.parent().filter(|p| !p.as_os_str().is_empty()) {
        std::fs::create_dir_all(parent)?;
    }
    std::fs::write(out, &bytes)?;
    Ok(())
}
