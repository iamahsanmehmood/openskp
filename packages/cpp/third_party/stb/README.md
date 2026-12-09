# Vendored stb headers

`stb_image.h` (v2.28) and `stb_image_write.h` (v1.16) from Sean Barrett's
[nothings/stb](https://github.com/nothings/stb), copied from the pinned
`tinygltf` commit (`488a70a3df62a4df1a736e9e56fb8836580c4888`) so
`src/glb_textures.cpp` (used by `src/instanced_scene.cpp`) builds without
fetching `tinygltf` when `OPENSKP_ENABLE_GLTF=OFF`.

License: dual-licensed under Public Domain (Unlicense) and MIT; see the
license notice at the end of each header.
