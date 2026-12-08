using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.IO.Compression;
using System.Text;
using System.Text.RegularExpressions;

namespace OpenSkp
{
    /// <summary>Geographic origin placement (WGS84 latitude, longitude, and clockwise north heading) for Google Earth KMZ export.</summary>
    public sealed class GeoLocation : IEquatable<GeoLocation>
    {
        /// <summary>Latitude in degrees (<c>[-90, 90]</c>, WGS84).</summary>
        public double Latitude { get; }

        /// <summary>Longitude in degrees (<c>[-180, 180]</c>, WGS84).</summary>
        public double Longitude { get; }

        /// <summary>Degrees clockwise from true north that the model's green (+Y) axis points to.</summary>
        public double Heading { get; }

        /// <summary>Creates a validated <see cref="GeoLocation"/>.</summary>
        /// <param name="latitude">Latitude in degrees (<c>[-90, 90]</c>).</param>
        /// <param name="longitude">Longitude in degrees (<c>[-180, 180]</c>).</param>
        /// <param name="heading">Clockwise heading in degrees for the model's +Y axis (default <c>0</c>).</param>
        public GeoLocation(double latitude, double longitude, double heading = 0.0)
        {
            if (double.IsNaN(latitude) || double.IsInfinity(latitude) || latitude < -90.0 || latitude > 90.0)
            {
                throw new ArgumentOutOfRangeException(nameof(latitude), $"latitude must be within [-90, 90], not {latitude}");
            }
            if (double.IsNaN(longitude) || double.IsInfinity(longitude) || longitude < -180.0 || longitude > 180.0)
            {
                throw new ArgumentOutOfRangeException(nameof(longitude), $"longitude must be within [-180, 180], not {longitude}");
            }
            Latitude = latitude;
            Longitude = longitude;
            Heading = heading;
        }

        /// <inheritdoc />
        public bool Equals(GeoLocation? other)
        {
            if (other is null) return false;
            return Latitude.Equals(other.Latitude) &&
                   Longitude.Equals(other.Longitude) &&
                   Heading.Equals(other.Heading);
        }

        /// <inheritdoc />
        public override bool Equals(object? obj) => Equals(obj as GeoLocation);

        /// <inheritdoc />
        public override int GetHashCode()
        {
            unchecked
            {
                int hash = Latitude.GetHashCode();
                hash = (hash * 397) ^ Longitude.GetHashCode();
                hash = (hash * 397) ^ Heading.GetHashCode();
                return hash;
            }
        }
    }

    /// <summary>Google Earth <c>.kmz</c> exporter wrapping COLLADA 1.4.1 (<see cref="DaeExport"/>) and KML 2.2 placement.</summary>
    public static class KmzExport
    {
        /// <summary>Tags SketchUp creates for the terrain/snapshot ground imported with a geo-location.</summary>
        public static readonly Regex LocationTags =
            new Regex(@"^(Location|Google Earth) (Terrain|Snapshot)$", RegexOptions.Compiled);

        /// <summary>Supported KML <c>&lt;altitudeMode&gt;</c> values.</summary>
        public static readonly IReadOnlyList<string> AltitudeModes =
            new string[] { "relativeToGround", "absolute", "clampToGround" };

        private static bool IsTruthy(object? value)
        {
            if (value == null) return false;
            if (value is bool b) return b;
            if (value is string s)
            {
                string trimmed = s.Trim().ToLowerInvariant();
                return trimmed == "1" || trimmed == "true" || trimmed == "yes";
            }
            if (value is sbyte sb) return sb != 0;
            if (value is byte by) return by != 0;
            if (value is short sh) return sh != 0;
            if (value is ushort ush) return ush != 0;
            if (value is int i) return i != 0;
            if (value is uint ui) return ui != 0;
            if (value is long l) return l != 0L;
            if (value is ulong ul) return ul != 0UL;
            if (value is float f) return f != 0.0f && !float.IsNaN(f);
            if (value is double d) return d != 0.0 && !double.IsNaN(d);
            if (value is System.Collections.ICollection col) return col.Count > 0;
            return true;
        }

