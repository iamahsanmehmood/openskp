import type { InstancedScene, InstancedNode } from './instanced';
import { resolveGltfTextures } from './glb-textures';
import type { ImageCodec } from './glb-textures';
import { encodeIndices } from './gltf-indices';
import type { LogLevel } from './observability';

/** Options for {@link toInstancedGLB}. */
export interface InstancedGlbOptions {
  /** Embed the scene's texture images in the GLB and point each textured
   * material's `baseColorTexture` at them. Off by default, matching
   * {@link toGLB}: photographic textures can multiply the file size, and
   * the geometry alone is what most callers are after. */
  textures?: boolean;
  /** Optional synchronous codec (`decode` / `encode`, e.g. `jpeg-js`) used to
   * bake colorized JPEG textures when `textures: true` (PNG textures are baked
   * natively via `fflate`). Without it, colorized JPEGs keep their source bytes
   * and tinted material factor with one warning. */
  imageCodec?: ImageCodec;
  /** Optional log hook receiving warnings (e.g. when a non-PNG/JPEG texture
   * kept via `originalTextures: true` is omitted from the GLB). */
  onLog?: (level: LogLevel, message: string) => void;
  /** Include hidden component/group placements (`InstancedNode.hidden === true`)
   * and everything below them. Off by default, matching {@link toGLB}: hidden
   * nodes and any meshes, materials, or textures used only by them are omitted. */
  includeHidden?: boolean;
}

function hasHiddenNode(node: InstancedNode): boolean {
  if (node.hidden === true) return true;
  for (const child of node.children) {
    if (hasHiddenNode(child)) return true;
  }
  return false;
}

function collectVisibleResourceIds(root: InstancedNode): Set<string> {
  const used = new Set<string>();
  const walk = (node: InstancedNode): void => {
    if (node.hidden === true) return;
    if (node.meshResourceId !== undefined) used.add(node.meshResourceId);
    for (const child of node.children) walk(child);
  };
  walk(root);
  return used;
}

/** Wrap glTF JSON and a binary buffer into a GLB container. Shared by
 * {@link toInstancedGLB} and index.ts's `toGLB`. */
export function createGlb(json: any, binaryBuffer: Uint8Array): Uint8Array {
  // Pad by UTF-8 byte length (not string length) with spaces, per the GLB spec.
  const jsonBytes = new TextEncoder().encode(JSON.stringify(json));
  const jsonBuffer = new Uint8Array((jsonBytes.length + 3) & ~3).fill(0x20);
  jsonBuffer.set(jsonBytes);

  let paddedBinaryBuffer = binaryBuffer;
  const binaryRemainder = binaryBuffer.length % 4;
  if (binaryRemainder !== 0) {
    const padLength = 4 - binaryRemainder;
    paddedBinaryBuffer = new Uint8Array(binaryBuffer.length + padLength);
    paddedBinaryBuffer.set(binaryBuffer);
  }

  const totalLength = 12 + 8 + jsonBuffer.length + 8 + paddedBinaryBuffer.length;
  const glb = new Uint8Array(totalLength);
  const view = new DataView(glb.buffer);

  view.setUint32(0, 0x46546c67, true); // 'glTF'
  view.setUint32(4, 2, true);
  view.setUint32(8, totalLength, true);

  view.setUint32(12, jsonBuffer.length, true);
  view.setUint32(16, 0x4e4f534a, true); // 'JSON'
  glb.set(jsonBuffer, 20);

  const binHeaderOffset = 20 + jsonBuffer.length;
  view.setUint32(binHeaderOffset, paddedBinaryBuffer.length, true);
  view.setUint32(binHeaderOffset + 4, 0x004e4942, true); // 'BIN'
  glb.set(paddedBinaryBuffer, binHeaderOffset + 8);

  return glb;
}

/**
 * Export an {@link InstancedScene} to GLB (binary glTF 2.0), PRESERVING
 * instancing: each mesh resource is written to the binary buffer exactly
 * once, and every placement is a glTF node whose `mesh` points at it.
 *
 * This is what {@link toGLB} cannot do from a baked {@link SkpScene}, whose
 * primitives already have the world transform folded into their vertex
 * data - there is nothing left to share. Here, a component placed 1,000
 * times contributes one copy of its vertex/index buffers plus 1,000 node
 * transforms.
 *
 * A definition that resolves to several materials becomes ONE glTF mesh
 * with several primitives (the normal glTF representation), not several
 * nodes.
 *
 * {@link toGLB} is untouched and still produces exactly what it always has.
 *
 * @param scene - The result of {@link buildInstancedScene}
 * @param options - See {@link InstancedGlbOptions}
 * @returns GLB file as Uint8Array
 */
