import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { GLTFExporter } from 'three/addons/exporters/GLTFExporter.js';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { mergeGeometries } from 'three/addons/utils/BufferGeometryUtils.js';
import {
  parseSkp,
  buildScene,
  toGLB,
  toOBJ,
  toSTLAscii,
  toSTLBinary,
  toPLYAscii,
  toPLYBinary,
  toDXF,
  toIFC,
  toJSON,
  purge,
  repair,
} from './dist/index.mjs';
import {
  CHECK_CLEAN_MAX_BYTES,
  analyzeSkpForClean,
  formatBytes,
  isVff2021Plus,
  runClientPurge,
  runClientRepair,
} from './check-clean.js';

// Application state variables
let scene, camera, renderer, controls;
let modelGroup;
let raycaster, mouse;
let selectedMesh = null;
let selectedBoxHelper = null;
let currentModel = null;
let currentScene = null;
let currentLoadedFilename = '';
let currentRawBytes = null;
let checkCleanBytes = null;
let checkCleanFilename = '';
let layerVisibility = {};

// SketchUp-style edge lines drawn over every face. One shared material so the
// toggle is a single visibility flip per overlay; overlays never take part in
// raycasting (see buildEdgeOverlay), so selection still hits the face mesh.
let showEdges = true;
const edgeMaterial = new THREE.LineBasicMaterial({ color: 0x0b0c0f, transparent: true, opacity: 0.85 });
// Edges whose two faces meet at less than this angle are treated as smooth
// (curved, tessellated surfaces) and hidden - the same idea as SketchUp's
// "soften edges", so a round table leg doesn't render as a cage of lines.
const EDGE_THRESHOLD_DEGREES = 30;

// Colour for faces that have no material of their own. The library colours
// those by layer (the same choice every port makes - useful for "colour by
// tag" exports), but SketchUp itself draws them in the style's default face
// colour, so that's what a viewer should show: a Layer0 colour of
// (255, 84, 84) otherwise paints every unpainted face bright red.
const DEFAULT_FACE_SRGB = [236 / 255, 234 / 255, 228 / 255];

// ?embed=1 renders a minimal, chrome-free viewer for embedding in another
// page (openskp.com uses it for its hero): no sidebars or status bar, a gentle
// auto-rotate until the visitor touches the model, and an "open full viewer"
// link. Everything else - parsing, rendering, drag-and-drop - is identical.
const isEmbed = new URLSearchParams(window.location.search).get('embed') === '1';
if (isEmbed) document.body.classList.add('embed');
let axesHelper = null;
let gridHelper = null;
let mainLight = null;

// The model shown before the visitor opens one: the villa from the OpenSKP
// film. Its garden side faces the viewer, a little closer than a plain fit,
// because the lawn around the house would otherwise make it look small.
const SAMPLE = { url: 'samples/villa.skp', name: 'villa.skp', dir: [-0.62, 0.4, -0.95], closer: isEmbed ? 0.68 : 0.76 };
if (isEmbed) edgeMaterial.opacity = 0.4; // small picture: thinner-looking outlines

// Three.js Texture objects decoded from currentScene.textures, keyed by index
// into that array - built lazily so a texture shared by several materials is
// only decoded once. Reset (and its object URLs revoked) on every new load.
let threeTextureCache = new Map();
let textureObjectUrls = [];
const textureLoader = new THREE.TextureLoader();

// DOM Elements
const canvasContainer = document.getElementById('canvas-container');
const dropOverlay = document.getElementById('drop-overlay');
const loadingOverlay = document.getElementById('loading-overlay');
const loadingText = document.getElementById('loading-text');
const fileInput = document.getElementById('file-input');
const btnLoad = document.getElementById('btn-load');
const btnExport = document.getElementById('btn-export');
const statusText = document.getElementById('status-text');
const sizeWarningOverlay = document.getElementById('size-warning-overlay');
const sizeWarningMessage = document.getElementById('size-warning-message');
const btnSizeCancel = document.getElementById('btn-size-cancel');
const btnSizeProceed = document.getElementById('btn-size-proceed');
const btnSizeWasm = document.getElementById('btn-size-wasm');
const btnCheckClean = document.getElementById('btn-check-clean');
const checkCleanOverlay = document.getElementById('check-clean-overlay');
const ccModal = document.getElementById('cc-modal');
const ccDropbar = document.getElementById('cc-dropbar');
const ccFileLabel = document.getElementById('cc-file-label');
const ccFileInput = document.getElementById('cc-file-input');
const btnCcPick = document.getElementById('btn-cc-pick');
const btnCcClose = document.getElementById('btn-cc-close');
const btnCcDone = document.getElementById('btn-cc-done');
const btnCcRepair = document.getElementById('btn-cc-repair');
const btnCcPurge = document.getElementById('btn-cc-purge');
const ccReport = document.getElementById('cc-report');
const ccFeedback = document.getElementById('cc-feedback');

// Lazily-initialized native (Emscripten/WASM) OpenSkp module, used only for
// the large-file fast-preview path below - loading it eagerly would cost
// every visitor a ~900KB download even if they never open a large file.
// parseSkpToGLB() only returns triangulated geometry + counts, not the full
// SkpModel/scene metadata the normal path renders from, so this path
// intentionally trades layers/properties/most export formats for a load
// that actually finishes instead of freezing the tab (openskp#305, #307).
let wasmModulePromise = null;
function loadWasmModule() {
  if (!wasmModulePromise) {
    wasmModulePromise = import('./wasm/openskp.js').then((mod) => mod.default());
  }
  return wasmModulePromise;
}

// This viewer runs entirely in one browser tab, which has a fixed JS heap
// ceiling (commonly ~4GB) that can't be raised from a web page the way
// Node's --max-old-space-size can. Verified directly: an 18.5MB file
// (1,264 definitions) loads fine in ~20s; a 113MB file (132,879
// definitions) - the same file confirmed to need 8-16GB of Node heap -
// hangs this tab outright rather than throwing a catchable error. These
// thresholds are deliberately conservative given that failure mode is
// unrecoverable once it starts.
const SOFT_WARNING_BYTES = 20 * 1024 * 1024;
const HARD_WARNING_BYTES = 50 * 1024 * 1024;
let pendingFile = null;

// Layers Panel
const layersListPlaceholder = document.getElementById('layers-list-placeholder');
const layersList = document.getElementById('layers-list');
const layerCountBadge = document.getElementById('layer-count');
const panelLayers = document.getElementById('panel-layers');
const panelInspector = document.getElementById('panel-inspector');
const mtoggleLayers = document.getElementById('mtoggle-layers');
const mtoggleInspector = document.getElementById('mtoggle-inspector');
const mtoggleLayerCount = document.getElementById('mtoggle-layer-count');
const btnCloseLayers = document.getElementById('btn-close-layers');
const btnCloseInspector = document.getElementById('btn-close-inspector');