        private static bool TryGetDouble(object? value, out double result)
        {
            result = 0.0;
            if (value == null) return false;
            if (value is double d)
            {
                if (double.IsNaN(d) || double.IsInfinity(d)) return false;
                result = d;
                return true;
            }
            if (value is float f)
            {
                if (float.IsNaN(f) || float.IsInfinity(f)) return false;
                result = f;
                return true;
            }
            if (value is bool b)
            {
                result = b ? 1.0 : 0.0;
                return true;
            }
            if (value is IConvertible)
            {
                try
                {
                    double parsed = Convert.ToDouble(value, CultureInfo.InvariantCulture);
                    if (double.IsNaN(parsed) || double.IsInfinity(parsed)) return false;
                    result = parsed;
                    return true;
                }
                catch
                {
                    return false;
                }
            }
            return false;
        }

        /// <summary>Reads a <see cref="GeoLocation"/> from a model's attribute dictionaries, returning <c>null</c>
        /// unless <c>GeoReference.UsesGeoReferencing</c> is truthy.</summary>
        /// <param name="attributeDictionaries">Model attribute dictionaries keyed by dictionary name.</param>
        /// <returns>The parsed <see cref="GeoLocation"/>, or <c>null</c> when the model is not geo-located.</returns>
        public static GeoLocation? LocationFromAttributes(
            IReadOnlyDictionary<string, Dictionary<string, object?>>? attributeDictionaries)
        {
            if (attributeDictionaries == null ||
                !attributeDictionaries.TryGetValue("GeoReference", out Dictionary<string, object?>? geo) ||
                geo == null)
            {
                return null;
            }
            if (!geo.TryGetValue("UsesGeoReferencing", out object? usesObj) || !IsTruthy(usesObj))
            {
                return null;
            }
            if (!geo.TryGetValue("Latitude", out object? latObj) || !TryGetDouble(latObj, out double latitude) ||
                !geo.TryGetValue("Longitude", out object? lonObj) || !TryGetDouble(lonObj, out double longitude))
            {
                return null;
            }
            double north = 0.0;
            if (geo.TryGetValue("GeoReferenceNorthAngle", out object? northObj) &&
                northObj != null &&
                IsTruthy(northObj) &&
                TryGetDouble(northObj, out double parsedNorth))
            {
                north = parsedNorth;
            }
            double heading = (((360.0 - north) % 360.0) + 360.0) % 360.0;
            if (heading > 180.0)
            {
                heading -= 360.0;
            }
            return new GeoLocation(latitude, longitude, heading);
        }

        /// <summary>Reads the model's own geo-location, or returns <c>null</c> when it is not geo-located.</summary>
        /// <param name="model">Parsed <see cref="SkpModel"/>.</param>
        /// <returns>The model's <see cref="GeoLocation"/>, or <c>null</c>.</returns>
        public static GeoLocation? LocationFromModel(SkpModel model)
        {
            if (model == null) throw new ArgumentNullException(nameof(model));
            return LocationFromAttributes(model.AttributeDictionaries);
        }

        /// <summary>Default primitive filter for KMZ export: skips SketchUp's imported location ground
        /// and any primitive on a hidden tag.</summary>
        /// <param name="scene">Baked <see cref="Scene"/>.</param>
        /// <returns>A predicate suitable for <see cref="DaeExport.ToDae"/>.</returns>
        public static Func<GlbPrimitive, MeshMetadata?, bool> DefaultInclude(Scene scene)
        {
            if (scene == null) throw new ArgumentNullException(nameof(scene));
            var hidden = new HashSet<string>(StringComparer.Ordinal);
            foreach (var kv in scene.LayerHidden)
            {
                if (kv.Value)
                {
                    hidden.Add(kv.Key);
                }
            }
            return (_, meta) =>
            {
                string layer = meta?.Layer ?? "";
                return !(LocationTags.IsMatch(layer) || hidden.Contains(layer));
            };
        }

