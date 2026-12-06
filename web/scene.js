import * as THREE from './lib/three/build/three.module.js';
import { GLTFLoader } from './lib/three/examples/jsm/loaders/GLTFLoader.js';
import { MeshoptDecoder } from './meshopt_decoder.module.js';
import { ParticleCharacter } from './particle-character.js?v=66';
import { VRMLoaderPlugin, VRMUtils } from './lib/three-vrm/three-vrm.module.js';

// === Scene ===
const C = document.getElementById('sc');
if (!C) { console.warn('3D scene container not found'); }
const scene = new THREE.Scene();

// Fog for depth
scene.fog = new THREE.FogExp2(0x08080d, 0.08);

const cam = new THREE.PerspectiveCamera(35, 1, 0.1, 100);
const ren = new THREE.WebGLRenderer({ antialias: true, alpha: true, powerPreference: 'high-performance' });
ren.setPixelRatio(Math.min(devicePixelRatio, 2));
ren.toneMapping = THREE.ACESFilmicToneMapping;
ren.toneMappingExposure = 1.1;
ren.outputColorSpace = THREE.SRGBColorSpace;
ren.shadowMap.enabled = true;
ren.shadowMap.type = THREE.PCFSoftShadowMap;
C.appendChild(ren.domElement);

// WebGL 上下文丢失/恢复：显存压力大时可能丢上下文，恢复后重新加载形象，避免白模
ren.domElement.addEventListener('webglcontextlost', (e) => {
  e.preventDefault();
  console.warn('[WebGL] context lost — 等待恢复后重新加载形象');
}, false);
ren.domElement.addEventListener('webglcontextrestored', () => {
  console.warn('[WebGL] context restored — 重新加载形象');
  if (_lastAvatarUrl) setTimeout(() => loadAvatar(_lastAvatarUrl), 300);
}, false);

// Initial size — wait for layout (sidebar applied) before measuring
function applyRendererSize() {
  if (!C) return;
  const w = Math.max(C.clientWidth, 1);
  const h = Math.max(C.clientHeight, 1);
  cam.aspect = w / h;
  cam.updateProjectionMatrix();
  ren.setSize(w, h, false);
}
// Try several times — layout may settle async
applyRendererSize();
requestAnimationFrame(applyRendererSize);
setTimeout(applyRendererSize, 100);
setTimeout(applyRendererSize, 500);

// Mini OrbitControls
const tgt = new THREE.Vector3(0, 1.03, 0);
const sph = { r: 2.05, th: 0, ph: Math.PI / 2.3 };

// ── 角色独立位置偏移（centering 之后再偏移，不影响相机）──
const MODEL_OFFSET = { x: 0, y: 0.5, z: 0 };
let md = false, mdr = false, mp = { x: 0, y: 0 };
function syncCam() {
  cam.position.set(tgt.x + sph.r * Math.sin(sph.ph) * Math.sin(sph.th), tgt.y + sph.r * Math.cos(sph.ph), tgt.z + sph.r * Math.sin(sph.ph) * Math.cos(sph.th));
  cam.lookAt(tgt);
}
syncCam();
ren.domElement.addEventListener('mousedown', e => {
  if (e.button === 0) md = true;
  if (e.button === 2) mdr = true;
  mp = { x: e.clientX, y: e.clientY };
});
ren.domElement.addEventListener('mousemove', e => {
  const dx = e.clientX - mp.x;
  const dy = e.clientY - mp.y;
  if (md) {
    sph.th -= dx * .002;  // 降低旋转灵敏度（原 0.005）
    sph.ph = Math.max(Math.PI * .12, Math.min(Math.PI * .72, sph.ph + dy * .002));
    syncCam();
  }
  if (mdr) {
    // 右键平移：根据相机朝向平移目标点
    const right = new THREE.Vector3();
    const up = new THREE.Vector3();
    cam.getWorldDirection(new THREE.Vector3());
    right.setFromMatrixColumn(cam.matrixWorld, 0);
    up.setFromMatrixColumn(cam.matrixWorld, 1);
    const speed = sph.r * 0.002;
    tgt.addScaledVector(right, -dx * speed);
    tgt.addScaledVector(up, dy * speed);
    syncCam();
  }
  mp = { x: e.clientX, y: e.clientY };
  // 粒子模式下的鼠标斥力交互
  if (_particleMode && particleChar && model) {
    updateMouseRepulsion(e);
  }
});
ren.domElement.addEventListener('mouseup', e => {
  if (e.button === 0) md = false;
  if (e.button === 2) mdr = false;
});
ren.domElement.addEventListener('mouseleave', () => { md = false; mdr = false; });
ren.domElement.addEventListener('contextmenu', e => e.preventDefault());
ren.domElement.addEventListener('wheel', e => { sph.r = Math.max(0.8, Math.min(8, sph.r + e.deltaY * .004)); syncCam(); e.preventDefault(); }, { passive: false });

// ── Lights ──
// Soft ambient
const amb = new THREE.AmbientLight(0xffeedd, 0.35);
scene.add(amb);

// Key light (warm from upper right)
const kl = new THREE.DirectionalLight(0xfff0e0, 1.0);
kl.position.set(2, 3, 2);
kl.castShadow = true;
kl.shadow.mapSize.set(1024, 1024);
kl.shadow.camera.near = 0.1;
kl.shadow.camera.far = 10;
kl.shadow.camera.left = -2;
kl.shadow.camera.right = 2;
kl.shadow.camera.top = 3;
kl.shadow.camera.bottom = -1;
kl.shadow.radius = 4;
scene.add(kl);

// Fill light (cool from left)
const fl = new THREE.DirectionalLight(0x8899bb, 0.2);
fl.position.set(-3, 1.5, -1);
scene.add(fl);

// Rim light (accent from behind)
const rl = new THREE.PointLight(0xc4a882, 0.6, 12);
rl.position.set(0, 2, -3);
scene.add(rl);

// Front fill for face
const ff = new THREE.PointLight(0xfff5ee, 0.25, 8);
ff.position.set(0, 1.2, 2.5);
scene.add(ff);

// Ground accent glow
const gglow = new THREE.PointLight(0xc4a882, 0.15, 4);
gglow.position.set(0, -0.38, 0.5);
scene.add(gglow);

// ── Ground ──
const floorMat = new THREE.MeshStandardMaterial({
  color: 0x0c0c14,
  roughness: 0.5,
  metalness: 0.3,
});
const floor = new THREE.Mesh(new THREE.CircleGeometry(4, 64), floorMat);
floor.rotation.x = -Math.PI / 2;
floor.position.y = -0.4;
floor.receiveShadow = true;
scene.add(floor);

// Soft glow ring on floor
const ringGeo = new THREE.RingGeometry(0.8, 1.2, 64);
const ringMat = new THREE.MeshBasicMaterial({
  color: 0xc4a882,
  transparent: true,
  opacity: 0.04,
  side: THREE.DoubleSide,
});
const ring = new THREE.Mesh(ringGeo, ringMat);
ring.rotation.x = -Math.PI / 2;
ring.position.y = -0.395;
scene.add(ring);

// ── Floating particles ──
const PARTICLE_COUNT = 80;
const particlesGeo = new THREE.BufferGeometry();
const particlePositions = new Float32Array(PARTICLE_COUNT * 3);
const particleSpeeds = new Float32Array(PARTICLE_COUNT);
for (let i = 0; i < PARTICLE_COUNT; i++) {
  particlePositions[i * 3] = (Math.random() - 0.5) * 5;
  particlePositions[i * 3 + 1] = Math.random() * 3.5;
  particlePositions[i * 3 + 2] = (Math.random() - 0.5) * 5;
  particleSpeeds[i] = 0.002 + Math.random() * 0.005;
}
particlesGeo.setAttribute('position', new THREE.BufferAttribute(particlePositions, 3));
const particlesMat = new THREE.PointsMaterial({
  color: 0xc4a882,
  size: 0.012,
  transparent: true,
  opacity: 0.4,
  blending: THREE.AdditiveBlending,
  sizeAttenuation: true,
  depthWrite: false,
});
const particles = new THREE.Points(particlesGeo, particlesMat);
particles.visible = false;  // ── 清除角色外粒子：背景氛围光点
scene.add(particles);

// === Particle Resonance Field ===
// 情绪驱动的粒子共鸣场 — 桌宠周围的情绪可视化层
// 用户表情 → 粒子行为变化（绽放/聚拢/爆散/浮动），数据本地处理
const RES_COUNT = 200;
const resGeo = new THREE.BufferGeometry();
const resPos = new Float32Array(RES_COUNT * 3);
const resCol = new Float32Array(RES_COUNT * 3);
const resBase = [];

for (let i = 0; i < RES_COUNT; i++) {
  const angle = Math.random() * Math.PI * 2;
  const radius = 1.0 + Math.random() * 1.0;
  const height = 0.2 + Math.random() * 2.0;
  resBase.push({ angle, radius, height, phase: Math.random() * Math.PI * 2 });

  resPos[i * 3] = Math.cos(angle) * radius;
  resPos[i * 3 + 1] = height;
  resPos[i * 3 + 2] = Math.sin(angle) * radius;

  resCol[i * 3] = 0.77;
  resCol[i * 3 + 1] = 0.66;
  resCol[i * 3 + 2] = 0.51;
}

resGeo.setAttribute('position', new THREE.BufferAttribute(resPos, 3));
resGeo.setAttribute('color', new THREE.BufferAttribute(resCol, 3));

const resMat = new THREE.PointsMaterial({
  size: 0.035,
  transparent: true,
  opacity: 0.5,
  blending: THREE.AdditiveBlending,
  sizeAttenuation: true,
  depthWrite: false,
  vertexColors: true,
});

const resParticles = new THREE.Points(resGeo, resMat);
resParticles.visible = false;  // ── 清除角色外粒子：情绪共鸣场
scene.add(resParticles);

const RESONANCE_MOODS = {
  happy:        { color: [1.0, 0.8, 0.3],   rMul: 1.4,  hBias: 0.4,  speed: 1.5, size: 0.045, opacity: 0.7 },
  sad:          { color: [0.3, 0.5, 0.75],  rMul: 0.65, hBias: -0.7, speed: 0.3, size: 0.02,  opacity: 0.3 },
  angry:        { color: [0.9, 0.3, 0.2],   rMul: 1.0,  hBias: 0,    speed: 2.5, size: 0.03,  opacity: 0.6 },
  surprised:    { color: [0.95, 0.9, 0.5],  rMul: 1.7,  hBias: 0.2,  speed: 2.5, size: 0.05,  opacity: 0.8 },
  fear:         { color: [0.5, 0.5, 0.6],   rMul: 0.8,  hBias: -0.3, speed: 1.8, size: 0.025, opacity: 0.4 },
  fearful:      { color: [0.5, 0.5, 0.6],   rMul: 0.8,  hBias: -0.3, speed: 1.8, size: 0.025, opacity: 0.4 },
  disgust:      { color: [0.4, 0.6, 0.4],   rMul: 0.7,  hBias: -0.2, speed: 0.5, size: 0.02,  opacity: 0.35 },
  contempt:     { color: [0.8, 0.5, 0.65],  rMul: 0.9,  hBias: 0.1,  speed: 0.9, size: 0.03,  opacity: 0.45 },
  affectionate: { color: [1.0, 0.6, 0.7],   rMul: 1.2,  hBias: 0.3,  speed: 1.2, size: 0.04,  opacity: 0.65 },
  neutral:      { color: [0.77, 0.66, 0.51], rMul: 1.0, hBias: 0,    speed: 1.0, size: 0.035, opacity: 0.5 },
  absent:       { color: [0.25, 0.25, 0.3],  rMul: 0.7,  hBias: -0.4, speed: 0.15, size: 0.012, opacity: 0.12 },
};

let _resMood = 'neutral';
let _resMoodTarget = 'neutral';
let _resMoodProgress = 1;

function setResonanceMood(m) {
  if (!RESONANCE_MOODS[m]) m = 'neutral';
  if (m === _resMoodTarget) return;
  _resMood = _resMoodTarget;
  _resMoodTarget = m;
  _resMoodProgress = 0;
}

function updateResonance(t, dt) {
  const from = RESONANCE_MOODS[_resMood] || RESONANCE_MOODS.neutral;
  const to = RESONANCE_MOODS[_resMoodTarget] || RESONANCE_MOODS.neutral;

  if (_resMoodProgress < 1) {
    _resMoodProgress = Math.min(1, _resMoodProgress + dt * 0.8);
    if (_resMoodProgress >= 1) _resMood = _resMoodTarget;
  }

  const p = _resMoodProgress;
  const ease = p < 0.5 ? 2 * p * p : 1 - Math.pow(-2 * p + 2, 2) / 2;

  const rMul = from.rMul + (to.rMul - from.rMul) * ease;
  const hBias = from.hBias + (to.hBias - from.hBias) * ease;
  const speed = from.speed + (to.speed - from.speed) * ease;
  const tR = from.color[0] + (to.color[0] - from.color[0]) * ease;
  const tG = from.color[1] + (to.color[1] - from.color[1]) * ease;
  const tB = from.color[2] + (to.color[2] - from.color[2]) * ease;

  resMat.size = from.size + (to.size - from.size) * ease;
  resMat.opacity = from.opacity + (to.opacity - from.opacity) * ease;

  const pos = resGeo.attributes.position.array;
  const col = resGeo.attributes.color.array;

  for (let i = 0; i < RES_COUNT; i++) {
    const b = resBase[i];
    const r = b.radius * rMul;
    const wave = Math.sin(t * speed * 0.5 + b.phase) * 0.1;
    const angle = b.angle + Math.sin(t * speed * 0.3 + b.phase) * 0.15;

    let yOff = wave;
    if (_resMoodTarget === 'happy') {
      yOff += Math.sin(t * speed * 2 + b.phase) * 0.15 * Math.abs(Math.sin(t * 0.5 + b.phase));
    } else if (_resMoodTarget === 'sad') {
      yOff -= Math.abs(Math.sin(t * speed + b.phase)) * 0.08;
    } else if (_resMoodTarget === 'angry') {
      yOff += (Math.random() - 0.5) * 0.05;
    } else if (_resMoodTarget === 'surprised' && _resMoodProgress < 0.3) {
      yOff += (1 - _resMoodProgress / 0.3) * 0.5;
    }

    pos[i * 3] = Math.cos(angle) * r + Math.sin(t * speed * 0.7 + b.phase) * 0.03;
    pos[i * 3 + 1] = b.height + hBias + yOff;
    pos[i * 3 + 2] = Math.sin(angle) * r + Math.cos(t * speed * 0.7 + b.phase) * 0.03;

    col[i * 3] += (tR - col[i * 3]) * 0.05;
    col[i * 3 + 1] += (tG - col[i * 3 + 1]) * 0.05;
    col[i * 3 + 2] += (tB - col[i * 3 + 2]) * 0.05;
  }

  resGeo.attributes.position.needsUpdate = true;
  resGeo.attributes.color.needsUpdate = true;
}

// === Character Model ===
let model = null;
let particleChar = null;
let _particleMode = false;
let bones = { head: null, neck: null, spine: null, chest: null, jaw: null, leftEye: null, rightEye: null, hips: null };
let vI = 0, tvI = 0; // voice intensity
let mood = 'neutral';
let mixer = null; // AnimationMixer
let activeAction = null; // current AnimationAction

const DEFAULT_AVATAR_URL = '../models/custom-girl.vrm';

// 可用模型列表
const AVATAR_LIST = [
  { id: 'custom-girl', name: '她', url: '../models/custom-girl.vrm' },
];

// 容错：如果本地存储的模型不在可用列表中，回退到默认模型
function _resolveAvatar() {
  const saved = localStorage.getItem('eoh_avatar');
  if (saved && (AVATAR_LIST.some(a => a.url === saved) || saved.startsWith('http'))) return saved;
  return DEFAULT_AVATAR_URL;
}
const DEFAULT_AVATAR = _resolveAvatar();

// Per-model overrides: scale, offset (x,y,z), rotationY
const MODEL_OVERRIDES = {
  'custom-girl': { scale: 1, offset: [0, 0, 0], rotY: 0 },
};

// 暴露模型列表和切换接口
window.getAvatarList = () => AVATAR_LIST;
window.getCurrentAvatar = () => _resolveAvatar();
window.getDefaultAvatar = () => DEFAULT_AVATAR_URL;
window.switchAvatar = (url) => {
  localStorage.setItem('eoh_avatar', url);
  loadAvatar(url);
};
const loader = new GLTFLoader();
loader.setMeshoptDecoder(MeshoptDecoder);
loader.register((parser) => new VRMLoaderPlugin(parser));

// Global VRM instance (for expression control)
let currentVRM = null;
let _avatarLoadSeq = 0;   // 加载序号：只有最新一次加载的结果允许落地，避免并发加载互相覆盖
let _lastAvatarUrl = null; // 最近一次请求的形象 URL（WebGL 恢复后自动重载）
window._vrm = null;

// ── 形象贴图完整性检查 ──────────────────────────────────────
// GLTFLoader 对单张贴图解码失败是"静默吞掉"的（loadTextureImage → catch → null），
// 材质会保留默认白色 → 表现为白模/局部贴图缺失。这里在模型落地前检查并重试。
const MAX_AVATAR_TEXTURE_RETRY = 2;

function _avatarTextureHealth(gltf, root) {
  const out = { expected: 0, missing: 0, missingNames: [] };
  const parser = gltf.parser;
  const json = parser && parser.json;
  const assoc = parser && parser.associations;
  if (!json || !assoc || !Array.isArray(json.materials)) return out;
  const seen = new Set();
  root.traverse(n => {
    if (!n.isMesh) return;
    const mats = Array.isArray(n.material) ? n.material : [n.material];
    for (const m of mats) {
      if (!m || seen.has(m)) continue;
      seen.add(m);
      const ref = assoc.get(m);
      const def = ref && ref.materials != null ? json.materials[ref.materials] : null;
      if (!def) continue;
      const pbr = def.pbrMetallicRoughness || {};
      const slots = [];
      if (pbr.baseColorTexture) slots.push('map');
      if (!m.isMeshBasicMaterial) {
        if (pbr.metallicRoughnessTexture) slots.push('metalnessMap', 'roughnessMap');
        if (def.normalTexture) slots.push('normalMap');
        if (def.occlusionTexture) slots.push('aoMap');
        if (def.emissiveTexture) slots.push('emissiveMap');
      }
      for (const slot of slots) {
        out.expected++;
        if (!m[slot]) {
          out.missing++;
          if (out.missingNames.length < 6) out.missingNames.push((m.name || 'material') + ':' + slot);
        }
      }
    }
  });
  return out;
}

/** 提前把所有贴图上传到 GPU，避免首帧才批量上传造成局部缺失/卡顿 */
function _preuploadAvatarTextures(root) {
  if (!ren || !ren.initTexture) return 0;
  const seen = new Set();
  root.traverse(n => {
    if (!n.isMesh) return;
    const mats = Array.isArray(n.material) ? n.material : [n.material];
    for (const m of mats) {
      if (!m) continue;
      for (const k in m) {
        const t = m[k];
        if (t && t.isTexture && !seen.has(t)) {
          seen.add(t);
          try { ren.initTexture(t); } catch (e) {}
        }
      }
    }
  });
  return seen.size;
}

function loadAvatar(url, attempt = 0) {
  _lastAvatarUrl = url;
  const seq = ++_avatarLoadSeq;
  const ml = document.getElementById('ml');
  if (ml) ml.classList.add('visible');
  window.__echoAvatarReady = false;

  // Remove old model（释放 GPU 资源，避免反复换模型累积显存导致贴图加载不全）
  if (model) {
    scene.remove(model);
    try { VRMUtils.deepDispose(model); } catch (e) { console.warn('dispose old avatar failed:', e); }
    model = null;
  }
  if (particleChar) {
    particleChar.dispose();
    particleChar = null;
  }
  placeholder = null;
  currentVRM = null;
  window._vrm = null;
  window.__VRM = null;
  window.__VRMSprings = [];

  const isVRM = url.toLowerCase().endsWith('.vrm');

  loader.load(url, gltf => {
    if (seq !== _avatarLoadSeq) {
      // 已经有更新的加载请求：丢弃这次结果，避免旧模型覆盖新模型
      console.warn('[Avatar] 丢弃过期加载结果:', url);
      try { VRMUtils.deepDispose(gltf.userData.vrm?.scene || gltf.scene); } catch (e) {}
      return;
    }
    const vrm = gltf.userData.vrm;
    
    if (isVRM && vrm) {
      currentVRM = vrm;
      window._vrm = vrm;
      window.__VRM = vrm;
      window.__VRMSprings = vrm?.springBoneManager?.springs ?? [];
      model = vrm.scene;
      VRMUtils.rotateVRM0(vrm);
      // rotateVRM0 自动对 VRM v0 设置 rotation.y = Math.PI，
      // 将模型从默认 face +Z 翻到 face -Z（Three.js forward=-Z 约定）。
      // 我们摄像机在 +Z 位置，所以模型 face -Z 正好正对摄像机。
      // 不要 -= Math.PI —— 那会让模型背对摄像机！
    } else {
      model = gltf.scene;
    }

    // 贴图完整性检查：GLTFLoader 解码失败会静默留白，检测到缺失先重试
    const texHealth = _avatarTextureHealth(gltf, model);
    window.__avatarTextureHealth = texHealth;
    if (texHealth.missing > 0 && attempt < MAX_AVATAR_TEXTURE_RETRY) {
      console.warn(`[Avatar] 贴图缺失 ${texHealth.missing}/${texHealth.expected}（${texHealth.missingNames.join(', ')}），第 ${attempt + 1} 次重试`);
      try { VRMUtils.deepDispose(model); } catch (e) {}
      model = null;
      currentVRM = null;
      window._vrm = null;
      window.__VRM = null;
      window.__VRMSprings = [];
      setTimeout(() => {
        if (seq === _avatarLoadSeq) loadAvatar(url, attempt + 1);
      }, 600);
      return;
    }
    if (texHealth.missing > 0) {
      console.warn(`[Avatar] 贴图仍缺失 ${texHealth.missing}/${texHealth.expected}，继续加载（显存/解码受限）`);
    } else if (texHealth.expected > 0) {
      console.log(`[Avatar] 贴图完整 ${texHealth.expected}/${texHealth.expected}`);
    }

    // ── Auto-center & auto-scale ──
    const box = new THREE.Box3().setFromObject(model);
    const size = box.getSize(new THREE.Vector3());
    const center = box.getCenter(new THREE.Vector3());

    // Scale: normalize to ~1.7m height
    const targetHeight = 1.7;
    const currentHeight = size.y;
    const autoScale = currentHeight > 0 ? targetHeight / currentHeight : 1;
    model.scale.setScalar(autoScale);

    // Recalc after scaling
    model.updateMatrixWorld(true);
    const scaledBox = new THREE.Box3().setFromObject(model);
    const scaledCenter = scaledBox.getCenter(new THREE.Vector3());

    // Center X/Z so model stands at origin horizontally
    model.position.x -= scaledCenter.x;
    model.position.z -= scaledCenter.z;
    // Place feet on ground (y=0)
    model.position.y -= scaledBox.min.y;
    // Now feet are at y=0. Compute new center.
    model.updateMatrixWorld(true);
    const finalBox = new THREE.Box3().setFromObject(model);
    const finalCenter = finalBox.getCenter(new THREE.Vector3());
    // Lift so center aligns with camera target
    model.position.y += (tgt.y - finalCenter.y);

    // ── 角色独立偏移（相机不动，角色动）──
    model.position.x += MODEL_OFFSET.x;
    model.position.y += MODEL_OFFSET.y;
    model.position.z += MODEL_OFFSET.z;

    // Store autoScale for the scale-in animation
    model.userData.autoScale = autoScale;

    // Apply per-model overrides
    const currentId = AVATAR_LIST.find(a => url.endsWith(a.url))?.id;
    const ov = MODEL_OVERRIDES[currentId];
    if (ov) {
      if (ov.scale) model.userData.autoScale *= ov.scale;
      if (ov.offset) { model.position.x += ov.offset[0]; model.position.y += ov.offset[1]; model.position.z += ov.offset[2]; }
      if (ov.rotY) model.rotation.y = ov.rotY;
    }

    // Find bones
    bones = {};

    if (currentVRM && currentVRM.humanoid) {
      // VRM 模型：优先用 humanoid API 获取标准骨骼（不受命名规范影响）
      const h = currentVRM.humanoid;
      const _get = (name) => {
        try { return h.getRawBoneNode(name) || null; } catch(e) { return null; }
      };
      
      // 完整的 Humanoid 骨骼映射表（标准名 → bones 对象 key）
      const boneMap = {
        // 躯干
        hips: 'hips',
        spine: 'spine',
        chest: 'chest',
        upperChest: 'upperChest',
        neck: 'neck',
        head: 'head',
        jaw: 'jaw',
        // 眼睛
        leftEye: 'leftEye',
        rightEye: 'rightEye',
        // 左臂
        leftShoulder: 'leftShoulder',
        leftUpperArm: 'leftArm',
        leftLowerArm: 'leftForeArm',
        leftHand: 'leftHand',
        // 右臂
        rightShoulder: 'rightShoulder',
        rightUpperArm: 'rightArm',
        rightLowerArm: 'rightForeArm',
        rightHand: 'rightHand',
        // 左腿
        leftUpperLeg: 'leftUpLeg',
        leftLowerLeg: 'leftLeg',
        leftFoot: 'leftFoot',
        leftToes: 'leftToes',
        // 右腿
        rightUpperLeg: 'rightUpLeg',
        rightLowerLeg: 'rightLeg',
        rightFoot: 'rightFoot',
        rightToes: 'rightToes',
        // 左手手指
        leftThumbMetacarpal: 'leftThumb0',
        leftThumbProximal: 'leftThumb1',
        leftThumbDistal: 'leftThumb2',
        leftIndexProximal: 'leftIndex1',
        leftIndexIntermediate: 'leftIndex2',
        leftIndexDistal: 'leftIndex3',
        leftMiddleProximal: 'leftMiddle1',
        leftMiddleIntermediate: 'leftMiddle2',
        leftMiddleDistal: 'leftMiddle3',
        leftRingProximal: 'leftRing1',
        leftRingIntermediate: 'leftRing2',
        leftRingDistal: 'leftRing3',
        leftLittleProximal: 'leftLittle1',
        leftLittleIntermediate: 'leftLittle2',
        leftLittleDistal: 'leftLittle3',
        // 右手手指
        rightThumbMetacarpal: 'rightThumb0',
        rightThumbProximal: 'rightThumb1',
        rightThumbDistal: 'rightThumb2',
        rightIndexProximal: 'rightIndex1',
        rightIndexIntermediate: 'rightIndex2',
        rightIndexDistal: 'rightIndex3',
        rightMiddleProximal: 'rightMiddle1',
        rightMiddleIntermediate: 'rightMiddle2',
        rightMiddleDistal: 'rightMiddle3',
        rightRingProximal: 'rightRing1',
        rightRingIntermediate: 'rightRing2',
        rightRingDistal: 'rightRing3',
        rightLittleProximal: 'rightLittle1',
        rightLittleIntermediate: 'rightLittle2',
        rightLittleDistal: 'rightLittle3',
      };
      
      let boneCount = 0;
      for (const [humanoidName, boneKey] of Object.entries(boneMap)) {
        const bone = _get(humanoidName);
        if (bone) {
          bones[boneKey] = bone;
          boneCount++;
        }
      }
      console.log('VRM bones bound:', boneCount, '/', Object.keys(boneMap).length);
      
      // 额外：缓存所有剩余的 isBone 节点（头发、裙子等布料骨骼），用骨骼名作为 key
      let extraCount = 0;
      const usedNames = new Set(Object.values(boneMap));
      model.traverse(n => {
        if (n.isBone) {
          // 跳过已经通过 humanoid 映射的骨骼
          let alreadyMapped = false;
          for (const key of usedNames) {
            if (bones[key] === n) { alreadyMapped = true; break; }
          }
          if (!alreadyMapped) {
            // 用骨骼名作为 key（替换特殊字符）
            const safeKey = n.name.replace(/[^a-zA-Z0-9_]/g, '_');
            if (!bones[safeKey]) {
              bones[safeKey] = n;
              extraCount++;
            }
          }
        }
      });
      console.log('Extra bones cached (hair/dress/etc):', extraCount);
      console.log('Total bones:', Object.keys(bones).filter(k => bones[k]).length);
    } else {
      // 非 VRM 模型：按名字匹配
      model.traverse(n => {
        if (n.isBone) {
          const nm = n.name.toLowerCase();
          if (nm.includes('head')) bones.head = n;
        if (nm === 'neck') bones.neck = n;
        if (nm.includes('spine') && !nm.includes('1') && !nm.includes('2')) bones.spine = n;
        if (nm === 'spine01') bones.spine = bones.spine || n;
        if (nm === 'spine1' || nm === 'chest' || nm === 'spine02') bones.chest = n;
        if (nm === 'spine2' || nm === 'upperchest') bones.upperChest = n;
        if (nm === 'jaw') bones.jaw = n;
        if (nm.includes('lefteye') || nm === 'left_eye') bones.leftEye = n;
        if (nm.includes('righteye') || nm === 'right_eye') bones.rightEye = n;
        if (nm === 'hips') bones.hips = n;
      }
    });
    }

    // Enable shadows, optimize materials
    model.traverse(n => {
      if (n.isMesh) {
        n.castShadow = true;
        if (n.material) n.material.needsUpdate = true;
      }
    });

    // Setup animation if available (skip for VRM - use expressionManager instead)
    mixer = null; activeAction = null;
    if (gltf.animations && gltf.animations.length > 0 && !isVRM) {
      mixer = new THREE.AnimationMixer(model);
      let clip = gltf.animations.find(a => /idle|walk|survey/i.test(a.name)) || gltf.animations[0];
      activeAction = mixer.clipAction(clip);
      activeAction.play();
      console.log('Animation:', clip.name);
    }

    _preuploadAvatarTextures(model);
    scene.add(model);
    if (ml) ml.classList.remove('visible');

    // Animate scale-in (use actual autoScale as target)
    const finalScale = model.userData.autoScale || 1;
    const scaleTarget = model;   // 固定目标，避免加载被切换后旧动画写到新模型上
    scaleTarget.scale.setScalar(0);
    const start = performance.now();
    function scaleIn() {
      if (scaleTarget !== model || !scaleTarget.parent) return;
      const p = Math.min(1, (performance.now() - start) / 800);
      const ease = 1 - Math.pow(1 - p, 3);
      scaleTarget.scale.setScalar(ease * finalScale);
      if (p < 1) requestAnimationFrame(scaleIn);
    }
    scaleIn();

    console.log('Avatar loaded:', url, isVRM ? '(VRM)' : '(GLB)');
    console.log('Bones found:', Object.keys(bones).filter(k => bones[k]));
    if (currentVRM) {
      const exprCount = currentVRM.expressionManager?.expressions?.length || 0;
      console.log('VRM expressions:', exprCount);
      // 自动检测表情语言，建立映射表
      _buildExpressionMap(currentVRM.expressionManager);
      // 为所有 SkinnedMesh 的材质启用 skinning（VRM 的 MToon 材质默认可能没开）
      _enableSkinningOnModel(model);
    }
    window.__model = model; window.__THREE = THREE; window.__scene = scene; window.__camera = cam;
    window.__echoAvatarReady = true;

    // 启动姿态识别（mimic.js 只做手势识别→动作交互，不再模仿用户骨骼）
    setTimeout(() => window.EchoMimic?.start(), 2000);

    // 加载完成后再做后置初始化(骨骼缓存/换装/morph扫描)——不能在调用时起算的定时器里做
    try {
      // 无内嵌动画的模型(如RPM/VRM头像)是T-pose, 程序化放下手臂
      if (!(gltf.animations && gltf.animations.length)) {
        // 优先用已经找到的骨骼（VRM 通过 humanoid API 获取的更可靠）
        const leftArm = bones.leftArm;
        const rightArm = bones.rightArm;
        const leftForeArm = bones.leftForeArm;
        const rightForeArm = bones.rightForeArm;
        
        if (leftArm && rightArm) {
          leftArm.rotation.z += 1.3;
          rightArm.rotation.z -= 1.3;
          if (leftForeArm) leftForeArm.rotation.y += 0.3;
          if (rightForeArm) rightForeArm.rotation.y -= 0.3;
          console.log('T-pose arms lowered (via bones cache)');
        } else {
          // 降级：按名字匹配（兼容非VRM模型）
          const arm = {};
          model.updateMatrixWorld(true);
          model.traverse(n => { if (n.isBone && /^(Left|Right)(Arm|ForeArm|UpperArm|lowerArm)$/.test(n.name)) arm[n.name] = n; });
          if (!arm.LeftArm) model.traverse(n => { if (n.isBone && n.name.toLowerCase().includes('leftupperarm')) arm.LeftArm = n; });
          if (!arm.RightArm) model.traverse(n => { if (n.isBone && n.name.toLowerCase().includes('rightupperarm')) arm.RightArm = n; });
          if (!arm.LeftForeArm) model.traverse(n => { if (n.isBone && n.name.toLowerCase().includes('leftlowerarm')) arm.LeftForeArm = n; });
          if (!arm.RightForeArm) model.traverse(n => { if (n.isBone && n.name.toLowerCase().includes('rightlowerarm')) arm.RightForeArm = n; });
          
          if (arm.LeftArm && arm.RightArm) {
            arm.LeftArm.rotation.z += 1.3;
            arm.RightArm.rotation.z -= 1.3;
            if (arm.LeftForeArm) arm.LeftForeArm.rotation.y += 0.3;
            if (arm.RightForeArm) arm.RightForeArm.rotation.y -= 0.3;
            console.log('T-pose arms lowered (via name match)');
          }
        }
      }
      // ── HOME 基准打印：把放下手臂后的自然姿态各骨骼 rotation 打出来，
      //    任何新动作写 raise=xxx 都要以此为参考做 +/− 偏移，不用再猜方向
      try {
        const _home = (name) => {
          const b = bones[name]; if (!b) return null;
          return { x: +b.rotation.x.toFixed(3), y: +b.rotation.y.toFixed(3), z: +b.rotation.z.toFixed(3) };
        };
        const _keys = ['head','neck','spine','chest','rightShoulder','rightArm','rightForeArm','rightHand',
                       'leftShoulder','leftArm','leftForeArm','leftHand',
                       'rightUpLeg','leftUpLeg'];
        const _out = {}; for (const k of _keys) { const h = _home(k); if (h) _out[k] = h; }
        console.log('[Bone HOME]', JSON.stringify(_out));
        window.__boneHome = JSON.stringify(_out);   // 存到 window 给 CDP 脚本读取
        // 同时把左右肩/手臂的"抬起方向"也打出来（+0.3rad 看哪只手抬）
        const probe = {};
        for (const side of ['right','left']) {
          const arm = bones[side+'Arm']; const fore = bones[side+'ForeArm'];
          if (arm) probe[side+'Arm_z_home'] = +arm.rotation.z.toFixed(3);
        }
        console.log('[Bone PROBE]', JSON.stringify(probe));
      } catch(e) {}
      if (typeof ColorCustomizer !== 'undefined' && ColorCustomizer.init) ColorCustomizer.init();
      if (typeof ExpressionSystem !== 'undefined' && ExpressionSystem.findMorphMesh) ExpressionSystem.findMorphMesh();

      // ── 粒子角色初始化 ──
      try {
        let skinnedMeshes = [];
        let firstMesh = null;
        let meshCount = 0;
        model.traverse(n => {
          if (n.isMesh) {
            meshCount++;
            if (!firstMesh) firstMesh = n;
          }
          if (n.isSkinnedMesh) skinnedMeshes.push(n);
        });
        console.log(`Model meshes: ${meshCount}, SkinnedMesh: ${skinnedMeshes.length}`);

        if (skinnedMeshes.length) {
          particleChar = new ParticleCharacter();
          const ok = particleChar.initFromSkinnedMeshes(skinnedMeshes, 40000, null);
          if (ok) {
            const lightDir = new THREE.Vector3();
            lightDir.subVectors(kl.position, tgt).normalize();
            particleChar.setLightDirection(lightDir);
            scene.add(particleChar.glowPoints);
            scene.add(particleChar.corePoints);
            // 恢复粒子模式状态
            console.log('[Particle Init] _particleMode=', _particleMode, '→ will setMode:', _particleMode ? 'YES' : 'NO');
            if (_particleMode) {
              particleChar.setMode(true);
              console.log('Particle mode ON for new model');
            }
            console.log('Particle character ready (V8 GPU skinning)');
            window.__pc = particleChar;
            window.__model = model;
          } else {
            console.warn('Particle character init failed');
          }
        } else if (firstMesh) {
          // 静态模型：降级使用静态粒子模式（蓬松漂浮效果）
          console.log('No SkinnedMesh — using static mesh particle mode (fluffy)');
          particleChar = new ParticleCharacter();
          const ok = particleChar.initFromStaticMesh(firstMesh, 40000, model);
          if (ok) {
            const lightDir = new THREE.Vector3();
            lightDir.subVectors(kl.position, tgt).normalize();
            particleChar.setLightDirection(lightDir);
            scene.add(particleChar.glowPoints);
            scene.add(particleChar.corePoints);
            if (_particleMode) {
              particleChar.setMode(true);
              console.log('Particle mode ON (static fluffy)');
            }
            console.log('Static particle character ready (fluffy mode)');
          } else {
            console.warn('Static particle character init failed');
          }
        } else {
          console.log('No mesh found — particle mode not available');
        }
      } catch (e) { console.error('Particle char init failed:', e); }
      
      // Init face camera sync for VRM
      if (currentVRM) {
        try {
          _initFaceCamSync();
        } catch (e) { console.warn('Face cam sync init skipped:', e.message); }
      }
    } catch (e) { console.error('avatar post-init failed:', e); }

  }, undefined, err => {
    if (seq !== _avatarLoadSeq) return;   // 旧请求失败，不影响当前加载
    console.error('Avatar load failed:', err);
    // 自定义模型失败时自动回退默认模型，避免只剩占位胶囊
    if (url !== DEFAULT_AVATAR_URL) {
      console.warn('[Avatar] 加载失败，回退默认模型:', DEFAULT_AVATAR_URL);
      loadAvatar(DEFAULT_AVATAR_URL);
      return;
    }
    if (ml) ml.classList.remove('visible');
    // Fallback: create placeholder
    createPlaceholder();
  });
}

