# Read a SketchUp model and export a GLB

This example uses OpenSkp's C++ API to print a model summary and export the
placed geometry. The sample has two top-level instances, Table and Chair.
The definition count also includes their nested components.

From the repository root, with Git, CMake 3.21 or newer, a C compiler and a
C++17 compiler:

```sh
cd examples/cpp
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build --config Release
./build/skp_to_glb ../web-viewer/samples/chair_and_table.skp
```

With a multi-configuration generator such as Visual Studio, run the executable
from `build/Release/`. CMake builds the library from `packages/cpp` and
fetches its pinned dependencies on the first configure.

```text
SketchUp version: {17.0.1}
Definitions: 9
Tags: 3
Materials: 4
Top-level instances:
  Table
  Chair
Wrote chair_and_table.glb
```

Pass a different `.skp` path to inspect another model. The example writes the
GLB in the same directory as its input. If that name already exists, move it
or choose a different input filename before running the example again.