        private static string FormatGeneral(double v)
        {
            if (v == 0.0) return "0";
            if (double.IsNaN(v) || double.IsInfinity(v)) return v.ToString(CultureInfo.InvariantCulture);
            double abs = Math.Abs(v);
            int exp = (int)Math.Floor(Math.Log10(abs));
            if (exp >= -4 && exp < 6)
            {
                int decimals = Math.Max(0, 5 - exp);
                string s = v.ToString($"F{decimals}", CultureInfo.InvariantCulture);
                return decimals > 0 ? s.TrimEnd('0').TrimEnd('.') : s;
            }
            string sci = v.ToString("e5", CultureInfo.InvariantCulture);
            int ePos = sci.IndexOf('e');
            string mant = sci.Substring(0, ePos).TrimEnd('0').TrimEnd('.');
            string expPart = sci.Substring(ePos + 1);
            char sign = expPart[0];
            string digits = expPart.Substring(1).TrimStart('0');
            if (digits.Length == 0) digits = "0";
            if (digits.Length < 2) digits = "0" + digits;
            return $"{mant}e{sign}{digits}";
        }

        /// <summary>Builds the KML 2.2 document placing one COLLADA model at <paramref name="location"/>.</summary>
        /// <param name="name">Placemark name.</param>
        /// <param name="location">Geographic origin placement.</param>
        /// <param name="modelHref">Relative path of the <c>.dae</c> inside the KMZ archive.</param>
        /// <param name="altitude">Altitude in metres, interpreted per <paramref name="altitudeMode"/>.</param>
        /// <param name="altitudeMode"><c>relativeToGround</c> (default), <c>absolute</c>, or <c>clampToGround</c>.</param>
        /// <param name="height">Model height in metres, used to frame camera range.</param>
        /// <returns>Formatted KML 2.2 XML document string.</returns>
        public static string ToKml(
            string name,
            GeoLocation location,
            string modelHref,
            double altitude = 0.0,
            string altitudeMode = "relativeToGround",
            double height = 0.0)
        {
            if (location == null) throw new ArgumentNullException(nameof(location));
            bool modeValid = false;
            for (int i = 0; i < AltitudeModes.Count; i++)
            {
                if (AltitudeModes[i] == altitudeMode)
                {
                    modeValid = true;
                    break;
                }
            }
            if (!modeValid)
            {
                throw new ArgumentException(
                    $"altitudeMode must be one of ({string.Join(", ", AltitudeModes)}), not '{altitudeMode}'",
                    nameof(altitudeMode));
            }
            double latVal = location.Latitude == 0.0 ? 0.0 : location.Latitude;
            double lonVal = location.Longitude == 0.0 ? 0.0 : location.Longitude;
            double headVal = location.Heading == 0.0 ? 0.0 : location.Heading;
            string lat = latVal.ToString("F8", CultureInfo.InvariantCulture);
            string lon = lonVal.ToString("F8", CultureInfo.InvariantCulture);
            string viewRange = Math.Max(200.0, 4.0 * height).ToString("F0", CultureInfo.InvariantCulture);
            string heading = headVal.ToString("F6", CultureInfo.InvariantCulture);

            return
                "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n" +
                "<kml xmlns=\"http://www.opengis.net/kml/2.2\"><Document>" +
                $"<name>{DaeExport.XmlAttr(name)}</name><Placemark><name>{DaeExport.XmlAttr(name)}</name>" +
                $"<LookAt><longitude>{lon}</longitude><latitude>{lat}</latitude>" +
                "<altitude>0</altitude><heading>0</heading><tilt>60</tilt>" +
                $"<range>{viewRange}</range><altitudeMode>relativeToGround</altitudeMode></LookAt>" +
                $"<Model><altitudeMode>{altitudeMode}</altitudeMode>" +
                $"<Location><longitude>{lon}</longitude><latitude>{lat}</latitude>" +
                $"<altitude>{FormatGeneral(altitude)}</altitude></Location>" +
                $"<Orientation><heading>{heading}</heading><tilt>0</tilt><roll>0</roll></Orientation>" +
                "<Scale><x>1</x><y>1</y><z>1</z></Scale>" +
                $"<Link><href>{DaeExport.XmlAttr(modelHref)}</href></Link></Model></Placemark></Document></kml>\n";
        }