// Placeholder fallback
let placeholder = null;
function createPlaceholder() {
  if (placeholder) return;
  const g = new THREE.Group();
  const bm = new THREE.MeshPhysicalMaterial({ color: 0x1a1520, roughness: 0.3, metalness: 0.1, transmission: 0.3, thickness: 0.5, clearcoat: 1, clearcoatRoughness: 0.1, side: THREE.DoubleSide });
  const b = new THREE.Mesh(new THREE.CylinderGeometry(0.25, 0.35, 1.4, 32, 1, true), bm); b.position.y = 0.7; g.add(b);
  const h = new THREE.Mesh(new THREE.SphereGeometry(0.2, 32, 32), bm.clone()); h.position.y = 1.6; g.add(h);
  const pg = new THREE.BufferGeometry(), pp = new Float32Array(600);
  for (let i = 0; i < 200; i++) { const th = Math.random()*Math.PI*2, ph = Math.random()*Math.PI, r = .5+Math.random()*.8; pp[i*3] = r*Math.sin(ph)*Math.cos(th); pp[i*3+1] = .5+r*Math.cos(ph); pp[i*3+2] = r*Math.sin(ph)*Math.sin(th); }
  pg.setAttribute('position', new THREE.BufferAttribute(pp, 3));
  const pm = new THREE.PointsMaterial({ color: 0xc4a882, size: 0.015, transparent: true, opacity: 0.6, blending: THREE.AdditiveBlending, sizeAttenuation: true });
  const platPts = new THREE.Points(pg, pm); platPts.visible = false;  // ── 清除角色外粒子：地台装饰
  g.add(platPts);
  scene.add(g);
  placeholder = g;
  model = g;
}

// === Animation Loop ===
const clock = new THREE.Clock();
window.__clock = clock;
let _prevT = 0;
let __lastFrameMs = performance.now();
const __frameIntervals = [];
window.__frameIntervals = __frameIntervals;
let __bigFrameStreak = 0;   // 连续大帧（>0.1s）计数器，用于降噪 large frame delta 警告

// === Auto-blink System ===
// 自然眨眼：随机间隔 + 平滑过渡 + 偶尔双连眨
let _blinkState = 'open';        // open / closing / closed / opening
let _blinkTimer = 3.0;            // 距离下次眨眼的时间
let _blinkValue = 0.0;            // 当前眨眼强度 0~1
let _blinkSpeed = 4.0;            // 眨眼速度
let _blinkDouble = false;         // 是否连眨
let _camBlinkSmoothed = 0.0;      // 摄像头眨眼平滑值
const _BLINK_MAX = 0.4;           // 眨眼最大幅度（0~1，减小眼睛闭合程度）

function _updateBlink(delta, t) {
  const em = currentVRM.expressionManager;
  if (!em) return;

  // 互动模式下：自动眨眼 + 偶尔的"反应性眨眼"
  // （不用镜像用户眨眼，她有自己的眨眼节奏更自然）
  let blinkMod = 1.0;
  
  // 对视害羞时，眨眼更频繁（紧张的表现）
  if (_faceCamEnabled && _faceCamActive && _interactState === 'shy') {
    blinkMod = 0.6; // 间隔变短 = 眨得更频繁
  }
  // 惊讶时眼睛睁大，少眨眼
  if (_faceCamEnabled && _faceCamActive && _interactState === 'curious') {
    blinkMod = 1.5; // 间隔变长 = 眨得更少
  }

  _blinkTimer -= delta * blinkMod;

  switch (_blinkState) {
    case 'open':
      if (_blinkTimer <= 0) {
        _blinkState = 'closing';
        _blinkSpeed = 4.0 + Math.random() * 2.0;
      }
      break;

    case 'closing':
      _blinkValue += delta * _blinkSpeed;
      if (_blinkValue >= _BLINK_MAX) {
        _blinkValue = _BLINK_MAX;
        _blinkState = 'closed';
        _blinkTimer = 0.08 + Math.random() * 0.06; // 闭眼停留
      }
      break;

    case 'closed':
      if (_blinkTimer <= 0) {
        _blinkState = 'opening';
        _blinkSpeed = 3.0 + Math.random() * 1.5;
      }
      break;

    case 'opening':
      _blinkValue -= delta * _blinkSpeed;
      if (_blinkValue <= 0) {
        _blinkValue = 0;
        if (_blinkDouble) {
          // 连眨：快速再闭一次
          _blinkDouble = false;
          _blinkState = 'closing';
          _blinkSpeed = 5.0;
        } else {
          _blinkState = 'open';
          // 下一次眨眼间隔：3~6秒，20%概率连眨
          _blinkTimer = 3.0 + Math.random() * 3.0;
          _blinkDouble = Math.random() < 0.2;
        }
      }
      break;
  }

  // 说话时减少眨眼（更专注）
  const talkMod = vI > 0.3 ? 0.7 : 1.0;
  const finalValue = _blinkValue * talkMod;

  _setExpr(em, 'blink', finalValue);
  // 同时设置左右单眼（如果有的话）
  _setExpr(em, 'blinkLeft', finalValue);
  _setExpr(em, 'blinkRight', finalValue);
}

// === VRM Lip Sync System ===
// 基于 viseme 的口型同步，5个口型自然过渡
let _lipVisemes = { aa: 0, ih: 0, ou: 0, ee: 0, oh: 0 };
let _lipNoiseTime = 0;
let _lipPrevIntensity = 0;
let _lipCurrentShape = 'aa'; // 当前主导口型
let _lipShapeTimer = 0;
let _lipSmooth = 0; // 平滑因子
const _LIP_SCALE = 1.0;  // 口型幅度系数（原 2.0 张得太夸张）
const _LIP_BASE = 0.04;  // 基础嘴部微张
const _LIP_MAX = 0.45;   // 单个口型上限，避免叠加后"血盆大口"

const _VISEME_LIST = ['aa', 'ih', 'ou', 'ee', 'oh'];

// 简单的 1D Perlin-like noise for natural variation
function _lipNoise(t) {
  const x = Math.sin(t * 1.7) * 43758.5453;
  return x - Math.floor(x);
}

function _updateLipSync(delta, t) {
  const em = currentVRM.expressionManager;
  if (!em) return;

  // 语速/音量在句内自然起伏（无音频分析时的近似），避免整句同一开口幅度
  const intensity = vI * (0.72 + 0.28 * (0.5 + 0.5 * Math.sin(t * 2.7 + Math.sin(t * 0.9) * 1.6)));
  
  // 没有说话时，嘴慢慢回到闭合
  if (intensity < 0.05) {
    for (const v of _VISEME_LIST) {
      _lipVisemes[v] *= Math.pow(0.01, delta); // 快速衰减
    }
  } else {
    // 说话时，口型随时间变化
    _lipShapeTimer -= delta;
    
    if (_lipShapeTimer <= 0) {
      // 切换到下一个口型
      // 基于噪音选择，不是完全随机
      const noise = _lipNoise(t * 3 + _lipSmooth);
      const idx = Math.floor(noise * _VISEME_LIST.length);
      _lipCurrentShape = _VISEME_LIST[idx];
      _lipShapeTimer = 0.08 + _lipNoise(t * 2) * 0.12; // 80~200ms 切换一次
      _lipSmooth += 0.1;
    }
    
    // 计算每个 viseme 的目标值
    // 当前主导口型占主要，相邻口型做过渡
    const currentIdx = _VISEME_LIST.indexOf(_lipCurrentShape);
    
    for (let i = 0; i < _VISEME_LIST.length; i++) {
      const v = _VISEME_LIST[i];
      let target = 0;
      
      if (i === currentIdx) {
        // 主导口型（收窄开口幅度，0.5~0.65 更接近真人说话）
        target = intensity * (0.50 + 0.15 * _lipNoise(t * 5 + i));
      } else {
        // 相邻口型做少量混合，让过渡更自然
        const dist = Math.abs(i - currentIdx);
        if (dist === 1) {
          target = intensity * 0.18 * _lipNoise(t * 4 + i * 2);
        }
      }
      
      // 平滑过渡
      const speed = 10.0; // 过渡速度
      _lipVisemes[v] += (target - _lipVisemes[v]) * Math.min(1, delta * speed);
    }
  }
  
  // 应用到 VRM expression（加上基础嘴部微张，并夹住总幅度）
  for (const v of _VISEME_LIST) {
    const baseVal = (v === 'aa') ? _LIP_BASE : 0;
    _setExpr(em, v, Math.min(_LIP_MAX, baseVal + _lipVisemes[v] * _LIP_SCALE));
  }
}

// 弹簧骨骼物理偶发发散会产生 NaN 旋转，一旦出现会永久污染世界矩阵，
// 导致头发/裙子网格消失，因此每帧检测并复位到单位旋转等待物理重新收敛
let _nanBoneWarned = 0;
function _sanitizeBoneNaN() {
  let bad = 0;
  let firstBad = null;
  const badSet = new Set();
  for (const key in bones) {
    const b = bones[key];
    if (!b) continue;
    const r = b.rotation;
    if (!Number.isFinite(r.x) || !Number.isFinite(r.y) || !Number.isFinite(r.z)) {
      bad++;
      badSet.add(b);
      if (!firstBad) firstBad = { key, name: b.name, parentName: b.parent?.name ?? null };
      r.set(0, 0, 0);
    }
  }
  if (bad > 0) {
    _nanBoneWarned++;
    if (_nanBoneWarned === 1) {
      // 首次出现时输出：根骨链路里哪些已经 NaN + 弹簧骨数量
      const root = currentVRM?.humanoid?.getRawBoneNode?.('hips');
      const chain = [];
      let cur = root;
      while (cur && chain.length < 20) {
        const r = cur.rotation;
        chain.push({ name: cur.name, isNaN: !Number.isFinite(r.x) || !Number.isFinite(r.y) || !Number.isFinite(r.z) });
        cur = cur.parent;
      }
      const springs = currentVRM?.springBoneManager?.springs ?? [];
      const badNames = Object.values(bones).filter(b => b && badSet.has(b)).map(b => b.name);
      console.warn('[VRM NaN DIAG]', JSON.stringify({
        bad, firstBad,
        chain,
        springCount: springs.length,
        sampleBadNames: badNames.slice(0, 15),
        hasSkelBad: Object.values(bones).some(b => b && !Number.isFinite(b.matrixWorld.elements[0])),
      }));
    }
    if (_nanBoneWarned <= 5) console.warn('[VRM] reset', bad, 'bones with NaN rotation');
  }
}

function animate() {
  requestAnimationFrame(animate);

  // Auto-resize renderer if container size changed
  if (C) {
    const w = C.clientWidth, h = C.clientHeight;
    if (w > 10 && h > 10 && ren.domElement.clientWidth !== w) {
      cam.aspect = w / h;
      cam.updateProjectionMatrix();
      ren.setSize(w, h, false);
    }
  }

  // ── MediaPipe Pose 每帧探测（内部节流到 ~8fps） ──
  if (window.EchoMimic) {
    window.EchoMimic._tickPoseSend();
    // 第一帧 mimic 启动后打一次日志，确认 animate 正在驱动 Pose 管道
    if (!window._mimicAnimateNotified && window.EchoMimic.isRunning()) {
      window._mimicAnimateNotified = true;
      console.log('[Mimic] animate 循环开始驱动 Pose 管道');
    }
  }

  // 采样实际帧间隔（绕开 clock.getDelta 诊断 rAF 节流问题）
  const __now = performance.now();
  const __intv = __now - __lastFrameMs;
  __lastFrameMs = __now;
  __frameIntervals.push(__intv);
  if (__frameIntervals.length > 300) __frameIntervals.shift();

  const delta = clock.getDelta();
  const t = clock.getElapsedTime();
  vI += (tvI - vI) * 0.1;

  // Update animation mixer
  if (mixer) mixer.update(delta);

  // Update VRM (expressions, lookAt, etc.)
  // springBone 物理对大 delta 敏感——浏览器后台/GC 可能导致 rAF 长间隔，
  // 直接传入会让弹簧积分发散成 NaN，因此限幅到 1/30s 并累计连续大帧计数
  if (currentVRM) {
    const vrmDelta = Math.min(Math.max(delta, 0), 1 / 30);
    if (delta > 0.1) {
      __bigFrameStreak++;
      // 连续 >= 3 次才警告，避免单次 GC spike 刷屏
      if (__bigFrameStreak === 3 || (__bigFrameStreak > 3 && __bigFrameStreak % 60 === 0)) {
        console.warn('[VRM] large frame delta streak', __bigFrameStreak, ', latest', delta.toFixed(3), '-> clamped to', vrmDelta.toFixed(3));
      }
    } else {
      __bigFrameStreak = 0;
    }
    currentVRM.update(vrmDelta);
    _sanitizeBoneNaN();
  }

  if (model && !placeholder) {
    // 应用自然站立基准姿态（必须在 vrm.update() 之后，因为 humanoid.update() 会重置骨骼）
    // 所有后续动作动画（挥手、眨眼、头部互动等）会在这个基础上叠加
    if (currentVRM && !mixer) {
      _applyRestPose(true);
      // 应用持久化的碰撞修正偏移（防止手臂穿身体）
      _applyCollisionOffset();
    }
    
    // Breathing（叠加在基准姿态上）
    const br = 1.5 + vI * 2;
    const breathe = Math.sin(t * br) * 0.003;
    if (bones.spine) bones.spine.rotation.x += breathe;
    if (bones.chest) bones.chest.rotation.x += breathe * 0.8;

    // Head subtle sway + 注视跟随 + 互动式头部反应
    // 注意：本段的 dt 要自己从 _prevT 推，不能引用后面才声明的 dt（TDZ）
    const gazeDt = Math.min(Math.max(t - _prevT, 0), 0.1);
    const gaze = _gazeUpdate(gazeDt);
    const headOwner = window.BodyController ? BodyController.owner('head') : 'reflex';
    const gazeAllowed = headOwner !== 'action' && headOwner !== 'interaction';
    if (bones.head) {
      let headY = Math.sin(t * 0.5) * 0.06;
      let headZ = Math.sin(t * 0.7) * 0.02;
      let headX = vI * Math.sin(t * 8) * 0.04;

      // 注视叠加：头部滞后跟随指针，动作/摄像头占用时让位
      if (gazeAllowed) {
        headY += gaze.yaw;
        headX += gaze.pitch;
      }

      // 互动模式（开启摄像头时）：不是镜像，是"她的反应"
      if (_faceCamEnabled && _faceCamActive) {
        // _finalHead 是最终计算好的头部姿态
        headY = _finalHead.yaw;
        headX = _finalHead.pitch;
        headZ = _finalHead.roll;
      }
      
      bones.head.rotation.y = headY;
      bones.head.rotation.z = headZ;
      bones.head.rotation.x = headX;
    }
    if (bones.neck) {
      if (_faceCamEnabled && _faceCamActive) {
        // 颈部分担一小部分（更自然）
        bones.neck.rotation.y = _finalHead.yaw * 0.2;
      } else {
        bones.neck.rotation.y = Math.sin(t * 0.5) * 0.03 + (gazeAllowed ? gaze.yaw * 0.25 : 0);
      }
    }

    // Jaw for speaking (skip for VRM - uses viseme lip sync instead)
    if (bones.jaw && !currentVRM) {
      const jawOpen = vI * 0.15 * (0.5 + 0.5 * Math.sin(t * 12));
      bones.jaw.rotation.x = -jawOpen;
    }
    // 说话口型(morph版): 无jaw骨骼但有blendshape的模型(如RPM)用jawOpen
    // VRM 模型用 viseme 口型系统，跳过 jawOpen
    if (!currentVRM) {
      ExpressionSystem.setMorph('jawOpen', vI > 0.2 ? Math.min(0.5, vI * 0.4) * (0.6 + 0.4 * Math.sin(t * 11)) : 0);
    }

    // Eye gaze：眼球先于头部看向指针，保留一点不同步让眼神更活
    if (bones.leftEye) {
      bones.leftEye.rotation.y = gaze.eyeYaw + Math.sin(t * 0.3) * 0.01;
      bones.leftEye.rotation.x = gaze.eyePitch;
    }
    if (bones.rightEye) {
      bones.rightEye.rotation.y = gaze.eyeYaw + Math.sin(t * 0.3 + 0.5) * 0.01;
      bones.rightEye.rotation.x = gaze.eyePitch;
    }

    // Auto-blink for VRM
    if (currentVRM && currentVRM.expressionManager) {
      _updateBlink(delta, t);
    }

    // VRM lip sync
    if (currentVRM && currentVRM.expressionManager) {
      _updateLipSync(delta, t);
    }

    // VRM mood expressions
    if (currentVRM && currentVRM.expressionManager) {
      _updateVRMMood(delta);
    }

    // VRM camera face sync
    if (currentVRM && currentVRM.expressionManager && _faceCamEnabled) {
      _updateFaceCamSync(delta);
    }

    // Merge all VRM expressions and apply
    if (currentVRM && currentVRM.expressionManager) {
      _mergeVRMExpressions();
    }

    // Subtle body sway
    if (bones.hips) {
      bones.hips.rotation.y = Math.sin(t * 0.4) * 0.01;
      bones.hips.position.y = Math.sin(t * br) * 0.002;
    }
  } else if (placeholder) {
    // Simple placeholder animation
    const br = 1.5 + vI * 2, ba = 0.01 + vI * 0.02;
    const breathe = Math.sin(t * br) * ba;
    placeholder.children[0].scale.set(1 + vI * .03, 1 + breathe, 1 + vI * .03);
    placeholder.children[0].position.y = 0.7 + breathe * 0.5;
    placeholder.children[1].rotation.y = Math.sin(t * 0.5) * 0.08;
    placeholder.children[1].rotation.x = vI * Math.sin(t * 8) * 0.06;
  }

  // Mood lighting
  const mc = {
    happy: 0xffcc77, sad: 0x6688aa, angry: 0xff6644,
    surprised: 0xffe088, fear: 0x8877aa, disgust: 0x77aa77,
    contempt: 0xcc88aa, thinking: 0x8888cc, calm: 0xaabbcc,
    neutral: 0xc4a882,
  };
  rl.color.lerp(new THREE.Color(mc[mood] || 0xc4a882), 0.02);
  rl.intensity = 0.5 + vI * 0.6;

  // ── 各系统更新 ──
  const dt = t - _prevT; _prevT = t;
  if (model && !placeholder) {
    BodyController.update(t);      // 姿态 → 预设动作 → 待机，统一由分层仲裁推进
    // VRM 模型用自己的 expressionManager，跳过旧的 ExpressionSystem
    if (!currentVRM) {
      ExpressionSystem.update(t, dt);
    }
    // 自碰撞修正与接触 IK 已收口到 BodyController.update 的物理后处理/IK 层

    // ── 动作模仿已关闭：不再把用户骨骼复制到 VRM ──
    // 摄像头只用于"识别用户动作 → 触发预设动作交互"（见 mimic.js 的 _detectGesture）
  }

  // 粒子角色更新：在所有骨骼修改之后、渲染之前，确保 boneMatrices 是最新值
  if (model) model.updateMatrixWorld(true);
  if (particleChar) particleChar.update(delta, t);

  // ── Floating particles ──
  const pos = particlesGeo.attributes.position.array;
  for (let i = 0; i < PARTICLE_COUNT; i++) {
    pos[i * 3 + 1] += particleSpeeds[i];
    pos[i * 3] += Math.sin(t * 0.3 + i) * 0.0003;
    if (pos[i * 3 + 1] > 3.5) {
      pos[i * 3 + 1] = -0.2;
      pos[i * 3] = (Math.random() - 0.5) * 5;
      pos[i * 3 + 2] = (Math.random() - 0.5) * 5;
    }
  }
  particlesGeo.attributes.position.needsUpdate = true;

  // ── Resonance particle field ──
  updateResonance(t, dt);

  // Floor glow ring pulse
  ring.material.opacity = 0.03 + Math.sin(t * 0.8) * 0.015;

  // Ground glow breathes with voice
  gglow.intensity = 0.12 + vI * 0.15 + Math.sin(t * 1.2) * 0.03;

  // ── 渲染 ──
  ren.render(scene, cam);
}
animate();

window.addEventListener('resize', () => {
  const w = C.clientWidth, h = C.clientHeight;
  if (w < 1 || h < 1) return;
  cam.aspect = w / h;
  cam.updateProjectionMatrix();
  ren.setSize(w, h, false);  // false = 不覆盖 CSS 尺寸
});

// VRM mood → expression 映射
const VRM_MOOD_MAP = {
  happy:        { happy: 0.62, relaxed: 0.15, surprised: 0.03 },
  sad:          { sad: 0.60, relaxed: 0.08 },
  tired:        { sad: 0.35, relaxed: 0.20 },
  depressed:    { sad: 0.55, relaxed: 0.10 },
  angry:        { angry: 0.58 },
  fear:         { sad: 0.30, surprised: 0.18, angry: 0.10 },
  fearful:      { sad: 0.32, surprised: 0.12 },
  disgust:      { angry: 0.45, sad: 0.15 },
  contempt:     { angry: 0.28, happy: 0.15 },
  surprised:    { surprised: 0.45, happy: 0.12 },
  thinking:     { relaxed: 0.35, surprised: 0.05 },
  curious:      { relaxed: 0.20, surprised: 0.15 },
  perplexed:    { relaxed: 0.25, surprised: 0.12 },
  calm:         { relaxed: 0.45 },
  cheerful:     { happy: 0.70, relaxed: 0.10 },
  affectionate: { happy: 0.55, relaxed: 0.28 },
  embarrassed:  { happy: 0.28, relaxed: 0.22, surprised: 0.08, blush: 0.35 },
  grateful:     { happy: 0.50, relaxed: 0.20 },
  touched:      { happy: 0.45, relaxed: 0.25 },
  proud:        { happy: 0.45, relaxed: 0.10 },
  neutral:      {}
};

let _vrmMoodValues = {}; // 当前各情绪值
let _vrmTargetMood = {}; // 目标情绪值

// 测试表情覆盖（测试按钮用，优先级最高，避免被动画循环覆盖）
let _testExprOverrides = {}; // { enName: value }
let _testBlinkOverride = null; // 数字 = 覆盖值, null = 不覆盖
let _testLipOverride = {}; // { aa: value, ... }

// ============================================================
// VRM 表情名映射（日文 → 英文，自动检测）
// ============================================================
let _exprMap = {}; // 英文名 → 实际模型里的名字
let _exprMapReady = false;