// Inspector Panel
const inspectorEmptyState = document.getElementById('inspector-empty-state');
const inspectorDetails = document.getElementById('inspector-details');
const propName = document.getElementById('prop-name');
const propDefinition = document.getElementById('prop-definition');
const propLayer = document.getElementById('prop-layer');
const propX = document.getElementById('prop-x');
const propY = document.getElementById('prop-y');
const propZ = document.getElementById('prop-z');
const customPropertiesTable = document.getElementById('custom-properties-table');
const sectionCustomProperties = document.getElementById('section-custom-properties');

// Stats
const modelStats = document.getElementById('model-stats');
const statVersion = document.getElementById('stat-version');
const statMeshes = document.getElementById('stat-meshes');

// Initialize the 3D viewport
function initViewport() {
  // Scene
  scene = new THREE.Scene();
  scene.background = new THREE.Color(0x08090b);
  scene.fog = new THREE.FogExp2(0x08090b, 0.015);

  // Camera
  camera = new THREE.PerspectiveCamera(45, window.innerWidth / window.innerHeight, 0.1, 1000);
  camera.position.set(15, 10, 15);

  // Renderer
  renderer = new THREE.WebGLRenderer({ antialias: true });
  renderer.setPixelRatio(window.devicePixelRatio);
  renderer.setSize(window.innerWidth, window.innerHeight);
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFSoftShadowMap;
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.0;
  canvasContainer.appendChild(renderer.domElement);
  // Required for OrbitControls' own touch gesture handling (rotate/pan/
  // pinch-zoom) to receive events at all - without this, mobile browsers
  // intercept single/multi-finger drags for page scroll/zoom first.
  renderer.domElement.style.touchAction = 'none';

  // Controls
  controls = new OrbitControls(camera, renderer.domElement);
  controls.enableDamping = true;
  controls.dampingFactor = 0.05;
  controls.maxPolarAngle = Math.PI / 2 + 0.1; // allow looking slightly below ground
  if (isEmbed) {
    controls.autoRotate = !window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    controls.autoRotateSpeed = 0.8;
    // Stop for good the moment the visitor takes control.
    controls.addEventListener('start', () => { controls.autoRotate = false; });
  }

  // Lighting
  const ambientLight = new THREE.AmbientLight(0xffffff, 0.5);
  scene.add(ambientLight);

  // Sky/ground light: lifts faces turned away from the key light so unlit
  // sides read as a darker shade of the material, not as near-black.
  const hemiLight = new THREE.HemisphereLight(0xdfe8ff, 0x6b6250, 1.5);
  scene.add(hemiLight);

  mainLight = new THREE.DirectionalLight(0xfff1dc, 2.4);
  mainLight.position.set(20, 40, 20);
  mainLight.castShadow = true;
  mainLight.shadow.mapSize.width = 2048;
  mainLight.shadow.mapSize.height = 2048;
  mainLight.shadow.bias = -0.0001;
  scene.add(mainLight);
  scene.add(mainLight.target);

  const fillLight = new THREE.DirectionalLight(0x90b0ff, 0.4);
  fillLight.position.set(-20, 20, -20);
  scene.add(fillLight);

  // Helpers (Grid & Axes)
  gridHelper = new THREE.GridHelper(50, 50, 0x3a3d46, 0x1b1c21);
  gridHelper.position.y = -0.01; // slightly lower than ground
  scene.add(gridHelper);

  axesHelper = new THREE.AxesHelper(5);
  axesHelper.visible = !isEmbed;
  scene.add(axesHelper);

  // Model Group Container
  modelGroup = new THREE.Group();
  scene.add(modelGroup);

  // Raycaster & Interaction
  raycaster = new THREE.Raycaster();
  mouse = new THREE.Vector2();

  // Resize Handler
  window.addEventListener('resize', onWindowResize);

  // Viewport Click Handler. Embedded, there is no panel to show a selection in.
  if (!isEmbed) renderer.domElement.addEventListener('pointerdown', onPointerDown);

  // Start animation loop
  animate();
}

function animate() {
  requestAnimationFrame(animate);
  if (document.hidden || !onScreen) return;
  controls.update();
  renderer.render(scene, camera);
}

// An embedded viewer stops drawing while it is scrolled out of view.
let onScreen = true;
if (isEmbed && 'IntersectionObserver' in window) {
  new IntersectionObserver((entries) => { onScreen = entries[entries.length - 1].isIntersecting; })
    .observe(canvasContainer);
}

function onWindowResize() {
  camera.aspect = window.innerWidth / window.innerHeight;
  camera.updateProjectionMatrix();
  renderer.setSize(window.innerWidth, window.innerHeight);
}

// Raycasting / Selection logic
function onPointerDown(event) {
  // Prevent raycast on drag/pan
  const startX = event.clientX;
  const startY = event.clientY;

  const onPointerUp = (upEvent) => {
    renderer.domElement.removeEventListener('pointerup', onPointerUp);
    
    const deltaX = Math.abs(upEvent.clientX - startX);
    const deltaY = Math.abs(upEvent.clientY - startY);

    if (deltaX < 3 && deltaY < 3) {
      // It's a clean click
      mouse.x = (upEvent.clientX / window.innerWidth) * 2 - 1;
      mouse.y = -(upEvent.clientY / window.innerHeight) * 2 + 1;

      raycaster.setFromCamera(mouse, camera);
      const intersects = raycaster.intersectObjects(modelGroup.children, true);

      if (intersects.length > 0) {
        // Find first visible SKP mesh intersection
        let match = null;
        for (let hit of intersects) {
          if (hit.object.userData && hit.object.userData.isSkpMesh && hit.object.visible) {
            match = hit.object;
            break;
          }
        }

        if (match) {
          selectMesh(match);
        } else {
          clearSelection();
        }
      } else {
        clearSelection();
      }
    }
  };

  renderer.domElement.addEventListener('pointerup', onPointerUp);
}

function selectMesh(mesh) {
  selectedMesh = mesh;

  // Add Box Highlight Helper
  if (selectedBoxHelper) {
    scene.remove(selectedBoxHelper);
  }
  selectedBoxHelper = new THREE.BoxHelper(mesh, 0xe8a33d);
  selectedBoxHelper.material.depthTest = false;
  selectedBoxHelper.material.transparent = true;
  selectedBoxHelper.material.opacity = 0.8;
  scene.add(selectedBoxHelper);

  // Update Inspector UI
  const data = mesh.userData;
  propName.textContent = data.name || 'Unnamed Component';
  propDefinition.textContent = data.definitionName || 'ROOT_MODEL';
  propLayer.textContent = data.layer || 'Layer0';
  
  // Coordinates (mm)
  propX.textContent = data.positionMm[0].toFixed(1);
  propY.textContent = data.positionMm[1].toFixed(1);
  propZ.textContent = data.positionMm[2].toFixed(1);

  // Custom attributes
  customPropertiesTable.innerHTML = '';
  const propKeys = Object.keys(data.properties || {});
  
  if (propKeys.length > 0) {
    sectionCustomProperties.style.display = 'block';
    for (const key of propKeys) {
      const row = document.createElement('tr');
      const keyCell = document.createElement('td');
      const valCell = document.createElement('td');
      
      keyCell.textContent = key;
      valCell.textContent = data.properties[key];
      valCell.className = 'selectable-text';
      
      row.appendChild(keyCell);
      row.appendChild(valCell);
      customPropertiesTable.appendChild(row);
    }
  } else {
    sectionCustomProperties.style.display = 'none';
  }

  // Switch display
  inspectorEmptyState.style.display = 'none';
  inspectorDetails.style.display = 'block';

  // On mobile, surface the drawer the selection just populated (no-op on
  // desktop, where .open only affects layout inside the phone media query).
  setDrawer(panelInspector, mtoggleInspector, true);
  setDrawer(panelLayers, mtoggleLayers, false);

  // Log to console for debugging
  console.log('Selected Mesh:', data);
}