        private static byte[] BuildKmzArchive(
            GeoLocation location,
            Scene scene,
            string label,
            double altitude,
            string altitudeMode,
            Func<GlbPrimitive, MeshMetadata?, bool>? include)
        {
            DaeDocument doc = DaeExport.ToDae(
                scene,
                textureDir: "textures",
                include: include ?? DefaultInclude(scene),
                name: label);
            double height = doc.Bounds.HasValue ? doc.Bounds.Value.Max.Z : 0.0;
            string kml = ToKml(
                label,
                location,
                "models/model.dae",
                altitude: altitude,
                altitudeMode: altitudeMode,
                height: height);

            var utf8 = new UTF8Encoding(false);
            using (var ms = new MemoryStream())
            {
                using (var archive = new ZipArchive(ms, ZipArchiveMode.Create, leaveOpen: true, entryNameEncoding: utf8))
                {
                    WriteZipEntry(archive, "doc.kml", utf8.GetBytes(kml));
                    WriteZipEntry(archive, "models/model.dae", utf8.GetBytes(doc.Xml));
                    foreach (var kv in doc.Textures)
                    {
                        WriteZipEntry(archive, $"models/{kv.Key}", kv.Value);
                    }
                }
                return ms.ToArray();
            }
        }

        private static void WriteZipEntry(ZipArchive archive, string entryName, byte[] data)
        {
            ZipArchiveEntry entry = archive.CreateEntry(entryName, CompressionLevel.Optimal);
            using (Stream s = entry.Open())
            {
                s.Write(data, 0, data.Length);
            }
        }

        /// <summary>Builds a KMZ archive in memory from an <c>.skp</c> file path.</summary>
        /// <param name="skpPath">Source <c>.skp</c> file path.</param>
        /// <param name="location">Explicit placement; read from the model's <c>GeoReference</c> when <c>null</c>.</param>
        /// <param name="altitude">Altitude in metres.</param>
        /// <param name="altitudeMode">KML altitude mode.</param>
        /// <param name="include">Optional primitive filter; <see cref="DefaultInclude"/> when <c>null</c>.</param>
        /// <param name="scene">Optional pre-built scene to reuse.</param>
        /// <param name="name">Optional placemark name; defaults to the file stem.</param>
        /// <param name="parseOptions">Optional parse options.</param>
        /// <returns>ZIP-compressed KMZ archive bytes.</returns>
        public static byte[] ToKmzBytes(
            string skpPath,
            GeoLocation? location = null,
            double altitude = 0.0,
            string altitudeMode = "relativeToGround",
            Func<GlbPrimitive, MeshMetadata?, bool>? include = null,
            Scene? scene = null,
            string? name = null,
            SkpParseOptions? parseOptions = null)
        {
            if (string.IsNullOrEmpty(skpPath))
            {
                throw new ArgumentException("SKP path cannot be null or empty.", nameof(skpPath));
            }
            GeoLocation? resolvedLocation = location;
            if (resolvedLocation == null)
            {
                resolvedLocation = LocationFromModel(SkpFile.Open(skpPath, parseOptions));
                if (resolvedLocation == null)
                {
                    throw new InvalidOperationException(
                        $"{skpPath} is not geo-located in SketchUp; pass location: new GeoLocation(latitude, longitude)");
                }
            }
            Scene resolvedScene = scene ?? SkpFile.BuildScene(skpPath, parseOptions);
            string stem = Path.GetFileNameWithoutExtension(skpPath);
            string label = !string.IsNullOrEmpty(name) ? name! : (!string.IsNullOrEmpty(stem) ? stem : "model");
            return BuildKmzArchive(resolvedLocation, resolvedScene, label, altitude, altitudeMode, include);
        }