// 常见日文表情名 → 英文名的映射表
const _JP_TO_EN_EXPRESSIONS = {
  // 基本表情
  '喜び': 'happy', '嬉しい': 'happy', '笑い': 'happy', 'smile': 'happy', 'Smile': 'happy',
  '悲しみ': 'sad', '悲しい': 'sad', '泣き': 'sad', 'sad': 'sad', 'Sad': 'sad',
  '怒り': 'angry', '怒る': 'angry', '怒': 'angry', 'angry': 'angry', 'Angry': 'angry',
  '安らぎ': 'relaxed', '安心': 'relaxed', 'リラックス': 'relaxed', 'relaxed': 'relaxed', 'Relaxed': 'relaxed',
  '中性': 'neutral', '通常': 'neutral', 'normal': 'neutral', 'Normal': 'neutral',
  // 眨眼
  '瞬き': 'blink', '瞬': 'blink', 'blink': 'blink', 'Blink': 'blink',
  '左瞬き': 'blinkLeft', '左目閉じ': 'blinkLeft', 'blinkLeft': 'blinkLeft',
  '右瞬き': 'blinkRight', '右目閉じ': 'blinkRight', 'blinkRight': 'blinkRight',
  // 视線
  '見上げ': 'lookUp', '上目使い': 'lookUp', 'lookUp': 'lookUp',
  '見下ろし': 'lookDown', 'lookDown': 'lookDown',
  '左目': 'lookLeft', 'lookLeft': 'lookLeft',
  '右目': 'lookRight', 'lookRight': 'lookRight',
  // 口型（visemes）
  'あ': 'aa', 'a': 'aa', 'A': 'aa', 'aa': 'aa',
  'い': 'ih', 'i': 'ih', 'I': 'ih', 'ih': 'ih',
  'う': 'ou', 'u': 'ou', 'U': 'ou', 'ou': 'ou',
  'え': 'ee', 'e': 'ee', 'E': 'ee', 'ee': 'ee',
  'お': 'oh', 'o': 'oh', 'O': 'oh', 'oh': 'oh',
  // 其他
  '驚き': 'surprised', 'びっくり': 'surprised',
  '恐れ': 'fear', '怖い': 'fear',
  '嫌悪': 'disgust', '嫌な': 'disgust',
  '軽蔑': 'contempt',
  '口開け': 'mouthOpen', '口を開ける': 'mouthOpen',
  '舌出し': 'tongueOut',
  '頬染め': 'blush', '照れ': 'blush',
};

/**
 * 自动构建表情名映射表
 * 检测模型里实际的表情名，建立英文名 → 实际名的映射
 */
function _buildExpressionMap(em) {
  _exprMap = {};
  const exprs = em.expressions || [];
  const details = [];
  // 记录已经被映射过的实际表情名，避免重复映射
  const mappedActualNames = new Set();
  
  for (const expr of exprs) {
    const name = expr.expressionName || expr.name || '';
    if (!name) continue;
    
    let mappedFrom = null;
    let mappedEnName = null;
    
    // 1. 尝试从日文映射表查找
    const enName = _JP_TO_EN_EXPRESSIONS[name];
    if (enName && !_exprMap[enName]) {
      _exprMap[enName] = name;
      mappedFrom = 'jp_map';
      mappedEnName = enName;
      mappedActualNames.add(name);
    }
    // 2. 本身就是英文名的，直接用（但避免和 JP 表重复映射同一个实际表情）
    if (!mappedActualNames.has(name) && 
        /^(happy|sad|angry|relaxed|neutral|blink|blinkLeft|blinkRight|aa|ih|ou|ee|oh|lookUp|lookDown|lookLeft|lookRight|mouthOpen|tongueOut|blush|surprised|fear|disgust|contempt)$/i.test(name)) {
      const lower = name.toLowerCase();
      if (!_exprMap[lower]) {
        _exprMap[lower] = name;
        mappedFrom = mappedFrom ? mappedFrom + '+regex' : 'regex';
        mappedEnName = lower;
        mappedActualNames.add(name);
      }
    }
    
    details.push({ name, mappedFrom, enName: mappedEnName });
  }
  
  _exprMapReady = true;
  console.log('[VRM] Expression map built:', Object.keys(_exprMap).length, 'english keys ↔', exprs.length, 'actual expressions');
  console.log('[VRM] Mapped names:', JSON.stringify(_exprMap));
  console.log('[VRM] Mapping details:', JSON.stringify(details));
}

/**
 * 安全设置表情（自动用模型里实际的表情名）
 */
function _setExpr(em, enName, value) {
  if (!_exprMapReady || !_exprMap[enName]) return false;
  em.setValue(_exprMap[enName], value);
  return true;
}

/**
 * 安全获取表情值
 */
function _getExpr(em, enName) {
  if (!_exprMapReady || !_exprMap[enName]) return 0;
  return em.getValue(_exprMap[enName]) || 0;
}

/**
 * 为模型中所有 SkinnedMesh 的材质启用 skinning
 * VRM 的 MToon 材质是 ShaderMaterial，默认可能没有启用 skinning，
 * 导致骨骼旋转完全不影响网格变形
 */
function _enableSkinningOnModel(model) {
  let count = 0;
  model.traverse(n => {
    if (n.isSkinnedMesh) {
      const mats = Array.isArray(n.material) ? n.material : [n.material];
      for (const mat of mats) {
        if (!mat) continue;
        // ShaderMaterial 需要手动设置 defines 和 skinning
        if (mat.isShaderMaterial) {
          if (!mat.defines) mat.defines = {};
          mat.defines.USE_SKINNING = '';
          mat.skinning = true;
          mat.needsUpdate = true;
          count++;
        } else if (mat.isMaterial) {
          // 标准材质直接设 skinning
          mat.skinning = true;
          mat.needsUpdate = true;
          count++;
        }
      }
    }
  });
  console.log('[VRM] Skinning enabled on', count, 'materials');
}

function _setVRMMood(m) {
  if (!currentVRM || !currentVRM.expressionManager) return;
  
  const target = VRM_MOOD_MAP[m] || VRM_MOOD_MAP.neutral;
  _vrmTargetMood = { ...target };
  
  // 8秒后回归 neutral（长回复期间表情不会中途消失）
  clearTimeout(_setVRMMood._t);
  _setVRMMood._t = setTimeout(() => {
    _vrmTargetMood = {};
  }, 8000);
}

// 语气脉冲：按句叠加的小幅表情（和情绪表情独立，衰减很快，不抢情绪）
let _toneValues = {};
const _TONE_MAP = {
  question: { surprised: 0.14, relaxed: 0.05 },   // 疑问：微微睁眼
  bright:   { happy: 0.16 },                       // 感叹/兴奋
  warm:     { happy: 0.10, relaxed: 0.08 },        // 撒娇/温柔
  soft:     { relaxed: 0.12, sad: 0.05 },          // 轻下来、省略号
  sigh:     { sad: 0.12, relaxed: 0.05 },          // 叹气
};
window.setTone = name => {
  const t = _TONE_MAP[name];
  if (!t) return;
  for (const k in t) _toneValues[k] = Math.max(_toneValues[k] || 0, t[k]);
};

const _VRM_EXPR_KEYS = ['happy', 'sad', 'angry', 'relaxed', 'surprised', 'blush'];

function _updateVRMMood(delta) {
  if (!currentVRM || !currentVRM.expressionManager) return;
  for (const expr of _VRM_EXPR_KEYS) {
    const current = _vrmMoodValues[expr] || 0;
    const target = _vrmTargetMood[expr] || 0;
    // 起表情快、回落慢，避免表情"啪"地消失
    const speed = target > current ? 7.0 : 2.2;
    const newValue = current + (target - current) * Math.min(1, delta * speed);
    _vrmMoodValues[expr] = newValue;
  }
  // 语气脉冲衰减（约 1.5 秒内归零）
  for (const k in _toneValues) {
    _toneValues[k] *= Math.pow(0.22, delta);
    if (_toneValues[k] < 0.005) delete _toneValues[k];
  }
}

// === Camera Face Expression Sync (v2.0) ===
// ============================================================
// 🎭 FaceCam 互动系统 v3.0 — 感知反应模式
// 不是镜像同步，而是「她感知到你 → 做出回应」
// ============================================================
let _faceCamActive = false;
let _faceCamMood = 'neutral';
let _faceCamConfidence = 0;
let _faceCamEnabled = false;
let _faceCamIntensity = 0.9; // 整体互动强度
let _faceCamCallbacksRegistered = false; // 回调是否已注册

// ═══ P3.2 注视跟随：指针 → 眼球 + 头部双弹簧 ═══
// 目标来自指针位置（NDC），带死区；眼球先动、头部滞后跟随，
// 头部被动作/摄像头占用时让位（BodyController.owner 判断）。
const GAZE_DEAD_ZONE = 0.08;   // 指针中心死区，避免盯着屏幕中间时抖
const GAZE_MAX_YAW = 0.30;     // 头部左右上限（弧度，约 17°）
const GAZE_MAX_PITCH = 0.18;   // 头部俯仰上限
const EYE_MAX_YAW = 0.22;      // 眼球额外转动上限
const EYE_MAX_PITCH = 0.14;
const GAZE_HEAD_RATE = 4.5;    // 头部弹簧速度（越大越快）
const GAZE_EYE_RATE = 9.0;     // 眼球比头部快一倍，形成“先看过去”的层次

const _gaze = {
  enabled: true,
  px: 0, py: 0,          // 指针 NDC（-1..1）
  yaw: 0, pitch: 0,      // 头部当前角度
  eyeYaw: 0, eyePitch: 0, // 眼球当前角度
};

function _gazeDeadZone(v) {
  const a = Math.abs(v);
  if (a < GAZE_DEAD_ZONE) return 0;
  return Math.sign(v) * (a - GAZE_DEAD_ZONE) / (1 - GAZE_DEAD_ZONE);
}

function _gazeApproach(cur, target, rate, dt) {
  // 指数收敛，帧率无关；dt 大时不会过冲
  const k = 1 - Math.exp(-rate * Math.max(dt, 0));
  return cur + (target - cur) * k;
}

/** 每帧推进注视弹簧，返回本帧应叠加到头部/眼球的偏移 */
function _gazeUpdate(dt) {
  if (!_gaze.enabled) {
    _gaze.yaw = _gazeApproach(_gaze.yaw, 0, GAZE_HEAD_RATE, dt);
    _gaze.pitch = _gazeApproach(_gaze.pitch, 0, GAZE_HEAD_RATE, dt);
    _gaze.eyeYaw = _gazeApproach(_gaze.eyeYaw, 0, GAZE_EYE_RATE, dt);
    _gaze.eyePitch = _gazeApproach(_gaze.eyePitch, 0, GAZE_EYE_RATE, dt);
    return _gaze;
  }
  const x = _gazeDeadZone(_gaze.px);
  const y = _gazeDeadZone(_gaze.py);
  // 指针向右 → 头转向 +X（屏幕右）；指针向上 → 抬头（pitch 取负）
  const targetYaw = x * GAZE_MAX_YAW;
  const targetPitch = -y * GAZE_MAX_PITCH;
  _gaze.yaw = _gazeApproach(_gaze.yaw, targetYaw, GAZE_HEAD_RATE, dt);
  _gaze.pitch = _gazeApproach(_gaze.pitch, targetPitch, GAZE_HEAD_RATE, dt);
  _gaze.eyeYaw = _gazeApproach(_gaze.eyeYaw, x * EYE_MAX_YAW, GAZE_EYE_RATE, dt);
  _gaze.eyePitch = _gazeApproach(_gaze.eyePitch, -y * EYE_MAX_PITCH, GAZE_EYE_RATE, dt);
  return _gaze;
}

window.addEventListener('pointermove', (e) => {
  _gaze.px = (e.clientX / window.innerWidth) * 2 - 1;
  _gaze.py = -((e.clientY / window.innerHeight) * 2 - 1);
});
// 指针离开窗口时回到正视，避免她一直斜眼看空气
document.addEventListener('mouseleave', () => { _gaze.px = 0; _gaze.py = 0; });
window.addEventListener('blur', () => { _gaze.px = 0; _gaze.py = 0; });

window.GazeController = {
  get enabled() { return _gaze.enabled; },
  setEnabled(v) { _gaze.enabled = !!v; },
  stats() {
    return {
      enabled: _gaze.enabled,
      pointer: { x: +_gaze.px.toFixed(3), y: +_gaze.py.toFixed(3) },
      head: { yaw: +_gaze.yaw.toFixed(3), pitch: +_gaze.pitch.toFixed(3) },
      eye: { yaw: +_gaze.eyeYaw.toFixed(3), pitch: +_gaze.eyePitch.toFixed(3) },
      owner: window.BodyController ? BodyController.owner('head') : 'unknown',
    };
  },
};

// ── 检测输入（原始数据） ──
let _detectedEmotions = {
  happy: 0, sad: 0, angry: 0, surprised: 0,
  fear: 0, disgust: 0, contempt: 0, neutral: 1,
};
let _detectedEyeOpen = 1.0;
let _detectedMouthOpen = 0;
let _detectedHeadPose = { yaw: 0, pitch: 0, roll: 0 };

// ── 互动状态机 ──
let _interactState = 'idle'; // idle | reacting | shy | curious | happy_ack
let _interactTimer = 0;      // 当前状态剩余时间
let _interactCooldown = 0;   // 反应冷却（避免频繁反应）

// ── 她的反应（输出到 VRM） ──
let _reactEmotions = { happy: 0, sad: 0, angry: 0, relaxed: 0.3 };
let _reactHead = { yaw: 0, pitch: 0, roll: 0 }; // 互动动作（衰减）
let _headFollow = { yaw: 0, pitch: 0 }; // 朝向用户（持续）
let _finalHead = { yaw: 0, pitch: 0, roll: 0 }; // 最终输出（用于渲染）
let _reactBlink = 0;
let _reactEyeOffset = { x: 0, y: 0 }; // 视线偏移（害羞时移开）

// ── 视线系统 ──
let _eyeContactTime = 0;     // 对视持续时间
let _lookAwayTimer = 0;      // 移开视线剩余时间
let _lookTarget = { x: 0, y: 0 }; // 当前视线目标

// ── 历史检测（用于检测变化） ──
let _prevDominant = 'neutral';
let _prevHeadYaw = 0;
let _prevHeadRoll = 0;
let _headShakeAccum = 0;     // 摇头累积
let _headNodAccum = 0;       // 点头累积

/**
 * 将用户表情 → 她的回应表情
 * 不是 1:1 镜像，而是"她看到后的反应"
 */
const _EMOTION_REACTION = {
  // 你笑 → 她也开心地笑（害羞版，幅度稍小）
  happy: { happy: 0.7, relaxed: 0.4 },
  // 你难过 → 她担心、有点难过
  sad: { sad: 0.5, relaxed: -0.1 },
  // 你生气 → 她有点委屈、害怕
  angry: { sad: 0.3, angry: 0.1, relaxed: -0.2 },
  // 你惊讶 → 她好奇、有点惊讶（开心混合）
  surprised: { happy: 0.5, relaxed: 0.2 },
  // 你害怕 → 她担心
  fear: { sad: 0.4, relaxed: -0.1 },
  // 你厌恶 → 她有点不安
  disgust: { sad: 0.2, relaxed: -0.15 },
  // 你轻蔑 → 她有点受伤
  contempt: { sad: 0.3, happy: -0.1 },
  // 中性 → 恢复放松
  neutral: { relaxed: 0.3 },
  absent: { relaxed: 0.2 },
};

/**
 * 根据检测到的连续表情值，计算 VRM 基础表情的目标值
 * 加权混合：每个检测表情的强度 × 对应 VRM 权重，然后累加
 */
/**
 * 根据用户表情，计算她的反应表情目标值
 * 不是 1:1 镜像，而是加权混合后的"回应"
 */
function _calcReactionFromEmotions(emotions) {
  const target = { happy: 0, sad: 0, angry: 0, relaxed: 0.2 };
  
  for (const [emo, intensity] of Object.entries(emotions)) {
    if (intensity <= 0.05) continue;
    const reaction = _EMOTION_REACTION[emo];
    if (!reaction) continue;
    for (const [vrmExpr, weight] of Object.entries(reaction)) {
      target[vrmExpr] = (target[vrmExpr] || 0) + intensity * weight;
    }
  }
  
  // 归一化到 0~1
  for (const k in target) {
    target[k] = Math.max(0, Math.min(1, target[k]));
  }
  
  return target;
}

/**
 * 获取主导表情
 */
function _getDominantEmotion(emotions) {
  let best = 'neutral', bestVal = 0;
  for (const k in emotions) {
    if (emotions[k] > bestVal) { bestVal = emotions[k]; best = k; }
  }
  return { name: best, value: bestVal };
}

function _initFaceCamSync() {
  if (typeof FaceMeshModule === 'undefined') return false;
  
  // 监听连续表情值更新
  if (FaceMeshModule.onEmotionUpdate) {
    FaceMeshModule.onEmotionUpdate((data) => {
      if (!_faceCamEnabled || !currentVRM) return;
      
      // 保存检测到的原始表情值
      for (const k in _detectedEmotions) {
        if (data[k] !== undefined) _detectedEmotions[k] = data[k];
      }
      
      // 眼睛开合度
      if (data.eyeOpen !== undefined) {
        _detectedEyeOpen = Math.max(0, Math.min(1, data.eyeOpen));
      }
      
      // 嘴巴开合度
      if (data.mouthOpen !== undefined) {
        _detectedMouthOpen = Math.max(0, Math.min(1, data.mouthOpen));
      }
      
      // 头部姿态
      if (data.headPose) {
        _detectedHeadPose.yaw = -data.headPose.yaw;
        _detectedHeadPose.pitch = data.headPose.pitch;
        _detectedHeadPose.roll = -data.headPose.roll;
      }
      
      // 置信度
      const nonNeutral = 1 - (data.neutral || 0);
      _faceCamConfidence = nonNeutral;
    });
  }
  
  // 主导表情变化回调
  FaceMeshModule.onMoodChange((mood, confidence) => {
    _faceCamMood = mood;
    if (mood === 'absent') _faceCamConfidence = 0;
  });
  
  return true;
}

/**
 * 互动主循环：感知用户状态 → 触发反应 → 平滑输出
 */
function _updateFaceCamSync(delta) {
  if (!currentVRM || !currentVRM.expressionManager || !_faceCamEnabled) return;
  
  const t = performance.now() / 1000;
  
  // ── 1. 分析检测数据 ──
  const dominant = _getDominantEmotion(_detectedEmotions);
  const facePresent = dominant.value > 0.1 || _detectedEmotions.neutral < 0.9;
  
  // 头部变化检测
  const yawDelta = _detectedHeadPose.yaw - _prevHeadYaw;
  const rollDelta = _detectedHeadPose.roll - _prevHeadRoll;
  _prevHeadYaw = _detectedHeadPose.yaw;
  _prevHeadRoll = _detectedHeadPose.roll;
  
  // 检测摇头（快速左右摆）
  if (Math.abs(yawDelta) > 0.03) {
    _headShakeAccum += Math.abs(yawDelta);
  }
  // 检测点头（快速上下动）
  const pitchDelta = _detectedHeadPose.pitch - (_prevHeadPitch || 0);
  _prevHeadPitch = _detectedHeadPose.pitch;
  if (Math.abs(pitchDelta) > 0.03) {
    _headNodAccum += Math.abs(pitchDelta);
  }
  
  // 累积衰减
  _headShakeAccum *= Math.pow(0.3, delta);
  _headNodAccum *= Math.pow(0.3, delta);
  
  // ── 2. 互动逻辑 ──
  _interactCooldown = Math.max(0, _interactCooldown - delta);
  _interactTimer = Math.max(0, _interactTimer - delta);
  
  // 表情变化触发反应（阈值 0.2，更容易触发）
  if (dominant.name !== _prevDominant && _interactCooldown <= 0 && facePresent) {
    if (dominant.value > 0.2 && dominant.name !== 'neutral') {
      _triggerEmotionReaction(dominant.name, dominant.value);
      _prevDominant = dominant.name;
    }
  }
  // 持续中性太久，恢复 idle
  if (dominant.name === 'neutral' && _interactTimer <= 0) {
    _prevDominant = 'neutral';
  }
  
  // 检测到"歪头"→ 她也好奇地歪头回应
  if (Math.abs(_detectedHeadPose.roll) > 0.15 && _interactCooldown <= 0 && facePresent) {
    _triggerCuriousTilt(_detectedHeadPose.roll);
  }
  
  // 检测到"点头"→ 她也轻轻点头
  if (_headNodAccum > 0.1 && _interactCooldown <= 0 && facePresent) {
    _triggerNodAck();
    _headNodAccum = 0;
  }
  
  // 检测到"摇头"→ 她也轻轻摇头回应
  if (_headShakeAccum > 0.15 && _interactCooldown <= 0 && facePresent) {
    _triggerHeadShakeAck();
    _headShakeAccum = 0;
  }
  
  // 检测到"张嘴说话"→ 她好奇歪头
  if (_detectedMouthOpen > 0.4 && facePresent) {
    _mouthOpenTime += delta;
    if (_mouthOpenTime > 0.5 && _interactCooldown <= 0) {
      _triggerMouthSpeaking();
      _mouthOpenTime = 0;
    }
  } else {
    _mouthOpenTime = Math.max(0, _mouthOpenTime - delta * 0.5);
  }
  
  // 持续开心 > 1.5s → 她鼓掌回应（热情版 happy_ack）
  if (_detectedEmotions.happy > 0.6 && facePresent) {
    _happySustainTime += delta;
    if (_happySustainTime > 1.5 && _interactCooldown <= 0) {
      _triggerHappyClap();
      _happySustainTime = 0;
    }
  } else {
    _happySustainTime = Math.max(0, _happySustainTime - delta * 0.5);
  }
  
  // 对视检测（yaw 接近 0 = 正对）
  const isFacing = Math.abs(_detectedHeadPose.yaw) < 0.3 && facePresent;
  if (isFacing) {
    _eyeContactTime += delta;
    // 对视超过 2 秒 → 害羞移开视线（更敏感可爱）
    if (_eyeContactTime > 2.0 && _lookAwayTimer <= 0) {
      _triggerShyLookAway();
      _eyeContactTime = 0;
    }
  } else {
    _eyeContactTime = Math.max(0, _eyeContactTime - delta * 0.5);
  }
  
  // 移开视线计时
  _lookAwayTimer = Math.max(0, _lookAwayTimer - delta);
  
  // ── 3. 计算目标表情 ──
  const targetExpr = _calcReactionFromEmotions(_detectedEmotions);
  // 乘以互动强度
  for (const k in targetExpr) {
    targetExpr[k] *= _faceCamIntensity;
  }
  
  // 平滑表情（速度适中，像真人反应）
  const exprSpeed = 5.0;
  for (const expr of ['happy', 'sad', 'angry', 'relaxed']) {
    const current = _reactEmotions[expr] || 0;
    const tgt = targetExpr[expr] || 0;
    _reactEmotions[expr] = current + (tgt - current) * Math.min(1, delta * exprSpeed);
  }
  
  // ── 4. 计算目标头部姿态 ──
  // 两部分：
  //   A. headFollow: 持续朝向用户（不衰减，像"她在看着你"）
  //   B. reactHead: 互动产生的动作（衰减，如点头回应、歪头回应）
  
  if (facePresent) {
    // A. 朝向用户（30% 跟随，明显但不会完全镜像）
    const followYaw = _detectedHeadPose.yaw * 0.3;
    const followPitch = _detectedHeadPose.pitch * 0.2;
    _headFollow.yaw += (followYaw - _headFollow.yaw) * Math.min(1, delta * 3);
    _headFollow.pitch += (followPitch - _headFollow.pitch) * Math.min(1, delta * 3);
  } else {
    // 没检测到人脸时，慢慢回到正面
    _headFollow.yaw += (0 - _headFollow.yaw) * Math.min(1, delta * 1.5);
    _headFollow.pitch += (0 - _headFollow.pitch) * Math.min(1, delta * 1.5);
  }
  
  // B. 互动头部动作（自动衰减）
  const decayY = Math.pow(0.4, delta); // yaw 衰减稍慢
  const decayX = Math.pow(0.3, delta); // pitch 衰减中等
  const decayZ = Math.pow(0.2, delta); // roll 衰减最快
  _reactHead.yaw *= decayY;
  _reactHead.pitch *= decayX;
  _reactHead.roll *= decayZ;
  
  // 最终头部 = 朝向 + 互动动作
  _finalHead.yaw = _headFollow.yaw + _reactHead.yaw;
  _finalHead.pitch = _headFollow.pitch + _reactHead.pitch;
  _finalHead.roll = _reactHead.roll;
  
  // ── 5. 视线目标 ──
  if (_lookAwayTimer > 0) {
    // 害羞移开时，视线看向别处
    _lookTarget.x += (_shyLookTarget.x - _lookTarget.x) * Math.min(1, delta * 3);
    _lookTarget.y += (_shyLookTarget.y - _lookTarget.y) * Math.min(1, delta * 3);
  } else {
    // 正常：看着你的眼睛方向（跟随你的头部位置）
    const targetX = _detectedHeadPose.yaw * 0.2;
    const targetY = _detectedHeadPose.pitch * 0.15;
    _lookTarget.x += (targetX - _lookTarget.x) * Math.min(1, delta * 2);
    _lookTarget.y += (targetY - _lookTarget.y) * Math.min(1, delta * 2);
  }
}

// ── 互动触发函数 ──

function _triggerEmotionReaction(emotion, intensity) {
  _interactCooldown = 1.0 + Math.random() * 1.5; // 1-2.5 秒冷却
  _interactTimer = 2.0 + intensity * 2.0;
  
  // 开心时 → 轻轻点头回应 + 开心笑
  if (emotion === 'happy') {
    _reactHead.pitch = -0.08; // 轻轻点头
    _interactState = 'happy_ack';
  }
  // 惊讶时 → 歪头好奇
  if (emotion === 'surprised') {
    _reactHead.roll = (Math.random() > 0.5 ? 1 : -1) * 0.08;
    _interactState = 'curious';
  }
  // 难过时 → 微微低头（担心）
  if (emotion === 'sad' || emotion === 'fear') {
    _reactHead.pitch = 0.06;
    _interactState = 'reacting';
  }
  // 生气时 → 有点委屈（低头 + sad 表情）
  if (emotion === 'angry') {
    _reactHead.pitch = 0.04;
    _detectedEmotions.sad = Math.max(_detectedEmotions.sad, 0.4);
    _interactState = 'reacting';
  }
  // 厌恶时 → 轻轻摇头（"怎么啦？"）
  if (emotion === 'disgust' || emotion === 'contempt') {
    _headShakeAccum = 0.2; // 模拟摇头累积，让 shake 动作自然触发
    _detectedEmotions.sad = Math.max(_detectedEmotions.sad, 0.25);
    _interactState = 'reacting';
  }
}

function _triggerCuriousTilt(userRoll) {
  _interactCooldown = 2.0 + Math.random() * 1.5;
  _interactTimer = 1.5;
  // 她也歪头，但方向和你相反（面对面的镜像），幅度小一点
  _reactHead.roll = -userRoll * 0.4;
  _interactState = 'curious';
  // 好奇时带一点开心
  _detectedEmotions.happy = Math.max(_detectedEmotions.happy, 0.3);
}

function _triggerNodAck() {
  _interactCooldown = 1.5 + Math.random();
  _interactTimer = 1.2;
  // 她也轻轻点头（幅度小，像"嗯，我在听"）
  _reactHead.pitch = -0.1;
  _interactState = 'happy_ack';
  // 带一点开心
  _detectedEmotions.happy = Math.max(_detectedEmotions.happy, 0.25);
}

function _triggerShyLookAway() {
  _lookAwayTimer = 1.0 + Math.random() * 1.5; // 1-2.5 秒
  _interactState = 'shy';
  // 害羞时微微低头（pitch 正 = 头往胸口收）
  _reactHead.pitch = 0.05;
  // 随机看向左下方或右下方（害羞的经典方向）
  const side = Math.random() > 0.5 ? 1 : -1;
  _shyLookTarget.x = side * (0.08 + Math.random() * 0.08);
  _shyLookTarget.y = 0.05 + Math.random() * 0.05;
  // 害羞时带一点开心笑（偷笑）
  _detectedEmotions.happy = Math.max(_detectedEmotions.happy, 0.2);
}

// 摇头回应：她也轻轻摇头 + 播 shake 动作
function _triggerHeadShakeAck() {
  _interactCooldown = 1.5 + Math.random();
  _interactTimer = 1.2;
  playAction?.('shake', { layer: 'interaction', source: 'face-cam' });
  _interactState = 'reacting';
  _detectedEmotions.sad = Math.max(_detectedEmotions.sad, 0.2); // 略带困惑
}

// 张嘴说话：她 think 歪头好奇
function _triggerMouthSpeaking() {
  _interactCooldown = 2.0 + Math.random();
  _interactTimer = 1.5;
  playAction?.('think', { layer: 'interaction', source: 'face-cam' });
  _interactState = 'curious';
  _detectedEmotions.happy = Math.max(_detectedEmotions.happy, 0.3);
}

// 持续开心 → 她 clap 拍手回应
function _triggerHappyClap() {
  _interactCooldown = 2.5 + Math.random();
  _interactTimer = 2.0;
  playAction?.('clap', { layer: 'interaction', source: 'face-cam' });
  _interactState = 'happy_ack';
  _detectedEmotions.happy = Math.max(_detectedEmotions.happy, 0.8);
}

let _shyLookTarget = { x: 0, y: 0 };
let _prevHeadPitch = 0;
let _mouthOpenTime = 0;       // 张嘴累积计时
let _happySustainTime = 0;    // 开心持续计时

// 合并所有表情源（mood + facecam + blinking + lipsync + test overrides）并应用到 VRM
function _mergeVRMExpressions() {
  if (!currentVRM || !currentVRM.expressionManager) return;
  
  const em = currentVRM.expressionManager;
  
  // 基础表情（来自对话情绪 + 互动反应，取最大值）
  // 乘以全局表情强度系数，防止幅度过大
  const _EXPR_STRENGTH = 0.65; // 表情更明显，有存在感
  const baseExprs = ['happy', 'sad', 'angry', 'relaxed', 'surprised', 'blush'];
  for (const expr of baseExprs) {
    const moodVal = _vrmMoodValues[expr] || 0;
    const reactVal = _reactEmotions[expr] || 0;
    // 情绪(取较大值) → 全局强度缩放 → 叠加语气脉冲
    let finalVal = Math.min(1, Math.max(moodVal, reactVal) * _EXPR_STRENGTH + (_toneValues[expr] || 0));
    // 测试覆盖优先级最高
    if (_testExprOverrides[expr] !== undefined) {
      finalVal = _testExprOverrides[expr];
    }
    _setExpr(em, expr, finalVal);
  }
  
  // 测试口型覆盖（也应用缩放 + 基础微张）
  for (const viseme of ['aa', 'ih', 'ou', 'ee', 'oh']) {
    if (_testLipOverride[viseme] !== undefined) {
      const baseVal = (viseme === 'aa') ? _LIP_BASE : 0;
      _setExpr(em, viseme, baseVal + _testLipOverride[viseme] * _LIP_SCALE);
    }
  }
  
  // 测试眨眼覆盖
  if (_testBlinkOverride !== null) {
    _setExpr(em, 'blink', _testBlinkOverride);
    _setExpr(em, 'blinkLeft', _testBlinkOverride);
    _setExpr(em, 'blinkRight', _testBlinkOverride);
  }
  
  // 应用到模型（关键！不调用 update 表情不会生效）
  // 注意：只调用 expressionManager.update()，不调用完整的 vrm.update()
  // 因为 vrm.update() 里的 humanoid.update() 会覆盖我们手动控制的骨骼旋转
  if (em.update) em.update();
}

