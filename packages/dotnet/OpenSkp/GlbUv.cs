namespace OpenSkp
{
    /// <summary>Texture coordinates as glTF wants them: SketchUp's V runs up the
    /// image, glTF's runs down from the top-left corner, so V becomes 1 - V.</summary>
    internal static class GlbUv
    {
        internal static float[] Flip(float[] uvs)
        {
            var output = new float[uvs.Length];
            for (var i = 0; i + 1 < uvs.Length; i += 2)
            {
                output[i] = uvs[i];
                output[i + 1] = 1f - uvs[i + 1];
            }
            return output;
        }
    }
}
