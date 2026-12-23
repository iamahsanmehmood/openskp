# OpenSKP

**The open-source SketchUp (`.skp`) file parser, writer, and converter — C# / .NET edition.**

Parse, write, and convert `.skp` files without SketchUp. No SDK. No license. Just code.

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](https://github.com/iamahsanmehmood/openskp/blob/main/LICENSE)
[![NuGet](https://img.shields.io/nuget/v/OpenSkp.svg?logo=nuget&logoColor=white)](https://www.nuget.org/packages/OpenSkp)

🏠 [openskp.com](https://openskp.com) · 🌐 [Try the Live Web Viewer](https://iamahsanmehmood.github.io/openskp/) · 📖 [Docs](https://iamahsanmehmood.github.io/openskp/docs/) · [Changelog](https://github.com/iamahsanmehmood/openskp/blob/main/CHANGELOG.md)

![One villa: OpenSKP reads the .skp file, converts it to GLB, IFC, DXF and more, and writes it again from code](https://raw.githubusercontent.com/iamahsanmehmood/openskp/main/assets/demo.gif)

Questions and ideas are welcome in [Discussions](https://github.com/iamahsanmehmood/openskp/discussions). If OpenSKP is useful to you, a [star on GitHub](https://github.com/iamahsanmehmood/openskp) helps others find it.

> [!IMPORTANT]
> This project was built by reverse engineering a proprietary binary format. It is not affiliated with or endorsed by Trimble Inc. or SketchUp.

---

## 🌟 What is OpenSKP?

OpenSKP is an open-source, cross-platform parser for
SketchUp binary files — reverse-engineered from both the modern **VFF
container** (SketchUp 2021+) and the classic **MFC `CArchive`** container
(SketchUp 3–2020; see [version support](https://github.com/iamahsanmehmood/openskp/blob/main/docs/LANGUAGE_PARITY.md#4-real-sketchup-file-version-support)). It gives .NET developers (desktop, cloud, and
mobile) full programmatic access to geometry, materials, components,
layers, and metadata, with no SketchUp installation and no proprietary SDK
required. The same parser and export API also ship as first-class packages
for Python, TypeScript, Dart, and C++ — see the
[project README](https://github.com/iamahsanmehmood/openskp) for the full
cross-language picture.

This package can also *write* new `.skp` files from scratch, and edit
existing ones, checked byte-for-byte in CI against the SDK-validated
Python writer (see [Writing](#-writing) below and
[Writer validation](https://github.com/iamahsanmehmood/openskp/blob/main/docs/LANGUAGE_PARITY.md#writer-validation)).

## ✨ Features

- **Full-fidelity parsing** — vertices, edges, faces, normals, UV
  coordinates, nested component hierarchies, layers/tags, materials,
  textures, styles, and dynamic-component attributes.
- **Both SketchUp file generations** — modern VFF (2021+) and classic MFC
  (SketchUp 3–2020) containers, transparently, behind one `SkpFile.Open()` call.
- **Scene baking** — an opt-in `SkpFile.BuildScene()` pass resolves the
  full placed scene graph to world-space, triangulated, export-ready
  geometry.
- **Native multi-format conversion** — glTF (GLB), Wavefront OBJ/MTL, STL,
  PLY, AutoCAD DXF (3DFACE and Polyface Mesh), IFC4 (BIM/ISO 10303-21
  STEP), and JSON — all written from scratch, no third-party CAD/BIM SDK
  involved. The DXF writer is verified against real desktop AutoCAD, not
  just lenient DXF readers. Also COLLADA 1.4.1 (`.dae`) and Google Earth
  KMZ, placed on the globe from the model's own SketchUp geo-location.
- **No practical file-size ceiling** — unlike the CLR's ~2.1 GB array/
  `MemoryStream` cap, OpenSKP's `ChunkedBuffer` and 64-bit TLV offsets
  remove that limit entirely: verified against a real 620 MB `.skp` file
  (153,586 definitions) with zero special configuration.
- **Structured observability** — opt-in progress reporting and
  location-carrying parse errors for debugging malformed or unusual files.
- **Write support** — build new classic (`SkpCreate.NewFile()`, SketchUp 2017)
  or modern 2021+ VFF (`SkpCreate.NewVffFile()`, SketchUp 2021+) `.skp` files
  from scratch: geometry (including true, editable circular/arc curves, freeform
  polylines, faces with holes cut out, and non-planar auto-triangulation),
  materials (solid + PNG/JPEG textures with positioned UVs), layers/tags, nested
  component definitions and groups, instance rotation/visibility, annotations
  (texts, dimensions, construction lines/points, section planes), scenes,
  the start camera (in VFF), and custom attribute dictionaries — or load and extend an existing
  classic file with `SkpEdit.OpenExisting()` or an existing 2021+ VFF file with
  `SkpCreate.NewVffFile(templatePath)`. No SDK at runtime; checked byte-for-byte
  in CI against the SDK-validated Python writer (see
  [Writer validation](https://github.com/iamahsanmehmood/openskp/blob/main/docs/LANGUAGE_PARITY.md#writer-validation)
  and [Writing](#-writing) below).

### 🌐 [Try the Live Web Viewer (Drag-and-Drop)](https://iamahsanmehmood.github.io/openskp/)

---

## 🚀 Installation

Install the package via the .NET CLI:

```bash
dotnet add package OpenSkp
```

Or via the NuGet Package Manager:

```powershell
Install-Package OpenSkp
```

---

## 💻 Quick Start

### 1. Parse an SKP File
Open and parse a SketchUp model to inspect its metadata:

```csharp
using System;
using OpenSkp;

class Program
{
    static void Main()
    {
        // Open and decode an SKP file
        SkpModel model = SkpFile.Open("house.skp");

        Console.WriteLine($"SketchUp File Version: {model.Version}");
        
        // Print Layer Names
        Console.WriteLine("Layers:");
        foreach (var layer in model.Layers)
        {
            Console.WriteLine($"- {layer.Name} (RGB: {layer.ColorR}, {layer.ColorG}, {layer.ColorB})");
        }

        // Print Materials List
        Console.WriteLine("Materials:");
        foreach (var material in model.Materials)
        {
            Console.WriteLine($"- {material.Name} (Opacity: {material.Transparency})");
        }

        // Walk component definitions and their geometry
        foreach (var kvp in model.Definitions)
        {
            Console.WriteLine($"Definition {kvp.Key}: {kvp.Value.Name} - {kvp.Value.Vertices.Count} vertices, {kvp.Value.Faces.Count} faces");
        }

        // model.Root holds whatever is placed directly in the model (not
        // inside any component/group), including root-level instances.
        Console.WriteLine($"Root-level instances: {model.Root.Instances.Count}");

        // Build scene graph into world-space meshes and export to DXF / IFC / GLB / OBJ / STL / PLY
        Scene scene = SkpFile.BuildScene("house.skp");
        DxfExport.ExportDxf(scene, "house.dxf");
        IfcExport.ExportIfc(scene, "house.ifc");
        GlbExport.ExportGlb(scene, "house.glb");
        ObjExport.ExportObj(scene, "house.obj");
        StlExport.ExportStl(scene, "house.stl");
        PlyExport.ExportPly(scene, "house.ply");

        // COLLADA 1.4.1, with textures written beside the .dae
        DaeExport.ExportDae(scene, "house.dae");
        // Google Earth KMZ: placed from the model's own geo-location, or pass one
        KmzExport.ExportKmz("house.skp", "house.kmz", new GeoLocation(48.8584, 2.2945));
    }
}
```

STL contains only the front winding of each SketchUp face, including faces
painted differently on each side; STL does not carry colour. GLB and the
colour-capable OBJ, PLY, DXF, IFC and Fragments exports retain separately
painted sides. When drawing or reading `GlbPrimitive.Positions` directly, add
`prim.Origin` (or call `Scene.WorldPositions(prim)`) because meshes further
than 100 m from the origin store float32 positions relative to a float64 `Origin`.

### 2. Colorized Textures in Scenes and GLB

`SkpFile.BuildScene` and `SkpFile.BuildInstancedScene`, as well as
`GlbExport.ToGlb` / `ExportGlb` and `InstancedGlbExport.ToInstancedGlb` /
`ExportInstancedGlb` with `Textures = true`, bake colorized PNG textures
natively with zero external dependencies (matching SketchUp's own shift and tint
modes within 1/255). To also bake colorized JPEG textures in scenes or GLB
exports, pass an optional `ISkpImageCodec` on `SkpParseOptions` or `GlbOptions`
— for example using
[`StbImageSharp`](https://www.nuget.org/packages/StbImageSharp) and
[`StbImageWriteSharp`](https://www.nuget.org/packages/StbImageWriteSharp)
(neither is a dependency of `OpenSkp`):

```csharp
using System.IO;
using OpenSkp;

sealed class StbJpegCodec : ISkpImageCodec
{
    public (int Width, int Height, byte[] Rgba)? Decode(byte[] data, string mimeType)
    {
        var img = StbImageSharp.ImageResult.FromMemory(
            data, StbImageSharp.ColorComponents.RedGreenBlueAlpha);
        return (img.Width, img.Height, img.Data);
    }

    public byte[] Encode(byte[] rgba, int width, int height, string mimeType, int quality = 95)
    {
        using var ms = new MemoryStream();
        new StbImageWriteSharp.ImageWriter().WriteJpg(
            rgba, width, height, StbImageWriteSharp.ColorComponents.RedGreenBlueAlpha, ms, quality);
        return ms.ToArray();
    }
}

byte[] glb = GlbExport.ToGlb(
    scene,
    new GlbOptions { Textures = true, ImageCodec = new StbJpegCodec() });
```

---

## ✏️ Writing

OpenSKP can also *create* new `.skp` files from scratch — a genuine,
from-scratch binary writer that emits a **SketchUp 2017 (`{17.0.1}`)** classic
MFC `CArchive` file (the empty document is built in code, readable in
SketchUp 2017+), with no SketchUp SDK and no file made by SketchUp involved at any point. Ports the same
feature set as the Python package's writer, verified byte-identical to
Python's own output on the same input: geometry, materials (solid +
PNG/JPEG textures), layers (with color and default visibility),
component definitions with multiple instances, groups, nested
definitions and nested group instances, per-instance rotation and
visibility, explicit per-side texture positioning, custom key/value
attribute dictionaries, circular faces and partial arcs, freeform
polyline curves, faces with holes cut out, and non-planar
auto-triangulation. `SkpEdit.OpenExisting()` loads an *existing*
legacy-format file and rebuilds it as a new builder, so more geometry can
be added before saving. See [`Create.cs`](https://github.com/iamahsanmehmood/openskp/blob/main/packages/dotnet/OpenSkp/Create.cs) for the full scope
notes.

```csharp
using OpenSkp;

var builder = SkpCreate.NewFile();

// Materials and layers
int red = builder.AddMaterial("Red", (255, 0, 0));
int roof = builder.AddLayer("Roof", color: (180, 60, 40));

// All AddComponentDefinition/AddGroup calls must come before any
// AddInstance/AddFace call - placing anything locks in the file's
// internal slot numbering for everything after it
var chair = builder.AddComponentDefinition("Chair");
using (chair)
{
    chair.AddFace(new (double, double, double)[] { (0, 0, 0), (20, 0, 0), (20, 20, 0), (0, 20, 0) });
}
builder.AddInstance(chair, translation: (50, 0, 0));
builder.AddInstance(chair, translation: (100, 0, 0), hidden: true);

builder.AddFace(
    new (double, double, double)[] { (0, 0, 0), (100, 0, 0), (100, 100, 0), (0, 100, 0) },
    material: red, layer: roof);

builder.Save("output.skp");
```

### Writing modern 2021+ VFF files (`SkpCreate.NewVffFile`)

`SkpCreate.NewVffFile()` writes native SketchUp 2021+ VFF `.skp` files (from OpenSKP's
code-built blank 2021+ document or by extending an existing 2021+ VFF file), including
scenes, camera orientation, active section planes, and material attribute dictionaries
stored in `material.xml` — verified byte-for-byte against Python's `create_vff()` and
against SketchUp's C library (`SUModelFixErrors == 0`):

```csharp
using OpenSkp;

var vff = SkpCreate.NewVffFile();
int wallMat = vff.AddMaterial("Brick", (200, 70, 50));
int walls = vff.AddLayer("Walls", (180, 60, 40));

vff.AddFace(
    new (double, double, double)[] { (0, 0, 0), (60, 0, 0), (60, 40, 0), (0, 40, 0) },
    material: wallMat, layer: walls);
vff.AddSectionPlane((0, 0, 12), (0, 0, -1), name: "Plan Cut", symbol: "P1", active: true);
vff.SetCamera((120, -100, 90), (30, 20, 0), perspective: true, fov: 38.0);
vff.AddScene("Top Plan", (30, 20, 180), (30, 20, 0), up: (0, 1, 0), perspective: false, orthoHeight: 120.0);

vff.Save("modern_2021.skp");
```

### Editing an existing file

```csharp
using OpenSkp;

var result = SkpEdit.OpenExisting("building.skp");
foreach (var w in result.Warnings) Console.WriteLine($"not fully reproduced: {w}");

result.Builder.AddCircle((0, 0, 100), (0, 0, 1), 50);
result.Builder.Save("building_edited.skp");
```

`result.Warnings` is the honest account of what couldn't be faithfully
reproduced from that specific source file. Every material/layer the
source had is reachable on `result.Builder.MaterialsByName`/
`LayersByName` without a separate lookup, and `result.Definitions` maps
each replayed component definition's own name to its builder for placing
more instances of something the source already defined.

### Generating code from a file

`Codegen.ToCSharpCode()` takes the opposite approach: instead of a
builder you keep editing, it returns a **string of source code** — a
re-runnable transcript of `SkpCreate.NewFile()` calls that rebuilds an
equivalent file when run:

```csharp
using OpenSkp;

SkpModel model = SkpFile.Open("building.skp");
Console.WriteLine(Codegen.ToCSharpCode(model));
```

Useful for handing a real model to an AI coding agent as editable
starting code, or for a diffable, reviewable text representation of a
`.skp` file. Shares the same fidelity scope as `SkpEdit.OpenExisting()`
above.

---

## ⚙️ Target Frameworks

OpenSKP targets **.NET Standard 2.0**, ensuring full compatibility with:
- **.NET 5 / 6 / 7 / 8 / 9** (Console, Web APIs, ASP.NET Core)
- **.NET Core 2.0+**
- **.NET Framework 4.6.1+** (WPF, WinForms)
- **Mono / Xamarin / .NET MAUI** (iOS, Android)

The core `OpenSkp` package has **zero NuGet dependencies** (BCL only). Direct
ThatOpen Fragments (`.frag`) export and import ship in the companion
[`OpenSkp.Fragments`](https://www.nuget.org/packages/OpenSkp.Fragments) NuGet
package (`Google.FlatBuffers >= 25.2.10`). Building and running the repository's
test projects requires the **.NET 9.0+ SDK** (`net9.0`).

---

## 🏭 Used in Production

OpenSKP powers the SketchUp import pipeline for
[FrameSmart](https://frame-smart.com/) (a 3D collaboration platform) and
[IngeTrazo](https://ingetrazo.com/) (a
SketchUp-alternative 3D modeler with a BIM → IFC bridge). Using OpenSKP in
your own project? [Open an issue](https://github.com/iamahsanmehmood/openskp/issues)
or a PR to get added here.

---

## 🖥️ Monorepo Package Ecosystem

OpenSKP is designed as a unified cross-platform monorepo:
* [Python Package](https://pypi.org/project/openskp/) (`openskp`)
* [TypeScript / JS Package](https://www.npmjs.com/package/openskp) (`openskp`)
* [.NET Package](https://www.nuget.org/packages/OpenSkp) (`OpenSkp`)
* [Dart Package](https://pub.dev/packages/openskp) (`openskp`)
* [C++ Package](https://github.com/iamahsanmehmood/openskp/releases?q=cpp-) (`OpenSkp`, source releases)

---

## 📄 License

This project is licensed under the **MIT License** — see the [LICENSE](https://github.com/iamahsanmehmood/openskp/blob/main/LICENSE) file for details.