// 切换摄像头表情同步
function toggleFaceCamSync(enable) {
  _faceCamEnabled = enable;
  
  if (enable) {
    if (typeof FaceMeshModule !== 'undefined') {
      // 确保回调已注册（每次开启前检查一次）
      if (!_faceCamCallbacksRegistered) {
        _initFaceCamSync();
        _faceCamCallbacksRegistered = true;
      }
      
      FaceMeshModule.start().then(() => {
        _faceCamActive = true;
        console.log('[FaceCam] 互动模式已开启（v3.0，感知反应模式）');
      }).catch(err => {
        console.warn('[FaceCam] 启动失败:', err);
        _faceCamEnabled = false;
      });
    } else {
      // 延迟重试，等 FaceMeshModule 加载
      setTimeout(() => toggleFaceCamSync(true), 1000);
    }
  } else {
    if (typeof FaceMeshModule !== 'undefined' && _faceCamActive) {
      FaceMeshModule.stop();
      _faceCamActive = false;
    }
    // 清零检测数据
    for (const k in _detectedEmotions) {
      _detectedEmotions[k] = k === 'neutral' ? 1 : 0;
    }
    _detectedEyeOpen = 1.0;
    _detectedMouthOpen = 0;
    _detectedHeadPose = { yaw: 0, pitch: 0, roll: 0 };
    // 清零反应
    _reactEmotions = { happy: 0, sad: 0, angry: 0, relaxed: 0.3 };
    _reactHead = { yaw: 0, pitch: 0, roll: 0 };
    _headFollow = { yaw: 0, pitch: 0 };
    _finalHead = { yaw: 0, pitch: 0, roll: 0 };
    // 重置状态机
    _interactState = 'idle';
    _interactTimer = 0;
    _interactCooldown = 0;
    _eyeContactTime = 0;
    _lookAwayTimer = 0;
    _prevDominant = 'neutral';
    console.log('[FaceCam] 互动模式已关闭');
  }
}

// Expose to window
window.setMood = m => {
  mood = m;
  if (particleChar) particleChar.setMood(m);
  _setVRMMood(m);
  setTimeout(() => { mood = 'neutral'; if (particleChar) particleChar.setMood('neutral'); }, 8000);
};
window.setVoiceIntensity = v => { tvI = Math.max(0, Math.min(1, v)); };
window.getMood = () => mood;
window.getVoiceIntensity = () => vI;
window.loadAvatar = loadAvatar;
window.toggleFaceCamSync = toggleFaceCamSync;

// ============================================================
// 🩺 VRM 诊断面板（按 Ctrl+Shift+V 显示）
// ============================================================
let _vrmDebugPanel = null;
let _armTestPanel = null;

function _showVRMDiagnostic() {
  if (_vrmDebugPanel) {
    _vrmDebugPanel.remove();
    _vrmDebugPanel = null;
    if (_armTestPanel) { _armTestPanel.remove(); _armTestPanel = null; }
    return;
  }
  
  const panel = document.createElement('div');
  panel.id = 'vrm-debug-panel';
  panel.style.cssText = `
    position:fixed;top:20px;right:20px;width:320px;
    background:rgba(10,10,30,0.92);color:#fff;
    font:12px/1.6 'Segoe UI',monospace;
    padding:14px 16px;border-radius:12px;
    z-index:99999;box-shadow:0 8px 32px rgba(0,0,0,0.5);
    border:1px solid rgba(100,150,255,0.2);
    backdrop-filter: blur(10px);
  `;
  document.body.appendChild(panel);
  _vrmDebugPanel = panel;
  
  // 创建独立的手臂测试面板（不会每帧重绘，滑块可以正常拖动）
  _createArmTestPanel();
  
  function update() {
    if (!_vrmDebugPanel) return;
    
    const isVRM = !!currentVRM;
    const em = currentVRM?.expressionManager;
    const exprList = em?.expressions || [];
    const boneList = Object.keys(bones).filter(k => bones[k]);
    
    // 当前表情值（用映射后的英文名）
    let exprValues = '';
    if (em && _exprMapReady) {
      const names = ['happy', 'sad', 'angry', 'relaxed', 'blink', 'aa', 'ih', 'ou', 'ee', 'oh'];
      for (const name of names) {
        const val = _getExpr(em, name);
        if (val > 0.001) {
          exprValues += `<span style="color:#8cf">${name}</span>: ${val.toFixed(3)} `;
        }
      }
    }
    
    panel.innerHTML = `
      <div style="font-size:14px;font-weight:bold;margin-bottom:10px;color:#8cf">
        🩺 VRM 诊断面板
      </div>
      <div>模型类型：<b style="color:${isVRM ? '#4f4' : '#f84'}">${isVRM ? 'VRM' : 'GLB/其他'}</b></div>
      <div>骨骼数量：<b>${boneList.length}</b> 个</div>
      <div style="font-size:11px;color:#888;margin-bottom:6px">${boneList.join(', ')}</div>
      <div>表情数量：<b>${exprList.length}</b> 个 (已映射 ${Object.keys(_exprMap).length} 个)</div>
      <div style="max-height:120px;overflow-y:auto;font-size:11px;margin-bottom:6px">
        ${exprList.map(e => {
          const name = e.expressionName || e.name || '?';
          const val = em.getValue(name);
          const color = val > 0.01 ? '#ff8' : '#888';
          // 查找对应的英文名
          let enName = '';
          for (const [en, jp] of Object.entries(_exprMap)) {
            if (jp === name) { enName = en; break; }
          }
          const enLabel = enName ? `<span style="color:#4af">[${enName}]</span> ` : '';
          return `<div style="color:${color}">${enLabel}${name}: ${val ? val.toFixed(3) : '0.000'}</div>`;
        }).join('')}
      </div>
      <div style="margin-top:8px;padding-top:8px;border-top:1px solid rgba(255,255,255,0.1)">
        <div style="color:#8cf;margin-bottom:4px">头部姿态：</div>
        <div style="font-size:11px">
          Yaw: ${bones.head ? bones.head.rotation.y.toFixed(3) : 'N/A'}
          Pitch: ${bones.head ? bones.head.rotation.x.toFixed(3) : 'N/A'}
          Roll: ${bones.head ? bones.head.rotation.z.toFixed(3) : 'N/A'}
        </div>
      </div>
      <div style="margin-top:8px;padding-top:8px;border-top:1px solid rgba(255,255,255,0.1)">
        <div style="color:#8cf;margin-bottom:4px">手臂旋转（左边独立面板可调整）：</div>
        <div style="font-size:11px">
          <div>左臂 Z: ${(_armTestOverrides.lz !== null ? _armTestOverrides.lz : _tposeArmZ.left).toFixed(2)} &nbsp; 右臂 Z: ${(_armTestOverrides.rz !== null ? _armTestOverrides.rz : _tposeArmZ.right).toFixed(2)}</div>
          <div>左臂 X: ${(_armTestOverrides.lx !== null ? _armTestOverrides.lx : 0).toFixed(2)} &nbsp; 右臂 X: ${(_armTestOverrides.rx !== null ? _armTestOverrides.rx : 0).toFixed(2)}</div>
        </div>
      </div>
      <div style="margin-top:8px;padding-top:8px;border-top:1px solid rgba(255,255,255,0.1)">
        <button onclick="window.__testHeadShake()" style="padding:4px 10px;background:#4a90d9;color:#fff;border:none;border-radius:4px;cursor:pointer;font-size:11px">
          🤔 测试转头
        </button>
        <button onclick="window.__testExpression()" style="padding:4px 10px;background:#4a90d9;color:#fff;border:none;border-radius:4px;cursor:pointer;font-size:11px;margin-left:6px">
          😊 测试表情
        </button>
        <button onclick="window.__testBlink()" style="padding:4px 10px;background:#4a90d9;color:#fff;border:none;border-radius:4px;cursor:pointer;font-size:11px;margin-left:6px">
          👁️ 测试眨眼
        </button>
        <button onclick="window.__testBigMorph()" style="padding:4px 10px;background:#e94a9d;color:#fff;border:none;border-radius:4px;cursor:pointer;font-size:11px;margin-left:6px">
          💥 最大变形
        </button>
        <button onclick="window.__testMorphDirect()" style="padding:4px 10px;background:#f50;color:#fff;border:none;border-radius:4px;cursor:pointer;font-size:11px;margin-left:6px">
          🔧 直接改mesh
        </button>
      </div>
      <div style="margin-top:8px;font-size:10px;color:#666">按 Ctrl+Shift+V 关闭</div>
    `;
    
    requestAnimationFrame(update);
  }
  update();
}

// 测试函数
window.__testHeadShake = () => {
  if (!bones.head) return;
  const start = performance.now();
  const origY = bones.head.rotation.y;
  function anim() {
    const t = (performance.now() - start) / 1000;
    if (t > 1.5) { bones.head.rotation.y = origY; return; }
    bones.head.rotation.y = origY + Math.sin(t * 6) * 0.2;
    requestAnimationFrame(anim);
  }
  anim();
};
window.__testExpression = () => {
  if (!currentVRM?.expressionManager) return;
  const start = performance.now();
  console.log('[Test] Expression test — happy mapped to:', _exprMap['happy'] || 'NOT FOUND');
  function anim() {
    const t = (performance.now() - start) / 1000;
    if (t > 2) { 
      delete _testExprOverrides.happy; 
      return; 
    }
    const v = Math.sin(t * Math.PI / 2) * 0.8 * (t < 1 ? 1 : (2 - t));
    _testExprOverrides.happy = v;
    requestAnimationFrame(anim);
  }
  anim();
};
window.__testBlink = () => {
  if (!currentVRM?.expressionManager) return;
  const start = performance.now();
  console.log('[Test] Blink test — blink mapped to:', _exprMap['blink'] || 'NOT FOUND');
  function anim() {
    const t = (performance.now() - start) / 1000;
    if (t > 0.4) { 
      _testBlinkOverride = null; 
      return; 
    }
    const v = Math.sin(t * Math.PI / 0.4);
    _testBlinkOverride = v;
    requestAnimationFrame(anim);
  }
  anim();
};

// 最大变形测试：把明显的表情都设到 1.0（用覆盖机制，避免被动画循环冲掉）
window.__testBigMorph = () => {
  if (!currentVRM?.expressionManager) return;
  const em = currentVRM.expressionManager;
  const exprs = em.expressions || [];
  console.log('[Test] Big morph — expressions:', exprs.length);
  console.log('[Test] Expression map:', JSON.stringify(_exprMap));
  
  // 优先测试这些明显的表情（按效果显著程度排序）
  const priorityMoods = ['happy', 'sad', 'angry', 'relaxed'];
  const priorityVisemes = ['aa', 'ih', 'ou', 'ee', 'oh'];
  
  let count = 0;
  let applied = [];
  
  // 设置情绪表情覆盖
  for (const enName of priorityMoods) {
    if (_exprMap[enName]) {
      _testExprOverrides[enName] = 1.0;
      applied.push(enName + '(' + _exprMap[enName] + ')');
      count++;
    }
  }
  
  // 设置口型覆盖（效果最明显）
  for (const enName of priorityVisemes) {
    if (_exprMap[enName]) {
      _testLipOverride[enName] = 1.0;
      applied.push(enName + '(' + _exprMap[enName] + ')');
      count++;
    }
  }
  
  // 如果还是不够，尝试直接用原始名设置（通过测试覆盖）
  if (count < 5) {
    for (const expr of exprs) {
      const name = expr.expressionName || expr.name;
      if (!name) continue;
      const lower = name.toLowerCase();
      if (lower.includes('blink') || lower.includes('look') || lower.includes('瞬') || lower.includes('見')) continue;
      // 检查是否已经应用过
      if (applied.some(a => a.includes(name))) continue;
      // 尝试找到对应的英文名
      let enName = null;
      for (const [en, jp] of Object.entries(_exprMap)) {
        if (jp === name) { enName = en; break; }
      }
      if (enName) {
        // 如果是情绪表情
        if (['happy', 'sad', 'angry', 'relaxed'].includes(enName)) {
          _testExprOverrides[enName] = 1.0;
        } else if (['aa', 'ih', 'ou', 'ee', 'oh'].includes(enName)) {
          _testLipOverride[enName] = 1.0;
        }
      }
      applied.push(name);
      count++;
      if (count >= 7) break;
    }
  }
  
  console.log('[Test] Big morph — applying', count, 'expressions:', applied.join(', '));
  
  // 2 秒后清除所有覆盖
  setTimeout(() => {
    _testExprOverrides = {};
    _testLipOverride = {};
    console.log('[Test] Big morph — cleared all overrides');
  }, 2000);
};

// 测试单个口型（带缩放）
window.__testViseme = (name, value = 1.0, duration = 3000) => {
  _testLipOverride = {};
  _testLipOverride[name] = value;
  console.log('[Test] Viseme', name, '=', value, '(scaled:', value * _LIP_SCALE, ')');
  setTimeout(() => {
    _testLipOverride = {};
    console.log('[Test] Viseme cleared');
  }, duration);
};

// 直接修改 mesh morph targets（绕过 expressionManager，验证底层是否工作）
window.__testMorphDirect = () => {
  if (!model) { console.warn('No model'); return; }
  let meshCount = 0;
  let morphCount = 0;
  
  model.traverse(n => {
    if (n.isMesh && n.morphTargetInfluences && n.morphTargetInfluences.length > 0) {
      meshCount++;
      morphCount = Math.max(morphCount, n.morphTargetInfluences.length);
      // 把第 0 个 morph target 设到 1.0
      n.morphTargetInfluences[0] = 1.0;
      // 同时设几个
      for (let i = 0; i < Math.min(3, n.morphTargetInfluences.length); i++) {
        n.morphTargetInfluences[i] = 1.0;
      }
      console.log('[Test] Mesh:', n.name, 'morphs:', n.morphTargetInfluences.length);
      if (n.morphTargetDictionary) {
        console.log('[Test] Morph dict keys:', Object.keys(n.morphTargetDictionary).slice(0, 10));
      }
    }
  });
  
  console.log('[Test] Direct morph — meshes:', meshCount, 'max morphs:', morphCount);
  
  // 2 秒后恢复
  setTimeout(() => {
    model.traverse(n => {
      if (n.isMesh && n.morphTargetInfluences) {
        for (let i = 0; i < n.morphTargetInfluences.length; i++) {
          n.morphTargetInfluences[i] = 0;
        }
      }
    });
    console.log('[Test] Direct morph reset');
  }, 2000);
};

// ===== 自然站立基准姿态 (RestPose) =====
// VRM 模型默认是 T-pose，这里定义自然站立的基准骨骼旋转
// 所有动作动画都会在这个基准姿态基础上叠加
const _restPose = {
  // 上臂 — 自然下垂到身体两侧，微向前倾
  leftArm:  { x:  0.18, y: -0.3, z:  0.85 }, // z=左右摆(正值往下), x=前后, y=旋转
  rightArm: { x:  0.18, y:  0.3, z: -0.85 },
  // 手肘 — 自然微弯，小臂随重力垂落
  leftForeArm:  { x: 0.0, y: -0.35, z: 0.0 }, // y=弯曲(左负右正=弯), z=内收
  rightForeArm: { x: 0.0, y:  0.35, z: 0.0 },
  // 手腕 — 放松微垂，手心朝向大腿内侧
  leftHand:  { x:  0.08, y: -0.15, z:  0.0 },
  rightHand: { x:  0.08, y:  0.15, z:  0.0 },
  // 手指 — 自然弯曲，越往指尖弯越多，食指稍直
  leftThumb1:  { x:  0.0, y:  0.0, z:  0.25 },
  leftThumb2:  { x:  0.0, y:  0.0, z:  0.15 },
  leftIndex1:  { x:  0.0, y:  0.0, z:  0.08 },
  leftIndex2:  { x:  0.0, y:  0.0, z:  0.15 },
  leftIndex3:  { x:  0.0, y:  0.0, z:  0.2 },
  leftMiddle1: { x:  0.0, y:  0.0, z:  0.12 },
  leftMiddle2: { x:  0.0, y:  0.0, z:  0.2 },
  leftMiddle3: { x:  0.0, y:  0.0, z:  0.25 },
  leftRing1:   { x:  0.0, y:  0.0, z:  0.12 },
  leftRing2:   { x:  0.0, y:  0.0, z:  0.2 },
  leftRing3:   { x:  0.0, y:  0.0, z:  0.25 },
  leftLittle1: { x:  0.0, y:  0.0, z:  0.15 },
  leftLittle2: { x:  0.0, y:  0.0, z:  0.22 },
  leftLittle3: { x:  0.0, y:  0.0, z:  0.28 },
  // 右手手指（镜像）
  rightThumb1:  { x:  0.0, y:  0.0, z: -0.25 },
  rightThumb2:  { x:  0.0, y:  0.0, z: -0.15 },
  rightIndex1:  { x:  0.0, y:  0.0, z: -0.08 },
  rightIndex2:  { x:  0.0, y:  0.0, z: -0.15 },
  rightIndex3:  { x:  0.0, y:  0.0, z: -0.2 },
  rightMiddle1: { x:  0.0, y:  0.0, z: -0.12 },
  rightMiddle2: { x:  0.0, y:  0.0, z: -0.2 },
  rightMiddle3: { x:  0.0, y:  0.0, z: -0.25 },
  rightRing1:   { x:  0.0, y:  0.0, z: -0.12 },
  rightRing2:   { x:  0.0, y:  0.0, z: -0.2 },
  rightRing3:   { x:  0.0, y:  0.0, z: -0.25 },
  rightLittle1: { x:  0.0, y:  0.0, z: -0.15 },
  rightLittle2: { x:  0.0, y:  0.0, z: -0.22 },
  rightLittle3: { x:  0.0, y:  0.0, z: -0.28 },
  // 腿部 — 膝盖微曲，重心稍向后
  leftUpLeg:  { x: -0.02, y: 0.0, z: 0.0 },
  rightUpLeg: { x: -0.02, y: 0.0, z: 0.0 },
  leftLeg:    { x:  0.04, y: 0.0, z: 0.0 },
  rightLeg:   { x:  0.04, y: 0.0, z: 0.0 },
  // 脊柱 — 自然挺直，胸部微含
  spine: { x:  0.015, y: 0.0, z: 0.0 },
  chest: { x: -0.015, y: 0.0, z: 0.0 },
};

/**
 * 应用基准姿态到骨骼
 * @param {boolean} withArmOverrides 是否应用手臂测试覆盖值
 */
function _applyRestPose(withArmOverrides = true) {
  for (const [boneName, rot] of Object.entries(_restPose)) {
    const bone = bones[boneName];
    if (!bone) continue;
    let rx = rot.x, ry = rot.y, rz = rot.z;
    
    // 手臂测试覆盖（调试用）
    if (withArmOverrides) {
      if (boneName === 'leftArm') {
        if (_armTestOverrides.lz !== null) rz = _armTestOverrides.lz;
        if (_armTestOverrides.lx !== null) rx = _armTestOverrides.lx;
      }
      if (boneName === 'rightArm') {
        if (_armTestOverrides.rz !== null) rz = _armTestOverrides.rz;
        if (_armTestOverrides.rx !== null) rx = _armTestOverrides.rx;
      }
      // 手肘
      if (boneName === 'leftForeArm') {
        if (_armTestOverrides.lhy !== null) ry = _armTestOverrides.lhy;
      }
      if (boneName === 'rightForeArm') {
        if (_armTestOverrides.rhy !== null) ry = _armTestOverrides.rhy;
      }
      // 手腕
      if (boneName === 'leftHand') {
        if (_armTestOverrides.lwx !== null) rx = _armTestOverrides.lwx;
        if (_armTestOverrides.lwy !== null) ry = _armTestOverrides.lwy;
      }
      if (boneName === 'rightHand') {
        if (_armTestOverrides.rwx !== null) rx = _armTestOverrides.rwx;
        if (_armTestOverrides.rwy !== null) ry = _armTestOverrides.rwy;
      }
    }
    
    bone.rotation.x = rx;
    bone.rotation.y = ry;
    bone.rotation.z = rz;
  }
}

// ===== 自碰撞检测系统 (SelfCollision) =====
// 防止手臂、手、肘部穿进身体
// 用球体近似碰撞体，检测后将末端骨骼推回表面
// 持久化偏移量：每帧累积，没有碰撞时缓慢回弹
const _collisionConfig = {
  enabled: true,
  // 躯干碰撞体（球体，中心在 chest/spine，半径近似身体宽度）
  torso: {
    chestRadius: 0.17,   // 胸部半径（米）
    bellyRadius: 0.20,   // 腹部半径
    pelvisRadius: 0.18,  // 骨盆半径
  },
  // 末端碰撞体半径
  handRadius: 0.06,     // 手的半径
  elbowRadius: 0.06,    // 肘的半径
  upperArmRadius: 0.06, // 上臂半径
  foreArmRadius: 0.05,  // 前臂半径
  // 腿部碰撞体
  thighRadius: 0.10,    // 大腿半径
  // 推出强度（越大越硬）
  pushStrength: 0.8,
  // 最大偏移角度限制（防止手臂转飞了）
  maxOffsetAngle: 0.5, // 约 29°
  // 回弹速度（没有碰撞时，修正量归零的速度）
  relaxSpeed: 3.0,
  // 调试模式（控制台输出碰撞信息）
  debug: false,
};

// 持久化的碰撞修正量（欧拉角，每帧累积）
const _collisionOffset = {
  left:  { x: 0, y: 0, z: 0 },
  right: { x: 0, y: 0, z: 0 },
};

/**
 * 获取骨骼的世界坐标
 */
function _getWorldPos(bone) {
  const v = new THREE.Vector3();
  bone.getWorldPosition(v);
  return v;
}

/**
 * 点到球体的碰撞检测 + 推出
 */
function _sphereCollision(point, sphereCenter, sphereRadius, pointRadius) {
  const diff = point.clone().sub(sphereCenter);
  const dist = diff.length();
  const minDist = sphereRadius + pointRadius;
  if (dist >= minDist) return null;
  const penetration = minDist - dist;
  const pushDir = dist > 0.001 ? diff.normalize() : new THREE.Vector3(0, 1, 0);
  return { pushDir, penetration };
}

/**
 * 应用持久化的碰撞修正到手臂
 * 在基准姿态之后、动画之前调用
 */
function _applyCollisionOffset() {
  if (!_collisionConfig.enabled) return;
  if (bones.leftArm) {
    bones.leftArm.rotation.x += _collisionOffset.left.x;
    bones.leftArm.rotation.y += _collisionOffset.left.y;
    bones.leftArm.rotation.z += _collisionOffset.left.z;
  }
  if (bones.rightArm) {
    bones.rightArm.rotation.x += _collisionOffset.right.x;
    bones.rightArm.rotation.y += _collisionOffset.right.y;
    bones.rightArm.rotation.z += _collisionOffset.right.z;
  }
}

/**
 * 更新碰撞修正量（检测碰撞，增加/减少偏移）
 * 在所有动画之后调用
 */
function _updateCollisionOffset() {
  if (!_collisionConfig.enabled) return;
  if (!bones.chest || !bones.spine || !bones.hips) return;
  
  // 先更新世界矩阵
  model.updateMatrixWorld(true);
  
  // 躯干碰撞体
  const chestPos = _getWorldPos(bones.chest);
  const spinePos = _getWorldPos(bones.spine);
  const hipsPos = _getWorldPos(bones.hips);
  
  const torsoColliders = [
    { center: chestPos, radius: _collisionConfig.torso.chestRadius },
    { center: spinePos, radius: _collisionConfig.torso.bellyRadius },
    { center: hipsPos,  radius: _collisionConfig.torso.pelvisRadius },
  ];
  
  const sides = [
    { side: 'left',  hand: bones.leftHand,  elbow: bones.leftForeArm,  upper: bones.leftArm,  thigh: bones.leftUpLeg, offset: _collisionOffset.left },
    { side: 'right', hand: bones.rightHand, elbow: bones.rightForeArm, upper: bones.rightArm, thigh: bones.rightUpLeg, offset: _collisionOffset.right },
  ];
  
  for (const s of sides) {
    if (!s.upper) continue;
    
    const upperPos = _getWorldPos(s.upper);
    const elbowPos = s.elbow ? _getWorldPos(s.elbow) : null;
    const handPos = s.hand ? _getWorldPos(s.hand) : null;
    
    // 上臂中点
    const upperMidPos = elbowPos 
      ? upperPos.clone().add(elbowPos).multiplyScalar(0.5)
      : upperPos.clone();
    
    let totalPush = new THREE.Vector3();
    let debugHits = [];
    
    // --- 上臂中点 vs 躯干 ---
    for (const col of torsoColliders) {
      const hit = _sphereCollision(upperMidPos, col.center, col.radius, _collisionConfig.upperArmRadius);
      if (hit) {
        totalPush.add(hit.pushDir.multiplyScalar(hit.penetration * _collisionConfig.pushStrength * 1.2));
        debugHits.push(`upperMid: pen=${hit.penetration.toFixed(3)}`);
      }
    }
    
    // --- 手 vs 躯干 ---
    if (handPos) {
      for (const col of torsoColliders) {
        const hit = _sphereCollision(handPos, col.center, col.radius, _collisionConfig.handRadius);
        if (hit) {
          totalPush.add(hit.pushDir.multiplyScalar(hit.penetration * _collisionConfig.pushStrength));
          debugHits.push(`hand: pen=${hit.penetration.toFixed(3)}`);
        }
      }
      
      // 手 vs 对侧大腿
      const otherThigh = s.side === 'left' ? bones.rightUpLeg : bones.leftUpLeg;
      if (otherThigh) {
        const thighPos = _getWorldPos(otherThigh);
        const hit = _sphereCollision(handPos, thighPos, _collisionConfig.thighRadius, _collisionConfig.handRadius);
        if (hit) {
          totalPush.add(hit.pushDir.multiplyScalar(hit.penetration * _collisionConfig.pushStrength));
          debugHits.push(`hand-thigh: pen=${hit.penetration.toFixed(3)}`);
        }
      }
    }
    
    // --- 肘 vs 躯干 ---
    if (elbowPos) {
      for (const col of torsoColliders) {
        const hit = _sphereCollision(elbowPos, col.center, col.radius, _collisionConfig.elbowRadius);
        if (hit) {
          totalPush.add(hit.pushDir.multiplyScalar(hit.penetration * _collisionConfig.pushStrength * 0.7));
          debugHits.push(`elbow: pen=${hit.penetration.toFixed(3)}`);
        }
      }
    }
    
    if (totalPush.length() > 0.001 && elbowPos) {
      // 有碰撞：只处理左右方向的推出（防止手臂穿进身体侧面）
      // 前后方向不动，避免把手推到后面去
      
      // 只取 X 分量（左右方向）
      const sidePush = totalPush.x;
      
      if (Math.abs(sidePush) > 0.001) {
        // 上臂长度
        const upperLen = elbowPos.distanceTo(upperPos);
        
        // 左右推出 → 绕 Z 轴旋转（外展/内收）
        // 左臂：sidePush<0(往左推) → deltaZ<0 → Z减小 → 抬起（正确）
        // 右臂：sidePush>0(往右推) → deltaZ>0 → Z增大(往0) → 抬起（正确）
        // 两边系数都为正（往外推 = 抬起）
        const deltaZ = sidePush / upperLen * 3.0;
        
        s.offset.z += deltaZ;
        
        // 限制最大偏移（只限制 z）
        const maxOff = _collisionConfig.maxOffsetAngle;
        s.offset.z = Math.max(-maxOff, Math.min(maxOff, s.offset.z));
        
        if (_collisionConfig.debug) {
          console.log(`[Collision ${s.side}] PUSH sidePush=${sidePush.toFixed(4)} dz=${deltaZ.toFixed(4)} z=${s.offset.z.toFixed(3)}`);
        }
      }
    } else {
      // 没有碰撞：缓慢回弹（只回弹 z 轴）
      const relax = _collisionConfig.relaxSpeed * 0.016;
      s.offset.z *= (1 - relax);
      if (Math.abs(s.offset.z) < 0.001) s.offset.z = 0;
    }

    // P3.3 本体感觉：把自碰撞结果回传给状态层（只记录，姿态修正仍由本函数负责）
    if (window.Proprioception) window.Proprioception.reportCollision(s.side, debugHits);
  }
}

// ===== 手臂旋转测试 =====
let _armTestOverrides = { lz: null, rz: null, lx: null, rx: null, lhy: null, rhy: null, lwx: null, rwx: null, lwy: null, rwy: null };
let _tposeArmZ = { left: 1.3, right: -1.3 }; // T-pose 修正默认值（保留兼容）

// 设置手臂测试值（从滑块调用，内联事件）
window.__setArmTest = (key, value) => {
  const v = parseFloat(value);
  if (isNaN(v)) return;
  _armTestOverrides[key] = v;
};

window.__resetArmTest = () => {
  _armTestOverrides = { lz: null, rz: null, lx: null, rx: null };
  console.log('[Arm] Test overrides reset');
};

window.__applyArmToTPose = () => {
  // 把当前滑块值设为默认 T-pose 修正值
  if (_armTestOverrides.lz !== null) _tposeArmZ.left = _armTestOverrides.lz;
  if (_armTestOverrides.rz !== null) _tposeArmZ.right = _armTestOverrides.rz;
  console.log('[Arm] New default T-pose correction:', JSON.stringify(_tposeArmZ));
};