export function toInstancedGLB(
  scene: InstancedScene,
  options?: InstancedGlbOptions
): Uint8Array {
  const allResources = scene.meshResources || [];
  const allMaterials = scene.gltfMaterials || [];
  const allTextures = scene.textures || [];
  const includeHidden = Boolean(options?.includeHidden);
  const filterHidden = !includeHidden && hasHiddenNode(scene.sceneHierarchy);

  let resources = allResources;
  let rawMaterials = allMaterials;
  let rawTextures = allTextures;
  let matIndexMap: Map<number, number> | null = null;

  if (filterHidden) {
    const visibleIds = collectVisibleResourceIds(scene.sceneHierarchy);
    resources = allResources.filter((r) => visibleIds.has(r.id));

    const usedMatIndices = new Set<number>();
    for (const res of resources) {
      for (const prim of res.primitives) {
        if (prim.materialIndex >= 0 && prim.materialIndex < allMaterials.length) {
          usedMatIndices.add(prim.materialIndex);
        }
      }
    }
    matIndexMap = new Map<number, number>();
    const keptRawMaterials: any[] = [];
    for (let i = 0; i < allMaterials.length; i++) {
      if (usedMatIndices.has(i)) {
        matIndexMap.set(i, keptRawMaterials.length);
        keptRawMaterials.push(allMaterials[i]);
      }
    }

    const usedTexIndices = new Set<number>();
    for (const mat of keptRawMaterials) {
      const texIdx = mat?.pbrMetallicRoughness?.baseColorTexture?.index;
      if (typeof texIdx === 'number' && texIdx >= 0 && texIdx < allTextures.length) {
        usedTexIndices.add(texIdx);
      }
    }
    const texIndexMap = new Map<number, number>();
    const keptTextures: typeof allTextures = [];
    for (let i = 0; i < allTextures.length; i++) {
      if (usedTexIndices.has(i)) {
        texIndexMap.set(i, keptTextures.length);
        keptTextures.push(allTextures[i]);
      }
    }

    rawTextures = keptTextures;
    rawMaterials = keptRawMaterials.map((mat) => {
      const pbr = mat?.pbrMetallicRoughness;
      const texRef = pbr?.baseColorTexture;
      if (texRef && typeof texRef.index === 'number' && texIndexMap.has(texRef.index)) {
        const mapped = texIndexMap.get(texRef.index)!;
        if (mapped !== texRef.index) {
          return {
            ...mat,
            pbrMetallicRoughness: {
              ...pbr,
              baseColorTexture: { ...texRef, index: mapped },
            },
          };
        }
      }
      return mat;
    });
  }

  const { textures: sceneTextures, materials } = resolveGltfTextures(
    rawTextures,
    rawMaterials,
    Boolean(options?.textures),
    options?.onLog,
    options?.imageCodec
  );

  // Narrow each index buffer to UNSIGNED_SHORT where every index fits.
  // Keyed by resource id + primitive position so the layout pass and the
  // write pass below agree exactly.
  const encodedIndices = new Map<string, ReturnType<typeof encodeIndices>>();
  const encodedKey = (resId: string, primIdx: number) => `${resId}:${primIdx}`;

  let totalBinaryLength = 0;
  for (const res of resources) {
    for (let i = 0; i < res.primitives.length; i++) {
      const prim = res.primitives[i];
      const encoded = encodeIndices(prim.indices);
      encodedIndices.set(encodedKey(res.id, i), encoded);
      totalBinaryLength += prim.positions.byteLength;
      totalBinaryLength += prim.normals.byteLength;
      totalBinaryLength += prim.uvs.byteLength;
      totalBinaryLength += encoded.data.byteLength;
      // A 16-bit index buffer of odd length leaves the offset 2-byte
      // aligned; the next primitive's POSITION accessor is float32 and
      // glTF requires 4-byte alignment.
      totalBinaryLength += (4 - (totalBinaryLength % 4)) % 4;
    }
  }

  const imagePlacements: { offset: number; length: number }[] = [];
  for (const tex of sceneTextures) {
    totalBinaryLength += (4 - (totalBinaryLength % 4)) % 4;
    imagePlacements.push({ offset: totalBinaryLength, length: tex.data.length });
    totalBinaryLength += tex.data.length;
  }

  const binaryBuffer = new Uint8Array(totalBinaryLength);
  const bufferViews: any[] = [];
  const accessors: any[] = [];
  const gltfMeshes: any[] = [];
  /** mesh resource id -> index into `gltfMeshes`. */
  const meshIndexById = new Map<string, number>();

  let byteOffset = 0;

  for (const res of resources) {
    const gltfPrimitives: any[] = [];

    for (let primIdx = 0; primIdx < res.primitives.length; primIdx++) {
      const prim = res.primitives[primIdx];
      const encoded = encodedIndices.get(encodedKey(res.id, primIdx))!;
      const posByteOffset = byteOffset;
      binaryBuffer.set(
        new Uint8Array(prim.positions.buffer, prim.positions.byteOffset, prim.positions.byteLength),
        posByteOffset
      );
      byteOffset += prim.positions.byteLength;

      const normByteOffset = byteOffset;
      binaryBuffer.set(
        new Uint8Array(prim.normals.buffer, prim.normals.byteOffset, prim.normals.byteLength),
        normByteOffset
      );
      byteOffset += prim.normals.byteLength;

      const uvByteOffset = byteOffset;
      binaryBuffer.set(
        new Uint8Array(prim.uvs.buffer, prim.uvs.byteOffset, prim.uvs.byteLength),
        uvByteOffset
      );
      byteOffset += prim.uvs.byteLength;

      const indByteOffset = byteOffset;
      binaryBuffer.set(
        new Uint8Array(encoded.data.buffer, encoded.data.byteOffset, encoded.data.byteLength),
        indByteOffset
      );
      byteOffset += encoded.data.byteLength;
      byteOffset += (4 - (byteOffset % 4)) % 4;

      const posBufferViewIdx = bufferViews.length;
      bufferViews.push({
        buffer: 0,
        byteOffset: posByteOffset,
        byteLength: prim.positions.byteLength,
        target: 34962, // ARRAY_BUFFER
      });

      const normBufferViewIdx = bufferViews.length;
      bufferViews.push({
        buffer: 0,
        byteOffset: normByteOffset,
        byteLength: prim.normals.byteLength,
        target: 34962,
      });

      const uvBufferViewIdx = bufferViews.length;
      bufferViews.push({
        buffer: 0,
        byteOffset: uvByteOffset,
        byteLength: prim.uvs.byteLength,
        target: 34962,
      });

      const indBufferViewIdx = bufferViews.length;
      bufferViews.push({
        buffer: 0,
        byteOffset: indByteOffset,
        byteLength: encoded.data.byteLength,
        target: 34963, // ELEMENT_ARRAY_BUFFER
      });

      let minX = Infinity, minY = Infinity, minZ = Infinity;
      let maxX = -Infinity, maxY = -Infinity, maxZ = -Infinity;
      for (let i = 0; i < prim.positions.length; i += 3) {
        const x = prim.positions[i];
        const y = prim.positions[i + 1];
        const z = prim.positions[i + 2];
        if (x < minX) minX = x; if (x > maxX) maxX = x;
        if (y < minY) minY = y; if (y > maxY) maxY = y;
        if (z < minZ) minZ = z; if (z > maxZ) maxZ = z;
      }
      if (minX === Infinity) {
        minX = minY = minZ = 0;
        maxX = maxY = maxZ = 0;
      }

      const posAccessorIdx = accessors.length;
      accessors.push({
        bufferView: posBufferViewIdx,
        byteOffset: 0,
        componentType: 5126, // FLOAT
        count: prim.positions.length / 3,
        type: 'VEC3',
        min: [minX, minY, minZ],
        max: [maxX, maxY, maxZ],
      });

      const normAccessorIdx = accessors.length;
      accessors.push({
        bufferView: normBufferViewIdx,
        byteOffset: 0,
        componentType: 5126,
        count: prim.normals.length / 3,
        type: 'VEC3',
      });

      const uvAccessorIdx = accessors.length;
      accessors.push({
        bufferView: uvBufferViewIdx,
        byteOffset: 0,
        componentType: 5126,
        count: prim.uvs.length / 2,
        type: 'VEC2',
      });

      const indAccessorIdx = accessors.length;
      accessors.push({
        bufferView: indBufferViewIdx,
        byteOffset: 0,
        componentType: encoded.componentType,
        count: prim.indices.length,
        type: 'SCALAR',
      });

      gltfPrimitives.push({
        attributes: {
          POSITION: posAccessorIdx,
          NORMAL: normAccessorIdx,
          TEXCOORD_0: uvAccessorIdx,
        },
        indices: indAccessorIdx,
        material: matIndexMap ? (matIndexMap.get(prim.materialIndex) ?? prim.materialIndex) : prim.materialIndex,
      });
    }

    if (gltfPrimitives.length === 0) continue;

    meshIndexById.set(res.id, gltfMeshes.length);
    gltfMeshes.push({
      name: res.definitionName || res.id,
      primitives: gltfPrimitives,
    });
  }

  // Flatten the instance tree into glTF nodes. Node transforms are already
  // parent-relative glTF matrices, so the hierarchy maps across directly
  // and each node keeps pointing at the ONE shared mesh.
  const gltfNodes: any[] = [];

  const IDENTITY = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1];
  const isIdentity = (m: number[]) =>
    m.length === 16 && m.every((v, i) => Math.abs(v - IDENTITY[i]) < 1e-12);

  function emitNode(node: InstancedNode, isRoot = false): number {
    const idx = gltfNodes.length;
    const gltfNode: any = {};
    if (node.name) gltfNode.name = node.name;
    else if (node.definitionName) gltfNode.name = node.definitionName;

    // glTF treats an omitted matrix as the identity; writing it out anyway
    // just costs bytes on every node of a large scene.
    if (!isIdentity(node.matrix)) {
      gltfNode.matrix = node.matrix;
    }

    if (filterHidden && isRoot && node.hidden === true) {
      gltfNodes.push(gltfNode);
      return idx;
    }

    const meshIdx =
      node.meshResourceId !== undefined ? meshIndexById.get(node.meshResourceId) : undefined;
    if (meshIdx !== undefined) {
      gltfNode.mesh = meshIdx;
    }

    gltfNodes.push(gltfNode);

    if (node.children.length > 0) {
      const childIndices: number[] = [];
      for (const child of node.children) {
        if (filterHidden && child.hidden === true) continue;
        childIndices.push(emitNode(child, false));
      }
      if (childIndices.length > 0) {
        // re-read: `gltfNodes[idx]` is the object pushed above
        gltfNodes[idx].children = childIndices;
      }
    }
    return idx;
  }

  const rootIdx = emitNode(scene.sceneHierarchy, true);

  const gltfImages: any[] = [];
  const gltfTextures: any[] = [];
  for (let i = 0; i < sceneTextures.length; i++) {
    const tex = sceneTextures[i];
    const place = imagePlacements[i];
    binaryBuffer.set(tex.data, place.offset);
    const viewIdx = bufferViews.length;
    bufferViews.push({ buffer: 0, byteOffset: place.offset, byteLength: place.length });
    gltfImages.push({ bufferView: viewIdx, mimeType: tex.mimeType });
    gltfTextures.push({ sampler: 0, source: gltfImages.length - 1 });
  }

  const gltfJson = {
    asset: {
      version: '2.0',
      generator: 'OpenSKP TypeScript Instanced Exporter',
    },
    scene: 0,
    scenes: [{ nodes: [rootIdx] }],
    nodes: gltfNodes,
    meshes: gltfMeshes,
    materials,
    buffers: [{ byteLength: totalBinaryLength }],
    bufferViews,
    accessors,
    ...(gltfImages.length > 0
      ? {
          images: gltfImages,
          textures: gltfTextures,
          samplers: [{ wrapS: 10497, wrapT: 10497 }], // REPEAT / REPEAT
        }
      : {}),
  };

  return createGlb(gltfJson, binaryBuffer);
}
