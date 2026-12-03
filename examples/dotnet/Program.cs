using OpenSkp;

// Pass a different .skp path as the first argument to inspect another model.
string input = args.Length > 0
    ? args[0]
    : Path.Combine("..", "web-viewer", "samples", "chair_and_table.skp");
string output = Path.ChangeExtension(input, ".glb");

SkpModel model = SkpFile.Open(input);

Console.WriteLine($"SketchUp version: {model.Version}");
Console.WriteLine($"Component definitions: {model.Definitions.Count}");
Console.WriteLine($"Tags (layers): {model.Layers.Count}");
Console.WriteLine($"Materials: {model.Materials.Count}");

// model.Root.Instances holds what is placed directly in the model.
Console.WriteLine("Top-level components:");
foreach (Instance instance in model.Root.Instances)
{
    string name = instance.Name;
    if (name.Length == 0
        && instance.RefIdx is long refIdx
        && model.Definitions.TryGetValue(refIdx, out Definition? definition))
    {
        name = definition.Name;
    }
    Console.WriteLine($" - {(name.Length > 0 ? name : "(unnamed)")}");
}

GlbExport.ExportGlb(SkpFile.BuildScene(input), output);
Console.WriteLine($"Wrote {Path.GetFileName(output)}");