        /// <summary>Builds a KMZ archive in memory from an <c>.skp</c> byte buffer.</summary>
        /// <param name="skpBuffer">Raw <c>.skp</c> file bytes.</param>
        /// <param name="location">Explicit placement; read from the model's <c>GeoReference</c> when <c>null</c>.</param>
        /// <param name="altitude">Altitude in metres.</param>
        /// <param name="altitudeMode">KML altitude mode.</param>
        /// <param name="include">Optional primitive filter; <see cref="DefaultInclude"/> when <c>null</c>.</param>
        /// <param name="scene">Optional pre-built scene to reuse.</param>
        /// <param name="name">Optional placemark name; defaults to <c>"model"</c>.</param>
        /// <param name="parseOptions">Optional parse options.</param>
        /// <returns>ZIP-compressed KMZ archive bytes.</returns>
        public static byte[] ToKmzBytes(
            byte[] skpBuffer,
            GeoLocation? location = null,
            double altitude = 0.0,
            string altitudeMode = "relativeToGround",
            Func<GlbPrimitive, MeshMetadata?, bool>? include = null,
            Scene? scene = null,
            string? name = null,
            SkpParseOptions? parseOptions = null)
        {
            if (skpBuffer == null) throw new ArgumentNullException(nameof(skpBuffer));
            GeoLocation? resolvedLocation = location;
            if (resolvedLocation == null)
            {
                resolvedLocation = LocationFromModel(SkpFile.Parse(skpBuffer, parseOptions));
                if (resolvedLocation == null)
                {
                    throw new InvalidOperationException(
                        "<buffer> is not geo-located in SketchUp; pass location: new GeoLocation(latitude, longitude)");
                }
            }
            Scene resolvedScene = scene ?? SkpFile.BuildScene(skpBuffer, parseOptions);
            string label = !string.IsNullOrEmpty(name) ? name! : "model";
            return BuildKmzArchive(resolvedLocation, resolvedScene, label, altitude, altitudeMode, include);
        }

        /// <summary>Writes a Google Earth <c>.kmz</c> file for an <c>.skp</c> file path.</summary>
        /// <param name="skpPath">Source <c>.skp</c> file path.</param>
        /// <param name="outputPath">Destination <c>.kmz</c> file path.</param>
        /// <param name="location">Explicit placement; read from the model's <c>GeoReference</c> when <c>null</c>.</param>
        /// <param name="altitude">Altitude in metres.</param>
        /// <param name="altitudeMode">KML altitude mode.</param>
        /// <param name="include">Optional primitive filter; <see cref="DefaultInclude"/> when <c>null</c>.</param>
        /// <param name="scene">Optional pre-built scene to reuse.</param>
        /// <param name="name">Optional placemark name; defaults to the input stem.</param>
        /// <param name="parseOptions">Optional parse options.</param>
        public static void ExportKmz(
            string skpPath,
            string outputPath,
            GeoLocation? location = null,
            double altitude = 0.0,
            string altitudeMode = "relativeToGround",
            Func<GlbPrimitive, MeshMetadata?, bool>? include = null,
            Scene? scene = null,
            string? name = null,
            SkpParseOptions? parseOptions = null)
        {
            if (string.IsNullOrEmpty(outputPath))
            {
                throw new ArgumentException("Output path cannot be null or empty.", nameof(outputPath));
            }
            byte[] data = ToKmzBytes(skpPath, location, altitude, altitudeMode, include, scene, name, parseOptions);
            string? dir = Path.GetDirectoryName(outputPath);
            if (!string.IsNullOrEmpty(dir) && !Directory.Exists(dir))
            {
                Directory.CreateDirectory(dir);
            }
            File.WriteAllBytes(outputPath, data);
        }

        /// <summary>Alias for <see cref="ExportKmz"/> matching Python's <c>kmz.export</c>.</summary>
        /// <param name="skpPath">Source <c>.skp</c> file path.</param>
        /// <param name="outputPath">Destination <c>.kmz</c> file path.</param>
        /// <param name="location">Explicit placement; read from the model's <c>GeoReference</c> when <c>null</c>.</param>
        /// <param name="altitude">Altitude in metres.</param>
        /// <param name="altitudeMode">KML altitude mode.</param>
        /// <param name="include">Optional primitive filter; <see cref="DefaultInclude"/> when <c>null</c>.</param>
        /// <param name="scene">Optional pre-built scene to reuse.</param>
        /// <param name="name">Optional placemark name; defaults to the input stem.</param>
        /// <param name="parseOptions">Optional parse options.</param>
        public static void Export(
            string skpPath,
            string outputPath,
            GeoLocation? location = null,
            double altitude = 0.0,
            string altitudeMode = "relativeToGround",
            Func<GlbPrimitive, MeshMetadata?, bool>? include = null,
            Scene? scene = null,
            string? name = null,
            SkpParseOptions? parseOptions = null)
        {
            ExportKmz(skpPath, outputPath, location, altitude, altitudeMode, include, scene, name, parseOptions);
        }
    }
}