// 创建独立的手臂测试面板（不会每帧重绘，滑块可以正常拖动）
function _createArmTestPanel() {
  if (_armTestPanel) return;
  
  const panel = document.createElement('div');
  panel.id = 'arm-test-panel';
  panel.style.cssText = `
    position:fixed;top:20px;left:20px;width:280px;
    background:rgba(10,10,30,0.92);color:#fff;
    font:12px/1.8 'Segoe UI',monospace;
    padding:14px 16px;border-radius:12px;
    z-index:99999;box-shadow:0 8px 32px rgba(0,0,0,0.5);
    border:1px solid rgba(100,150,255,0.2);
    backdrop-filter: blur(10px);
    user-select:none;
  `;
  
  const mkSlider = (label, key, initVal) => `
    <div style="display:flex;align-items:center;gap:6px">
      <span style="width:50px;font-size:11px">${label}</span>
      <input type="range" min="-3.14" max="3.14" step="0.01" value="${initVal}" 
        data-key="${key}" style="flex:1;cursor:pointer">
      <input type="number" class="arm-input" data-key="${key}" value="${initVal.toFixed(2)}"
        step="0.01" style="width:50px;padding:2px 4px;background:#222;color:#8cf;border:1px solid #444;border-radius:3px;font-size:11px;text-align:right">
    </div>
  `;
  
  panel.innerHTML = `
    <div class="arm-panel-header" style="font-size:14px;font-weight:bold;margin-bottom:10px;color:#8cf;padding:4px 0">
      💪 手臂姿态调整
    </div>
    <div style="color:#888;font-size:10px;margin-bottom:8px">拖动滑块实时调整，找到自然下垂的姿态</div>
    <div style="color:#6af;font-size:11px;margin:8px 0 4px;border-top:1px solid #333;padding-top:6px">上臂</div>
    ${mkSlider('左臂 Z', 'lz', _restPose.leftArm.z)}
    ${mkSlider('右臂 Z', 'rz', _restPose.rightArm.z)}
    ${mkSlider('左臂 X', 'lx', _restPose.leftArm.x)}
    ${mkSlider('右臂 X', 'rx', _restPose.rightArm.x)}
    <div style="color:#6af;font-size:11px;margin:8px 0 4px;border-top:1px solid #333;padding-top:6px">手肘（弯曲）</div>
    ${mkSlider('左肘 Y', 'lhy', _restPose.leftForeArm.y)}
    ${mkSlider('右肘 Y', 'rhy', _restPose.rightForeArm.y)}
    <div style="color:#6af;font-size:11px;margin:8px 0 4px;border-top:1px solid #333;padding-top:6px">手腕（手心朝向）</div>
    ${mkSlider('左腕 X', 'lwx', _restPose.leftHand.x)}
    ${mkSlider('右腕 X', 'rwx', _restPose.rightHand.x)}
    ${mkSlider('左腕 Y', 'lwy', _restPose.leftHand.y)}
    ${mkSlider('右腕 Y', 'rwy', _restPose.rightHand.y)}
    <div style="margin-top:10px;display:flex;gap:6px">
      <button onclick="window.__resetArmTest()" style="flex:1;padding:5px 8px;background:#666;color:#fff;border:none;border-radius:4px;cursor:pointer;font-size:11px">重置</button>
      <button onclick="window.__applyArmToTPose()" style="flex:1;padding:5px 8px;background:#4a90d9;color:#fff;border:none;border-radius:4px;cursor:pointer;font-size:11px">设为默认</button>
    </div>
    <div style="margin-top:8px;font-size:10px;color:#666">Z=左右摆 &nbsp; X=前后摆 &nbsp; Y=旋转</div>
  `;
  
  // 绑定滑块事件
  panel.querySelectorAll('input[type="range"]').forEach(slider => {
    slider.addEventListener('input', (e) => {
      const key = e.target.dataset.key;
      const v = parseFloat(e.target.value);
      _armTestOverrides[key] = v;
      // 同步数字输入框
      const numInput = panel.querySelector(`input[type="number"][data-key="${key}"]`);
      if (numInput) numInput.value = v.toFixed(2);
    });
  });
  
  // 绑定数字输入框事件
  panel.querySelectorAll('input[type="number"]').forEach(input => {
    input.addEventListener('change', (e) => {
      const key = e.target.dataset.key;
      let v = parseFloat(e.target.value);
      if (isNaN(v)) v = 0;
      v = Math.max(-3.14, Math.min(3.14, v)); // 限制范围
      _armTestOverrides[key] = v;
      // 同步滑块
      const slider = panel.querySelector(`input[type="range"][data-key="${key}"]`);
      if (slider) slider.value = v;
      e.target.value = v.toFixed(2);
    });
    // 回车也触发
    input.addEventListener('keydown', (e) => {
      if (e.key === 'Enter') e.target.blur();
    });
  });
  
  // ===== 拖拽功能 =====
  let dragState = { dragging: false, startX: 0, startY: 0, startLeft: 0, startTop: 0 };
  
  // 找到标题栏作为拖拽区域
  const header = panel.querySelector('.arm-panel-header');
  if (header) {
    header.style.cursor = 'move';
    
    header.addEventListener('mousedown', (e) => {
      if (e.button !== 0) return; // 只响应左键
      dragState.dragging = true;
      dragState.startX = e.clientX;
      dragState.startY = e.clientY;
      const rect = panel.getBoundingClientRect();
      dragState.startLeft = rect.left;
      dragState.startTop = rect.top;
      e.preventDefault();
      e.stopPropagation();
    });
  }
  
  document.addEventListener('mousemove', (e) => {
    if (!dragState.dragging) return;
    const dx = e.clientX - dragState.startX;
    const dy = e.clientY - dragState.startY;
    panel.style.left = (dragState.startLeft + dx) + 'px';
    panel.style.top = (dragState.startTop + dy) + 'px';
    e.preventDefault();
  });
  
  document.addEventListener('mouseup', () => {
    dragState.dragging = false;
  });
  
  document.body.appendChild(panel);
  _armTestPanel = panel;
}

// 安全调用 update（兼容不同版本的 three-vrm）
function _safeApply(em) {
  try { if (em.update) em.update(); } catch (e) {}
}

// 暴露碰撞调试到全局
window.__collision = _collisionConfig;
window.__dumpCollision = () => {
  if (!bones.chest || !bones.spine || !bones.hips) return 'No bones';
  model.updateMatrixWorld(true);
  const chest = _getWorldPos(bones.chest);
  const spine = _getWorldPos(bones.spine);
  const hips = _getWorldPos(bones.hips);
  const lUpper = bones.leftArm ? _getWorldPos(bones.leftArm) : null;
  const rUpper = bones.rightArm ? _getWorldPos(bones.rightArm) : null;
  const lElbow = bones.leftForeArm ? _getWorldPos(bones.leftForeArm) : null;
  const rElbow = bones.rightForeArm ? _getWorldPos(bones.rightForeArm) : null;
  const lHand = bones.leftHand ? _getWorldPos(bones.leftHand) : null;
  const rHand = bones.rightHand ? _getWorldPos(bones.rightHand) : null;
  
  const fmt = (v) => v ? `(${v.x.toFixed(3)}, ${v.y.toFixed(3)}, ${v.z.toFixed(3)})` : 'null';
  const dist = (a, b) => a && b ? a.distanceTo(b).toFixed(3) : 'N/A';
  
  const lUpperMid = lUpper && lElbow ? lUpper.clone().add(lElbow).multiplyScalar(0.5) : null;
  const rUpperMid = rUpper && rElbow ? rUpper.clone().add(rElbow).multiplyScalar(0.5) : null;
  
  console.log('=== Collision Diagnostic ===');
  console.log('Torso: chest=' + fmt(chest) + ' r=' + _collisionConfig.torso.chestRadius);
  console.log('       spine=' + fmt(spine) + ' r=' + _collisionConfig.torso.bellyRadius);
  console.log('       hips='  + fmt(hips)  + ' r=' + _collisionConfig.torso.pelvisRadius);
  console.log('Left:  upper='    + fmt(lUpper));
  console.log('       elbow='    + fmt(lElbow));
  console.log('       hand='     + fmt(lHand));
  console.log('       upperMid=' + fmt(lUpperMid));
  console.log('       mid-to-chest dist=' + dist(lUpperMid, chest) + ' (threshold=' + (_collisionConfig.torso.chestRadius + _collisionConfig.upperArmRadius) + ')');
  console.log('       mid-to-spine dist=' + dist(lUpperMid, spine) + ' (threshold=' + (_collisionConfig.torso.bellyRadius + _collisionConfig.upperArmRadius) + ')');
  console.log('       mid-to-hips  dist=' + dist(lUpperMid, hips)  + ' (threshold=' + (_collisionConfig.torso.pelvisRadius + _collisionConfig.upperArmRadius) + ')');
  console.log('Right: upper='    + fmt(rUpper));
  console.log('       elbow='    + fmt(rElbow));
  console.log('       hand='     + fmt(rHand));
  console.log('       upperMid=' + fmt(rUpperMid));
  console.log('       mid-to-chest dist=' + dist(rUpperMid, chest) + ' (threshold=' + (_collisionConfig.torso.chestRadius + _collisionConfig.upperArmRadius) + ')');
  console.log('       mid-to-spine dist=' + dist(rUpperMid, spine) + ' (threshold=' + (_collisionConfig.torso.bellyRadius + _collisionConfig.upperArmRadius) + ')');
  console.log('       mid-to-hips  dist=' + dist(rUpperMid, hips)  + ' (threshold=' + (_collisionConfig.torso.pelvisRadius + _collisionConfig.upperArmRadius) + ')');
  
  const lHitChest = lUpperMid && lUpperMid.distanceTo(chest) < _collisionConfig.torso.chestRadius + _collisionConfig.upperArmRadius;
  const rHitChest = rUpperMid && rUpperMid.distanceTo(chest) < _collisionConfig.torso.chestRadius + _collisionConfig.upperArmRadius;
  const lHitSpine = lUpperMid && lUpperMid.distanceTo(spine) < _collisionConfig.torso.bellyRadius + _collisionConfig.upperArmRadius;
  const rHitSpine = rUpperMid && rUpperMid.distanceTo(spine) < _collisionConfig.torso.bellyRadius + _collisionConfig.upperArmRadius;
  console.log('Left:  chest=' + (lHitChest ? 'HIT ✓' : 'no hit ✗') + '  spine=' + (lHitSpine ? 'HIT ✓' : 'no hit ✗'));
  console.log('Right: chest=' + (rHitChest ? 'HIT ✓' : 'no hit ✗') + '  spine=' + (rHitSpine ? 'HIT ✓' : 'no hit ✗'));
};

// 快捷键
document.addEventListener('keydown', (e) => {
  if (e.ctrlKey && e.shiftKey && e.key === 'V') {
    e.preventDefault();
    _showVRMDiagnostic();
  }
});
window.getFaceCamStatus = () => ({
  enabled: _faceCamEnabled,
  active: _faceCamActive,
  mood: _faceCamMood,
  confidence: _faceCamConfidence,
  // 检测到的用户表情
  detected: { ..._detectedEmotions },
  // 她的反应
  reaction: { ..._reactEmotions },
  // 互动状态
  state: _interactState,
  eyeContact: _eyeContactTime,
  cooldown: _interactCooldown,
  // 头部
  headFinal: { ..._finalHead },
  headFollow: { ..._headFollow },
  headReact: { ..._reactHead },
  intensity: _faceCamIntensity,
});

// Debug: expose VRM lip sync internals
window._debugVRM = () => ({
  vI, tvI, currentVRM: !!currentVRM,
  lipVisemes: { ..._lipVisemes },
  lipShape: _lipCurrentShape,
  moodValues: { ..._vrmMoodValues },
  moodTarget: { ..._vrmTargetMood },
  faceCam: {
    enabled: _faceCamEnabled,
    active: _faceCamActive,
    state: _interactState,
    detected: { ..._detectedEmotions },
    reaction: { ..._reactEmotions },
    headPose: { ..._reactHead },
  },
});

// ========== 辅助：扩展骨骼查找 ==========
function findBone(...patterns) {
  let result = null;
  if (!model) return null;
  model.traverse(n => {
    if (n.isBone && !result) {
      const nm = n.name.toLowerCase();
      for (const p of patterns) {
        if (nm.includes(p.toLowerCase())) { result = n; break; }
      }
    }
  });
  return result;
}

// 缓存更多骨骼（arm/leg 等）
function cacheBones() {
  if (!model) return;
  
  // VRM 模型：优先用 humanoid API（最可靠），绑定所有可用骨骼
  if (currentVRM?.humanoid) {
    const h = currentVRM.humanoid;
    console.log('cacheBones: using VRM humanoid, humanBones count:', Object.keys(h.humanBones || {}).length);
    const _get = (name) => {
      try { return h.getRawBoneNode(name) || null; } catch(e) { return null; }
    };
    
    // 完整的 Humanoid 骨骼映射表（标准名 → bones 对象 key）
    const boneMap = {
      // 躯干
      hips: 'hips',
      spine: 'spine',
      chest: 'chest',
      upperChest: 'spine2',
      neck: 'neck',
      head: 'head',
      jaw: 'jaw',
      // 眼睛
      leftEye: 'leftEye',
      rightEye: 'rightEye',
      // 左臂
      leftShoulder: 'leftShoulder',
      leftUpperArm: 'leftArm',
      leftLowerArm: 'leftForeArm',
      leftHand: 'leftHand',
      // 右臂
      rightShoulder: 'rightShoulder',
      rightUpperArm: 'rightArm',
      rightLowerArm: 'rightForeArm',
      rightHand: 'rightHand',
      // 左腿
      leftUpperLeg: 'leftUpLeg',
      leftLowerLeg: 'leftLeg',
      leftFoot: 'leftFoot',
      leftToes: 'leftToes',
      // 右腿
      rightUpperLeg: 'rightUpLeg',
      rightLowerLeg: 'rightLeg',
      rightFoot: 'rightFoot',
      rightToes: 'rightToes',
      // 左手手指
      leftThumbMetacarpal: 'leftThumb0',
      leftThumbProximal: 'leftThumb1',
      leftThumbDistal: 'leftThumb2',
      leftIndexProximal: 'leftIndex1',
      leftIndexIntermediate: 'leftIndex2',
      leftIndexDistal: 'leftIndex3',
      leftMiddleProximal: 'leftMiddle1',
      leftMiddleIntermediate: 'leftMiddle2',
      leftMiddleDistal: 'leftMiddle3',
      leftRingProximal: 'leftRing1',
      leftRingIntermediate: 'leftRing2',
      leftRingDistal: 'leftRing3',
      leftLittleProximal: 'leftLittle1',
      leftLittleIntermediate: 'leftLittle2',
      leftLittleDistal: 'leftLittle3',
      // 右手手指
      rightThumbMetacarpal: 'rightThumb0',
      rightThumbProximal: 'rightThumb1',
      rightThumbDistal: 'rightThumb2',
      rightIndexProximal: 'rightIndex1',
      rightIndexIntermediate: 'rightIndex2',
      rightIndexDistal: 'rightIndex3',
      rightMiddleProximal: 'rightMiddle1',
      rightMiddleIntermediate: 'rightMiddle2',
      rightMiddleDistal: 'rightMiddle3',
      rightRingProximal: 'rightRing1',
      rightRingIntermediate: 'rightRing2',
      rightRingDistal: 'rightRing3',
      rightLittleProximal: 'rightLittle1',
      rightLittleIntermediate: 'rightLittle2',
      rightLittleDistal: 'rightLittle3',
    };
    
    let count = 0;
    const failed = [];
    for (const [humanoidName, boneKey] of Object.entries(boneMap)) {
      const bone = _get(humanoidName);
      if (bone) {
        bones[boneKey] = bone;
        count++;
      } else {
        failed.push(humanoidName);
      }
    }
    console.log('Bones cached:', count, '(via VRM humanoid)');
    if (failed.length > 0) console.log('Bones not found:', failed.join(', '));
  } else {
    // 非 VRM 模型：按名字匹配（保留原逻辑）
    const f = (...p) => findBone(...p);
    bones.rightArm = f('RightArm');
    bones.leftArm = f('LeftArm');
    bones.rightForeArm = f('RightForeArm');
    bones.leftForeArm = f('LeftForeArm');
    bones.rightHand = f('RightHand');
    bones.leftHand = f('LeftHand');
    bones.rightUpLeg = f('RightUpLeg');
    bones.leftUpLeg = f('LeftUpLeg');
    bones.rightLeg = f('RightLeg');
    bones.leftLeg = f('LeftLeg');
    bones.rightFoot = f('RightFoot');
    bones.leftFoot = f('LeftFoot');
    bones.spine2 = bones.spine2 || f('Spine2', 'UpperChest');
    console.log('Bones cached:', Object.keys(bones).filter(k => bones[k]).length);
  }
}

