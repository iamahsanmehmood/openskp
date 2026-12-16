using System;

namespace OpenSkp
{
    /// <summary>Mirrors Microsoft.Extensions.Logging's LogLevel split without
    /// taking a dependency on it: "Debug" for fine-grained per-record/
    /// per-instance detail, "Information" for start/stage/completion
    /// summaries, and "Warning" for non-fatal partial-read or export
    /// warnings.</summary>
    public enum SkpLogLevel
    {
        /// <summary>Fine-grained per-record or per-instance diagnostic detail.</summary>
        Debug,
        /// <summary>High-level start, stage, and completion summaries.</summary>
        Information,
        /// <summary>Non-fatal partial-read, skipped-texture, or export fidelity warnings.</summary>
        Warning,
    }

    /// <summary>One progress update during a long parse/scene-bake walk.</summary>
    public readonly struct SkpParseProgress
    {
        /// <summary>Which stage is reporting, e.g. "tlv_walk",
        /// "legacy_defs", "build_scene".</summary>
        public string Stage { get; }

        /// <summary>Units completed so far (records, definitions, or
        /// instances, depending on Stage).</summary>
        public long Current { get; }

        /// <summary>Total units expected for this stage.</summary>
        public long Total { get; }

        /// <summary>Initializes one progress snapshot for <paramref name="stage"/>.</summary>
        public SkpParseProgress(string stage, long current, long total)
        {
            Stage = stage;
            Current = current;
            Total = total;
        }
    }

    /// <summary>Optional progress/log hooks for a parse or scene-bake call.
    /// openskp never logs or prints on its own - callers that want
    /// visibility into a parse (progress through a large file, which stage
    /// is running, when it completes) pass a <see cref="SkpParseOptions"/>
    /// with <see cref="Progress"/>/<see cref="OnLog"/> set, wiring into
    /// whatever logging/monitoring the host application already uses.
    /// Silent by default: with no options, nothing is called.</summary>
    public sealed class SkpParseOptions
    {
        /// <summary>Reports periodically (every <see cref="ParseTuning.ProgressInterval"/>
        /// units) during a long walk, using the BCL's standard IProgress&lt;T&gt;
        /// convention - so a caller can report "N of M processed" without any
        /// extra pass over the data.</summary>
        public IProgress<SkpParseProgress>? Progress { get; set; }

        /// <summary>Called for start/stage/completion messages.</summary>
        public Action<SkpLogLevel, string>? OnLog { get; set; }

        /// <summary>Colour of a face side with no paint on it or on any
        /// enclosing instance when building a scene: <c>"style"</c> (default)
        /// uses the model's front and back face colours
        /// (<see cref="SkpModel.FaceFrontColor"/> /
        /// <see cref="SkpModel.FaceBackColor"/>), while <c>"tag"</c> uses the
        /// colour of the face's tag as one double-sided primitive.</summary>
        public string UnpaintedFaces { get; set; } = "style";

        /// <summary>Bake loose edges (edges no face uses) into
        /// <see cref="Scene.CurveSets"/> and
        /// <see cref="InstancedScene.CurveResources"/>. Defaults to <c>true</c>;
        /// set to <c>false</c> to skip loose-edge chaining and arc solving.</summary>
        public bool IncludeCurveSets { get; set; } = true;

        /// <summary>Keep a texture that is not PNG or JPEG in
        /// <see cref="Scene.Textures"/> and <see cref="InstancedScene.Textures"/>
        /// in its own format (<c>image/tiff</c>, <c>image/gif</c>,
        /// <c>image/bmp</c>, <c>image/x-tga</c>, <c>image/webp</c>,
        /// <c>image/vnd.adobe.photoshop</c>, <c>image/vnd.ms-dds</c>,
        /// <c>image/jp2</c>) instead of leaving it out with a warning. Off by
        /// default because glTF carries only PNG and JPEG.</summary>
        public bool OriginalTextures { get; set; }

        /// <summary>Also emit faces, loose edges, and (in <see cref="SkpFile.BuildScene(byte[], SkpParseOptions?)"/>)
        /// group/component placements carrying SketchUp's own "Hide" flag. Off by
        /// default: SketchUp does not draw them. In
        /// <see cref="SkpFile.BuildInstancedScene(byte[], SkpParseOptions?)"/>,
        /// hidden placements always remain in
        /// <see cref="InstancedScene.SceneHierarchy"/> with
        /// <see cref="InstancedNode.Hidden"/> set to <c>true</c>, while hidden
        /// faces inside mesh resources and hidden loose edges inside curve
        /// resources are omitted unless
        /// <see cref="IncludeHidden"/> is <c>true</c>. Tag (layer) visibility is
        /// separate and unchanged (<see cref="Scene.LayerHidden"/>).</summary>
        public bool IncludeHidden { get; set; }

        /// <summary>Optional synchronous codec used to decode and re-encode colorized
        /// JPEG textures during scene building (colorized PNG textures are baked
        /// natively without external codecs).</summary>
        public ISkpImageCodec? ImageCodec { get; set; }
    }

    /// <summary>Shared tuning constants for progress reporting.</summary>
    public static class ParseTuning
    {
        /// <summary>How often (in records/definitions/instances) to report
        /// progress during a long walk - coarse enough that it costs
        /// nothing on a 300k-definition file. Mirrors the Python port's
        /// _PROGRESS_INTERVAL.</summary>
        public const int ProgressInterval = 500;
    }

    internal static class Observability
    {
        public static void Log(SkpParseOptions? options, SkpLogLevel level, string message)
        {
            options?.OnLog?.Invoke(level, message);
        }

        public static void Progress(SkpParseOptions? options, string stage, long current, long total)
        {
            options?.Progress?.Report(new SkpParseProgress(stage, current, total));
        }
    }
}