function clearSelection() {
  selectedMesh = null;
  if (selectedBoxHelper) {
    scene.remove(selectedBoxHelper);
    selectedBoxHelper = null;
  }

  inspectorDetails.style.display = 'none';
  inspectorEmptyState.style.display = 'flex';

  // A tap on empty canvas is a signal the user wants the 3D view, not a
  // drawer, in front - close both (no-op on desktop).
  setDrawer(panelLayers, mtoggleLayers, false);
  setDrawer(panelInspector, mtoggleInspector, false);
}

// Clear scene of old loaded model
function clearScene() {
  clearSelection();
  layerVisibility = {};

  // Traverse model group and dispose geometry & material
  modelGroup.traverse((child) => {
    if (child.isLineSegments && child.userData && child.userData.isEdgeOverlay) {
      child.geometry.dispose();
    }
    if (child.isMesh) {
      if (child.geometry) child.geometry.dispose();
      if (child.material) {
        const materials = Array.isArray(child.material) ? child.material : [child.material];
        materials.forEach((mat) => {
          if (mat.map) mat.map.dispose();
          mat.dispose();
        });
      }
    }
  });

  // Remove all children
  while (modelGroup.children.length > 0) {
    modelGroup.remove(modelGroup.children[0]);
  }

  // Drop the decoded-texture cache from the previous model and free the
  // object URLs backing it - each load gets its own set of textures.
  textureObjectUrls.forEach((url) => URL.revokeObjectURL(url));
  textureObjectUrls = [];
  threeTextureCache.clear();
}

// Decodes currentScene.textures[index] (raw PNG/JPEG bytes from the .skp) into
// a THREE.Texture, caching by index so a texture shared by several materials
// is only decoded once per load.
function getSceneTexture(index) {
  if (threeTextureCache.has(index)) return threeTextureCache.get(index);

  const sceneTexture = currentScene.textures && currentScene.textures[index];
  if (!sceneTexture) return null;

  const blob = new Blob([sceneTexture.data], { type: sceneTexture.mimeType });
  const url = URL.createObjectURL(blob);
  textureObjectUrls.push(url);

  const texture = textureLoader.load(url);
  texture.colorSpace = THREE.SRGBColorSpace;
  texture.wrapS = THREE.RepeatWrapping;
  texture.wrapT = THREE.RepeatWrapping;

  threeTextureCache.set(index, texture);
  return texture;
}

// Show/hide loader
function setLoader(show, text = 'Parsing SketchUp model...') {
  if (show) {
    loadingText.textContent = text;
    loadingOverlay.classList.remove('hidden');
  } else {
    loadingOverlay.classList.add('hidden');
  }
}

// Render dynamic layers list
function populateLayers(layers) {
  layersList.innerHTML = '';
  
  if (!layers || layers.length === 0) {
    layersListPlaceholder.style.display = 'flex';
    layersList.style.display = 'none';
    layerCountBadge.textContent = '0';
    mtoggleLayerCount.textContent = '0';
    return;
  }

  layersListPlaceholder.style.display = 'none';
  layersList.style.display = 'flex';
  layerCountBadge.textContent = layers.length.toString();
  mtoggleLayerCount.textContent = layers.length.toString();

  layers.forEach((layer) => {
    layerVisibility[layer.name] = true;

    const li = document.createElement('li');
    li.className = 'layer-item';

    const left = document.createElement('div');
    left.className = 'layer-left';

    const pill = document.createElement('div');
    pill.className = 'layer-color-pill';
    pill.style.backgroundColor = `rgb(${layer.color.r}, ${layer.color.g}, ${layer.color.b})`;

    const label = document.createElement('span');
    label.className = 'layer-name';
    label.textContent = layer.name;
    label.title = layer.name;

    left.appendChild(pill);
    left.appendChild(label);

    const toggle = document.createElement('label');
    toggle.className = 'switch';

    const checkbox = document.createElement('input');
    checkbox.type = 'checkbox';
    checkbox.checked = true;
    checkbox.addEventListener('change', (e) => {
      toggleLayer(layer.name, e.target.checked);
    });

    const slider = document.createElement('span');
    slider.className = 'slider';

    toggle.appendChild(checkbox);
    toggle.appendChild(slider);

    li.appendChild(left);
    li.appendChild(toggle);
    layersList.appendChild(li);
  });
}

function toggleLayer(layerName, visible) {
  layerVisibility[layerName] = visible;
  
  modelGroup.traverse((child) => {
    if (child.isMesh && child.userData && child.userData.layer === layerName) {
      child.visible = visible;
    }
  });

  // Clear outline helper if the selected object is hidden
  if (selectedMesh && !selectedMesh.visible) {
    clearSelection();
  }
}