// ========== 1. 预设动作系统 (AnimationPresets) + AI 过渡 ==========
const AnimationPresets = (() => {
  let current = null, startTime = 0, duration = 0;
  // 保存动画开始时的骨骼 rotation（作为基准）
  const baseRot = new Map();
  const gb = (...names) => { for (const n of names) if (bones[n]) return bones[n]; return null; };
  const ease = t => t < 0.5 ? 2*t*t : 1-Math.pow(-2*t+2,2)/2;

  // ===== 冲突仲裁层 =====
  // 优先级：1=camera(摄像头), 2=chat-mood(对话情绪), 3=chat-keyword(对话关键词)
  let _currentPriority = null;       // 当前动作的优先级
  const _actionCooldowns = {};       // { source: 截止时间 } 每源独立冷却

  // ===== AI 过渡系统 =====
  // 记录上一个动作的最终姿态，用于平滑过渡
  let _prevPose = new Map();    // 上一个动作结束时的姿态
  let _transitioning = false;   // 是否在过渡中
  let _transStartTime = 0;      // 过渡开始时间
  let _transDuration = 0.35;    // 过渡时长
  let _transEase = ease;        // 过渡缓动曲线
  let _transitionMode = 'in';   // 'in' 入场 / 'out' 出场
  let _transitionFromAction = null; // 出场过渡来源动作名
  
  // 身体部位分层过渡延迟（秒）
  // 头部最快 → 手臂 → 躯干 → 腿部最慢
  const _layerDelay = {
    head: 0.0,
    neck: 0.02,
    leftArm: 0.05, rightArm: 0.05,
    leftForeArm: 0.08, rightForeArm: 0.08,
    leftHand: 0.1, rightHand: 0.1,
    spine: 0.06, chest: 0.08,
    leftUpLeg: 0.12, rightUpLeg: 0.12,
    leftLeg: 0.14, rightLeg: 0.14,
    default: 0.05
  };

  // ═══════════════════════════════════════════════════════════════════════
  //  WaveSpec 关节坐标系规范（所有新动作必须严格对齐）
  //  基准来源：wave（手臂硬编码 HOME）、nod/shake（头 baseRot 叠加）
  //  运行时以 baseRot.get(bone).axis + raise 动态叠加，HOME 值已在
  //  T-pose 放下手臂时打印到 [Bone HOME] 日志
  // ═══════════════════════════════════════════════════════════════════════
  //  手臂（运行时真实 HOME = -1.3/+1.3，scene.js v=145 实测）
  //  rightArm.z   : HOME=-1.3(侧面下垂) → +0.70 抬到肩高水平(-0.60)
  //                 正方向 = 往身体中线走 = 抬高手臂
  //  rightArm.x   : HOME≈0(下垂时前后摆归零) → 正=前摆
  //  rightArm.y   : HOME≈0 → 正=旋前(掌心朝内)
  //  rightForeArm.y:HOME=-0.3(旋后下垂) → +0.50 旋前伸直(+0.20)
  //                 正=旋前(掌心朝下/朝内)
  //  左臂镜像：leftArm.z 负=抬高，leftForeArm.y 负=旋前
  //  头部/躯干（baseRot≈0，直接正方向=描述方向）
  //  head.x       : 正=低头(往胸口收)
  //  head.y       : 正=右转
  //  head.z       : 正=右歪
  //  spine/chest.x: 正=弓背前倾
  // ═══════════════════════════════════════════════════════════════════════

  // 动作类型 → 过渡配置
  const _actionConfig = {
    wave:  { transIn: 0.25, transOut: 0.3,  ease: 'spring',  layerDelay: 0.8 },
    think: { transIn: 0.35, transOut: 0.4,  ease: 'ease',    layerDelay: 1.0 },
    clap:  { transIn: 0.2,  transOut: 0.25, ease: 'spring',  layerDelay: 0.6 },
    shy:   { transIn: 0.4,  transOut: 0.5,  ease: 'ease',    layerDelay: 1.2 },
    nod:   { transIn: 0.15, transOut: 0.2,  ease: 'snappy',  layerDelay: 0.3 },
    shake: { transIn: 0.15, transOut: 0.2,  ease: 'snappy',  layerDelay: 0.3 },
    cheer: { transIn: 0.25, transOut: 0.35, ease: 'spring',  layerDelay: 0.7 },
    hello: { transIn: 0.25, transOut: 0.3,  ease: 'spring',  layerDelay: 0.7 },
    waveBoth:{transIn: 0.25, transOut: 0.3, ease: 'spring',  layerDelay: 0.8 },
    hardWave:{transIn: 0.2,  transOut: 0.25, ease: 'snappy', layerDelay: 0.6 },
    whisperWave:{transIn: 0.3, transOut: 0.35, ease: 'ease', layerDelay: 1.0 },
    quickWave:{transIn: 0.1,  transOut: 0.12, ease: 'snappy', layerDelay: 0.4 },
  };

  // 缓动曲线集合
  const _easings = {
    ease: ease,
    snappy: t => 1 - Math.pow(1 - t, 3),
    spring: t => {
      if (t === 0 || t === 1) return t;
      return Math.pow(2, -10 * t) * Math.sin((t - 0.1) * 5 * Math.PI) + 1;
    },
    bounce: t => {
      const n1 = 7.5625, d1 = 2.75;
      if (t < 1 / d1) return n1 * t * t;
      if (t < 2 / d1) return n1 * (t -= 1.5 / d1) * t + 0.75;
      if (t < 2.5 / d1) return n1 * (t -= 2.25 / d1) * t + 0.9375;
      return n1 * (t -= 2.625 / d1) * t + 0.984375;
    }
  };

  function saveBase() {
    baseRot.clear();
    for (const b of Object.values(bones)) if (b) baseRot.set(b, b.rotation.clone());
  }

  // 保存当前姿态为"上一个姿态"（用于过渡起点）
  function capturePrevPose() {
    _prevPose.clear();
    for (const [boneName, bone] of Object.entries(bones)) {
      if (bone && bone.rotation) {
        _prevPose.set(boneName, bone.rotation.clone());
      }
    }
  }

  // 单根骨骼的分层过渡进度
  function getLayerProgress(boneName, totalProgress, actionName) {
    const delay = (_layerDelay[boneName] ?? _layerDelay.default) * 
                  (_actionConfig[actionName]?.layerDelay ?? 1.0);
    const effective = (totalProgress - delay) / (1 - delay);
    return Math.max(0, Math.min(1, effective));
  }

  const actions = {
    // ═══════════════════════════════════════════════════════════════════
    //  温柔慢挥：上臂几乎不动，手腕带前臂灵巧摆动（像真人挥手）
    //  来源文本：上臂缓缓抬起、手肘松垮弯出柔和钝角、
    //            腕关节带动整只手、指节随惯性轻轻晃
    // ═══════════════════════════════════════════════════════════════════
    wave(el) {
      const s = gb('rightArm'), f = gb('rightForeArm');
      const br = baseRot.get(s), brFr = baseRot.get(f);
      const raiseEase = _easings.spring(Math.min(el / 0.3, 1));
      // ═══ 方向修正 ═══
      // baseRot.rightArm.z = -0.85（自然下垂）
      // 抬手 = 往 0 方向走 = + offset！（不是 -）
      // 原来 wave 硬编码 -0.85 + 0.55 = -0.30 ✅ 抬起 0.55 rad
      if (s) {
        // arm.z: 抬到肩高下方 (-0.85 + 0.40 = -0.45)
        s.rotation.z = (br?.z || 0) + 0.40 * raiseEase + Math.sin(el * 6) * 0.04;
        // arm.x: 前摆 (+ 方向正确)
        s.rotation.x = (br?.x || 0) + 0.20 * raiseEase + Math.sin(el * 5) * 0.06;
        // arm.y: 旋前让掌心朝内 (+ 方向正确)
        s.rotation.y = (br?.y || 0) + 0.30 * raiseEase;
      }
      if (f) {
        // foreArm.y: 主摆动轴（+ 方向正确）
        f.rotation.y = (brFr?.y || 0) + 0.45 * raiseEase + Math.sin(el * 7) * 0.18;
        f.rotation.x = (brFr?.x || 0) + Math.sin(el * 14) * 0.06;
        f.rotation.z = (brFr?.z || 0) + Math.sin(el * 7) * 0.04;
      }
    },
    // 点头：加起落包络，避免结束时被硬切回基准姿态
    nod(el, total) {
      const h = gb('head');
      if (!h) return;
      const dur = total || 0.9;
      const env = Math.sin(Math.PI * Math.min(el / dur, 1));
      h.rotation.x = (baseRot.get(h)?.x || 0) + Math.sin(el * Math.PI * 3) * 0.15 * env;
    },
    // 摇头：同样用包络收尾
    shake(el, total) {
      const h = gb('head');
      if (!h) return;
      const dur = total || 1.0;
      const env = Math.sin(Math.PI * Math.min(el / dur, 1));
      h.rotation.y = (baseRot.get(h)?.y || 0) + Math.sin(el * Math.PI * 4) * 0.2 * env;
    },
    // 害羞：低头 + 偏头
    shy(el, total) {
      const p = ease(Math.min(el / (total * 0.4), 1)) * (1 - ease(Math.max(0, (el - total * 0.6) / (total * 0.4))));
      const h = gb('head'), nk = gb('neck');
      if (h) { h.rotation.x = (baseRot.get(h)?.x || 0) + p * 0.2; h.rotation.z = (baseRot.get(h)?.z || 0) + p * 0.1; }
      if (nk) nk.rotation.z = (baseRot.get(nk)?.z || 0) + p * 0.08;
    },
    // 思考：歪头 + 右手抬到下巴
    think(el, total) {
      const p = ease(Math.min(el / (total * 0.35), 1)) * (1 - ease(Math.max(0, (el - total * 0.7) / (total * 0.3))));
      const h = gb('head'), s = gb('rightArm'), f = gb('rightForeArm');
      if (h) { h.rotation.z = (baseRot.get(h)?.z || 0) + p * 0.12; h.rotation.y = (baseRot.get(h)?.y || 0) + p * 0.1; }
      if (s) { s.rotation.z = (baseRot.get(s)?.z || 0) + p * 0.55; s.rotation.x = (baseRot.get(s)?.x || 0) + p * 0.3; }
      if (f) { f.rotation.y = (baseRot.get(f)?.y || 0) + p * 0.9; f.rotation.z = (baseRot.get(f)?.z || 0) + p * 0.1; }
    },
    // 拍手：wave 同款 baseRot + offset 模式
    // Phase 1 (0~0.35s): 双臂快速外展抬起（offset 严格对齐 wave +0.55）
    // Phase 2 (0.35s 后): 快速前后摆（sin*0.28）+ 小臂合拢（wave +0.6 × squeeze）
    clap(el) {
      const la = gb('leftArm'), ra = gb('rightArm'), lf = gb('leftForeArm'), rf = gb('rightForeArm');
      const raiseP = Math.min(el / 0.35, 1);
      const raiseEase = _easings.spring(raiseP);
      const clapPhase = Math.max(0, el - 0.35);
      const synch = Math.sin(clapPhase * Math.PI * 10);
      const squeeze = (Math.sin(clapPhase * Math.PI * 10) + 1) / 2;
      const brR = baseRot.get(ra), brL = baseRot.get(la), brFrR = baseRot.get(rf), brFrL = baseRot.get(lf);
      // 方向修正：rightArm base=-0.85 + 0.55 = -0.30；leftArm base=+0.85 - 0.55 = +0.30
      if (ra) {
        ra.rotation.z = (brR?.z || 0) + 0.55 * raiseEase + synch * 0.03;
        ra.rotation.x = (brR?.x || 0) + 0.25 * raiseEase + synch * 0.28;
      }
      if (la) {
        la.rotation.z = (brL?.z || 0) - 0.55 * raiseEase - synch * 0.03;
        la.rotation.x = (brL?.x || 0) + 0.25 * raiseEase + synch * 0.28;
      }
      // 右小臂旋前合拢：wave +0.6 × raise + squeeze × 0.3
      if (rf) rf.rotation.y = (brFrR?.y || 0) + 0.6 * raiseEase + squeeze * 0.3;
      // 左小臂镜像：-0.6
      if (lf) lf.rotation.y = (brFrL?.y || 0) - 0.6 * raiseEase - squeeze * 0.3;
    },
    // 欢呼：双手举过头顶（rightArm + 0.75, leftArm - 0.75 方向修正后举过头顶）
    cheer(el, total) {
      const p = ease(Math.min(el / (total * 0.3), 1)) * (1 - ease(Math.max(0, (el - total * 0.7) / (total * 0.3))));
      const la = gb('leftArm'), ra = gb('rightArm'), lf = gb('leftForeArm'), rf = gb('rightForeArm');
      const h = gb('head'), brR = baseRot.get(ra), brL = baseRot.get(la);
      // 方向修正：rightArm base=-0.85 + 1.75 = +0.90（举过头顶）；leftArm +0.85 - 1.75 = -0.90
      if (ra) {
        ra.rotation.z = (brR?.z || 0) + 1.75 * p + Math.sin(el * 4) * 0.06;
        ra.rotation.x = (brR?.x || 0) + 0.15 * p + Math.sin(el * 4) * 0.08;
      }
      if (la) {
        la.rotation.z = (brL?.z || 0) - 1.75 * p - Math.sin(el * 4) * 0.06;
        la.rotation.x = (brL?.x || 0) + 0.15 * p + Math.sin(el * 4 + 0.5) * 0.08;
      }
      if (rf) rf.rotation.y = (baseRot.get(rf)?.y || 0) + 0.35 * p;
      if (lf) lf.rotation.y = (baseRot.get(lf)?.y || 0) - 0.35 * p;
      if (h) h.rotation.x = (baseRot.get(h)?.x || 0) - 0.15 * p;
    },
    // ═══════════════════════════════════════════════════════════════════
    //  友好问候（左手 wave 镜像，更克制，适合打招呼）
    // ═══════════════════════════════════════════════════════════════════
    hello(el) {
      const la = gb('leftArm'), lf = gb('leftForeArm');
      const raiseEase = _easings.spring(Math.min(el / 0.3, 1));
      const brL = baseRot.get(la), brFrL = baseRot.get(lf);
      // 方向修正：leftArm base=+0.85，抬手 = - offset
      if (la) {
        la.rotation.z = (brL?.z || 0) - 0.40 * raiseEase - Math.sin(el * 6) * 0.03;
        la.rotation.x = (brL?.x || 0) + 0.20 * raiseEase + Math.sin(el * 5) * 0.05;
        la.rotation.y = (brL?.y || 0) - 0.25 * raiseEase;
      }
      if (lf) {
        lf.rotation.y = (brFrL?.y || 0) - 0.45 * raiseEase - Math.sin(el * 7) * 0.16;
        lf.rotation.x = (brFrL?.x || 0) + Math.sin(el * 14) * 0.05;
        lf.rotation.z = (brFrL?.z || 0) + Math.sin(el * 7) * 0.03;
      }
    },
    waveBoth(el) {
      const ra = gb('rightArm'), la = gb('leftArm'), rf = gb('rightForeArm'), lf = gb('leftForeArm');
      const raiseEase = _easings.spring(Math.min(el / 0.3, 1));
      const brR = baseRot.get(ra), brL = baseRot.get(la), brFrR = baseRot.get(rf), brFrL = baseRot.get(lf);
      // 方向修正：rightArm base=-0.85 +0.40；leftArm base=+0.85 -0.40
      if (ra) {
        ra.rotation.z = (brR?.z || 0) + 0.40 * raiseEase + Math.sin(el * 6) * 0.035;
        ra.rotation.x = (brR?.x || 0) + 0.20 * raiseEase + Math.sin(el * 5) * 0.055;
        ra.rotation.y = (brR?.y || 0) + 0.30 * raiseEase;
      }
      if (la) {
        la.rotation.z = (brL?.z || 0) - 0.40 * raiseEase - Math.sin(el * 6) * 0.035;
        la.rotation.x = (brL?.x || 0) + 0.20 * raiseEase + Math.sin(el * 5) * 0.055;
        la.rotation.y = (brL?.y || 0) - 0.30 * raiseEase;
      }
      if (rf) {
        rf.rotation.y = (brFrR?.y || 0) + 0.45 * raiseEase + Math.sin(el * 7) * 0.17;
        rf.rotation.x = (brFrR?.x || 0) + Math.sin(el * 14) * 0.055;
        rf.rotation.z = (brFrR?.z || 0) + Math.sin(el * 7) * 0.035;
      }
      if (lf) {
        lf.rotation.y = (brFrL?.y || 0) - 0.45 * raiseEase - Math.sin(el * 7) * 0.17;
        lf.rotation.x = (brFrL?.x || 0) + Math.sin(el * 14) * 0.055;
        lf.rotation.z = (brFrL?.z || 0) + Math.sin(el * 7) * 0.035;
      }
    },
    hardWave(el) {
      const s = gb('rightArm'), f = gb('rightForeArm');
      const raiseP = Math.min(el / 0.25, 1);
      const br = baseRot.get(s), brFr = baseRot.get(f);
      // 方向修正：rightArm base=-0.85 + 1.10 = +0.25（举过头顶！远超 wave +0.40）
      if (s) {
        s.rotation.z = (br?.z || 0) + 1.10 * raiseP + Math.sin(el * 12) * 0.12;
        s.rotation.x = (br?.x || 0) + 0.35 * raiseP + Math.sin(el * 10) * 0.15;
        s.rotation.y = (br?.y || 0) + 0.25 * raiseP;
      }
      if (f) {
        f.rotation.y = (brFr?.y || 0) + 0.10 * raiseP + Math.sin(el * 12) * 0.55;
        f.rotation.x = (brFr?.x || 0) + Math.sin(el * 20) * 0.10;
        f.rotation.z = (brFr?.z || 0) + Math.sin(el * 12) * 0.12;
      }
    },
    whisperWave(el) {
      const s = gb('rightArm'), f = gb('rightForeArm');
      const raiseP = Math.min(el / 0.2, 1);
      const br = baseRot.get(s), brFr = baseRot.get(f);
      // 方向修正：rightArm base=-0.85 + 0.10 = -0.75（几乎不动！只抬 0.1 rad）
      if (s) {
        s.rotation.z = (br?.z || 0) + 0.10 * raiseP + Math.sin(el * 4) * 0.01;
        s.rotation.x = (br?.x || 0) + 0.05 * raiseP + Math.sin(el * 3) * 0.01;
        s.rotation.y = (br?.y || 0) + 0.10 * raiseP;
      }
      if (f) {
        f.rotation.y = (brFr?.y || 0) + 0.85 * raiseP + Math.sin(el * 4) * 0.05;
        f.rotation.x = (brFr?.x || 0) + Math.sin(el * 8) * 0.03;
        f.rotation.z = (brFr?.z || 0) + Math.sin(el * 4) * 0.02;
      }
    },
    quickWave(el) {
      const s = gb('rightArm'), f = gb('rightForeArm');
      const raiseP = Math.min(el / 0.1, 1);
      const br = baseRot.get(s), brFr = baseRot.get(f);
      // 方向修正：rightArm base=-0.85 + 0.20 = -0.65
      if (s) {
        s.rotation.z = (br?.z || 0) + 0.20 * raiseP + Math.sin(el * 20) * 0.02;
        s.rotation.x = (br?.x || 0) + 0.10 * raiseP + Math.sin(el * 20) * 0.02;
        s.rotation.y = (br?.y || 0) + 0.20 * raiseP;
      }
      if (f) {
        f.rotation.y = (brFr?.y || 0) + 0.30 * raiseP + Math.sin(el * 20) * 0.08;
        f.rotation.x = (brFr?.x || 0) + Math.sin(el * 20) * 0.04;
        f.rotation.z = (brFr?.z || 0) + Math.sin(el * 20) * 0.02;
      }
    }
  };

  // ═══════════════════════════════════════════════════════════════════════
  //  JSON 动作系统（echo-action/v1）—— 声明式骨骼动画
  //  格式规范：docs/action-format-spec.md
  //  所有偏移量叠加在 baseRot(HOME) 之上，与硬编码动作共用同一运行时
  // ═══════════════════════════════════════════════════════════════════════
  const _specs = new Map();       // name → 已注册规格
  const _durations = new Map();   // name → 时长（覆盖 play() 内硬编码表）
  const _contactSpecs = new Map(); // name → 接触目标（元数据，IK 层消费）

  const _easeFn = { ..._easings, linear: t => t };

  const LIMITS = {
    maxOffset: 1.5,      // 单轴偏移上限（弧度）
    maxAmp: 0.5,         // 振荡振幅上限
    minFreq: 0.1, maxFreq: 15,
    minDuration: 0.5, maxDuration: 6.0,
    maxKeys: 64,
  };

  // VRM Humanoid 允许的骨骼名（与 boneMap 的 value 对应）
  const ALLOWED_BONES = new Set([
    'hips', 'spine', 'chest', 'upperChest', 'neck', 'head', 'jaw',
    'leftEye', 'rightEye',
    'leftShoulder', 'leftArm', 'leftForeArm', 'leftHand',
    'rightShoulder', 'rightArm', 'rightForeArm', 'rightHand',
    'leftUpLeg', 'leftLeg', 'leftFoot', 'leftToes',
    'rightUpLeg', 'rightLeg', 'rightFoot', 'rightToes',
    ...['Thumb0', 'Thumb1', 'Thumb2',
        'Index1', 'Index2', 'Index3',
        'Middle1', 'Middle2', 'Middle3',
        'Ring1', 'Ring2', 'Ring3',
        'Little1', 'Little2', 'Little3']
      .flatMap(f => [`left${f}`, `right${f}`]),
  ]);

  const _clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));

  // ═══ 接触目标元数据（contacts）═══
  // offset / handAim / elbow 均使用锚点朝向坐标：[右, 上, 前]，单位为米。
  // "右"分量会按手侧镜像（左手取负），因此左右对称动作只写一份偏移即可。
  const CONTACT_LIMITS = {
    maxOffset: 1.0, maxAim: 2.0, maxOscAmp: 0.2,
    minOscFreq: 0.1, maxOscFreq: 15,
  };
  const CONTACT_ANCHORS = new Set(['head', 'chest']);
  const CONTACT_OSC_AXES = new Set(['right', 'up', 'forward']);
  const HAND_POSES = new Set(['heart', 'point', 'cheek']);

  const _isNum = v => typeof v === 'number' && Number.isFinite(v);
  const _isVec3 = v => Array.isArray(v) && v.length === 3 && v.every(_isNum);
  const _clampVec3 = (v, limit) =>
    [_clamp(v[0], -limit, limit), _clamp(v[1], -limit, limit), _clamp(v[2], -limit, limit)];

  // 校验并补默认值；错误写入 errors，返回 null 表示该条接触不可用
  function _normContact(raw, index, duration, errors) {
    const at = `contacts[${index}]`;
    if (!raw || typeof raw !== 'object' || Array.isArray(raw)) {
      errors.push(`${at}: 必须是对象`);
      return null;
    }
    if (raw.side !== 'left' && raw.side !== 'right') {
      errors.push(`${at}.side 必须为 left 或 right`);
      return null;
    }
    const anchor = raw.anchor ?? 'head';
    if (!CONTACT_ANCHORS.has(anchor)) {
      errors.push(`${at}.anchor 必须为 head 或 chest`);
      return null;
    }
    const offset = raw.offset === undefined ? [0, 0, 0] : raw.offset;
    if (!_isVec3(offset)) {
      errors.push(`${at}.offset 必须是 [右, 上, 前] 三个数字`);
      return null;
    }
    let handAim = null;
    if (raw.handAim !== undefined) {
      if (!_isVec3(raw.handAim)) {
        errors.push(`${at}.handAim 必须是 [右, 上, 前] 三个数字`);
        return null;
      }
      handAim = _clampVec3(raw.handAim, CONTACT_LIMITS.maxAim);
    }
    const elbow = raw.elbow === undefined ? [0.45, 0.55, 0.05] : raw.elbow;
    if (!_isVec3(elbow)) {
      errors.push(`${at}.elbow 必须是 [外, 下, 前] 三个数字`);
      return null;
    }
    let handPose = null;
    if (raw.handPose !== undefined) {
      if (typeof raw.handPose !== 'string' || !HAND_POSES.has(raw.handPose)) {
        errors.push(`${at}.handPose 仅支持: ${Array.from(HAND_POSES).join('/')}`);
        return null;
      }
      handPose = raw.handPose;
    }
    const weight = raw.weight === undefined ? 1 : Number(raw.weight);
    if (!_isNum(weight) || weight < 0 || weight > 1) {
      errors.push(`${at}.weight 需在 0~1`);
      return null;
    }
    let osc = null;
    if (raw.osc !== undefined) {
      const o = raw.osc;
      if (!o || typeof o !== 'object' || !CONTACT_OSC_AXES.has(o.axis)) {
        errors.push(`${at}.osc.axis 必须为 right/up/forward`);
        return null;
      }
      const amp = Number(o.amp ?? 0);
      const freq = Number(o.freq ?? 1);
      const base = Number(o.base ?? 0);
      const start = Number(o.start ?? 0);
      if (!_isNum(amp) || Math.abs(amp) > CONTACT_LIMITS.maxOscAmp) {
        errors.push(`${at}.osc.amp 需在 ±${CONTACT_LIMITS.maxOscAmp} 米内`);
        return null;
      }
      if (!_isNum(freq) || freq < CONTACT_LIMITS.minOscFreq || freq > CONTACT_LIMITS.maxOscFreq) {
        errors.push(`${at}.osc.freq 需在 ${CONTACT_LIMITS.minOscFreq}~${CONTACT_LIMITS.maxOscFreq} Hz`);
        return null;
      }
      if (!_isNum(base) || Math.abs(base) > CONTACT_LIMITS.maxOffset) {
        errors.push(`${at}.osc.base 需在 ±${CONTACT_LIMITS.maxOffset} 米内`);
        return null;
      }
      if (!_isNum(start) || start < 0 || start > duration) {
        errors.push(`${at}.osc.start 需在 0~${duration} 秒`);
        return null;
      }
      osc = { axis: o.axis, amp, freq, base, start };
    }
    return {
      side: raw.side,
      anchor,
      offset: _clampVec3(offset, CONTACT_LIMITS.maxOffset),
      handAim,
      elbow: _clampVec3(elbow, CONTACT_LIMITS.maxOffset),
      handPose,
      weight,
      osc,
    };
  }

  // 解析动作的 contacts 字段；返回 { contacts, errors }
  function _parseContacts(raw, duration) {
    const errors = [];
    if (raw === undefined) return { contacts: null, errors };
    if (!Array.isArray(raw)) {
      errors.push('contacts 必须是数组');
      return { contacts: null, errors };
    }
    const contacts = [];
    raw.forEach((item, i) => {
      const c = _normContact(item, i, duration, errors);
      if (c) contacts.push(c);
    });
    return { contacts, errors };
  }

  // 轨道标准化：支持关键帧数组 / raise-hold-release 简写
  function _normKeys(def, dur) {
    let keys = [];
    if (Array.isArray(def)) {
      keys = def.map(k => ({
        t: _clamp(Number(k.t) || 0, 0, dur),
        v: _clamp(Number(k.v) || 0, -LIMITS.maxOffset, LIMITS.maxOffset),
        ease: (k.ease && _easeFn[k.ease]) ? k.ease : 'linear',
      })).sort((a, b) => a.t - b.t).slice(0, LIMITS.maxKeys);
    } else if (def && typeof def === 'object') {
      const at = _clamp(Number(def.at) || 0, 0, dur);
      const raise = _clamp(Number(def.raise) || 0, -LIMITS.maxOffset, LIMITS.maxOffset);
      const hold = Math.max(0, Number(def.hold) || 0);
      const release = Math.max(0, Number(def.release) || 0);
      const e = (def.ease && _easeFn[def.ease]) ? def.ease : 'ease';
      const t1 = Math.min(at, dur);
      const t2 = Math.min(at + hold, dur);
      const t3 = Math.min(at + hold + release, dur);
      keys = [
        { t: 0, v: 0, ease: 'linear' },
        { t: t1, v: raise, ease: e },
        { t: t2, v: raise, ease: 'linear' },
        { t: t3, v: 0, ease: e },
      ];
    }
    if (!keys.length) keys = [{ t: 0, v: 0, ease: 'linear' }];
    return keys;
  }

  // 关键帧采样
  function _sampleKeys(keys, el) {
    const first = keys[0], last = keys[keys.length - 1];
    if (el <= first.t) return first.v;
    if (el >= last.t) return last.v;
    for (let i = 1; i < keys.length; i++) {
      const a = keys[i - 1], b = keys[i];
      if (el < b.t) {
        const span = (b.t - a.t) || 1;
        const p = (el - a.t) / span;
        const fn = _easeFn[b.ease] || _easeFn.linear;
        return a.v + (b.v - a.v) * fn(p);
      }
    }
    return last.v;
  }

  // 规格 → 逐帧函数 (el) => void
  function _compile(spec) {
    const dur = _clamp(Number(spec.duration) || 1.8, LIMITS.minDuration, LIMITS.maxDuration);
    const tracks = new Map();   // boneName → { x:{keys,osc}, y:..., z:... }
    for (const [boneName, axes] of Object.entries(spec.bones || {})) {
      if (!ALLOWED_BONES.has(boneName) || !axes || typeof axes !== 'object') continue;
      for (const [key, def] of Object.entries(axes)) {
        let axis = null, isOsc = false;
        if (/^[xyz]$/.test(key)) axis = key;
        else if (/^[xyz]_osc$/.test(key)) { axis = key[0]; isOsc = true; }
        if (!axis) continue;
        let node = tracks.get(boneName);
        if (!node) { node = {}; tracks.set(boneName, node); }
        if (!node[axis]) node[axis] = {};
        if (isOsc) {
          node[axis].osc = {
            freq: _clamp(Number(def.freq) || 2, LIMITS.minFreq, LIMITS.maxFreq),
            amp: _clamp(Number(def.amp) || 0, -LIMITS.maxAmp, LIMITS.maxAmp),
            phase: Number(def.phase) || 0,
          };
        } else {
          node[axis].keys = _normKeys(def, dur);
        }
      }
    }
    const list = Array.from(tracks.entries());

    return function (el) {
      for (const [boneName, axes] of list) {
        const bone = gb(boneName);
        if (!bone) continue;
        const br = baseRot.get(bone);
        for (const axis of ['x', 'y', 'z']) {
          const tr = axes[axis];
          if (!tr) continue;
          let off = 0;
          if (tr.keys) off += _sampleKeys(tr.keys, el);
          if (tr.osc) off += Math.sin(el * tr.osc.freq * Math.PI * 2 + tr.osc.phase) * tr.osc.amp;
          bone.rotation[axis] = (br ? br[axis] : 0) + off;
        }
      }
    };
  }

  // 校验 + 注册
  function registerAction(spec, opts = {}) {
    const errors = [];
    if (!spec || typeof spec !== 'object') {
      return { ok: false, errors: ['规格不是对象'] };
    }
    if (spec.format && spec.format !== 'echo-action/v1') {
      errors.push(`不支持的格式版本: ${spec.format}`);
    }
    if (!spec.name || !/^[a-z][a-z0-9_]{1,31}$/.test(spec.name)) {
      errors.push('name 必须为 2~32 位小写字母/数字/下划线');
    }
    if (!spec.bones || typeof spec.bones !== 'object' || !Object.keys(spec.bones).length) {
      errors.push('bones 缺失或为空');
    } else {
      for (const [b, axes] of Object.entries(spec.bones)) {
        if (!ALLOWED_BONES.has(b)) errors.push(`未知骨骼: ${b}`);
        else if (!axes || typeof axes !== 'object') errors.push(`骨骼 ${b} 轨道非对象`);
      }
    }
    if (spec.duration !== undefined) {
      const d = Number(spec.duration);
      if (!(d >= LIMITS.minDuration && d <= LIMITS.maxDuration)) {
        errors.push(`duration 需在 ${LIMITS.minDuration}~${LIMITS.maxDuration} 秒`);
      }
    }
    const dur = _clamp(Number(spec.duration) || 1.8, LIMITS.minDuration, LIMITS.maxDuration);
    const contactResult = _parseContacts(spec.contacts, dur);
    errors.push(...contactResult.errors);
    if (errors.length) return { ok: false, errors };

    const name = spec.name;
    if (actions[name] && !opts.override) {
      return { ok: false, errors: [`动作 ${name} 已存在`] };
    }

    const fn = _compile(spec);
    const tr = spec.transition || {};
    actions[name] = fn;
    _durations.set(name, dur);
    _actionConfig[name] = {
      transIn: _clamp(Number(tr.transIn) || 0.25, 0, 1),
      transOut: _clamp(Number(tr.transOut) || 0.35, 0, 1),
      ease: (tr.ease && _easeFn[tr.ease]) ? tr.ease : 'ease',
      layerDelay: _clamp(Number(tr.layerDelay) || 1.0, 0, 3),
    };
    _specs.set(name, { ...spec, duration: dur });
    if (contactResult.contacts && contactResult.contacts.length) {
      _contactSpecs.set(name, contactResult.contacts);
    } else {
      _contactSpecs.delete(name);
    }
    return { ok: true, errors: [], name };
  }

  function listActions() {
    const out = [];
    _specs.forEach((s, name) => out.push({
      name, label: s.label || name, description: s.description || '',
      duration: s.duration, keywords: s.keywords || [], moods: s.moods || [],
      source: s.source || '', priority: s.priority || 1,
    }));
    return out;
  }

  function unregisterAction(name) {
    if (!_specs.has(name)) return false;
    delete actions[name];
    _durations.delete(name);
    _contactSpecs.delete(name);
    delete _actionConfig[name];
    _specs.delete(name);
    return true;
  }

  // ═══ 接触类动作：两骨骼手臂 IK ═══
  // 目标点相对头部/胸部骨骼计算，避免不同模型比例下手落在错误位置。
  const _ikUp = new THREE.Vector3(0, 1, 0);
  let _faceSign = null;

  function calibrateFaceSign() {
    if (!bones.head || !model) return;
    const q = bones.head.getWorldQuaternion(new THREE.Quaternion());
    const axis = new THREE.Vector3(0, 0, 1).applyQuaternion(q);
    const headPos = bones.head.getWorldPosition(new THREE.Vector3());
    const camDir = cam.position.clone().sub(headPos);
    camDir.y = 0;
    _faceSign = axis.dot(camDir) >= 0 ? 1 : -1;
  }

  // 锚点朝向坐标：F=面朝方向（水平），R=观察者右侧，U=世界上方
  function _contactFrame(anchorName) {
    const anchor = anchorName === 'chest'
      ? (bones.chest || bones.spine || bones.head)
      : (bones.head || bones.chest);
    if (!anchor) return null;
    const q = anchor.getWorldQuaternion(new THREE.Quaternion());
    const f = new THREE.Vector3(0, 0, _faceSign).applyQuaternion(q);
    f.y = 0;
    if (f.lengthSq() < 1e-6) f.set(0, 0, -1);
    f.normalize();
    const r = new THREE.Vector3().crossVectors(f, _ikUp).normalize();
    return {
      pos: anchor.getWorldPosition(new THREE.Vector3()),
      f, r, u: _ikUp,
    };
  }

  function _contactSideSign(side) { return side === 'right' ? 1 : -1; }

  // [右, 上, 前] 元数据 → 世界坐标；"右"分量按手侧镜像
  function _contactTarget(c, frame, el) {
    const sign = _contactSideSign(c.side);
    const target = frame.pos.clone()
      .addScaledVector(frame.r, c.offset[0] * sign)
      .addScaledVector(frame.u, c.offset[1])
      .addScaledVector(frame.f, c.offset[2]);
    if (c.osc) {
      const phase = Math.max(0, el - c.osc.start);
      const value = c.osc.base + c.osc.amp * Math.abs(Math.sin(phase * Math.PI * c.osc.freq));
      if (c.osc.axis === 'right') target.addScaledVector(frame.r, value * sign);
      else if (c.osc.axis === 'up') target.addScaledVector(frame.u, value);
      else target.addScaledVector(frame.f, value);
    }
    return target;
  }

  // [外, 下, 前] 相对肩部的肘部极向
  function _contactPole(c, frame, shoulder) {
    const sign = _contactSideSign(c.side);
    return shoulder.clone()
      .addScaledVector(frame.r, c.elbow[0] * sign)
      .addScaledVector(frame.u, -c.elbow[1])
      .addScaledVector(frame.f, c.elbow[2]);
  }

  function _contactHandDir(c, frame) {
    const sign = _contactSideSign(c.side);
    return frame.r.clone().multiplyScalar(c.handAim[0] * sign)
      .addScaledVector(frame.u, c.handAim[1])
      .addScaledVector(frame.f, c.handAim[2]);
  }

  // 把骨骼的局部 +Y（或实际子骨骼方向）转向目标方向
  function aimBone(bone, child, dirWorld, strength) {
    if (!bone || !child) return;
    const localDir = child.position.clone();
    if (localDir.lengthSq() < 1e-8) return;
    localDir.normalize();
    const parentInv = bone.parent.getWorldQuaternion(new THREE.Quaternion()).invert();
    const v = dirWorld.clone().normalize().applyQuaternion(parentInv);
    const solved = new THREE.Quaternion().setFromUnitVectors(localDir, v);
    if (strength >= 1) bone.quaternion.copy(solved);
    else bone.quaternion.slerp(solved, Math.max(0, strength));
  }

  // 两骨骼解析 IK：肩固定，解出肘部位置，再分别对准上臂与前臂
  function solveArmIK(side, target, poleWorld, strength) {
    const upper = bones[side + 'Arm'];
    const fore = bones[side + 'ForeArm'];
    const hand = bones[side + 'Hand'];
    if (!upper || !fore) return;
    model.updateMatrixWorld(true);
    const S = upper.getWorldPosition(new THREE.Vector3());
    const E = fore.getWorldPosition(new THREE.Vector3());
    const W = (hand || fore).getWorldPosition(new THREE.Vector3());
    const L1 = S.distanceTo(E);
    const L2 = E.distanceTo(W);
    if (L1 < 1e-4 || L2 < 1e-4) return;
    const toT = target.clone().sub(S);
    let d = toT.length();
    if (d < 1e-5) return;
    d = Math.min(Math.max(d, Math.abs(L1 - L2) + 1e-3), L1 + L2 - 1e-3);
    const axis = toT.clone().normalize();
    const a = (L1 * L1 - L2 * L2 + d * d) / (2 * d);
    const h = Math.sqrt(Math.max(L1 * L1 - a * a, 0));
    const perp = poleWorld.clone().sub(S);
    perp.addScaledVector(axis, -perp.dot(axis));
    if (perp.lengthSq() < 1e-6) perp.set(0, -1, 0);
    perp.normalize();
    const elbow = S.clone().addScaledVector(axis, a).addScaledVector(perp, h);

    aimBone(upper, fore, elbow.clone().sub(S), strength);
    model.updateMatrixWorld(true);
    const E2 = fore.getWorldPosition(new THREE.Vector3());
    aimBone(fore, hand || fore, target.clone().sub(E2), strength);
    model.updateMatrixWorld(true);
  }

  // 消费动作的 contacts 元数据；返回实际求解的接触数
  function applyContactIK(name, el, strength) {
    if (!model || !bones.head) return 0;
    if (_faceSign === null) calibrateFaceSign();
    const contacts = _contactSpecs.get(name);
    if (!contacts || !contacts.length) return 0;
    const frames = new Map();
    let applied = 0;
    for (const c of contacts) {
      const w = strength * c.weight;
      if (w <= 0) continue;
      const upper = bones[c.side + 'Arm'];
      if (!upper) continue;
      let frame = frames.get(c.anchor);
      if (!frame) {
        frame = _contactFrame(c.anchor);
        if (frame) frames.set(c.anchor, frame);
      }
      if (!frame) continue;
      const shoulder = upper.getWorldPosition(new THREE.Vector3());
      solveArmIK(c.side, _contactTarget(c, frame, el), _contactPole(c, frame, shoulder), w);
      // 手掌朝向：避免掌心朝外像挥手
      if (c.handAim) {
        const hand = bones[c.side + 'Hand'];
        const finger = currentVRM?.humanoid?.getNormalizedBoneNode?.(c.side + 'MiddleProximal');
        if (hand && finger) {
          const dir = _contactHandDir(c, frame);
          if (dir.lengthSq() > 1e-8) aimBone(hand, finger, dir, w);
        }
      }
      if (c.handPose) applyHandPose(c.handPose, c.side, w);
      model.updateMatrixWorld(true);
      applied++;
    }
    return applied;
  }

  // 比心的手指姿态：中/无名/小指蜷起，食指内弯、拇指内收
  function poseHeartFingers(side, strength) {
    const sign = side === 'right' ? -1 : 1;
    const add = (key, axis, value) => {
      const b = bones[key];
      if (b) b.rotation[axis] += value * sign * strength;
    };
    for (const f of ['Middle', 'Ring', 'Little']) {
      add(side + f + '1', 'y', 1.15);
      add(side + f + '2', 'y', 0.95);
      add(side + f + '3', 'y', 0.60);
    }
    add(side + 'Index1', 'z', 0.28);
    add(side + 'Index1', 'y', 0.10);
    add(side + 'Thumb1', 'y', 0.85);
    add(side + 'Thumb2', 'y', 0.55);
  }

  // 指向：食指伸直，其余三指蜷起，拇指内收
  function posePointFingers(side, strength) {
    const sign = side === 'right' ? -1 : 1;
    const add = (key, axis, value) => {
      const b = bones[key];
      if (b) b.rotation[axis] += value * sign * strength;
    };
    for (const f of ['Middle', 'Ring', 'Little']) {
      add(side + f + '1', 'y', 1.15);
      add(side + f + '2', 'y', 0.95);
      add(side + f + '3', 'y', 0.60);
    }
    add(side + 'Thumb1', 'y', 0.55);
    add(side + 'Thumb2', 'y', 0.35);
  }

  // 贴脸：手指虚握，掌根贴住脸颊
  function poseCheekFingers(side, strength) {
    const sign = side === 'right' ? -1 : 1;
    const add = (key, axis, value) => {
      const b = bones[key];
      if (b) b.rotation[axis] += value * sign * strength;
    };
    for (const f of ['Middle', 'Ring', 'Little']) {
      add(side + f + '1', 'y', 0.55);
      add(side + f + '2', 'y', 0.45);
      add(side + f + '3', 'y', 0.25);
    }
    add(side + 'Index1', 'z', 0.12);
    add(side + 'Index1', 'y', 0.05);
    add(side + 'Thumb1', 'y', 0.35);
    add(side + 'Thumb2', 'y', 0.25);
  }

  // 手型预设
  function applyHandPose(pose, side, strength) {
    if (pose === 'heart') poseHeartFingers(side, strength);
    else if (pose === 'point') posePointFingers(side, strength);
    else if (pose === 'cheek') poseCheekFingers(side, strength);
  }

  function update(t) {
    if (!current) return;
    const el = t - startTime;
    
    // 动作结束，开始返回过渡
    if (el >= duration) {
      // 保存结束姿态
      capturePrevPose();
      // 重置骨骼到基准姿态
      resetBones();
      // 启动"返回过渡"：从动作结束姿态过渡回基准姿态
      _transitioning = true;
      _transStartTime = t;
      const cfg = _actionConfig[current];
      _transDuration = cfg?.transOut ?? 0.35;
      _transEase = _easings[cfg?.ease ?? 'ease'];
      _transitionFromAction = current;
      _transitionMode = 'out';
      current = null;
      window._mimicBlocked = false;   // 仲裁：动作结束，模仿恢复
      _currentPriority = null;  // 清优先级，让低 P 源下次能触发
      AnimationPresets._currentName = null;
      return;
    }
    
    // 先重置到基准姿态（确保叠加正确）
    resetBones();
    
    // 计算动作
    const fn = actions[current];
    if (fn) fn(el, duration);
    
    // 入场过渡：从之前姿态平滑过渡到当前动作
    if (_transitioning && _transitionMode === 'in') {
      const transEl = t - _transStartTime;
      const transProgress = Math.min(transEl / _transDuration, 1);
      
      if (transProgress >= 1) {
        _transitioning = false;
      } else {
        // 对每根骨骼做分层插值
        for (const [boneName, bone] of Object.entries(bones)) {
          if (!bone || !bone.rotation) continue;
          const prevRot = _prevPose.get(boneName);
          if (!prevRot) continue;
          
          const layerProg = getLayerProgress(boneName, transProgress, current);
          const easedProg = _transEase(layerProg);
          
          // 欧拉角插值（用最短路径）
          bone.rotation.x = prevRot.x + (bone.rotation.x - prevRot.x) * easedProg;
          bone.rotation.y = prevRot.y + (bone.rotation.y - prevRot.y) * easedProg;
          bone.rotation.z = prevRot.z + (bone.rotation.z - prevRot.z) * easedProg;
        }
      }
    }
  }

  // IK 层入口：由 BodyController 在碰撞修正之后调用
  function solveContacts(t, weight = 1) {
    if (!current) return null;
    const el = t - startTime;
    const trans = (_transitioning && _transitionMode === 'in')
      ? Math.min(1, Math.max(0, _transEase(Math.min((t - _transStartTime) / Math.max(_transDuration, 1e-3), 1))))
      : 1;
    const strength = trans * Math.max(0, Math.min(1, weight));
    if (strength <= 0) return null;
    const applied = applyContactIK(current, el, strength);
    return applied ? { action: current, applied, strength } : null;
  }

  function resetBones() { baseRot.forEach((rot, b) => b.rotation.copy(rot)); }

  function play(name, opts = {}) {
    if (!actions[name] || !model || placeholder) return;
    
    // 数字优先级与分层权重取较大值：确保 action(4) > speech(3) > emotion(2)，
    // 避免关键词动作和句子手势同为 3 时互相抢占。
    let priority = opts.priority ?? _specs.get(name)?.priority ?? 1;
    const layerWeight = window.BodyController && window.BodyController.layerWeight;
    if (opts.layer && typeof layerWeight === 'function') {
      priority = Math.max(priority, layerWeight(opts.layer));
    }
    const source = opts.source ?? _specs.get(name)?.source ?? 'camera';
    
    // ══════ 冲突仲裁层 ══════
    // 冷却检查：每个 source 独立 1.2s 冷却，防止同一源刷屏
    const now = clock.getElapsedTime();
    if ((_actionCooldowns[source] || 0) > now) {
      console.log('[Action] blocked by cooldown:', name, 'source=' + source);
      return;
    }
    
    // 抢占规则：
    // 1. 当前没在播 → 直接播
    // 2. 新 P > 当前 P → 抢占（摄像头 P1 可被对话 P2 覆盖）
    // 3. 同 P 但新动作 != 当前动作 → 允许（情绪变了换动作）
    // 4. 同 P 同动作或新 P ≤ 当前 P → 忽略
    if (current) {
      const samePrioSameAction = (_currentPriority === priority) && (current === name);
      const newLower = priority < _currentPriority;
      if (samePrioSameAction || newLower) {
        return;
      }
    }
    
    // 通过检查 → 设置冷却 + 优先级记录
    _actionCooldowns[source] = now + 1.2;
    _currentPriority = priority;
    
    // 保存当前姿态作为过渡起点
    capturePrevPose();
    
    // 保存基准姿态（动作会在基准上叠加）
    saveBase();
    
    current = name;
    window._mimicBlocked = true;   // 仲裁：动作系统抢占模仿
    startTime = clock.getElapsedTime();
    duration = _durations.get(name)
      || ({ clap: 2, cheer: 2, hello: 1.5, hardWave: 1.2, whisperWave: 1.8, quickWave: 0.8,
            nod: 0.9, shake: 1.0, tilt_head: 1.4, think: 2.2, shy: 2.2 }[name] || 1.8);
    
    // 配置入场过渡
    const cfg = _actionConfig[name];
    _transitioning = true;
    _transStartTime = startTime;
    _transDuration = cfg?.transIn ?? 0.25;
    _transEase = _easings[cfg?.ease ?? 'ease'];
    _transitionMode = 'in';
    _transitionFromAction = null;
    
    AnimationPresets._currentName = name;
    setTimeout(() => { /* duration handled in update */ }, duration * 1000);
  }

  // 出场过渡更新（在 AnimationPresets.update 之后调用，处理返回基准姿态的过渡）
  function updateOutTransition(t) {
    if (!_transitioning || _transitionMode !== 'out') return;
    
    const transEl = t - _transStartTime;
    const transProgress = Math.min(transEl / _transDuration, 1);
    
    if (transProgress >= 1) {
      _transitioning = false;
      return;
    }
    
    // 从 _prevPose（动作结束姿态）插值到当前骨骼姿态（基准姿态）
    const easedProg = _transEase(transProgress);
    const actionName = _transitionFromAction || 'wave';
    
    for (const [boneName, bone] of Object.entries(bones)) {
      if (!bone || !bone.rotation) continue;
      const fromRot = _prevPose.get(boneName);
      if (!fromRot) continue;
      
      // 反向分层：头先回，身体后回（和入场一样的分层逻辑）
      const layerProg = getLayerProgress(boneName, transProgress, actionName);
      const layerEased = _transEase(layerProg);
      
      // 从动作姿态插值回基准姿态
      bone.rotation.x = fromRot.x + (bone.rotation.x - fromRot.x) * layerEased;
      bone.rotation.y = fromRot.y + (bone.rotation.y - fromRot.y) * layerEased;
      bone.rotation.z = fromRot.z + (bone.rotation.z - fromRot.z) * layerEased;
    }
  }

  // 代码动作的接触元数据：与 JSON contacts 共用同一 schema
  const _BUILTIN_CONTACTS = {
    think: {
      duration: 2.2,
      contacts: [{
        side: 'right', anchor: 'head',
        offset: [0.01, -0.025, 0.10],
        handAim: [0.15, 1, 0.15],
      }],
    },
    clap: {
      duration: 2.0,
      contacts: [
        {
          side: 'right', anchor: 'chest',
          offset: [0.01, 0.10, 0.30],
          handAim: [0, 1, 0.35],
          elbow: [0.15, 0.95, 0.02],
          osc: { axis: 'right', amp: 0.06, freq: 5, start: 0.35 },
        },
        {
          side: 'left', anchor: 'chest',
          offset: [0.01, 0.10, 0.30],
          handAim: [0, 1, 0.35],
          elbow: [0.15, 0.95, 0.02],
          osc: { axis: 'right', amp: 0.06, freq: 5, start: 0.35 },
        },
      ],
    },
    shy: {
      duration: 2.2,
      contacts: [{
        side: 'right', anchor: 'head',
        offset: [0.075, -0.02, 0.075],
        handAim: [-0.2, 1, 0.1],
        elbow: [0.55, 0.75, 0.10],
        handPose: 'cheek',
      }],
    },
  };
  for (const [name, def] of Object.entries(_BUILTIN_CONTACTS)) {
    const builtin = _parseContacts(def.contacts, def.duration);
    if (builtin.errors.length) {
      console.warn('[echo-action] 内置接触元数据无效', name, builtin.errors);
    } else if (builtin.contacts && builtin.contacts.length) {
      _contactSpecs.set(name, builtin.contacts);
    }
  }

  return { 
    update, 
    play, 
    updateOutTransition,
    solveContacts,
    hasContacts: name => _contactSpecs.has(name),
    isTransitioning: () => _transitioning,
    // JSON 动作系统
    registerAction,
    unregisterAction,
    listActions,
    hasAction: name => !!actions[name],
  };
})();
// ═══ 具身控制：分层仲裁入口（P3.1）═══
// 旧的 window.playAction / echoActions.play / 双击互动都从这里进入，
// 每帧的身体推进也只保留 BodyController.update 一个入口。
// 纯头部动作：不应把 arms 标记为占用，否则说话手势/意图层会被无谓压制
const _HEAD_ONLY_ACTIONS = new Set(['nod', 'shake', 'tilt_head']);
BodyController.init({
  update(t) {
    PoseSystem.apply(t);
    if (window.Proprioception) window.Proprioception.applyIntent(t);  // P3.3 高层姿态意图
    AnimationPresets.update(t);
    AnimationPresets.updateOutTransition(t);
    IdleActions.update(t);         // 待机随机小动作
    IdleLife.apply(t);             // 持续生命层：呼吸/重心/说话节拍/聆听姿态
    if (window.BodyIntent) window.BodyIntent.update(t);   // 意图层：有理由、有时机地选择动作
    if (window.Proprioception) window.Proprioception.tick(t);         // P3.3 限位 + 100ms 状态采样
  },
  // 物理后处理：自碰撞偏移累积（必须在动作写入之后）
  physics() {
    if (currentVRM) _updateCollisionOffset();
  },
  // IK 层：在碰撞修正之后解 contacts 目标，权重由 BodyController 仲裁
  solveIK(t, weight) {
    return AnimationPresets.solveContacts(t, weight);
  },
  request(name, opts) {
    return AnimationPresets.play(name, opts);
  },
  current: () => AnimationPresets._currentName,   // P3.5 抢占/释放判定用
  owners: {
    // 头部目前由“动作 > 摄像头交互 > 呼吸微摆”决定，供注视层（3.2）接管时查询
    head: () => {
      if (_faceCamEnabled && _faceCamActive) return 'interaction';
      return AnimationPresets._currentName ? 'action' : 'reflex';
    },
    arms: () => {
      const cur = AnimationPresets._currentName;
      return cur && !_HEAD_ONLY_ACTIONS.has(cur) ? 'action' : 'base';
    },
    // 手部链由接触 IK 层接管（动作声明了 contacts 时）
    hands: () => {
      const cur = AnimationPresets._currentName;
      if (!cur) return 'base';
      return AnimationPresets.hasContacts(cur) ? 'ik' : 'action';
    },
    mouth: () => (vI > 0.12 ? 'speech' : 'base'),
  },
});
window.playAction = (name, opts) => BodyController.request(name, opts);

