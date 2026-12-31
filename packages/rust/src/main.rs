//! The `openskp` command: `openskp info`, `openskp convert` and
//! `openskp purge`, with the options and the output of the Python package's
//! command of the same name.

use std::error::Error;
use std::ffi::OsString;
use std::io::{self, Write as _};
use std::path::{Path, PathBuf};
use std::process::ExitCode;

use openskp::{
    export_dae, export_dxf, export_glb, export_ifc, export_instanced_glb, export_json, export_kmz,
    export_obj, export_ply, export_stl, export_usd_instanced, purge_file, to_json_string,
    DaeOptions, GeoLocation, GlbOptions, InstancedGlbOptions, JsonValue, KmzOptions, ParseOptions,
    PurgeOptions, SkpFile, UsdOptions, METRES_TO_INCHES, METRES_TO_MM,
};

const FORMATS: &str = ".glb, .obj, .stl, .ply, .dxf, .ifc, .json, .dae, .kmz, .usda";

const USAGE: &str = "usage: openskp [-h] [--version] COMMAND ...

Inspect and convert SketchUp (.skp) files.

commands:
  info FILE [--json]        Show metadata and entity counts for a .skp file
  convert FILE OUTPUT       Convert a .skp file to the format of OUTPUT's extension
  purge FILE [OUTPUT]       Write a copy of a 2021+ .skp file without unused data

options:
  -h, --help                Show this help message and exit
  --version                 Show the version and exit

Run 'openskp COMMAND --help' for a command's options.
";

const INFO_USAGE: &str = "usage: openskp info [-h] [--json] FILE

Show metadata and entity counts for a .skp file.

options:
  -h, --help   Show this help message and exit
  --json       Format output as JSON
";

const CONVERT_USAGE: &str = "usage: openskp convert [-h] [options] FILE OUTPUT

Convert a .skp file. The format is inferred from OUTPUT's extension:
.glb, .obj, .stl, .ply, .dxf, .ifc, .json, .dae, .kmz, .usda

options:
  -h, --help             Show this help message and exit

.kmz placement (a model geo-located in SketchUp is placed from its own location):
  --latitude DEGREES     Latitude of the model origin
  --longitude DEGREES    Longitude of the model origin
  --heading DEGREES      Degrees clockwise from true north that the model's
                         green (+Y) axis points to (default 0)