// Fit camera view to bounding box of loaded model
function zoomToFit(view = currentLoadedFilename === SAMPLE.name ? SAMPLE : null) {
  modelGroup.updateMatrixWorld(true);
  const box = new THREE.Box3().setFromObject(modelGroup);
  if (box.isEmpty()) return;

  const center = box.getCenter(new THREE.Vector3());
  const size = box.getSize(new THREE.Vector3());

  const maxDim = Math.max(size.x, size.y, size.z);
  // Fit the model's bounding sphere inside the narrower of the vertical and
  // horizontal fields of view. Using only the vertical FOV (as before) crops
  // the model on portrait screens, where the horizontal FOV is the smaller.
  const sphere = box.getBoundingSphere(new THREE.Sphere());
  const vfov = camera.fov * (Math.PI / 180);
  const hfov = 2 * Math.atan(Math.tan(vfov / 2) * camera.aspect);
  let cameraZ = sphere.radius / Math.sin(Math.min(vfov, hfov) / 2);

  cameraZ *= view ? view.closer : 1.05; // a little breathing room around the sphere

  // The camera's near/far planes and OrbitControls' zoom-out limit were
  // fixed constants (near=0.1, far=1000, no maxDistance) sized for the
  // small default sample model. Real models range from centimeter-scale
  // furniture to buildings hundreds of units across - a fixed far=1000
  // clips large models as soon as a user zooms out past that distance
  // (looks like the model vanished, not like a normal clipping edge), and
  // a fixed near=0.1 loses depth precision at large scale. Both now scale
  // with the loaded model's own size, computed fresh on every load.
  camera.near = Math.max(0.01, maxDim / 1000);
  camera.far = Math.max(1000, cameraZ * 20);
  camera.updateProjectionMatrix();
  controls.minDistance = camera.near * 10;
  controls.maxDistance = cameraZ * 15;

  // FogExp2's falloff distance is roughly 1/density - the fixed 0.015
  // (a ~65-unit falloff) was tuned for the same small default model and
  // fogs out anything larger long before its own far plane would, making
  // a big model look empty even where it isn't clipped. Tied to the far
  // plane (already scaled above) rather than cameraZ directly, so small
  // models keep roughly their original look instead of going darker.
  if (scene.fog) scene.fog.density = 3 / camera.far;

  // Animate camera to look at the model center
  const viewDir = new THREE.Vector3(...(view ? view.dir : [0.7, 0.5, 0.7])).normalize();
  camera.position.copy(center).addScaledVector(viewDir, cameraZ);
  controls.target.copy(center);

  // Keep the grid under models that reach below the ground, and give the sun a
  // shadow area of the model's own size, on the side the model is seen from.
  // Far enough below the model not to flicker through a flat lawn.
  gridHelper.position.y = Math.min(0, box.min.y) - Math.max(0.01, box.max.distanceTo(box.min) * 0.004);
  if (axesHelper) axesHelper.visible = !isEmbed && !view;
  const sun = mainLight.shadow.camera;
  mainLight.target.position.copy(center);
  mainLight.position.copy(center).addScaledVector(
    new THREE.Vector3(viewDir.x * 0.2 + viewDir.z * 0.8, 1.1, viewDir.z * 0.7 - viewDir.x * 0.5).normalize(), sphere.radius * 2);
  sun.left = sun.bottom = -sphere.radius;
  sun.right = sun.top = sphere.radius;
  sun.near = sphere.radius * 0.5;
  sun.far = sphere.radius * 3.5;
  sun.updateProjectionMatrix();
  mainLight.shadow.normalBias = sphere.radius / 1000;

  camera.lookAt(center);
  controls.update();
}

// True when a primitive's colour is the library's layer-colour fallback for
// an unpainted face (see DEFAULT_FACE_SRGB): it equals the colour of the
// layer the mesh was built on and matches none of the file's own materials.
function isLayerFallbackColor(colorFactor, layerName) {
  if (!currentModel || !colorFactor) return false;
  const key = colorFactor.slice(0, 3).map((v) => Math.round(v * 255)).join(',');
  const materials = currentModel.materials || [];
  if (materials.some((m) => m.color && `${m.color.r},${m.color.g},${m.color.b}` === key)) return false;
  const layer = (currentModel.layers || []).find((l) => l.name === (layerName || 'Layer0'));
  return !!layer && `${layer.color.r},${layer.color.g},${layer.color.b}` === key;
}

// SketchUp-style outline for one mesh: only hard edges (see
// EDGE_THRESHOLD_DEGREES). Excluded from raycasting so clicks select faces.
function buildEdgeOverlay(geometry) {
  const edges = new THREE.LineSegments(new THREE.EdgesGeometry(geometry, EDGE_THRESHOLD_DEGREES), edgeMaterial);
  edges.userData = { isEdgeOverlay: true };
  edges.raycast = () => {};
  edges.visible = showEdges;
  return edges;
}

// The embedded viewer has no layer or property panel, so parts that look the
// same can be drawn as one. A house of 2,000 parts then takes a few dozen draw
// calls instead of 4,000, which keeps it smooth on phones.
function mergeForEmbed() {
  const groups = new Map();
  const lines = [];
  modelGroup.updateMatrixWorld(true);
  modelGroup.children.slice().forEach((mesh) => {
    if (!mesh.isMesh || mesh.material.map || !mesh.visible) return;
    const m = mesh.material;
    const key = [m.color.getHex(), m.opacity, m.side].join();
    const g = mesh.geometry.clone().applyMatrix4(mesh.matrixWorld);
    g.deleteAttribute('uv');
    if (!groups.has(key)) groups.set(key, { mesh, parts: [] });
    groups.get(key).parts.push(g);
    mesh.children.forEach((c) => { if (c.userData.isEdgeOverlay) lines.push(c.geometry.clone().applyMatrix4(mesh.matrixWorld)); });
    modelGroup.remove(mesh);
  });
  groups.forEach(({ mesh, parts }) => {
    const all = new THREE.Mesh(mergeGeometries(parts), mesh.material);
    all.castShadow = mesh.castShadow;
    all.receiveShadow = true;
    all.userData = { isSkpMesh: true };
    modelGroup.add(all);
  });
  if (lines.length) {
    const edges = new THREE.LineSegments(mergeGeometries(lines), edgeMaterial);
    edges.userData = { isEdgeOverlay: true };
    edges.visible = showEdges;
    modelGroup.add(edges);
  }
}

function setEdgesVisible(visible) {
  showEdges = visible;
  modelGroup.traverse((child) => {
    if (child.userData && child.userData.isEdgeOverlay) child.visible = visible;
  });
  const btn = document.getElementById('btn-edges');
  if (btn) {
    btn.classList.toggle('active', visible);
    btn.setAttribute('aria-pressed', String(visible));
  }
}