// ═══ 本体感觉（P3.3）：关节限位、姿态意图、状态回传 ═══
// bones 会在模型加载时被整体重建，所以传 getter 而不是快照
if (window.Proprioception) {
  window.Proprioception.init({ getBones: () => bones });
  console.log('[Proprioception] ready — stats() 可查询关节角/手部坐标/碰撞状态');
}

// ═══ P3.4 说话手势：按句子语气在语音开始时对齐 ═══
// chat.js 在每句音频真正开始播放时调用，触发点就是句子的起点。
const SPEECH_GESTURE_COOLDOWN = 3.5;   // 两句手势至少隔这么久，避免"手舞足蹈"
let _lastSpeechGesture = 0;

// 全局头部手势闸门：说话手势 / 对话动作 / 意图层共用，避免不同来源连续点头歪头。
// weight 越大越优先：高权重可覆盖低权重，低权重在高权重冷却期内让位。
const _headGesture = { at: 0, weight: 0, name: '' };
window.headGestureGate = (name, gapMs = 5000, weight = 1) => {
  if (!/^(nod|shake|tilt_head)$/.test(name)) return true;
  const now = performance.now();
  if (now - _headGesture.at < gapMs && weight <= _headGesture.weight) return false;
  _headGesture.at = now;
  _headGesture.weight = weight;
  _headGesture.name = name;
  return true;
};

function _speechGestureFor(text) {
  const s = String(text || '');
  if (!s) return null;
  if (/[?？]/.test(s)) return 'tilt_head';        // 疑问 → 歪头
  if (/^(不行|不要|不是|没有|别|才不)/.test(s)) return 'shake';   // 句首否定 → 轻轻摇头
  if (/[!！]|哈哈|太好了|真的呀/.test(s)) return 'nod'; // 强调 → 点头
  if (s.length > 18 && /[，,]/.test(s)) return 'nod';   // 长句换气处
  return null;
}

window.onSpeechSentence = (text) => {
  const name = _speechGestureFor(text);
  if (!name) return false;
  const now = performance.now() / 1000;
  if (now - _lastSpeechGesture < SPEECH_GESTURE_COOLDOWN) return false;
  // 已有主动动作在播时不打断（说话手势属 speech 层，低于 action）
  if (BodyController.owner('arms') !== 'base') return false;
  // 与对话动作/意图层共用头部手势闸门，优先级高于意图层
  if (window.headGestureGate && !window.headGestureGate(name, 4500, 2)) return false;
  _lastSpeechGesture = now;
  BodyController.request(name, { layer: 'speech', priority: 3, source: 'speech' });
  return true;
};

// ========== JSON 动作热加载（echo-action/v1） ==========
// 扫描 /assets/actions/manifest.json，逐个读取、校验、注册
async function loadActionSpecs() {
  const BASE = '/assets/actions/';
  let manifest = null;
  try {
    const res = await fetch(BASE + 'manifest.json', { cache: 'no-store' });
    if (!res.ok) return { ok: false, reason: `manifest HTTP ${res.status}`, loaded: 0 };
    manifest = await res.json();
  } catch (e) {
    return { ok: false, reason: `manifest 读取失败: ${e && e.message}`, loaded: 0 };
  }

  const names = Array.isArray(manifest) ? manifest
    : Array.isArray(manifest?.actions) ? manifest.actions
    : [];
  let loaded = 0;
  const failed = [];

  for (const item of names) {
    const name = typeof item === 'string' ? item : item?.name;
    if (!name) continue;
    try {
      const r = await fetch(`${BASE}${name}.json`, { cache: 'no-store' });
      if (!r.ok) { failed.push(`${name}: HTTP ${r.status}`); continue; }
      const spec = await r.json();
      const result = AnimationPresets.registerAction(spec, { override: item?.override === true });
      if (!result.ok) {
        failed.push(`${name}: ${result.errors.join('; ')}`);
        console.warn('[echo-action] 注册失败', name, result.errors);
      } else {
        loaded++;
        console.log(`[echo-action] 已注册 ${name} (${spec.label || ''}) ${result.name}`);
      }
    } catch (e) {
      failed.push(`${name}: ${e && e.message}`);
      console.warn('[echo-action] 读取失败', name, e && e.message);
    }
  }
  if (loaded) console.log(`[echo-action] 共加载 ${loaded} 个 JSON 动作`);
  return { ok: loaded > 0, loaded, failed };
}

window.echoActions = {
  reload: loadActionSpecs,
  register: (spec, opts) => AnimationPresets.registerAction(spec, opts),
  unregister: name => AnimationPresets.unregisterAction(name),
  list: () => AnimationPresets.listActions(),
  play: (name, opts) => BodyController.request(name, Object.assign({ layer: 'interaction', source: 'echo-action' }, opts)),
  // 保存到后端 + 本地热注册（磁盘为权威，注册覆盖本地同名）
  async install(spec, opts = {}) {
    const res = await fetch('/api/actions', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ spec, override: opts.override === true }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      const detail = data.detail;
      return { ok: false, errors: Array.isArray(detail) ? detail : [detail || `HTTP ${res.status}`] };
    }
    const saved = data.action || spec;
    const reg = AnimationPresets.registerAction(saved, { override: true });
    return { ok: reg.ok, errors: reg.errors, name: saved.name };
  },
  async remove(name) {
    const res = await fetch(`/api/actions/${name}`, { method: 'DELETE' });
    if (!res.ok) return { ok: false, errors: [`HTTP ${res.status}`] };
    AnimationPresets.unregisterAction(name);
    return { ok: true };
  },
  // 让她学一个新动作：检索 → LLM 生成 → 校验 → 落盘 → 本地热注册
  async learn(description, opts = {}) {
    const res = await fetch('/api/actions/learn', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        description,
        name: opts.name || null,
        search: opts.search !== false,
        override: opts.override === true,
        preview: opts.preview === true,
        sid: opts.sid || 'default',
      }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      const d = data.detail;
      return { ok: false, errors: Array.isArray(d) ? d : [d || `HTTP ${res.status}`] };
    }
    if (data.saved && data.spec) {
      AnimationPresets.registerAction(data.spec, { override: true });
    }
    return data;
  },
};

loadActionSpecs();

// ========== 2. 表情系统 (ExpressionSystem) ==========
const ExpressionSystem = (() => {
  let blinkTimer = 0, nextBlink = 2 + Math.random() * 3;
  let blinking = false, blinkStart = 0;
  const BLINK_DUR = 0.15;
  let morphMeshes = [];
  let currentMoodExpr = 'neutral', exprBlend = 0, lastExprFn = null;

  function findMorphMeshFn() {
    if (!model) return;
    morphMeshes = [];
    model.traverse(n => { if (n.isMesh && n.morphTargetDictionary && Object.keys(n.morphTargetDictionary).length) morphMeshes.push(n); });
    if (morphMeshes.length) console.log('Morph meshes:', morphMeshes.length, '|', morphMeshes.map(m => m.name).join(','), '|', Object.keys(morphMeshes[0].morphTargetDictionary).length, 'targets');
  }

  // 应用到所有含该目标的网格; 支持ARKit左右成对命名(mouthSmile -> mouthSmileLeft/Right)
  const usedMorphs = new Set();
  function setMorph(name, val) {
    usedMorphs.add(name);
    for (const mesh of morphMeshes) {
      const d = mesh.morphTargetDictionary;
      if (d[name] !== undefined) { mesh.morphTargetInfluences[d[name]] = val; continue; }
      const l = d[name + 'Left'], r = d[name + 'Right'];
      if (l !== undefined) mesh.morphTargetInfluences[l] = val;
      if (r !== undefined) mesh.morphTargetInfluences[r] = val;
    }
  }

  const moodExprs = {
    happy: v => { setMorph('mouthSmile', v * 0.7); setMorph('browInnerUp', v * 0.25); setMorph('eyeSquint', v * 0.3); },
    sad: v => { setMorph('browDown', v * 0.45); setMorph('browInnerUp', v * 0.35); setMorph('mouthFrown', v * 0.4); setMorph('eyeSquint', v * 0.25); },
    thinking: v => { setMorph('browInnerUp', v * 0.4); setMorph('eyeSquint', v * 0.2); setMorph('mouthPucker', v * 0.15); },
    embarrassed: v => { setMorph('browDown', v * 0.3); setMorph('mouthSmile', v * 0.3); setMorph('eyeSquint', v * 0.4); },
    angry: v => { setMorph('browDown', v * 0.6); setMorph('mouthPress', v * 0.3); setMorph('noseSneer', v * 0.25); },
    fearful: v => { setMorph('eyeWide', v * 0.5); setMorph('browInnerUp', v * 0.5); setMorph('mouthShrugLower', v * 0.3); },
    surprised: v => { setMorph('eyeWide', v * 0.6); setMorph('browInnerUp', v * 0.4); setMorph('jawOpen', v * 0.2); },
    affectionate: v => { setMorph('mouthSmile', v * 0.6); setMorph('eyeSquint', v * 0.45); },
    calm: v => { setMorph('mouthSmile', v * 0.2); },
    cheerful: v => { setMorph('mouthSmile', v * 0.7); setMorph('eyeSquint', v * 0.35); setMorph('browInnerUp', v * 0.2); }
  };

  function setMoodExpr(m) {
    currentMoodExpr = moodExprs[m] ? m : 'neutral';
    exprBlend = moodExprs[m] ? 1 : 0;
    if (moodExprs[m]) lastExprFn = moodExprs[m];
  }

  function triggerExpression(name) {
    currentMoodExpr = moodExprs[name] ? name : 'neutral';
    exprBlend = 1;
    if (moodExprs[name]) lastExprFn = moodExprs[name];
    setTimeout(() => { currentMoodExpr = 'neutral'; }, 3000);
  }

  function update(t, dt) {
    if (!model || placeholder) return;
    // 眨眼
    blinkTimer += dt;
    if (!blinking && blinkTimer >= nextBlink) {
      blinking = true; blinkStart = t; blinkTimer = 0;
      nextBlink = 2 + Math.random() * 3;
    }
    if (blinking) {
      const bp = t - blinkStart;
      if (bp < BLINK_DUR) {
        const c = Math.sin(bp / BLINK_DUR * Math.PI);
        if (bones.leftEye) bones.leftEye.scale.y = 1 - c * 0.8;
        if (bones.rightEye) bones.rightEye.scale.y = 1 - c * 0.8;
      } else {
        blinking = false;
        if (bones.leftEye) bones.leftEye.scale.y = 1;
        if (bones.rightEye) bones.rightEye.scale.y = 1;
      }
    }
    // 清零历史morph避免表情切换残影(jawOpen由主循环口型单独管理), 再应用当前表情
    for (const k of usedMorphs) if (k !== 'jawOpen') setMorph(k, 0);
    // 情绪表情（morphTargets 优先，骨骼为辅）; 中性态继续套用上个表情函数使其平滑归零
    const fn = moodExprs[currentMoodExpr] || (currentMoodExpr === 'neutral' && lastExprFn ? lastExprFn : null);
    if (fn) fn(exprBlend);
    // 骨骼辅助(模型无morph targets时这是唯一可见表情通道, 幅度需肉眼可辨)
    if (bones.head && exprBlend > 0.01) {
      const off = currentMoodExpr === 'sad' ? 0.2 : currentMoodExpr === 'embarrassed' ? 0.22 : currentMoodExpr === 'happy' ? -0.05 : 0;
      const zz = currentMoodExpr === 'thinking' ? 0.2 : currentMoodExpr === 'embarrassed' ? 0.18 : currentMoodExpr === 'happy' ? 0.14 : 0;
      const yy = currentMoodExpr === 'thinking' ? 0.15 : 0;
      bones.head.rotation.x += off * exprBlend;
      bones.head.rotation.z += zz * exprBlend;
      bones.head.rotation.y += yy * exprBlend;
    }
    if (bones.spine && exprBlend > 0.01) {
      if (currentMoodExpr === 'sad') bones.spine.rotation.x += 0.1 * exprBlend;        // 垂头丧气
      if (currentMoodExpr === 'happy') bones.spine.rotation.x -= 0.05 * exprBlend;     // 挺胸
    }
    // 表情衰减(中性态按上个表情函数渐归零, 避免冻结)
    if (currentMoodExpr === 'neutral') {
      exprBlend *= 0.95;
      if (exprBlend < 0.01) lastExprFn = null;
    }
  }

  // 跟随 mood
  const origSetMood = window.setMood;
  window.setMood = m => { origSetMood(m); setMoodExpr(m); };

  return {
    update, trigger: triggerExpression, findMorphMesh: findMorphMeshFn, setMorph,
    debug: () => ({
      n: morphMeshes.length,
      names: morphMeshes.map(m => m.name),
      cur: currentMoodExpr, blend: +exprBlend.toFixed(3)
    }),
    probe: key => morphMeshes.map(m => {
      const d = m.morphTargetDictionary, f = m.morphTargetInfluences;
      if (d[key] !== undefined) return { mesh: m.name, [key]: +f[d[key]].toFixed(3) };
      const l = d[key + 'Left'], r = d[key + 'Right'];
      return { mesh: m.name, [key]: l !== undefined ? ((+f[l] + +f[r]) / 2).toFixed(3) : null };
    })
  };
})();
window.setExpression = name => ExpressionSystem.trigger(name);
window.__exprDebug = ExpressionSystem.debug;
window.__rescanMorph = () => { cacheBones(); ExpressionSystem.findMorphMesh(); return ExpressionSystem.debug(); };
window.__morphProbe = ExpressionSystem.probe;
window.__morphSet = ExpressionSystem.setMorph;
// 朝向探针: 牙齿(脸部前沿)相对头部中心的Z偏移, 正值=面向相机
window.__faceDir = () => {
  if (!model) return null;
  model.updateMatrixWorld(true);
  let head = null, teeth = null;
  model.traverse(n => {
    if (!n.isMesh) return;
    if (n.name === 'Wolf3D_Head') head = n;
    if (n.name === 'Wolf3D_Teeth') teeth = n;
  });
  if (!head || !teeth) return 'no-head-teeth';
  const c = n => new THREE.Box3().setFromObject(n).getCenter(new THREE.Vector3());
  return +(c(teeth).z - c(head).z).toFixed(3);
};
// 人物在屏幕上的占比(3D包围盒投影)
window.__screenBBox = () => {
  if (!model) return null;
  model.updateMatrixWorld(true);
  const box = new THREE.Box3().setFromObject(model);
  const pts = [];
  for (const x of [box.min.x, box.max.x]) for (const y of [box.min.y, box.max.y]) for (const z of [box.min.z, box.max.z])
    pts.push(new THREE.Vector3(x, y, z).project(cam));
  const xs = pts.map(p => p.x), ys = pts.map(p => p.y);
  return { wPct: +((Math.max(...xs) - Math.min(...xs)) * 100).toFixed(1), hPct: +((Math.max(...ys) - Math.min(...ys)) * 100).toFixed(1), boxW: +box.getSize(new THREE.Vector3()).x.toFixed(2), boxH: +box.getSize(new THREE.Vector3()).y.toFixed(2), fov: cam.fov, aspect: +cam.aspect.toFixed(2), camDist: +cam.position.distanceTo(tgt).toFixed(2), camPos: cam.position.toArray().map(v => +v.toFixed(2)), boxMin: box.min.toArray().map(v => +v.toFixed(2)), boxMax: box.max.toArray().map(v => +v.toFixed(2)) };
};

// ========== 3. 换装换色系统 (ColorCustomizer) ==========
const ColorCustomizer = (() => {
  const PRESETS = {
    hair:  [
      // 自然系
      '#1a1a2e', '#2c1810', '#4a3728', '#8B4513', '#c4a882', '#d4a574',
      // 浅色系
      '#e8d5b7', '#f4e4bc', '#f5deb3',
      // 潮流色
      '#ff6b9d', '#a855f7', '#60a5fa', '#4ade80', '#e5e7eb'
    ],
    cloth: [
      // 基础色
      '#1a1a2e', '#2d2d3d', '#c4a882', '#e8d5b7',
      // 冷暖对比
      '#dc5050', '#f97316', '#fbbf24', '#4a6fa5', '#5b7553', '#8b5e83',
      // 潮流色
      '#ec4899', '#a855f7', '#06b6d4', '#84cc16', '#f43f5e'
    ],
    skin:  [
      '#ffe4c4', '#ffdab9', '#f5d0a9', '#e8b88a',
      '#d4a574', '#c49a6c', '#a67c52', '#8d6e4c', '#6b4f3a', '#4a3728'
    ]
  };
  const KWS = {
    hair:  ['hair'],
    cloth: ['outfit', 'cloth', 'clothing', 'shirt', 'pant', 'shoe', 'wear', 'atlas', 'jacket', 'coat', 'dress', 'skirt'],
    skin:  ['body', 'skin', 'face', 'eyebrow', 'nose', 'teeth', 'eye', 'tongue']
  };
  let matMap = { hair: [], cloth: [], skin: [] };
  let origColors = { hair: null, cloth: null, skin: null }; // 每个模型的原始色

  /** 获取材质的当前主色（兼容 ShaderMaterial 和 MeshStandardMaterial） */
  function getMatColor(m) {
    if (m.uniforms?.diffuse?.value?.getHexString) return '#' + m.uniforms.diffuse.value.getHexString();
    if (m.color?.getHexString) return '#' + m.color.getHexString();
    return null;
  }

  /** 给材质染色（同时处理 ShaderMaterial uniforms 和 MeshStandardMaterial.color） */
  function paintMat(m, hex) {
    try {
      // ShaderMaterial (three-vrm 卡通渲染) — 改 uniforms.diffuse
      if (m.uniforms?.diffuse?.value) {
        m.uniforms.diffuse.value.set(hex);
        // 轮廓线也跟着变（让 Outline 不突兀）
        if (m.uniforms.outlineColorFactor?.value) {
          // 加深一点作为轮廓
          const c = new THREE.Color(hex);
          c.multiplyScalar(0.35);
          m.uniforms.outlineColorFactor.value.copy(c);
        }
        // 阴影色也跟着变（稍微深一点）
        if (m.uniforms.shadeColorFactor?.value) {
          const c = new THREE.Color(hex);
          c.multiplyScalar(0.72);
          m.uniforms.shadeColorFactor.value.copy(c);
        }
        m.needsUpdate = true;
      } else if (m.color) {
        // MeshStandardMaterial / MeshBasicMaterial
        m.color.set(hex);
      }
    } catch(e) { /* ignore */ }
  }

  function init() {
    if (!model) return;
    matMap = { hair: [], cloth: [], skin: [] };
    origColors = { hair: null, cloth: null, skin: null };
    model.traverse(n => {
      if (!n.isMesh || !n.material) return;
      const mats = Array.isArray(n.material) ? n.material : [n.material];
      for (const m of mats) {
        if (matMap.hair.includes(m) || matMap.cloth.includes(m) || matMap.skin.includes(m)) continue;
        const nm = (n.name + ' ' + (m.name || '')).toLowerCase();
        if (KWS.hair.some(k => nm.includes(k))) matMap.hair.push(m);
        else if (KWS.skin.some(k => nm.includes(k))) matMap.skin.push(m);
        else if (KWS.cloth.some(k => nm.includes(k))) matMap.cloth.push(m);
        else matMap.skin.push(m); // 兜底归为 skin（五官/杂项）
      }
    });
    // 保存原始色
    for (const cat of ['hair', 'cloth', 'skin']) {
      if (matMap[cat].length > 0) {
        origColors[cat] = getMatColor(matMap[cat][0]);
      }
    }
    buildUI();
    // 恢复保存的颜色
    const saved = JSON.parse(localStorage.getItem('eoh_colors') || 'null');
    if (saved) for (const cat of ['hair', 'cloth', 'skin']) if (saved[cat]) setColor(cat, saved[cat]);
  }

  function resetColors() {
    for (const cat of ['hair', 'cloth', 'skin']) {
      if (origColors[cat]) matMap[cat].forEach(m => paintMat(m, origColors[cat]));
    }
    localStorage.removeItem('eoh_colors');
    buildUI();
  }

  function setColor(cat, color) {
    matMap[cat].forEach(m => paintMat(m, color));
    const saved = JSON.parse(localStorage.getItem('eoh_colors') || '{}');
    saved[cat] = color;
    localStorage.setItem('eoh_colors', JSON.stringify(saved));
  }

  function buildUI() {
    [{ k: 'hair', id: 'hairColors' }, { k: 'cloth', id: 'clothColors' }, { k: 'skin', id: 'skinColors' }].forEach(({ k, id }) => {
      const el = document.getElementById(id);
      if (!el) return;
      el.innerHTML = '';
      // 原始色按钮
      if (origColors[k]) {
        const os = document.createElement('div');
        os.className = 'sp-swatch sp-orig'; os.style.background = origColors[k];
        os.title = '原始色';
        os.style.border = '2px dashed rgba(255,255,255,0.5)';
        os.onclick = () => { setColor(k, origColors[k]); el.querySelectorAll('.sp-swatch').forEach(x => x.classList.remove('active')); os.classList.add('active'); };
        el.appendChild(os);
      }
      PRESETS[k].forEach(c => {
        const s = document.createElement('div');
        s.className = 'sp-swatch'; s.style.background = c;
        s.onclick = () => { setColor(k, c); el.querySelectorAll('.sp-swatch').forEach(x => x.classList.remove('active')); s.classList.add('active'); };
        el.appendChild(s);
      });
      const inp = document.createElement('input');
      inp.type = 'color'; inp.className = 'sp-custom'; inp.value = PRESETS[k][1];
      inp.oninput = () => { setColor(k, inp.value); el.querySelectorAll('.sp-swatch').forEach(x => x.classList.remove('active')); };
      el.appendChild(inp);
    });
  }

  window.resetAvatarColors = () => resetColors();

  return { init };
})();

// ColorCustomizer.init() will be called from loadAvatar — buildUI checks for element existence

