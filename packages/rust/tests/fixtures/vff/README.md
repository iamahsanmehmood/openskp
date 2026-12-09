# VFF average-colour fixtures

`source.png` is a 24x16 deterministic RGB gradient generated with Pillow
(`R=(x*11+3)%256`, `G=(y*17+7)%256`, `B=(x*5+y*13+19)%256`). The JPEG files are
Pillow re-encodes of that image:

- `baseline_444.jpg`: quality 82, subsampling 0
- `baseline_420.jpg`: quality 82, subsampling 2
- `progressive_420.jpg`: quality 82, subsampling 2, progressive
- `grey.jpg`: Pillow `L` conversion at quality 82

They exist only to pin `create_vff`'s PNG/JPEG average RGB decoder to the
Pillow results used by the Python writer. No SketchUp asset or screenshot is
included, and the directory is excluded from the published crate.