// Load and Parse SKP ArrayBuffer
function loadSkpBuffer(arrayBuffer, filename) {
  setLoader(true, 'Extracting & parsing SKP binary...');

  // Use a setTimeout to allow the browser thread to render the spinner before blocking parsing
  setTimeout(() => {
    try {
      clearScene();
      currentLoadedFilename = filename || 'model.skp';
      currentRawBytes = arrayBuffer.byteLength <= CHECK_CLEAN_MAX_BYTES
        ? new Uint8Array(arrayBuffer)
        : null;
      
      const startTime = performance.now();
      // parseSkp() is the light, per-definition raw parse (version, layers,
      // materials); buildScene() is the separate, opt-in step that resolves
      // the full placed scene graph into triangulated GLB-ready meshes. The
      // viewer needs both, since it renders the baked scene but reports
      // model-level metadata (version, layer list) from the light parse.
      currentModel = parseSkp(arrayBuffer);
      currentScene = buildScene(arrayBuffer);
      const parseTimeMs = performance.now() - startTime;

      console.log('Model parsed successfully:', currentModel);
      console.log(`Parsed in ${parseTimeMs.toFixed(1)}ms`);

      statusText.textContent = `Loaded ${filename} (${(arrayBuffer.byteLength / (1024 * 1024)).toFixed(2)} MB) in ${parseTimeMs.toFixed(0)}ms.`;

      // Set up layer panel
      populateLayers(currentModel.layers);

      // Reconstruct Three.js Meshes from pre-triangulated GLB primitives
      const prims = currentScene.glbPrimitives || [];
      console.log(`Building ${prims.length} geometry primitives...`);

      prims.forEach((prim) => {
        const geometry = new THREE.BufferGeometry();

        geometry.setAttribute('position', new THREE.BufferAttribute(prim.positions, 3));
        geometry.setAttribute('normal', new THREE.BufferAttribute(prim.normals, 3));
        if (prim.uvs && prim.uvs.length > 0) {
          geometry.setAttribute('uv', new THREE.BufferAttribute(prim.uvs, 2));
        }
        geometry.setIndex(new THREE.BufferAttribute(prim.indices, 1));

        // Get metadata
        const metadata = currentScene.meshIndex[prim.geomName] || {};

        // Material & Color setup (Fallback to layer color if material factor is missing)
        const matIdx = prim.materialIndex;
        let colorFactor = [0.6, 0.6, 0.6, 1.0];
        let baseColorTextureIndex = null;
        let isColorized = false;
        let doubleSided = true;

        if (currentScene.gltfMaterials && currentScene.gltfMaterials[matIdx]) {
          const gltfMat = currentScene.gltfMaterials[matIdx];
          const pbr = gltfMat.pbrMetallicRoughness;
          colorFactor = pbr.baseColorFactor;
          if (pbr.baseColorTexture) baseColorTextureIndex = pbr.baseColorTexture.index;
          isColorized = Boolean(gltfMat.extras?.sketchup?.colorized);
          doubleSided = Boolean(gltfMat.doubleSided);
        } else {
          // Attempt to find layer color
          const lay = currentModel.layers.find((l) => l.name === metadata.layer);
          if (lay) {
            colorFactor = [lay.color.r / 255, lay.color.g / 255, lay.color.b / 255, 1.0];
          }
        }

        // OpenSKP's material colours are the file's own sRGB values scaled
        // to 0-1 (not linear-light values as glTF factors usually are), so
        // they're read as sRGB here. Reading them as linear washed every
        // colour out - a walnut brown rendered as a pale salmon.
        if (baseColorTextureIndex === null && isLayerFallbackColor(colorFactor, metadata.layer)) {
          colorFactor = [...DEFAULT_FACE_SRGB, 1.0];
        }

        const materialOptions = {
          color: new THREE.Color().setRGB(colorFactor[0], colorFactor[1], colorFactor[2], THREE.SRGBColorSpace),
          roughness: 0.6,
          metalness: 0.1,
          side: doubleSided ? THREE.DoubleSide : THREE.FrontSide
        };

        // A textured material may be a cutout (leaf clusters, chain-link,
        // signage) where the image's own alpha channel carves the visible
        // shape out of an otherwise plain rectangle - very common on
        // SketchUp Warehouse trees/foliage/fences. The parsed file's
        // material.transparency flag says which materials mean this, but
        // that flag isn't in the exported glTF material yet (tracked
        // separately as a cross-language library bug). Until that lands,
        // alphaTest is applied to every textured material as a safe
        // default: a fully-opaque texture (alpha=255 everywhere) renders
        // identically with or without it, so this only changes anything
        // for textures that actually carry a cutout.
        if (baseColorTextureIndex !== null) {
          const texture = getSceneTexture(baseColorTextureIndex);
          if (texture) {
            // Non-colorized textured materials store the image's average RGB in
            // scene.gltfMaterials; reset material.color to white so Three.js does
            // not multiply the texture by its own average colour (#657).
            if (!isColorized) {
              materialOptions.color = new THREE.Color(1, 1, 1);
            }
            materialOptions.map = texture;
            materialOptions.transparent = true;
            if (colorFactor[3] < 1.0) {
              materialOptions.opacity = colorFactor[3];
            } else {
              materialOptions.alphaTest = 0.5;
            }
          }
        }

        // Glass and water: a plain see-through colour, without a texture.
        if (baseColorTextureIndex === null && colorFactor[3] < 1) {
          Object.assign(materialOptions, { transparent: true, opacity: colorFactor[3], depthWrite: false, roughness: 0.1 });
        }

        const material = new THREE.MeshStandardMaterial(materialOptions);

        const mesh = new THREE.Mesh(geometry, material);
        if (prim.origin && (prim.origin[0] !== 0 || prim.origin[1] !== 0 || prim.origin[2] !== 0)) {
          mesh.position.set(prim.origin[0], prim.origin[1], prim.origin[2]);
        }
        mesh.castShadow = !material.transparent || Boolean(material.map);
        mesh.receiveShadow = true;
        mesh.add(buildEdgeOverlay(geometry));

        // Store metadata details
        mesh.userData = {
          isSkpMesh: true,
          geomName: prim.geomName,
          name: metadata.name || 'Component',
          definitionName: metadata.definitionName || 'ROOT_MODEL',
          layer: metadata.layer || 'Layer0',
          positionMm: metadata.positionMm || [0, 0, 0],
          properties: metadata.properties || {}
        };

        // Align visible state with layers
        mesh.visible = layerVisibility[mesh.userData.layer] !== false;

        modelGroup.add(mesh);
      });

      if (isEmbed) mergeForEmbed();

      // Fit Viewport
      zoomToFit();

      // Update HUD Stats
      modelStats.style.visibility = 'visible';
      statVersion.textContent = `SKP v${currentModel.version || 'Unknown'}`;
      statMeshes.textContent = `Meshes: ${prims.length}`;
      
      btnExport.disabled = false;

      // Lets a page that embeds the viewer swap its still picture for the model.
      if (isEmbed && window.parent !== window) window.parent.postMessage({ type: 'openskp-viewer-ready' }, '*');

    } catch (err) {
      console.error(err);
      statusText.textContent = `Error parsing ${filename}: ${err.message}`;
      btnExport.disabled = true;
      modelStats.style.visibility = 'hidden';
      const rawBytes = new Uint8Array(arrayBuffer);
      if (rawBytes.byteLength <= CHECK_CLEAN_MAX_BYTES && isVff2021Plus(rawBytes)) {
        openCheckCleanWithBytes(rawBytes, filename || 'model.skp', {
          banner: `Could not open "${filename}" directly (${err.message}). Inspecting for repair below.`,
          isError: true,
        });
      } else {
        alert(`Failed to load file: ${err.message}`);
      }
    } finally {
      setLoader(false);
    }
  }, 100);
}