// ========== 4. 多姿态系统 (PoseSystem) ==========
const PoseSystem = (() => {
  let current = 'stand';
  // 当前偏移（每帧平滑）
  const off = {
    hips:        { rx: 0, ry: 0, rz: 0, px: 0, py: 0, pz: 0 },
    spine:       { rx: 0, ry: 0, rz: 0 },
    chest:       { rx: 0, ry: 0, rz: 0 },
    head:        { rx: 0, ry: 0, rz: 0 },
    leftUpLeg:   { rx: 0, ry: 0, rz: 0 },
    rightUpLeg:  { rx: 0, ry: 0, rz: 0 },
    leftLeg:     { rx: 0, ry: 0, rz: 0 },
    rightLeg:    { rx: 0, ry: 0, rz: 0 },
    leftArm:     { rx: 0, ry: 0, rz: 0 },
    rightArm:    { rx: 0, ry: 0, rz: 0 },
    leftForeArm: { rx: 0, ry: 0, rz: 0 },
    rightForeArm:{ rx: 0, ry: 0, rz: 0 }
  };
  let target = null; // 目标偏移

  const poseData = {
    stand: null, // 全零
    sit: {
      hips:      { rx: 0.9, ry: 0, rz: 0, px: 0, py: -0.45, pz: 0.05 },
      spine:     { rx: -0.1, ry: 0, rz: 0 },
      chest:     { rx: -0.05, ry: 0, rz: 0 },
      leftUpLeg: { rx: -1.6, ry: 0, rz: 0.05 },
      rightUpLeg:{ rx: -1.6, ry: 0, rz: -0.05 },
      leftLeg:   { rx: 1.6, ry: 0, rz: 0 },
      rightLeg:  { rx: 1.6, ry: 0, rz: 0 }
    },
    lean: {
      hips:      { rx: 0.05, ry: 0.08, rz: 0.1, px: -0.05, py: 0, pz: 0.02 },
      spine:     { rx: -0.08, ry: 0, rz: 0.05 },
      chest:     { rx: -0.05, ry: 0.05, rz: 0.08 },
      leftArm:   { rx: 0, ry: 0, rz: 0.15 },
      rightArm:  { rx: 0, ry: 0, rz: -0.15 },
      rightUpLeg:{ rx: 0.02, ry: 0, rz: -0.05 }
    },
    against: {
      // 靠墙 — 重心后移，身体微向后靠
      hips:      { rx: -0.08, ry: 0, rz: 0, px: 0, py: 0, pz: -0.08 },
      spine:     { rx: -0.12, ry: 0, rz: 0 },
      chest:     { rx: -0.06, ry: 0, rz: 0 },
      leftArm:   { rx: 0.05, ry: 0, rz: 0.08 },
      rightArm:  { rx: 0.05, ry: 0, rz: -0.08 },
      head:      { rx: 0.05, ry: 0, rz: 0 }
    },
    akimbo: {
      // 叉腰 — 肘部外撑，自信站姿
      hips:      { rx: -0.02, ry: 0, rz: 0, px: 0, py: 0.02, pz: 0 },
      spine:     { rx: -0.04, ry: 0, rz: 0 },
      chest:     { rx: -0.02, ry: 0, rz: 0 },
      leftArm:   { rx: 0.35, ry: 0.1, rz: 0.35 },
      rightArm:  { rx: 0.35, ry: -0.1, rz: -0.35 },
      leftUpLeg: { rx: 0, ry: 0, rz: 0.08 },
      rightUpLeg:{ rx: 0, ry: 0, rz: -0.08 }
    },
    shy: {
      // 害羞 — 身体微缩，头低下，手臂前收
      hips:      { rx: 0.06, ry: 0, rz: 0, px: 0, py: -0.02, pz: 0 },
      spine:     { rx: 0.12, ry: 0, rz: 0 },
      chest:     { rx: 0.06, ry: 0, rz: 0 },
      head:      { rx: 0.22, ry: 0, rz: 0.04 },
      leftArm:   { rx: -0.3, ry: 0.15, rz: 0.15 },
      rightArm:  { rx: -0.3, ry: -0.15, rz: -0.15 },
      leftForeArm:{ rx: 0.35, ry: 0, rz: 0 },
      rightForeArm:{ rx: 0.35, ry: 0, rz: 0 }
    }
  };

  // 创建零偏移
  for (const k of Object.keys(off)) poseData.stand = poseData.stand || {};
  poseData.stand = JSON.parse(JSON.stringify(off));

  function setPose(name) {
    if (!poseData[name] || name === current) return;
    current = name;
    target = poseData[name];
    document.querySelectorAll('.sp-pose-btn').forEach(b => b.classList.toggle('active', b.dataset.pose === name));
  }

  function apply(t) {
    const speed = 3; // lerp 速度
    for (const boneName of Object.keys(off)) {
      const b = bones[boneName];
      if (!b) continue;
      const cur = off[boneName];
      const tgt = target ? (target[boneName] || cur) : cur;
      // 位置偏移
      if ('px' in tgt) {
        b.position.x += (tgt.px - cur.px) * speed * 0.016;
        b.position.y += (tgt.py - cur.py) * speed * 0.016;
        b.position.z += (tgt.pz - cur.pz) * speed * 0.016;
        cur.px += (tgt.px - cur.px) * speed * 0.016;
        cur.py += (tgt.py - cur.py) * speed * 0.016;
        cur.pz += (tgt.pz - cur.pz) * speed * 0.016;
      }
      // 旋转偏移（叠加到 idle 值上）
      b.rotation.x += (tgt.rx - cur.rx) * speed * 0.016;
      b.rotation.y += (tgt.ry - cur.ry) * speed * 0.016;
      b.rotation.z += (tgt.rz - cur.rz) * speed * 0.016;
      cur.rx += (tgt.rx - cur.rx) * speed * 0.016;
      cur.ry += (tgt.ry - cur.ry) * speed * 0.016;
      cur.rz += (tgt.rz - cur.rz) * speed * 0.016;
    }
  }

  return { apply, setPose };
})();
window.setPose = name => PoseSystem.setPose(name);

// 姿态按钮事件
document.querySelectorAll('.sp-pose-btn').forEach(b => {
  b.addEventListener('click', () => PoseSystem.setPose(b.dataset.pose));
});

// ========== 5. 待机随机小动作 (IdleActions) ==========
const IdleActions = (() => {
  let nextIdle = 5, currentIdle = null, idleStart = 0, idleDur = 0;

  const poses = {
    lookSide: (el, p) => {
      const h = bones.head; if (!h) return;
      h.rotation.y += Math.sin(el * 3) * p * 0.12;
      h.rotation.z += Math.sin(el * 2) * p * 0.04;
    },
    tiltHead: (el, p) => {
      const h = bones.head, nk = bones.neck;
      if (h) { h.rotation.z += p * 0.08; h.rotation.x += p * 0.04; }
      if (nk) nk.rotation.z += p * 0.04;
    },
    stretchArms: (el, p) => {
      const ra = bones.rightArm, la = bones.leftArm, ch = bones.chest;
      if (ch) ch.rotation.x += p * 0.04;
      if (ra) { ra.rotation.z -= p * 0.25; ra.rotation.x -= p * 0.15; }
      if (la) { la.rotation.z += p * 0.15; la.rotation.x -= p * 0.08; }
    },
    subtleSway: (el, p) => {
      const hb = bones.hips, sp = bones.spine;
      // 只用旋转表达重心摇摆：位置偏移在非 VRM 模型上不会被 humanoid 重置，会逐帧累积
      if (hb) { hb.rotation.z += Math.sin(el * 2.5) * p * 0.018; hb.rotation.y += Math.sin(el * 2) * p * 0.015; }
      if (sp) sp.rotation.z += Math.cos(el * 3) * p * 0.02;
    }
  };

  const names = Object.keys(poses);
  const HEAD_POSES = new Set(['lookSide', 'tiltHead']);   // 会写头/颈的待机动作

  function update(t) {
    if (vI > 0.12 || AnimationPresets._currentName || !model || placeholder) {
      currentIdle = null; nextIdle = t + 3; return;
    }
    // 头部被摄像头镜像或动作占用时：停掉头部小动作，只保留躯干类待机
    const headFree = !window.BodyController || window.BodyController.owner('head') === 'reflex';
    if (!headFree && currentIdle && HEAD_POSES.has(currentIdle)) {
      currentIdle = null; nextIdle = t + 2;
    }
    if (!currentIdle && t >= nextIdle) {
      const pool = headFree ? names : names.filter(n => !HEAD_POSES.has(n));
      currentIdle = pool[Math.floor(Math.random() * pool.length)];
      idleStart = t; idleDur = 1.5 + Math.random() * 2;
    }
    if (currentIdle) {
      const el = t - idleStart;
      if (el >= idleDur) { currentIdle = null; nextIdle = t + 3 + Math.random() * 8; }
      else {
        const half = idleDur / 2;
        const p = el < half ? el / half : 1 - (el - half) / half;
        poses[currentIdle](el, p);
      }
    } else nextIdle = Math.max(nextIdle, t);
  }

  return { update };
})();

// ========== 5.5 持续生命层 (IdleLife) ==========
// 待机与说话时都保持连续的小幅动作，避免"站桩"；只叠加到当前空闲的部件。
const IdleLife = (() => {
  let prevT = 0;
  let talkBlend = 0;
  let listenBlend = 0;
  let listenTarget = 0;
  let talkPhase = 0;

  // 三个不可公度频率叠加，避免明显的循环节拍感
  const drift = (t, a, b, c) =>
    Math.sin(t * a) * 0.62 + Math.sin(t * b + 1.7) * 0.28 + Math.sin(t * c + 4.1) * 0.10;

  function apply(t) {
    if (!model || placeholder) return;
    const dt = Math.min(Math.max(t - prevT, 0.001), 0.05);
    prevT = t;

    const action = AnimationPresets._currentName;
    const armsFree = !action && (!window.BodyController || BodyController.owner('arms') === 'base');
    const headFree = !action && (!window.BodyController || BodyController.owner('head') === 'reflex');
    const speaking = vI > 0.06;

    talkBlend += ((speaking ? 1 : 0) - talkBlend) * Math.min(1, dt * 4);
    listenBlend += (listenTarget - listenBlend) * Math.min(1, dt * 3);

    // 呼吸：胸/肩缓慢起伏，说话与聆听时略强
    const breathAmp = 0.006 + 0.004 * talkBlend + 0.003 * listenBlend;
    const breath = Math.sin(t * (1.25 + vI * 0.4)) * breathAmp;
    if (bones.chest) bones.chest.rotation.x += breath;
    if (bones.spine) bones.spine.rotation.x += breath * 0.55;
    if (bones.leftShoulder) bones.leftShoulder.rotation.z -= breath * 0.4;
    if (bones.rightShoulder) bones.rightShoulder.rotation.z += breath * 0.4;

    // 重心：极慢的左右转移（髋部转动，脊柱反向补偿保持稳定）
    const shift = drift(t * 0.38, 0.23, 0.14, 0.071) * (0.010 + 0.004 * listenBlend);
    if (bones.hips) bones.hips.rotation.z += shift;
    if (bones.spine) bones.spine.rotation.z -= shift * 0.7;

    // 垂手时的自然惯性摆动
    if (armsFree) {
      const sway = drift(t * 0.55, 0.37, 0.21, 0.089) * 0.016;
      if (bones.leftArm) bones.leftArm.rotation.z += sway;
      if (bones.rightArm) bones.rightArm.rotation.z -= sway;
      if (bones.leftForeArm) bones.leftForeArm.rotation.x += Math.sin(t * 0.83 + 0.6) * 0.010;
      if (bones.rightForeArm) bones.rightForeArm.rotation.x += Math.sin(t * 0.77 + 2.1) * 0.010;
      if (bones.leftHand) bones.leftHand.rotation.z += Math.sin(t * 0.61 + 1.2) * 0.008;
      if (bones.rightHand) bones.rightHand.rotation.z += Math.sin(t * 0.57 + 3.0) * 0.008;
    }

    // 头部微动：不抢占注视、预设动作与摄像头
    if (headFree && bones.head) {
      bones.head.rotation.z += drift(t * 0.5, 0.31, 0.13, 0.057) * 0.011;
      bones.head.rotation.x += drift(t * 0.42, 0.27, 0.19, 0.083) * 0.007;
    }

    // 聆听：微微前倾 + 歪头，表示"在听"
    if (listenBlend > 0.01) {
      if (bones.chest) bones.chest.rotation.x += 0.012 * listenBlend;
      if (headFree && bones.head) {
        bones.head.rotation.z += 0.028 * listenBlend;
        bones.head.rotation.x += 0.010 * listenBlend;
      }
      if (bones.neck) bones.neck.rotation.z += 0.010 * listenBlend;
    }

    // 说话节拍：头部轻点、躯干起伏、右手小幅打拍（仅在部件空闲时）
    if (talkBlend > 0.01) {
      talkPhase += dt * (2.4 + vI * 3.2);
      const beat = Math.sin(talkPhase);
      const gate = talkBlend * (0.45 + 0.55 * Math.min(1, vI * 1.6));
      if (headFree && bones.head) bones.head.rotation.x += beat * 0.010 * gate;
      if (bones.chest) bones.chest.rotation.x += Math.sin(talkPhase * 0.5) * 0.006 * gate;
      if (armsFree && bones.rightForeArm) {
        const tap = Math.max(0, beat);
        bones.rightForeArm.rotation.x += tap * 0.045 * gate;
        bones.rightForeArm.rotation.y += tap * 0.025 * gate;
      }
      if (armsFree && bones.rightArm) bones.rightArm.rotation.x += Math.max(0, beat) * 0.015 * gate;
    }
  }

  return {
    apply,
    setListening(on) { listenTarget = on ? 1 : 0; },
  };
})();
window.setListeningPose = on => IdleLife.setListening(!!on);

// ═══ 6. 3D 场景状态浮标 ═══
// Update a CSS status overlay on top of the 3D view
const StatusOverlay = (() => {
  let el = null;
  let currentVS = 'idle', currentSub = '';

  function ensure() {
    if (el) return;
    el = document.createElement('div');
    el.id = 'scene-status';
    el.style.cssText = `
      position:absolute;top:12px;left:50%;transform:translateX(-50%);z-index:10;
      padding:6px 16px;border-radius:20px;font-size:0.72rem;font-weight:500;
      letter-spacing:0.03em;pointer-events:none;
      background:rgba(20,20,28,0.85);border:1px solid rgba(255,255,255,0.08);
      color:var(--text-secondary);backdrop-filter:blur(8px);
      transition:all 0.35s cubic-bezier(0.16,1,0.3,1);
      opacity:0;
    `;
    const panel = document.getElementById('scene3d-panel');
    if (panel) panel.appendChild(el);
  }

  function set(vs, sub) {
    currentVS = vs; currentSub = sub;
    ensure();
    if (!el) return;
    const cfg = {
      idle:       { text: '✦',           color: 'rgba(196,168,130,0.6)' },
      listening:  { text: '聆听中',        color: 'var(--info)' },
      thinking:   { text: '思考中',        color: 'var(--purple)' },
      speaking:   { text: '她在说',        color: 'var(--accent)' },
      off:        { text: '已静音',        color: 'var(--text-tertiary)' }
    };
    const c = cfg[vs] || cfg.idle;
    el.textContent = c.text;
    el.style.color = c.color;
    el.style.opacity = vs === 'idle' ? '0' : '1';
    el.style.fontWeight = vs === 'idle' ? '300' : '500';
  }

  return { set, ensure };
})();

// Hook into existing setVS to mirror on 3D overlay
const _origSetVS = window.setVS;
window.setVS = (vs, sub) => {
  if (_origSetVS) _origSetVS(vs, sub);
  StatusOverlay.set(vs, sub);
};

// ═══ 7. 点击角色互动 ═══
ren.domElement.style.cursor = 'pointer';
ren.domElement.addEventListener('dblclick', () => {
  // Only on double-click (single click = orbit rotate)
  const actions = ['wave', 'nod', 'shake', 'clap'];
  const pick = actions[Math.floor(Math.random() * actions.length)];
  BodyController.request(pick, { layer: 'interaction', source: 'click' });
});

// Click nameplate to show the character's display name
window.updateNameplate = (n) => {
  const el = document.getElementById('dn');
  if (el) {
    el.textContent = n || '';
    // Re-trigger fade animation
    el.style.animation = 'none';
    el.offsetHeight; // force reflow
    el.style.animation = 'fadeIn 1s ease forwards';
    el.style.opacity = n ? '1' : '0';
  }
};
window.setAvatarUrl = (url) => {
  window.switchAvatar(url);
  // Update setup UI nameplate
  const el = document.getElementById('dn');
  if (el) window.updateNameplate(herName || '');
};

// ═══ 8. 粒子共鸣场 — setMood 联动 ═══
// 包装 setMood，让情绪变化同时驱动粒子共鸣场
const _prevSetMoodForResonance = window.setMood;
window.setMood = m => {
  _prevSetMoodForResonance(m);
  setResonanceMood(m);
};
window.setResonanceMood = setResonanceMood;

// ═══ 粒子角色切换 ═══
window.toggleParticleMode = () => {
  _particleMode = !_particleMode;
  if (particleChar) particleChar.setMode(_particleMode);
  // 诊断：暴露当前状态到 window，方便运行时检查
  window.__particleDebug = {
    mode: _particleMode,
    charExists: !!particleChar,
    coreVisible: !!particleChar?.corePoints?.visible,
    glowVisible: !!particleChar?.glowPoints?.visible,
    transition: particleChar?.transition,
    transitionTarget: particleChar?.transitionTarget,
    // 原始网格可见性抽样
    originalMeshSample: (() => {
      if (!particleChar?.skinnedMesh) return 'no skinnedMesh';
      const root = particleChar.skinnedMesh;
      const samples = [];
      root.parent?.traverse?.(o => {
        if (o.isMesh && samples.length < 5) samples.push({ name: o.name || o.type, visible: o.visible });
      });
      return samples;
    })(),
  };
  console.log('[Particle Debug]', JSON.stringify(window.__particleDebug));
  return _particleMode;
};
window.setParticleMode = (on) => {
  _particleMode = !!on;
  if (particleChar) particleChar.setMode(_particleMode);
};
window.isParticleMode = () => _particleMode;

// 临时诊断：对比模型与粒子的世界包围盒、平均颜色
window.__particleMetrics = () => {
  const out = {};
  const sm = particleChar?.skinnedMesh || particleChar?.staticMesh;
  out.particleKind = particleChar?._isStatic ? 'static' : 'skinned';
  if (sm) {
    out.sampledMeshName = sm.name || sm.type;
    const g = sm.geometry;
    g.computeBoundingBox();
    const pb = particleChar.geometry;
    pb.computeBoundingBox();
    const pm = sm.matrixWorld;
    out.sampledWorldBox = {
      min: pb.boundingBox.min.clone().applyMatrix4(pm).toArray().map(v => +v.toFixed(3)),
      max: pb.boundingBox.max.clone().applyMatrix4(pm).toArray().map(v => +v.toFixed(3)),
    };
    out.sampledGeoBox = {
      min: g.boundingBox.min.toArray().map(v => +v.toFixed(3)),
      max: g.boundingBox.max.toArray().map(v => +v.toFixed(3)),
    };
  }
  if (model) {
    const mb = new THREE.Box3().setFromObject(model);
    out.modelWorldBox = {
      min: mb.min.toArray().map(v => +v.toFixed(3)),
      max: mb.max.toArray().map(v => +v.toFixed(3)),
    };
    const meshes = [];
    model.traverse(o => {
      if (o.isSkinnedMesh || o.isMesh) {
        const b = new THREE.Box3().setFromObject(o);
        meshes.push({
          name: o.name || o.type, skinned: !!o.isSkinnedMesh, visible: o.visible,
          min: b.min.toArray().map(v => +v.toFixed(2)), max: b.max.toArray().map(v => +v.toFixed(2)),
        });
      }
    });
    out.meshCount = meshes.length;
    out.meshes = meshes.slice(0, 6);
  }
  if (particleChar?.geometry) {
    const ca = particleChar.geometry.attributes.aColor;
    let r = 0, g2 = 0, b2 = 0;
    for (let i = 0; i < ca.count; i++) { r += ca.array[i*3]; g2 += ca.array[i*3+1]; b2 += ca.array[i*3+2]; }
    out.avgParticleColor = [r/ca.count, g2/ca.count, b2/ca.count].map(v => +v.toFixed(3));
    out.camPos = cam.position.toArray().map(v => +v.toFixed(2));
    out.coreUniforms = {
      disperse: particleChar.coreMaterial?.uniforms?.uDisperse?.value,
      size: particleChar.coreMaterial?.uniforms?.uParticleSize?.value,
      mood: particleChar.coreMaterial?.uniforms?.uMoodIntensity?.value,
    };
  }
  return JSON.stringify(out);
};

// 临时诊断：列出所有网格与骨骼共享情况
window.__meshStats = () => {
  const skels = {};
  const list = [];
  if (model) {
    model.traverse(o => {
      if (!o.isSkinnedMesh) return;
      const sk = o.skeleton;
      if (!skels[sk.uuid]) skels[sk.uuid] = { bones: sk.bones.length, meshes: 0 };
      skels[sk.uuid].meshes++;
      const g = o.geometry;
      list.push({
        name: o.name || o.type,
        tris: g.index ? Math.round(g.index.count / 3) : 0,
        verts: g.attributes.position.count,
        uv: !!g.attributes.uv,
        vcol: !!g.attributes.color,
        map: !!o.material?.map,
        skel: sk.uuid.slice(0, 6),
      });
    });
  }
  list.sort((a, b) => b.tris - a.tris);
  return JSON.stringify({ total: list.length, skels, top: list.slice(0, 10) });
};

// ═══ 9. 技能激活可视化 ═══
// 当她调用某个技能时，触发对应的视觉效果
let _activeSkill = null;
let _skillEffectTime = 0;
let _prevSkillConfig = null;     // 上一个技能的配置（用于过渡）
let _transitionProgress = 1;     // 过渡进度 0→1
let _transitionDuration = 1.2;   // 过渡时长（秒）
let _skillChain = [];            // 技能链（多技能协作时的步骤列表）
let _skillChainIndex = -1;       // 当前执行到第几步

const SKILL_VISUAL_CONFIG = {
  researcher: {
    mood: 'thinking',
    resonanceMood: 'thinking',
    particleColor: new THREE.Color(0x8899bb),  // 思考蓝
    glowIntensity: 1.5,
    particleSpeed: 1.8,
    animation: 'search',
    icon: '🔍',
  },
  writer: {
    mood: 'happy',
    resonanceMood: 'creative',
    particleColor: new THREE.Color(0xddbb88),  // 温暖金
    glowIntensity: 1.6,
    particleSpeed: 1.5,
    animation: 'spiral',
    icon: '✍️',
  },
  default: {
    mood: 'thinking',
    resonanceMood: 'neutral',
    particleColor: new THREE.Color(0xc4a882),
    glowIntensity: 1.2,
    particleSpeed: 1.3,
    animation: 'pulse',
    icon: '✨',
  },
};

/**
 * 激活/取消技能可视化效果
 * @param {string} skillName 技能名
 * @param {boolean} active 是否激活
 */
function setSkillActive(skillName, active) {
  if (active) {
    const prevSkill = _activeSkill;
    const prevConfig = _activeSkill
      ? (SKILL_VISUAL_CONFIG[_activeSkill] || SKILL_VISUAL_CONFIG.default)
      : null;

    _activeSkill = skillName;
    _skillEffectTime = 0;

    const config = SKILL_VISUAL_CONFIG[skillName] || SKILL_VISUAL_CONFIG.default;

    // 如果有上一个技能，启动过渡动画
    if (prevSkill && prevSkill !== skillName && prevConfig) {
      _prevSkillConfig = prevConfig;
      _transitionProgress = 0;
      console.log(`[Skill] 🔄 技能过渡: ${prevSkill} → ${skillName}`);
    } else {
      _transitionProgress = 1;  // 直接到目标状态
    }

    // 设置情绪（带过渡）
    if (config.mood && window.setMood) {
      window.setMood(config.mood, _transitionDuration);
    }

    // 共鸣场
    if (config.resonanceMood) {
      setResonanceMood(config.resonanceMood, _transitionDuration);
    }

    // 粒子角色（如果在粒子模式下）
    if (particleChar) {
      // 颜色和强度会在 update 中做过渡
      particleChar.setMoodIntensity?.(config.glowIntensity || 1, _transitionDuration);
      if (config.particleColor) {
        particleChar.setMoodColor?.(config.particleColor, _transitionDuration);
      }
    }

    console.log(`[Skill] ✨ 激活技能可视化: ${skillName}`);
  } else {
    const deactivatedSkill = _activeSkill;
    _activeSkill = null;

    // 启动淡出过渡
    if (deactivatedSkill) {
      _prevSkillConfig = SKILL_VISUAL_CONFIG[deactivatedSkill] || SKILL_VISUAL_CONFIG.default;
      _transitionProgress = 0;
      // 目标是 default 的中性状态
      const config = SKILL_VISUAL_CONFIG.default;

      if (particleChar) {
        particleChar.setMoodIntensity?.(0, _transitionDuration);
        particleChar.setMoodColor?.(config.particleColor, _transitionDuration);
      }
      setResonanceMood('neutral', _transitionDuration);
    }

    // 清空技能链
    _skillChain = [];
    _skillChainIndex = -1;

    console.log(`[Skill] ✨ 技能可视化结束: ${deactivatedSkill}`);
  }
}

/**
 * 设置技能链（多技能协作时显示执行进度）
 * @param {Array} steps 步骤数组 [{id, skill, description}]
 * @param {number} currentIndex 当前执行到第几步
 */
function setSkillChain(steps, currentIndex) {
  _skillChain = steps || [];
  _skillChainIndex = currentIndex ?? -1;

  // 如果有新步骤，激活对应技能的可视化
  if (currentIndex >= 0 && currentIndex < _skillChain.length) {
    const step = _skillChain[currentIndex];
    if (step && step.skill && step.skill !== _activeSkill) {
      setSkillActive(step.skill, true);
    }
  }
}

/**
 * 获取当前技能链状态（用于UI显示）
 */
function getSkillChainState() {
  return {
    steps: _skillChain,
    currentIndex: _skillChainIndex,
    activeSkill: _activeSkill,
  };
}

window.setSkillActive = setSkillActive;
window.getActiveSkill = () => _activeSkill;
window.setSkillChain = setSkillChain;
window.getSkillChainState = getSkillChainState;

// ═══ 粒子鼠标斥力交互 ═══
const _raycaster = new THREE.Raycaster();
const _mouseNdc = new THREE.Vector2();
const _mouseHitPoint = new THREE.Vector3();

function updateMouseRepulsion(e) {
  if (!particleChar || !model) return;
  const rect = ren.domElement.getBoundingClientRect();
  _mouseNdc.x = ((e.clientX - rect.left) / rect.width) * 2 - 1;
  _mouseNdc.y = -((e.clientY - rect.top) / rect.height) * 2 + 1;
  _raycaster.setFromCamera(_mouseNdc, cam);

  // 收集可 raycast 的 mesh
  const targets = [];
  model.traverse(n => {
    if (n.isMesh) targets.push(n);
  });
  if (targets.length === 0) {
    particleChar.setMouseWorld(_mouseHitPoint, false);
    return;
  }

  const hits = _raycaster.intersectObjects(targets, false);
  if (hits.length > 0) {
    // 命中了模型，用命中点作为斥力中心
    _mouseHitPoint.copy(hits[0].point);
    // 沿法线方向稍微抬一点，避免粒子被推到模型内部
    if (hits[0].face && hits[0].face.normal) {
      const n = hits[0].face.normal.clone();
      n.transformDirection(hits[0].object.matrixWorld);
      _mouseHitPoint.add(n.multiplyScalar(0.05));
    }
    particleChar.setMouseWorld(_mouseHitPoint, true);
  } else {
    // 没命中，斥力消失
    particleChar.setMouseWorld(_mouseHitPoint, false);
  }
}

// 鼠标离开 canvas 时关闭斥力
ren.domElement.addEventListener('mouseleave', () => {
  md = false;
  if (particleChar) particleChar.setMouseWorld(_mouseHitPoint, false);
});

// ═════════════════════════════════════════════════════════
// 📡 BroadcastChannel 桥：聊天情绪 → 3D 角色互动联动
//
// chat.js / pet.html 已经在 BroadcastChannel('echo-of-her') 上发消息
// payload: { text, mood, fromHer }
// 这里让 3D 粒子角色也接收到：
//   1. mood → particleChar.setMood(mood) 改颜色/强度/驱散
//   2. fromHer=true → 追加一次小脉冲（她说完话，粒子微微散开再收）
//   3. 同时支持 window.postMessage 作为单页 fallback
// ═════════════════════════════════════════════════════════
(function _initEchoChannelBridge() {
  const MOOD_REMAP = {
    'happy': 'happy', 'cheerful': 'happy', 'joyful': 'happy',
    'sad': 'sad', 'unhappy': 'sad', 'depressed': 'sad',
    'angry': 'angry', 'mad': 'angry',
    'thinking': 'thinking', 'confused': 'thinking',
    'affectionate': 'affectionate', 'loving': 'affectionate',
    'embarrassed': 'embarrassed', 'shy': 'embarrassed',
    'scared': 'fearful', 'fearful': 'fearful', 'anxious': 'fearful',
    'excited': 'excited', 'surprised': 'surprised',
    'calm': 'calm', 'neutral': 'neutral',
    'unknown': 'neutral',
  };

  function onPetMsg(e) {
    const data = e && (e.data || e.detail);
    if (!data) return;
    const mood = MOOD_REMAP[data.mood] || 'neutral';
    const fromHer = !!data.fromHer;
    const text = (data.text || '').slice(0, 60);

    // 1. 核心：驱动粒子角色情绪
    if (particleChar) {
      particleChar.setMood(mood);
      if (fromHer) {
        // 她说完话：粒子追加一次小脉冲（0.8s 渐强→渐弱驱散）
        particleChar._targetDisperse = (particleChar._targetDisperse || 0) + 0.08;
        setTimeout(() => { if (particleChar) particleChar._targetDisperse *= 0.5; }, 800);
      }
    }

    // 2. 暴露到 window 供调试/其他模块观察
    window.__lastPetMsg = { mood, fromHer, text, ts: Date.now() };

    // 3. 情绪瞬间：2s 后自动回 neutral（避免一直挂着紧张态）
    //    window.setMood 自己也有 5s neutral reset，这里用更短的 2s 让体验更灵动
    clearTimeout(_bridgeNeutralTimer);
    _bridgeNeutralTimer = setTimeout(() => {
      if (particleChar && mood !== 'calm') particleChar.setMood('neutral');
    }, 2000);
  }
  let _bridgeNeutralTimer = null;

  // BroadcastChannel（多窗口联动，pet.html 桌宠用的那个通道）
  try {
    const _ch = new BroadcastChannel('echo-of-her');
    _ch.onmessage = onPetMsg;
    console.log('[Bridge] BroadcastChannel echo-of-her 已连接 → 粒子角色');
  } catch (e) { /* BroadcastChannel 不可用时静默降级 */ }

  // window.postMessage 单页 fallback（setup.js / chat.js 在同页时用这个也能触发）
  window.addEventListener('message', (e) => {
    if (e.data && typeof e.data === 'object' && 'mood' in e.data) {
      onPetMsg({ data: e.data });
    }
  });

  console.log('[Bridge] Chat → 3D 角色联动已就绪 ✅');
})();
