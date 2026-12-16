#!/usr/bin/env python3
"""
OpenSKP — Export to GLB Example

Converts a SketchUp file to GLB (binary glTF 2.0) format
for use in Three.js, Blender, or any 3D viewer.
"""

from openskp import SkpFile
from openskp.export import glb

# Parse the SKP file
skp = SkpFile.open("model.skp")
skp.parse()

# Export to GLB in metres, glTF's own unit. The API's default is still
# millimetres ("mm") and changes to metres in a later release.
glb.export(skp, "output.glb", units="m")
print("GLB exported successfully!")

# Also embed the textures, and keep each component's mesh once instead of
# copying it for every placement.
from openskp.export import instanced_glb

instanced_glb.export(skp, "output_instanced.glb", units="m", textures=True)

# For path tracers such as Blender Cycles, write each face once as a
# double-sided surface using the front's paint (where front and back have
# different paint, the front wins).
glb.export(skp, "output_single_surface.glb", units="m", textures=True, single_surface=True)