// Fast-preview path for files too large for loadSkpBuffer()'s pure-JS
// parse to survive: hands the raw bytes to the native (WASM) parser and
// renders the GLB it returns directly, via Three.js's own GLTFLoader.
// Trades away layers, the properties inspector, and every export format -
// none of that metadata exists in parseSkpToGLB()'s return value - for a
// load of the same file that actually finishes.
function loadSkpBufferViaWasm(arrayBuffer, filename) {
  setLoader(true, 'Loading via native WASM parser (fast preview)...');

  setTimeout(async () => {
    try {
      clearScene();
      currentModel = null;
      currentScene = null;
      currentLoadedFilename = filename || 'model.skp';

      const startTime = performance.now();
      const Module = await loadWasmModule();
      const result = Module.parseSkpToGLB(new Uint8Array(arrayBuffer));
      if (result.error) {
        throw new Error(result.error);
      }
      const parseTimeMs = performance.now() - startTime;
      console.log(`WASM parsed in ${parseTimeMs.toFixed(1)}ms:`, result);

      const gltf = await new Promise((resolve, reject) => {
        new GLTFLoader().parse(result.glbBytes.buffer, '', resolve, reject);
      });
      gltf.scene.traverse((child) => {
        if (child.isMesh) child.add(buildEdgeOverlay(child.geometry));
      });
      modelGroup.add(gltf.scene);

      statusText.textContent =
        `Loaded ${filename} (${(arrayBuffer.byteLength / (1024 * 1024)).toFixed(2)} MB) via WASM ` +
        `fast preview in ${parseTimeMs.toFixed(0)}ms. Layers, properties, and export aren't ` +
        `available for this load.`;

      populateLayers([]);
      zoomToFit();

      modelStats.style.visibility = 'visible';
      statVersion.textContent = 'WASM preview';
      statMeshes.textContent = `Meshes: ${result.componentCount}`;

      // No SkpModel/scene metadata exists for this load - every export
      // format in handleExportFormat() needs currentModel/currentScene,
      // neither of which this path produces.
      btnExport.disabled = true;
    } catch (err) {
      console.error(err);
      statusText.textContent = `Error parsing ${filename} via WASM: ${err.message}`;
      alert(`Failed to load file via WASM: ${err.message}`);
      btnExport.disabled = true;
      modelStats.style.visibility = 'hidden';
    } finally {
      setLoader(false);
    }
  }, 100);
}

// Helper function to trigger browser file download
function downloadFile(filename, content, mimeType) {
  const blob = content instanceof Blob ? content : new Blob([content], { type: mimeType });
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = filename;
  link.click();
  URL.revokeObjectURL(url);
}

// Multi-format exporter router
function handleExportFormat(format) {
  if (!currentScene || !currentModel) {
    alert('No active model loaded to export.');
    return;
  }

  const stem = currentLoadedFilename ? currentLoadedFilename.replace(/\.skp$/i, '') : 'model';

  setLoader(true, `Exporting model as ${format.toUpperCase()}...`);

  setTimeout(() => {
    try {
      if (format === 'json') {
        const data = toJSON(currentModel, currentScene);
        downloadFile(`${stem}_metadata.json`, JSON.stringify(data, null, 2), 'application/json');
        statusText.textContent = 'JSON metadata exported and downloaded!';
      } else if (format === 'ifc') {
        const ifcText = toIFC(currentScene);
        downloadFile(`${stem}.ifc`, ifcText, 'application/x-step');
        statusText.textContent = 'IFC4 BIM model exported and downloaded!';
      } else if (format === 'dxf-polyface' || format === 'dxf') {
        const dxfText = toDXF(currentScene, 39.37007874015748, 'polyface');
        downloadFile(`${stem}_polyface.dxf`, dxfText, 'image/vnd.dxf');
        statusText.textContent = 'AutoCAD 3D Polyface Mesh DXF exported and downloaded!';
      } else if (format === 'dxf-3dface') {
        const dxfText = toDXF(currentScene, 39.37007874015748, '3dface');
        downloadFile(`${stem}_3dface.dxf`, dxfText, 'image/vnd.dxf');
        statusText.textContent = 'AutoCAD 3DFACE Entities DXF exported and downloaded!';
      } else if (format === 'ply') {
        const plyBytes = toPLYBinary(currentScene);
        downloadFile(`${stem}.ply`, plyBytes, 'application/octet-stream');
        statusText.textContent = 'Stanford PLY mesh exported and downloaded!';
      } else if (format === 'stl') {
        const stlBytes = toSTLBinary(currentScene);
        downloadFile(`${stem}.stl`, stlBytes, 'application/octet-stream');
        statusText.textContent = '3D Printing STL exported and downloaded!';
      } else if (format === 'glb') {
        const glbBytes = toGLB(currentScene);
        downloadFile(`${stem}.glb`, glbBytes, 'model/gltf-binary');
        statusText.textContent = 'glTF 2.0 GLB binary exported and downloaded!';
      } else if (format === 'obj') {
        const objText = toOBJ(currentScene);
        downloadFile(`${stem}.obj`, objText, 'text/plain');
        statusText.textContent = 'Wavefront OBJ exported and downloaded!';
      }
    } catch (err) {
      console.error(`Export ${format} error:`, err);
      alert(`Failed to export ${format.toUpperCase()}: ${err.message}`);
    } finally {
      setLoader(false);
    }
  }, 50);
}

// Drag-and-drop HUD triggers
function initDragAndDrop() {
  ['dragenter', 'dragover'].forEach((eventName) => {
    window.addEventListener(eventName, (e) => {
      e.preventDefault();
      dropOverlay.classList.add('active');
    }, false);
  });

  ['dragleave', 'drop'].forEach((eventName) => {
    // We bind dragleave specifically to dropOverlay to avoid flickering when hovering items
    dropOverlay.addEventListener(eventName, (e) => {
      e.preventDefault();
      if (e.target === dropOverlay || eventName === 'drop') {
        dropOverlay.classList.remove('active');
      }
    }, false);
  });

  window.addEventListener('drop', (e) => {
    e.preventDefault();
    dropOverlay.classList.remove('active');

    const file = e.dataTransfer.files[0];
    if (file && file.name.toLowerCase().endsWith('.skp')) {
      handleFile(file);
    } else {
      alert('Only .skp files are supported!');
    }
  });
}

// Format a byte count as a human-readable MB string.
function formatMB(bytes) {
  return (bytes / (1024 * 1024)).toFixed(1);
}

// Entry point for any newly selected/dropped file: checks size before
// touching the parser at all, since a file large enough to exhaust this
// tab's heap can freeze it mid-parse with no chance to show an error
// afterward - the only reliable point to warn is before starting.
function handleFile(file) {
  if (file.size >= HARD_WARNING_BYTES) {
    pendingFile = file;
    sizeWarningMessage.textContent =
      `"${file.name}" is ${formatMB(file.size)} MB. Files around this size or ` +
      `larger have been confirmed to freeze this viewer's browser tab.`;
    sizeWarningOverlay.classList.remove('hidden');
    return;
  }
  if (file.size >= SOFT_WARNING_BYTES) {
    statusText.textContent = `Loading ${file.name} (${formatMB(file.size)} MB) - large files parse slower in-browser than via the CLI packages...`;
  }
  readAndLoad(file);
}

function readAndLoad(file, loader = loadSkpBuffer) {
  const reader = new FileReader();
  reader.onload = (event) => {
    loader(event.target.result, file.name);
  };
  reader.readAsArrayBuffer(file);
}