.glb options (a .glb file is written in metres, glTF's own unit):
  --textures             Embed the texture images (off by default: they can make
                         the file much larger)
  --instanced            Store each component's mesh once and place it with
                         transforms, instead of a copy for every placement
  --single-surface       Write each face once with the front's paint,
                         double-sided (front wins where front and back differ)
";

const PURGE_USAGE: &str = "usage: openskp purge [-h] [--dry-run] [--json] FILE [OUTPUT]

Write a copy of a SketchUp 2021 or later .skp file without unused definitions,
materials, tags, empty tag folders, styles and thumbnails. FILE is not changed.

options:
  -h, --help   Show this help message and exit
  --dry-run    Only report what would be removed
  --json       Format output as JSON
";

/// Why a command did not finish.
enum Failure {
    /// The arguments do not parse: the usage text and what is wrong (exit 2).
    Usage(&'static str, String),
    /// The command could not do its work (exit 1).
    Failed(String),
}

impl<E: Error> From<E> for Failure {
    fn from(e: E) -> Self {
        Failure::Failed(e.to_string())
    }
}

fn failed(message: impl Into<String>) -> Failure {
    Failure::Failed(message.into())
}

fn main() -> ExitCode {
    match run(std::env::args_os().skip(1).collect()) {
        Ok(()) => ExitCode::SUCCESS,
        Err(Failure::Usage(usage, message)) => {
            let first = usage.lines().next().unwrap_or_default();
            eprintln!("{first}\nopenskp: error: {message}");
            ExitCode::from(2)
        }
        Err(Failure::Failed(message)) => {
            eprintln!("Error: {message}");
            ExitCode::FAILURE
        }
    }
}

/// Writes to stdout; a closed pipe (`openskp info x.skp | head -1`) comes back
/// as an error instead of the panic `print!` would raise.
fn print(text: &str) -> Result<(), Failure> {
    let mut out = io::stdout().lock();
    match out.write_all(text.as_bytes()).and_then(|()| out.flush()) {
        Err(e) if e.kind() != io::ErrorKind::BrokenPipe => Err(e.into()),
        _ => Ok(()),
    }
}

fn run(args: Vec<OsString>) -> Result<(), Failure> {
    let Some(first) = args.first() else {
        return print(USAGE);
    };
    match first.to_str() {
        Some("-h" | "--help") => print(USAGE),
        Some("--version") => print(&format!("openskp {}\n", env!("CARGO_PKG_VERSION"))),
        Some("info") => info(Arguments::parse(INFO_USAGE, &args[1..], &["--json"], &[])?),
        Some("convert") => convert(Arguments::parse(
            CONVERT_USAGE,
            &args[1..],
            &["--textures", "--instanced", "--single-surface"],
            &["--latitude", "--longitude", "--heading"],
        )?),
        Some("purge") => purge(Arguments::parse(
            PURGE_USAGE,
            &args[1..],
            &["--dry-run", "--json"],
            &[],
        )?),
        // `openskp model.skp` is `openskp info model.skp`.
        name if args.len() == 1 && !name.is_some_and(|n| n.starts_with('-')) => {
            info(Arguments::parse(INFO_USAGE, &args, &[], &[])?)
        }
        _ => Err(Failure::Usage(
            USAGE,
            format!(
                "unknown command '{}' (choose from info, convert, purge)",
                first.to_string_lossy()
            ),
        )),
    }
}

/// One command's arguments, split into flags, numbers and paths.
struct Arguments {
    usage: &'static str,
    help: bool,
    flags: Vec<&'static str>,
    numbers: Vec<(&'static str, f64)>,
    paths: Vec<PathBuf>,
}

impl Arguments {
    fn parse(
        usage: &'static str,
        args: &[OsString],
        flags: &[&'static str],
        numbers: &[&'static str],
    ) -> Result<Self, Failure> {
        let mut parsed = Arguments {
            usage,
            help: false,
            flags: Vec::new(),
            numbers: Vec::new(),
            paths: Vec::new(),
        };
        let mut only_paths = false;
        let mut rest = args.iter();
        while let Some(arg) = rest.next() {
            let text = arg.to_string_lossy();
            if only_paths || !text.starts_with('-') || text == "-" {
                parsed.paths.push(arg.into());
                continue;
            }
            let (name, inline) = match text.split_once('=') {
                Some((name, value)) => (name, Some(value.to_string())),
                None => (&*text, None),
            };
            if let Some(number) = numbers.iter().find(|n| **n == name) {
                let value = inline
                    .or_else(|| rest.next().map(|v| v.to_string_lossy().into_owned()))
                    .ok_or_else(|| parsed.error(format!("argument {name}: expected a value")))?;
                let value = value.trim().parse().map_err(|_| {
                    parsed.error(format!("argument {name}: invalid number: '{value}'"))
                })?;
                parsed.numbers.push((number, value));
            } else if let (Some(flag), None) = (flags.iter().find(|f| **f == name), &inline) {
                parsed.flags.push(flag);
            } else if matches!(&*text, "-h" | "--help") {
                parsed.help = true;
            } else if text == "--" {
                only_paths = true;
            } else {
                return Err(parsed.error(format!("unrecognized argument: {text}")));
            }
        }
        Ok(parsed)
    }

    fn error(&self, message: String) -> Failure {
        Failure::Usage(self.usage, message)
    }

    fn flag(&self, name: &str) -> bool {
        self.flags.contains(&name)
    }

    /// The last value given for a number option.
    fn number(&self, name: &str) -> Option<f64> {
        let given = self.numbers.iter().rev();
        given.filter(|(n, _)| *n == name).map(|(_, v)| *v).next()
    }

    fn paths<const N: usize>(&self, names: [&str; N]) -> Result<[&Path; N], Failure> {
        if let Some(extra) = self.paths.get(N) {
            return Err(self.error(format!("unrecognized argument: {}", extra.display())));
        }
        if self.paths.len() < N {
            return Err(self.error(format!(
                "the following arguments are required: {}",
                names[self.paths.len()..].join(", ")
            )));
        }
        Ok(std::array::from_fn(|i| self.paths[i].as_path()))
    }
}

/// A control character or line break as Python's `repr` spells it.
fn escape(c: char) -> String {
    match c {
        '\n' => "\\n".to_string(),
        '\r' => "\\r".to_string(),
        '\t' => "\\t".to_string(),
        c if (c as u32) < 0x100 => format!("\\x{:02x}", c as u32),
        c => format!("\\u{:04x}", c as u32),
    }
}

/// A name from the file for one line of terminal output. Names come from
/// whoever made the file: a newline would forge a row of the table and an ANSI
/// escape would drive the terminal, so both are escaped. A name that starts or
/// ends with a space is quoted to keep that visible.
fn display_name(name: &str) -> String {
    let breaks = |c: char| c.is_control() || matches!(c, '\u{2028}' | '\u{2029}');
    let edge = |c: Option<char>| c.is_some_and(|c| c.is_whitespace() && !breaks(c));
    if edge(name.chars().next()) || edge(name.chars().next_back()) {
        let quote = if name.contains('\'') && !name.contains('"') {
            '"'
        } else {
            '\''
        };
        let mut out = String::from(quote);
        for c in name.chars() {
            if c == quote || c == '\\' {
                out.extend(['\\', c]);
            } else if breaks(c) || (c.is_whitespace() && c != ' ') {
                out.push_str(&escape(c));
            } else {
                out.push(c);
            }
        }
        out.push(quote);
        return out;
    }
    let escaped = |c: char| {
        if breaks(c) {
            escape(c)
        } else {
            c.to_string()
        }
    };
    name.chars().map(escaped).collect()
}

fn purge(args: Arguments) -> Result<(), Failure> {
    if args.help {
        return print(PURGE_USAGE);
    }
    let (src, dst) = match args.paths.len() {
        2 => {
            let [src, dst] = args.paths(["FILE", "OUTPUT"])?;
            (src, Some(dst))
        }
        _ => {
            let [src] = args.paths(["FILE"])?;
            (src, None)
        }
    };
    let dry_run = args.flag("--dry-run");
    if dst.is_none() && !dry_run {
        return Err(failed("give an output path, or --dry-run to only report"));
    }
    let result = purge_file(src, dst, &PurgeOptions { dry_run })?;
    if args.flag("--json") {
        return print(&format!("{}\n", to_json_string(&result.to_json(), 2)));
    }
    print(&format!("{}\n", result.format_text()))
}

fn info(args: Arguments) -> Result<(), Failure> {
    if args.help {
        return print(INFO_USAGE);
    }
    let [src] = args.paths(["FILE"])?;
    let model = SkpFile::open(src)?.parse(&ParseOptions::default())?;

    let version = model.version.trim_matches(['{', '}']);
    let units = model.units.as_deref().filter(|u| !u.is_empty());
    let units = units.unwrap_or("unknown");
    let definitions = || std::iter::once(model.root()).chain(model.definitions.values());
    let counts = [
        ("definitions", model.definitions.len()),
        ("instances", definitions().map(|d| d.instances.len()).sum()),
        ("faces", definitions().map(|d| d.faces.len()).sum()),
        ("tags", model.layers.len()),
        ("materials", model.materials.len()),
    ];
    let tags: Vec<&str> = model.layers.iter().map(|l| l.name.as_str()).collect();
    let materials: Vec<&str> = model.materials.iter().map(|m| m.name.as_str()).collect();

    if args.flag("--json") {
        let names = |names: &[&str]| {
            let mut array = JsonValue::array();
            for name in names {
                array.push(*name);
            }
            array
        };
        let mut out = JsonValue::object();
        out.set("file", src.display().to_string());
        out.set("version", version);
        out.set("units", units);
        for (name, count) in counts {
            out.set(name, count as i64);
        }
        out.set("tag_list", names(&tags));
        out.set("material_list", names(&materials));
        return print(&format!("{}\n", to_json_string(&out, 2)));
    }

    let list = |names: &[&str]| {
        if names.is_empty() {
            return "(none)".to_string();
        }
        let names: Vec<String> = names.iter().map(|n| display_name(n)).collect();
        names.join(", ")
    };
    let mut out = String::new();
    let mut row = |label: &str, value: &str| {
        out.push_str(&format!("{label:<15} {value}\n"));
    };
    row("File:", &src.display().to_string());
    row("Version:", version);
    row("Units:", units);
    for (name, count) in counts {
        let label = format!("{}{}:", name[..1].to_uppercase(), &name[1..]);
        row(&label, &count.to_string());
    }
    row("Tag list:", &list(&tags));
    row("Material list:", &list(&materials));
    print(&out)
}

fn convert(args: Arguments) -> Result<(), Failure> {
    if args.help {
        return print(CONVERT_USAGE);
    }
    let [src, dst] = args.paths(["FILE", "OUTPUT"])?;
    let ext = dst
        .extension()
        .map(|e| format!(".{}", e.to_string_lossy().to_lowercase()))
        .unwrap_or_default();
    if ext.is_empty() {
        return Err(failed(format!(
            "Output path '{}' has no file extension. Supported formats: {FORMATS}",
            dst.display()
        )));
    }
    if !FORMATS.split(", ").any(|f| f == ext) {
        return Err(failed(format!(
            "Unsupported output format '{ext}'. Supported formats: {FORMATS}"
        )));
    }

    let latitude = args.number("--latitude");
    let longitude = args.number("--longitude");
    let heading = args.number("--heading");
    if ext != ".kmz" && !args.numbers.is_empty() {
        return Err(failed(
            "--latitude/--longitude/--heading only apply to .kmz output",
        ));
    }
    if ext != ".glb" && !args.flags.is_empty() {
        return Err(failed(
            "--textures/--instanced/--single-surface only apply to .glb output",
        ));
    }
    let location = match (latitude, longitude) {
        (Some(lat), Some(lon)) => Some(GeoLocation::new(lat, lon, heading.unwrap_or(0.0))?),
        (None, None) if heading.is_some() => {
            return Err(failed("--heading needs --latitude and --longitude"));
        }
        (None, None) => None,
        _ => return Err(failed("pass both --latitude and --longitude")),
    };

    let skp = SkpFile::open(src)?;
    let options = ParseOptions::default().with_single_surface(args.flag("--single-surface"));
    match ext.as_str() {
        ".kmz" => {
            let options = KmzOptions {
                location,
                ..KmzOptions::default()
            };
            export_kmz(&skp, dst, &options)?;
        }
        ".usda" => {
            let scene = skp.build_instanced_scene(&options)?;
            export_usd_instanced(&scene, dst, &UsdOptions::default())?;
        }
        ".glb" if args.flag("--instanced") => {
            let scene = skp.build_instanced_scene(&options)?;
            let options = InstancedGlbOptions::new().with_textures(args.flag("--textures"));
            create_parent(dst)?;
            export_instanced_glb(&scene, dst, &options)?;
        }
        _ => {
            let scene = skp.build_scene(&options)?;
            create_parent(dst)?;
            match ext.as_str() {
                ".glb" => {
                    let options = GlbOptions::new().with_textures(args.flag("--textures"));
                    export_glb(&scene, dst, &options)?;
                }
                ".json" => export_json(&skp.parse(&options)?, dst, Some(&scene), 2)?,
                ".dae" => {
                    export_dae(&scene, dst, &DaeOptions::default())?;
                }
                ".obj" => export_obj(&scene, dst, true)?,
                ".stl" => export_stl(&scene, dst, false, 1.0)?,
                ".ply" => export_ply(&scene, dst, false)?,
                ".dxf" => export_dxf(&scene, dst, METRES_TO_INCHES, "polyface")?,
                ".ifc" => export_ifc(&scene, dst, METRES_TO_MM, "IFC4", None, false)?,
                _ => unreachable!("the extension was checked against FORMATS"),
            }
        }
    }
    print(&format!(
        "Converted {} -> {}\n",
        src.display(),
        dst.display()
    ))
}

/// Some exporters expect the output directory to exist.
fn create_parent(path: &Path) -> io::Result<()> {
    match path.parent() {
        Some(dir) if !dir.as_os_str().is_empty() => std::fs::create_dir_all(dir),
        _ => Ok(()),
    }
}