// Event Bindings
btnLoad.addEventListener('click', () => fileInput.click());
fileInput.addEventListener('change', (e) => {
  const file = e.target.files[0];
  if (file) {
    handleFile(file);
  }
  // Allow re-selecting the same file path twice in a row.
  fileInput.value = '';
});

btnSizeCancel.addEventListener('click', () => {
  sizeWarningOverlay.classList.add('hidden');
  pendingFile = null;
});

btnSizeProceed.addEventListener('click', () => {
  sizeWarningOverlay.classList.add('hidden');
  const file = pendingFile;
  pendingFile = null;
  if (file) {
    readAndLoad(file);
  }
});

if (btnSizeWasm) {
  btnSizeWasm.addEventListener('click', () => {
    sizeWarningOverlay.classList.add('hidden');
    const file = pendingFile;
    pendingFile = null;
    if (file) {
      readAndLoad(file, loadSkpBufferViaWasm);
    }
  });
}

const exportDropdown = document.getElementById('export-dropdown');
const exportMenu = document.getElementById('export-menu');

btnExport.addEventListener('click', (e) => {
  e.stopPropagation();
  if (!btnExport.disabled && exportDropdown) {
    exportDropdown.classList.toggle('active');
  }
});

document.addEventListener('click', (e) => {
  if (exportDropdown && !exportDropdown.contains(e.target)) {
    exportDropdown.classList.remove('active');
  }
});

if (exportMenu) {
  exportMenu.querySelectorAll('.dropdown-item').forEach((item) => {
    item.addEventListener('click', (e) => {
      e.stopPropagation();
      const fmt = item.getAttribute('data-format');
      if (exportDropdown) exportDropdown.classList.remove('active');
      if (fmt) {
        handleExportFormat(fmt);
      }
    });
  });
}

// Mobile drawers: on phone-width screens the Layers/Inspector panels are
// hidden by default (see the max-width:768px block in style.css) so the
// 3D canvas stays full-screen and interactive. These toggles open them as
// dismissible drawers instead of permanently competing with the canvas
// for space.
function setDrawer(panel, toggleBtn, open) {
  panel.classList.toggle('open', open);
  if (toggleBtn) toggleBtn.classList.toggle('active', open);
}

mtoggleLayers.addEventListener('click', () => {
  const willOpen = !panelLayers.classList.contains('open');
  setDrawer(panelLayers, mtoggleLayers, willOpen);
  if (willOpen) setDrawer(panelInspector, mtoggleInspector, false);
});

mtoggleInspector.addEventListener('click', () => {
  const willOpen = !panelInspector.classList.contains('open');
  setDrawer(panelInspector, mtoggleInspector, willOpen);
  if (willOpen) setDrawer(panelLayers, mtoggleLayers, false);
});

btnCloseLayers.addEventListener('click', () => setDrawer(panelLayers, mtoggleLayers, false));
btnCloseInspector.addEventListener('click', () => setDrawer(panelInspector, mtoggleInspector, false));

// View toolbar: zoom-to-fit and edge toggle, plus F / E keyboard shortcuts.
const btnFit = document.getElementById('btn-fit');
const btnEdges = document.getElementById('btn-edges');
if (btnFit) btnFit.addEventListener('click', () => zoomToFit());
if (btnEdges) btnEdges.addEventListener('click', () => setEdgesVisible(!showEdges));
window.addEventListener('keydown', (e) => {
  if (e.key === 'Escape' && checkCleanOverlay && !checkCleanOverlay.classList.contains('hidden')) {
    checkCleanOverlay.classList.add('hidden');
    return;
  }
  if (e.target && /INPUT|TEXTAREA|SELECT/.test(e.target.tagName)) return;
  if (e.key === 'f' || e.key === 'F') zoomToFit();
  if (e.key === 'e' || e.key === 'E') setEdgesVisible(!showEdges);
});

// ── Check & Clean modal (100% in-browser, #828) ────────────────────────
function escapeHtml(text) {
  return String(text)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function setCcFeedback(message, isError = false) {
  if (!ccFeedback) return;
  if (!message) {
    ccFeedback.classList.add('hidden');
    ccFeedback.classList.remove('error');
    ccFeedback.textContent = '';
    return;
  }
  ccFeedback.textContent = message;
  ccFeedback.classList.toggle('error', isError);
  ccFeedback.classList.remove('hidden');
}

function renderCheckCleanReport(analysis) {
  if (!ccReport) return;
  if (btnCcRepair) btnCcRepair.disabled = !analysis || !analysis.canRepair;
  if (btnCcPurge) btnCcPurge.disabled = !analysis || !analysis.canPurge;

  if (!analysis) {
    ccFileLabel.textContent = 'No file selected yet — drop a .skp here or choose a file.';
    ccReport.innerHTML =
      '<div class="cc-empty">Drop a SketchUp 2021+ (.skp) file to inspect archive health, repair damage, or purge unused definitions, materials, tags, folders, and styles.</div>';
    return;
  }

  ccFileLabel.textContent = `${analysis.filename} (${formatBytes(analysis.inputBytes)})`;
  const parts = [];
  parts.push(
    `<div class="cc-verdict-row">` +
      `<span class="cc-pill ${escapeHtml(analysis.verdictKind)}">${escapeHtml(analysis.verdict)}</span>` +
      `<span style="font-size:0.78rem;color:var(--text-2);font-family:var(--font-mono)">${escapeHtml(formatBytes(analysis.inputBytes))}</span>` +
    `</div>`
  );
  parts.push(`<p class="cc-message">${escapeHtml(analysis.message)}</p>`);

  if (analysis.cliHint) {
    parts.push(`<div class="cc-cli-box">${escapeHtml(analysis.cliHint)}</div>`);
  }

  if (analysis.repairPreview) {
    const rp = analysis.repairPreview;
    const stats = [
      ['Archive entries', `${rp.entriesRecovered} intact, ${rp.entriesLost} lost`],
      ['Repair fixes', `${rp.fixes.length} fix(es), ${rp.unrepaired.length} unrepaired`],
    ];
    if (analysis.purgePreview) {
      const pp = analysis.purgePreview;
      stats.push(
        ['Model data', `${formatBytes(pp.modelDataBytesBefore)} → ${formatBytes(pp.modelDataBytesAfter)}`],
        ['Definitions', `${pp.definitionsBefore} total, ${pp.definitionsRemoved} unused (${formatBytes(pp.definitionBytesRemoved)})`],
        ['Materials / Tags', `${pp.materialsRemoved}/${pp.materialsBefore} mats, ${pp.tagsRemoved}/${pp.tagsBefore} tags`],
        ['Folders / Styles', `${pp.tagFoldersRemoved}/${pp.tagFoldersBefore} folders, ${pp.stylesRemoved}/${pp.stylesBefore} styles`]
      );
    }
    parts.push(
      '<div class="cc-grid">' +
        stats
          .map(
            ([label, val]) =>
              `<div class="cc-stat"><div class="cc-stat-label">${escapeHtml(label)}</div><div class="cc-stat-val">${escapeHtml(val)}</div></div>`
          )
          .join('') +
      '</div>'
    );

    if (rp.fixes.length > 0) {
      parts.push(
        '<div class="cc-list-block"><h4>Repairs ready</h4><ul class="cc-list">' +
          rp.fixes.map((f) => `<li class="fix">+ ${escapeHtml(f)}</li>`).join('') +
        '</ul></div>'
      );
    }
    if (rp.unrepaired.length > 0) {
      parts.push(
        '<div class="cc-list-block"><h4>Could not be repaired automatically</h4><ul class="cc-list">' +
          rp.unrepaired.map((u) => `<li class="unrep">! ${escapeHtml(u)}</li>`).join('') +
        '</ul></div>'
      );
    }
    if (analysis.purgeError && !analysis.canRepair) {
      parts.push(
        `<div class="cc-list-block"><h4>Purge check skipped</h4><ul class="cc-list"><li class="note">${escapeHtml(analysis.purgeError)}</li></ul></div>`
      );
    }
  }

  ccReport.innerHTML = parts.join('');
}

function openCheckCleanWithBytes(bytes, filename, feedbackOpts = null) {
  checkCleanBytes = bytes;
  checkCleanFilename = filename || 'model.skp';
  setCcFeedback(feedbackOpts ? feedbackOpts.banner : '', Boolean(feedbackOpts && feedbackOpts.isError));
  if (checkCleanOverlay) checkCleanOverlay.classList.remove('hidden');
  if (bytes) {
    const analysis = analyzeSkpForClean(bytes, checkCleanFilename, { purge, repair });
    renderCheckCleanReport(analysis);
  } else {
    renderCheckCleanReport(null);
  }
}

function inspectFileInCheckClean(file) {
  if (!file) return;
  if (!file.name.toLowerCase().endsWith('.skp')) {
    setCcFeedback('Please choose a .skp file.', true);
    return;
  }
  if (file.size > CHECK_CLEAN_MAX_BYTES) {
    checkCleanBytes = null;
    checkCleanFilename = file.name;
    setCcFeedback('', false);
    renderCheckCleanReport({
      filename: file.name,
      inputBytes: file.size,
      status: 'too-large',
      verdict: 'Too large for browser',
      verdictKind: 'warn',
      message:
        `This file is ${formatBytes(file.size)}, above the ${formatBytes(CHECK_CLEAN_MAX_BYTES)} browser limit. ` +
        'For larger files (including models over 4 GiB), run openskp purge or openskp repair from the command line.',
      cliHint: `openskp purge "${file.name}" "${file.name.replace(/\.skp$/i, '')}_purged.skp"`,
      canRepair: false,
      canPurge: false,
      repairPreview: null,
      purgePreview: null,
      purgeError: null,
    });
    return;
  }
  const reader = new FileReader();
  reader.onload = (ev) => {
    openCheckCleanWithBytes(new Uint8Array(ev.target.result), file.name);
  };
  reader.readAsArrayBuffer(file);
}

if (btnCheckClean) {
  btnCheckClean.addEventListener('click', () => {
    openCheckCleanWithBytes(currentRawBytes, currentLoadedFilename);
  });
}
if (btnCcClose) btnCcClose.addEventListener('click', () => checkCleanOverlay.classList.add('hidden'));
if (btnCcDone) btnCcDone.addEventListener('click', () => checkCleanOverlay.classList.add('hidden'));
if (checkCleanOverlay) {
  checkCleanOverlay.addEventListener('click', (e) => {
    if (e.target === checkCleanOverlay) checkCleanOverlay.classList.add('hidden');
  });
}
if (btnCcPick && ccFileInput) {
  btnCcPick.addEventListener('click', () => ccFileInput.click());
  ccFileInput.addEventListener('change', (e) => {
    const file = e.target.files[0];
    if (file) inspectFileInCheckClean(file);
    ccFileInput.value = '';
  });
}
if (ccModal && ccDropbar) {
  ['dragenter', 'dragover'].forEach((evName) => {
    ccModal.addEventListener(evName, (e) => {
      e.preventDefault();
      e.stopPropagation();
      ccDropbar.classList.add('dragover');
    });
  });
  ccModal.addEventListener('dragleave', () => ccDropbar.classList.remove('dragover'));
  ccModal.addEventListener('drop', (e) => {
    e.preventDefault();
    e.stopPropagation();
    ccDropbar.classList.remove('dragover');
    const file = e.dataTransfer && e.dataTransfer.files[0];
    if (file) inspectFileInCheckClean(file);
  });
}
if (btnCcRepair) {
  btnCcRepair.addEventListener('click', () => {
    if (!checkCleanBytes) return;
    try {
      const { data, downloadName, result } = runClientRepair(checkCleanBytes, checkCleanFilename, { repair });
      downloadFile(downloadName, data, 'application/octet-stream');
      openCheckCleanWithBytes(data, downloadName, {
        banner: `Repaired (${result.fixes.length} fix(es)) and downloaded ${downloadName}. Loaded into the viewer.`,
        isError: false,
      });
      loadSkpBuffer(data.buffer.slice(data.byteOffset, data.byteOffset + data.byteLength), downloadName);
    } catch (err) {
      setCcFeedback(`Repair failed: ${err instanceof Error ? err.message : String(err)}`, true);
    }
  });
}
if (btnCcPurge) {
  btnCcPurge.addEventListener('click', () => {
    if (!checkCleanBytes) return;
    try {
      const { data, downloadName, result } = runClientPurge(checkCleanBytes, checkCleanFilename, { purge });
      const saved = Math.max(0, result.inputBytes - (result.outputBytes || data.length));
      downloadFile(downloadName, data, 'application/octet-stream');
      openCheckCleanWithBytes(data, downloadName, {
        banner: `Purged (${result.definitionsRemoved} def(s), ${result.materialsRemoved} mat(s), ${result.tagsRemoved} tag(s), saved ${formatBytes(saved)} on disk) and downloaded ${downloadName}.`,
        isError: false,
      });
      loadSkpBuffer(data.buffer.slice(data.byteOffset, data.byteOffset + data.byteLength), downloadName);
    } catch (err) {
      setCcFeedback(`Purge failed: ${err instanceof Error ? err.message : String(err)}`, true);
    }
  });
}

// Kickstart
initViewport();
initDragAndDrop();
setLoader(false);

// Load a real sample model by default, so a first-time visitor sees something
// rendered immediately instead of an empty drop zone: the villa from the
// OpenSKP film, an .skp written by OpenSKP itself and read back here.
// Failure here (e.g. a deployment that doesn't bundle samples/) just falls
// back to the normal empty "drop a file" state, silently.
fetch(SAMPLE.url)
  .then((res) => (res.ok ? res.arrayBuffer() : Promise.reject(res.status)))
  .then((buffer) => loadSkpBuffer(buffer, SAMPLE.name))
  .catch((err) => console.warn('Default sample model did not load:', err));
