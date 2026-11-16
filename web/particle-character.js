/**
 * Particle Character V3 — 3D角色粒子化模块（双层辉光 + 轮廓增强）
 *
 * V3 核心改进：
 * - 双层渲染：核心层(Normal混合)定义清晰人形轮廓 + 辉光层(Additive混合)营造发光感
 * - 坐标空间修正：粒子作为model子对象，蒙皮后转换到model局部空间
 * - 轮廓增强：边缘粒子更大更亮，确保人形剪影清晰可辨
 * - 密度提升：20000粒子，形体更饱满
 * - 尺寸放大：基础粒子尺寸提升，确保在聊天界面中清晰可见
 */

import * as THREE from 'three';

// 合并后骨骼总数上限（本模型 5 套骨架合并去重后 466 根骨骼）
const MAX_BONES = 800;
// 采样源网格数量上限（每个网格一个 bind→world 的前缀矩阵）
const MAX_MESHES = 32;

// ══════════════════════════════════════════════
// 采样工具：三角形内低差异序列 + 五官重要度权重
// ══════════════════════════════════════════════

// R2 低差异序列（plastic number 构造），二维均匀铺点。
// 相比 Math.random() 撒点，同一三角面内部的粒子间距更均匀，不会出现团簇/空洞。
const _R2_A = 0.7548776662466927;   // 1/g
const _R2_B = 0.5698402909980532;   // 1/g²
// 取序列第 k 个点（x, y ∈ [0,1)）
function _ld2x(k) { const x = 0.5 + _R2_A * k; return x - Math.floor(x); }
function _ld2y(k) { const y = 0.5 + _R2_B * k; return y - Math.floor(y); }

// 三角形内重心坐标（u,v → r1,r2,r3），均匀分布且低差异
function _baryLowDiscrepancy(k, out) {
  const u = _ld2x(k), v = _ld2y(k);
  const su = Math.sqrt(u);
  const r2 = v * su;
  out[0] = 1 - su;      // 顶点 A
  out[1] = r2;          // 顶点 B
  out[2] = su - r2;     // 顶点 C
}

// 五官重要度：按网格名/材质名关键词提升粒子密度，保证眼睛、眉毛、嘴部在粒子形态下仍可辨识
const _FACE_WEIGHT_RULES = [
  ['eyeline', 4.5], ['eyelid', 4.0], ['eyelash', 4.0], ['eyewhite', 3.5],
  ['eyebrow', 4.5], ['brow', 4.0],
  ['iris', 6.0], ['pupil', 6.0],
  ['eyel', 5.5], ['eyer', 5.5],   // 本模型 material_eyel / material_eyer 即左右虹膜
  ['lip', 4.5], ['mouth', 4.0],
  ['nose', 3.0],
  ['teeth', 1.8], ['tongue', 1.5],
  ['eye', 4.0],
  ['face', 2.5],
];
function _importanceFor(meshName, matName) {
  const s = ((meshName || '') + ' ' + (matName || '')).toLowerCase();
  for (let i = 0; i < _FACE_WEIGHT_RULES.length; i++) {
    if (s.includes(_FACE_WEIGHT_RULES[i][0])) return _FACE_WEIGHT_RULES[i][1];
  }
  return 1;
}

// ══════════════════════════════════════════════
// Vertex Shader — 通用（核心层和辉光层共用）
// ══════════════════════════════════════════════
const vertexShader = /* glsl */ `
uniform float uTime;
uniform float uMoodIntensity;
uniform vec3 uMoodColor;
uniform float uParticleSize;
uniform float uDisperse;
uniform vec3 uLightDir;
uniform vec3 uLightColor;
uniform vec3 uAmbientColor;
uniform float uRimPower;
uniform float uGlowMode; // 0=核心层, 1=辉光层

// GPU 骨骼蒙皮
uniform mat4 uBoneMatrices[${MAX_BONES}]; // 合并多套骨架后的骨骼矩阵
uniform int  uBoneCount;
// 各网格的 bind→world 前缀矩阵（不同网格的 bindMatrix 缩放不同，必须逐粒子区分）
uniform mat4 uPreMatrices[${MAX_MESHES}];

attribute vec3 aNormal;
attribute vec3 aColor;
attribute float aRandom;
attribute float aHeight;
attribute float aSizeVar;
attribute float aDepthLayer;
attribute float aCurvature;  // 曲率/边缘度（0=平面，1=边缘）
attribute vec4 aSkinIndex;   // 骨骼索引
attribute vec4 aSkinWeight;  // 骨骼权重
attribute float aMeshId;     // 该粒子所属网格索引（用于选取 uPreMatrices）

varying vec3 vColor;
varying float vAlpha;
varying float vRandom;
varying float vHeight;
varying float vDepthLayer;
varying float vLightFactor;
varying float vCurvature;

// GPU 蒙皮：position 已是绑定姿态的世界坐标，骨骼矩阵直接映射到当前世界坐标
vec3 applySkinning(vec3 bindWorldPos) {
  vec4 skinVertex = vec4(bindWorldPos, 1.0);

  ivec4 index = ivec4(aSkinIndex + 0.5);
  vec4 weight = aSkinWeight;

  vec4 skinned = vec4(0.0);
  skinned += weight.x * uBoneMatrices[index.x] * skinVertex;
  skinned += weight.y * uBoneMatrices[index.y] * skinVertex;
  skinned += weight.z * uBoneMatrices[index.z] * skinVertex;
  skinned += weight.w * uBoneMatrices[index.w] * skinVertex;

  return skinned.xyz;
}

// 蒙皮法线（简化版，用于光照）
vec3 applySkinningNormal(vec3 normal) {
  // 用第一根骨骼的矩阵做近似变换（大多数情况下权重最高的骨骼决定法线方向）
  ivec4 index = ivec4(aSkinIndex + 0.5);
  mat4 boneMat = uBoneMatrices[index.x];

  // 提取 3x3 部分变换法线
  vec3 n = vec3(
    dot(boneMat[0].xyz, normal),
    dot(boneMat[1].xyz, normal),
    dot(boneMat[2].xyz, normal)
  );
  return normalize(n);
}

void main() {
  // ── GPU 骨骼蒙皮 ──
  // 1) 骨骼矩阵把绑定姿态映射到当前世界；2) 再用该粒子所属网格的前缀矩阵修正
  int mid = int(aMeshId + 0.5);
  vec3 skinnedPos = (uPreMatrices[mid] * vec4(applySkinning(position), 1.0)).xyz;
  vec3 skinnedNormal = normalize(mat3(uPreMatrices[mid]) * applySkinningNormal(aNormal));

  // 法线方向扩散（情绪驱动）
  float dispAmount = uDisperse * (0.3 + aRandom * 0.7);
  vec3 pos = skinnedPos + skinnedNormal * dispAmount;

  // 情绪驱动的脉动
  float pulse = sin(uTime * (1.5 + aRandom * 2.0) + aRandom * 6.28) * 0.5 + 0.5;
  pos += skinnedNormal * uMoodIntensity * pulse * 0.05;

  // 上下浮动
  float floatY = sin(uTime * (1.0 + aRandom) + aRandom * 10.0) * uMoodIntensity * 0.04;
  pos.y += floatY;

  // ── 光照计算 ──
  vec3 normal = normalize(skinnedNormal);
  float diff = max(dot(normal, normalize(uLightDir)), 0.0);
  float halfLambert = diff * 0.5 + 0.5;

  // 边缘光
  vec4 mvPosition = viewMatrix * vec4(pos, 1.0);
  vec3 viewDir = normalize(-mvPosition.xyz);
  float rim = 1.0 - max(dot(normal, viewDir), 0.0);
  rim = pow(rim, uRimPower);

  float ambient = 0.5;
  float diffuseTerm = halfLambert * 0.5;
  float rimTerm = rim * 0.5 * (0.6 + uMoodIntensity * 0.6);

  vLightFactor = ambient + diffuseTerm + rimTerm;

  // ── 粒子尺寸 ──
  float sizeMul = aSizeVar;
  sizeMul *= 1.0 + uMoodIntensity * 0.5;
  sizeMul *= 0.85 + aHeight * 0.3; // 头部稍大
  sizeMul *= 1.0 - aDepthLayer * 0.35; // 内层更小
  // 边缘粒子更大（增强轮廓）
  sizeMul *= 1.0 + aCurvature * 0.5;

  // 辉光层尺寸放大
  if (uGlowMode > 0.5) {
    sizeMul *= 1.15;
  }

  gl_Position = projectionMatrix * mvPosition;

  float size = uParticleSize * sizeMul;
  gl_PointSize = size * (300.0 / -mvPosition.z);

  // ── 颜色 ──
  vec3 baseCol = mix(aColor, uMoodColor, uMoodIntensity * 0.5);
  // 提高环境光占比，让贴图本色（白衬衫/格裙/蓝领结）更接近原模型
  vec3 litColor = baseCol * uAmbientColor * 0.9 + baseCol * uLightColor * (diffuseTerm * 0.9 + rimTerm * 0.5);
  // 边缘处混合情绪色
  vColor = mix(litColor, uMoodColor, uMoodIntensity * 0.4 * rim);

  // 边缘更亮
  vColor += aCurvature * 0.2;

  // ── 透明度 ──
  // 40000 粒子密度下，单点透明度必须压低，否则重叠累积会把贴图色洗成白色
  vAlpha = (0.55 - uDisperse * 0.25) * (1.0 - aDepthLayer * 0.5);
  vAlpha *= 0.8 + uMoodIntensity * 0.4;
  // 辉光层更透明
  if (uGlowMode > 0.5) {
    vAlpha *= 0.10;
  }

  vRandom = aRandom;
  vHeight = aHeight;
  vDepthLayer = aDepthLayer;
  vCurvature = aCurvature;
}
`;

// ══════════════════════════════════════════════
// Fragment Shader — 核心层（Normal混合，清晰轮廓）
// ══════════════════════════════════════════════
const coreFragmentShader = /* glsl */ `
uniform float uTime;
uniform float uMoodIntensity;
uniform vec3 uMoodColor;

varying vec3 vColor;
varying float vAlpha;
varying float vRandom;
varying float vHeight;
varying float vDepthLayer;
varying float vLightFactor;
varying float vCurvature;

void main() {
  vec2 uv = gl_PointCoord - vec2(0.5);
  float dist = length(uv);

  if (dist > 0.5) discard;

  // 软圆点：中心实、边缘快速淡出（避免半透明的一圈仍然写入深度）
  float alpha = smoothstep(0.5, 0.32, dist);
  if (alpha * vAlpha < 0.02) discard;

  // 核心亮点
  float core = exp(-dist * dist * 20.0);

  // 闪烁
  float twinkle = sin(uTime * (2.0 + vRandom * 3.0) + vRandom * 12.566) * 0.5 + 0.5;
  float twinkleAmount = 0.15 + uMoodIntensity * 0.2;

  // 高度渐变
  float heightGlow = 0.8 + vHeight * 0.4;

  // 组合强度
  float intensity = (core * 0.8 + alpha * 0.4) * vLightFactor * heightGlow;
  intensity *= 0.85 + twinkle * twinkleAmount;

  // 核心偏白（少量，避免整体发灰发白）
  vec3 finalColor = mix(vColor, vec3(1.0), core * 0.15);
  finalColor *= intensity;

  // 情绪额外辉光（边缘处）
  finalColor += uMoodColor * uMoodIntensity * 0.15 * (1.0 - dist * 2.0);

  float finalAlpha = vAlpha * alpha;
  finalAlpha = min(finalAlpha, 1.0);

  gl_FragColor = vec4(finalColor, finalAlpha);
}
`;

// ══════════════════════════════════════════════
// Fragment Shader — 辉光层（Additive混合，发光感）
// ══════════════════════════════════════════════
const glowFragmentShader = /* glsl */ `
uniform float uTime;
uniform float uMoodIntensity;
uniform vec3 uMoodColor;

varying vec3 vColor;
varying float vAlpha;
varying float vRandom;
varying float vHeight;
varying float vDepthLayer;
varying float vLightFactor;
varying float vCurvature;

void main() {
  vec2 uv = gl_PointCoord - vec2(0.5);
  float dist = length(uv);

  if (dist > 0.5) discard;

  // 柔和光晕（高斯分布，更宽更软）
  float glow = exp(-dist * dist * 8.0);
  float outer = smoothstep(0.5, 0.0, dist);
  float intensity = glow * 0.7 + outer * 0.3;

  // 闪烁
  float twinkle = sin(uTime * (1.5 + vRandom * 2.5) + vRandom * 9.0) * 0.5 + 0.5;
  intensity *= 0.75 + twinkle * 0.5 * (0.3 + uMoodIntensity * 0.5);

  // 高度渐变
  intensity *= 0.75 + vHeight * 0.5;

  // 光照因子
  intensity *= vLightFactor * 0.5 + 0.5;

  // 颜色：更偏向情绪色和原色
  vec3 glowColor = mix(vColor, uMoodColor, 0.3 + uMoodIntensity * 0.4);

  vec3 finalColor = glowColor * intensity;

  // 情绪驱动的额外辉光
  finalColor += uMoodColor * uMoodIntensity * 0.3 * glow;

  float finalAlpha = vAlpha * (glow * 0.8 + outer * 0.2);
  finalAlpha = min(finalAlpha, 0.9);

  gl_FragColor = vec4(finalColor, finalAlpha);
}
`;

// ══════════════════════════════════════════════
// Particle Character Class
// ══════════════════════════════════════════════
export class ParticleCharacter {
  constructor(particleCount = 20000) {
    this.particleCount = particleCount;
    this.corePoints = null;
    this.glowPoints = null;
    this.coreMaterial = null;
    this.glowMaterial = null;
    this.geometry = null;
    this.skinnedMesh = null;
    this.skeleton = null;
    this.parentModel = null;

    // 采样数据
    this._origPositions = null;
    this._origNormals = null;
    this._skinIndices = null;
    this._skinWeights = null;

    // 绑定姿态骨骼矩阵（mesh 局部空间），在 init 时计算
    this._bindPoseMatrices = null;

    // 临时矩阵
    this._m0 = new THREE.Matrix4();
    this._m1 = new THREE.Matrix4();
    this._skinMat = new THREE.Matrix4();
    this._v = new THREE.Vector3();
    this._n = new THREE.Vector3();
    this._invModelMatrix = new THREE.Matrix4();

    // 状态
    this.active = false;
    this.transition = 0;
    this.transitionTarget = 0;
    this.transitionSpeed = 1.5;
    // 实例 ID — 诊断用
    this._instanceId = 'pc_' + Math.random().toString(36).slice(2, 9);
    this._updateLoggedOnce = false;
    console.log('[ParticleChar] NEW INSTANCE:', this._instanceId);

    // 情绪
    this.moodColor = new THREE.Color(0xffeedd);
    this.moodIntensity = 0;
    this.targetMoodIntensity = 0;
    this.targetMoodColor = new THREE.Color(0xffeedd);
    this._targetDisperse = 0;

    this.baseSize = 0.035;

    // 鼠标交互（粒子斥力）
    this._targetMouseWorld = new THREE.Vector3(0, 0, -10);
    this._currentMouseWorld = new THREE.Vector3(0, 0, -10);
    this._mouseActive = false;

    // 光照参数
    this.lightDir = new THREE.Vector3(0.5, 0.8, 0.6).normalize();
    this.lightColor = new THREE.Color(0xfff0e0);
    this.ambientColor = new THREE.Color(0x8899bb);
  }

  /**
   * 从多个 SkinnedMesh 合并采样粒子（还原完整角色外观）
   *
   * 只采样单个网格会丢掉头发/衣服/鞋子等部件，导致粒子化后只剩一块残缺形状。
   * 这里改为：合并所有网格的骨架，采样时把顶点烘焙为「绑定姿态世界坐标」，
   * 骨骼矩阵直接把绑定姿态映射到当前姿态，因此多套骨架可以共用一套 uniform。
   * 颜色优先用各网格自己的贴图 UV 采样，还原真实颜色。
   */
  initFromSkinnedMeshes(meshList, count = null, parentModel = null) {
    if (count) this.particleCount = count;
    this.parentModel = parentModel;

    const meshes = (Array.isArray(meshList) ? meshList : [meshList]).filter(m =>
      m && m.isSkinnedMesh && m.geometry && m.geometry.index &&
      m.geometry.attributes.position && m.geometry.attributes.skinIndex && m.geometry.attributes.skinWeight
    );
    if (!meshes.length) {
      console.warn('[ParticleChar] No valid SkinnedMesh');
      return false;
    }

    meshes.forEach(m => m.updateMatrixWorld(true));
    this.skinnedMesh = meshes[0];
    this.skeleton = meshes[0].skeleton;

    // ── 1. 合并骨骼表（按骨架分块：不同骨架共享骨骼对象但 boneInverse 不同，不能跨骨架去重）──
    const mergedBones = [];
    const boneMaps = [];
    const skelBases = new Map();
    meshes.forEach(m => {
      const sk = m.skeleton;
      let base = skelBases.get(sk.uuid);
      if (base === undefined) {
        base = mergedBones.length;
        for (let i = 0; i < sk.bones.length; i++) {
          mergedBones.push({ bone: sk.bones[i], inv: sk.boneInverses[i] });
        }
        skelBases.set(sk.uuid, base);
      }
      const map = new Int32Array(sk.bones.length);
      for (let i = 0; i < sk.bones.length; i++) map[i] = base + i;
      boneMaps.push(map);
    });
    this._mergedBones = mergedBones;
    console.log('[ParticleChar] Merged', mergedBones.length, 'bones from', meshes.length, 'meshes');

    // ── 2. 提取属性 + 统计面积 + 取贴图 ──
    const getComp = (attr, i, c) => attr.isInterleavedBufferAttribute
      ? attr.array[i * attr.data.stride + attr.offset + c]
      : attr.array[i * attr.itemSize + c];

    const extract = (attr) => {
      if (!attr || !attr.isInterleavedBufferAttribute) return attr;
      const { itemSize, count } = attr;
      const arr = new Float32Array(count * itemSize);
      for (let i = 0; i < count; i++) {
        for (let j = 0; j < itemSize; j++) {
          arr[i * itemSize + j] = attr.array[i * attr.data.stride + attr.offset + j];
        }
      }
      return new THREE.BufferAttribute(arr, itemSize);
    };

    const vA = new THREE.Vector3(), vB = new THREE.Vector3(), vC = new THREE.Vector3();
    const e1 = new THREE.Vector3(), e2 = new THREE.Vector3();
    const nA = new THREE.Vector3(), nB = new THREE.Vector3(), nC = new THREE.Vector3();
    const tmpV = new THREE.Vector3();

    const sources = [];

    for (let mi = 0; mi < meshes.length; mi++) {
      const m = meshes[mi];
      const g = m.geometry;
      const pos = extract(g.attributes.position) || g.attributes.position;
      const nor = extract(g.attributes.normal) || g.attributes.normal;
      const uv = extract(g.attributes.uv) || g.attributes.uv;
      const col = extract(g.attributes.color) || g.attributes.color;
      const si = extract(g.attributes.skinIndex) || g.attributes.skinIndex;
      const sw = extract(g.attributes.skinWeight) || g.attributes.skinWeight;
      const idx = g.index;
      const triCount = Math.floor(idx.count / 3);

      const triAreas = new Float32Array(triCount);
      let meshArea = 0;
      for (let t = 0; t < triCount; t++) {
        const ai = idx.getX(t * 3), bi = idx.getX(t * 3 + 1), ci = idx.getX(t * 3 + 2);
        vA.fromBufferAttribute(pos, ai);
        vB.fromBufferAttribute(pos, bi);
        vC.fromBufferAttribute(pos, ci);
        e1.subVectors(vB, vA);
        e2.subVectors(vC, vA);
        const a = e1.cross(e2).length() * 0.5;
        triAreas[t] = a;
        meshArea += a;
      }

      // 材质基色 + 贴图
      const mat = Array.isArray(m.material) ? m.material[0] : m.material;
      let tex = null;
      if (mat && mat.map && mat.map.image && mat.map.image.width > 0) {
        try {
          const img = mat.map.image;
          const cv = document.createElement('canvas');
          const sc = Math.min(1, 512 / Math.max(img.width, img.height));
          cv.width = Math.max(1, Math.round(img.width * sc));
          cv.height = Math.max(1, Math.round(img.height * sc));
          const c2 = cv.getContext('2d');
          c2.drawImage(img, 0, 0, cv.width, cv.height);
          tex = { data: c2.getImageData(0, 0, cv.width, cv.height).data, w: cv.width, h: cv.height };
        } catch (e) {
          tex = null;
        }
      }

      sources.push({
        pos, nor, uv, col, si, sw, idx, triCount, triAreas, meshArea, tex,
        mw: m.matrixWorld.clone(),
        bind: m.bindMatrix,
        nm: new THREE.Matrix3().getNormalMatrix(m.matrixWorld),
        boneMap: boneMaps[mi],
        skel: m.skeleton.uuid,
        skelBones: m.skeleton.bones.length,
        name: m.name || m.type,
        base: mat && mat.color ? mat.color : new THREE.Color(1, 0.9, 0.85),
        importance: _importanceFor(m.name, mat && mat.name),
      });
    }

    // ── 3. 分配粒子数量（面积加权 + 单网格/单骨架上限）──
    const nP = this.particleCount;
    const surfaceCount = Math.floor(nP * 0.82);
    const innerCount = nP - surfaceCount;

    // 头发这种「网格数量多 + 面积占比过半」的组，纯面积加权会把粒子全部吸走，
    // 胳膊、领结等小部件既分不到粒子、又会被大量发丝粒子遮住。
    // 改为两级分配：
    //   ① 骨架组预算——单个骨架组封顶，多出的份额按比例让给其他组；
    //   ② 组内按面积分配——同时给每个网格保底，小部件不至于只剩几十个粒子。
    const MAX_GROUP_SHARE = 0.20;    // 同一骨架的网格合计最多占 20%
    const MIN_MESH_PARTICLES = 120;  // 每个网格保底粒子数

    // 权重 = 面积 × 五官重要度：面部细节材质面积小但权重高，避免眼睛/嘴在粒子化后消失
    let totalWeighted = 0;
    const meshShare = sources.map(s => {
      const w = s.meshArea * (s.importance || 1);
      totalWeighted += w;
      return w;
    });
    for (let i = 0; i < meshShare.length; i++) meshShare[i] /= Math.max(totalWeighted, 1e-8);
    const groupOf = new Map();       // skel.uuid -> { idx: [], share }
    for (let i = 0; i < sources.length; i++) {
      const s = sources[i];
      let g = groupOf.get(s.skel);
      if (!g) { g = { idx: [], share: 0 }; groupOf.set(s.skel, g); }
      g.idx.push(i);
      g.share += meshShare[i];
    }

    // 组预算「水填充」：超上限的组固定在 20%，缺口按比例分给未超限的组（迭代至收敛）
    for (let pass = 0; pass < 8; pass++) {
      let excess = 0, freeShare = 0;
      const over = new Set();
      for (const [key, g] of groupOf) {
        if (g.share > MAX_GROUP_SHARE) { over.add(key); excess += g.share - MAX_GROUP_SHARE; }
      }
      if (excess <= 1e-9) break;
      for (const [key, g] of groupOf) if (!over.has(key)) freeShare += g.share;
      if (freeShare <= 1e-9) break;
      for (const [key, g] of groupOf) {
        if (over.has(key)) g.share = MAX_GROUP_SHARE;
        else g.share += excess * (g.share / freeShare);
      }
    }

    // 组内分配：先保底，再按面积分剩余（浮点），最后用小数部分补齐取整误差
    const allocF = new Float64Array(sources.length);
    for (const g of groupOf.values()) {
      const budget = g.share * surfaceCount;
      const idx = g.idx.filter(i => sources[i].meshArea > 0);
      if (!idx.length) continue;
      const floorEach = Math.min(MIN_MESH_PARTICLES, Math.floor(budget / idx.length));
      let gW = 0;
      for (const i of idx) gW += meshShare[i];
      if (gW <= 0) gW = 1;
      const rest = Math.max(0, budget - floorEach * idx.length);
      for (const i of idx) allocF[i] = floorEach + (meshShare[i] / gW) * rest;
    }
    const alloc = new Int32Array(sources.length);
    let assigned = 0;
    for (let i = 0; i < allocF.length; i++) { alloc[i] = Math.floor(allocF[i]); assigned += alloc[i]; }
    const order = Array.from({ length: sources.length }, (_, i) => i)
      .sort((a, b) => (allocF[b] - alloc[b]) - (allocF[a] - alloc[a]));
    let guard = 0, oi = 0;
    while (assigned < surfaceCount && guard++ < 20000 && order.length) {
      alloc[order[oi++ % order.length]]++;
      assigned++;
    }

    // ── 4. 采样 ──
    const posArr = new Float32Array(nP * 3);
    const normArr = new Float32Array(nP * 3);
    const siArr = new Uint16Array(nP * 4);
    const swArr = new Float32Array(nP * 4);
    const colorArr = new Float32Array(nP * 3);
    const randomArr = new Float32Array(nP);
    const heightArr = new Float32Array(nP);
    const sizeVarArr = new Float32Array(nP);
    const depthLayerArr = new Float32Array(nP);
    const curvatureArr = new Float32Array(nP);
    const meshIdArr = new Float32Array(nP);

    let pIdx = 0;
    // 低差异序列游标 + 重心坐标复用缓冲（避免每次分配数组）
    let _ldk = 0;
    const _bary = [0, 0, 0];
    for (let mi = 0; mi < sources.length; mi++) {
      const S = sources[mi];
      if (alloc[mi] <= 0 || S.meshArea <= 0) continue;

      const triCounts = new Int32Array(S.triCount);
      let put = 0;
      const rema = new Float64Array(S.triCount);
      for (let t = 0; t < S.triCount; t++) {
        const exact = S.triAreas[t] / S.meshArea * alloc[mi];
        const n = Math.floor(exact);
        triCounts[t] = n;
        rema[t] = exact - n;
        put += n;
      }
      // 余数用最大余数法补齐（余数从大到小），避免随机补点把粒子堆到同一个三角面
      const need = alloc[mi] - put;
      if (need > 0) {
        const triOrder = Array.from({ length: S.triCount }, (_, t) => t)
          .filter(t => S.triAreas[t] > 0)
          .sort((a, b) => rema[b] - rema[a]);
        for (let i = 0; i < need && triOrder.length; i++) triCounts[triOrder[i % triOrder.length]]++;
      }

      for (let t = 0; t < S.triCount && pIdx < nP; t++) {
        const nS = triCounts[t];
        if (!nS) continue;
        const ai = S.idx.getX(t * 3), bi = S.idx.getX(t * 3 + 1), ci = S.idx.getX(t * 3 + 2);
        vA.fromBufferAttribute(S.pos, ai);
        vB.fromBufferAttribute(S.pos, bi);
        vC.fromBufferAttribute(S.pos, ci);
        if (S.nor) {
          nA.fromBufferAttribute(S.nor, ai);
          nB.fromBufferAttribute(S.nor, bi);
          nC.fromBufferAttribute(S.nor, ci);
        } else { nA.set(0, 1, 0); nB.set(0, 1, 0); nC.set(0, 1, 0); }

        for (let s = 0; s < nS && pIdx < nP; s++) {
          // 三角形内低差异采样：R2 序列 → 重心坐标，粒子在面内均匀铺开
          _baryLowDiscrepancy(_ldk++, _bary);
          const r1 = _bary[0], r2 = _bary[1], r3 = _bary[2];

          // 位置：局部重心插值 → 烘焙到绑定姿态（bindMatrix 空间）
          // 着色器里用 mesh.matrixWorld * bindMatrixInverse * bone.matrixWorld * boneInverse 映射回世界
          tmpV.set(
            vA.x * r1 + vB.x * r2 + vC.x * r3,
            vA.y * r1 + vB.y * r2 + vC.y * r3,
            vA.z * r1 + vB.z * r2 + vC.z * r3
          ).applyMatrix4(S.bind);
          posArr[pIdx * 3] = tmpV.x;
          posArr[pIdx * 3 + 1] = tmpV.y;
          posArr[pIdx * 3 + 2] = tmpV.z;

          // 法线
          tmpV.set(
            nA.x * r1 + nB.x * r2 + nC.x * r3,
            nA.y * r1 + nB.y * r2 + nC.y * r3,
            nA.z * r1 + nB.z * r2 + nC.z * r3
          ).applyMatrix3(S.nm).normalize();
          normArr[pIdx * 3] = tmpV.x;
          normArr[pIdx * 3 + 1] = tmpV.y;
          normArr[pIdx * 3 + 2] = tmpV.z;

          // 蒙皮权重（局部骨骼索引重映射到合并表）
          let wSum = 0;
          for (let j = 0; j < 4; j++) {
            const lA = Math.round(getComp(S.si, ai, j));
            const lB = Math.round(getComp(S.si, bi, j));
            const lC = Math.round(getComp(S.si, ci, j));
            let li = Math.round(lA * r1 + lB * r2 + lC * r3);
            if (li < 0 || li >= S.boneMap.length) li = 0;
            siArr[pIdx * 4 + j] = S.boneMap[li];

            const w = getComp(S.sw, ai, j) * r1 + getComp(S.sw, bi, j) * r2 + getComp(S.sw, ci, j) * r3;
            swArr[pIdx * 4 + j] = w;
            wSum += w;
          }
          if (wSum > 1e-6) {
            for (let j = 0; j < 4; j++) swArr[pIdx * 4 + j] /= wSum;
          } else {
            swArr[pIdx * 4] = 1;
          }

          // 颜色：贴图 UV 采样 → 顶点色 → 材质基色
          const shade = 0.9 + Math.random() * 0.2;
          let cr, cg, cb;
          if (S.tex && S.uv) {
            const u = Math.min(0.9999, Math.max(0, getComp(S.uv, ai, 0) * r1 + getComp(S.uv, bi, 0) * r2 + getComp(S.uv, ci, 0) * r3));
            const v = Math.min(0.9999, Math.max(0, getComp(S.uv, ai, 1) * r1 + getComp(S.uv, bi, 1) * r2 + getComp(S.uv, ci, 1) * r3));
            const tx = Math.floor(u * S.tex.w);
            const ty = Math.floor((1 - v) * S.tex.h);
            const o = (ty * S.tex.w + tx) * 4;
            const d = S.tex.data;
            // sRGB → 线性（渲染器输出为 sRGB，直接当线性会明显发白）
            cr = Math.pow(d[o] / 255, 2.2) * shade;
            cg = Math.pow(d[o + 1] / 255, 2.2) * shade;
            cb = Math.pow(d[o + 2] / 255, 2.2) * shade;
            if (d[o + 3] < 10) { cr = S.base.r * shade; cg = S.base.g * shade; cb = S.base.b * shade; }
          } else if (S.col) {
            cr = (getComp(S.col, ai, 0) * r1 + getComp(S.col, bi, 0) * r2 + getComp(S.col, ci, 0) * r3) * shade;
            cg = (getComp(S.col, ai, 1) * r1 + getComp(S.col, bi, 1) * r2 + getComp(S.col, ci, 1) * r3) * shade;
            cb = (getComp(S.col, ai, 2) * r1 + getComp(S.col, bi, 2) * r2 + getComp(S.col, ci, 2) * r3) * shade;
          } else {
            cr = S.base.r * shade; cg = S.base.g * shade; cb = S.base.b * shade;
          }
          colorArr[pIdx * 3] = cr;
          colorArr[pIdx * 3 + 1] = cg;
          colorArr[pIdx * 3 + 2] = cb;

          randomArr[pIdx] = Math.random();
          sizeVarArr[pIdx] = 0.75 + Math.random() * 0.7;
          depthLayerArr[pIdx] = 0;
          curvatureArr[pIdx] = Math.random() * 0.5;
          meshIdArr[pIdx] = mi;
          pIdx++;
        }
      }
    }

    const surfaceEnd = pIdx;

    // ── 5. 内层粒子（向内偏移，增加体积感）──
    for (let i = 0; i < innerCount && pIdx < nP && surfaceEnd > 0; i++) {
      const src = Math.floor(Math.random() * surfaceEnd);
      const off = 0.015 + Math.random() * 0.05;
      posArr[pIdx * 3] = posArr[src * 3] - normArr[src * 3] * off;
      posArr[pIdx * 3 + 1] = posArr[src * 3 + 1] - normArr[src * 3 + 1] * off;
      posArr[pIdx * 3 + 2] = posArr[src * 3 + 2] - normArr[src * 3 + 2] * off;
      normArr[pIdx * 3] = normArr[src * 3];
      normArr[pIdx * 3 + 1] = normArr[src * 3 + 1];
      normArr[pIdx * 3 + 2] = normArr[src * 3 + 2];
      for (let j = 0; j < 4; j++) {
        siArr[pIdx * 4 + j] = siArr[src * 4 + j];
        swArr[pIdx * 4 + j] = swArr[src * 4 + j];
      }
      colorArr[pIdx * 3] = colorArr[src * 3] * 0.62;
      colorArr[pIdx * 3 + 1] = colorArr[src * 3 + 1] * 0.62;
      colorArr[pIdx * 3 + 2] = colorArr[src * 3 + 2] * 0.68;
      randomArr[pIdx] = Math.random();
      sizeVarArr[pIdx] = 0.4 + Math.random() * 0.5;
      depthLayerArr[pIdx] = 1;
      curvatureArr[pIdx] = 0;
      meshIdArr[pIdx] = meshIdArr[src];
      pIdx++;
    }

    // ── 6. 高度归一化（用于尺寸/亮度渐变）──
    if (pIdx === 0) {
      console.warn('[ParticleChar] Sampling produced 0 particles');
      return false;
    }
    let minY = Infinity, maxY = -Infinity;
    for (let i = 0; i < pIdx; i++) {
      const y = posArr[i * 3 + 1];
      if (y < minY) minY = y;
      if (y > maxY) maxY = y;
    }
    const heightRange = Math.max(1e-6, maxY - minY);
    for (let i = 0; i < pIdx; i++) {
      heightArr[i] = (posArr[i * 3 + 1] - minY) / heightRange;
    }
    this._origPositions = new Float32Array(posArr.subarray(0, pIdx * 3));

    // ── 7. 几何体 ──
    this.geometry = new THREE.BufferGeometry();
    this.geometry.setAttribute('position', new THREE.BufferAttribute(posArr.subarray(0, pIdx * 3), 3));
    this.geometry.setAttribute('aNormal', new THREE.BufferAttribute(normArr.subarray(0, pIdx * 3), 3));
    this.geometry.setAttribute('aColor', new THREE.BufferAttribute(colorArr.subarray(0, pIdx * 3), 3));
    this.geometry.setAttribute('aRandom', new THREE.BufferAttribute(randomArr.subarray(0, pIdx), 1));
    this.geometry.setAttribute('aHeight', new THREE.BufferAttribute(heightArr.subarray(0, pIdx), 1));
    this.geometry.setAttribute('aSizeVar', new THREE.BufferAttribute(sizeVarArr.subarray(0, pIdx), 1));
    this.geometry.setAttribute('aDepthLayer', new THREE.BufferAttribute(depthLayerArr.subarray(0, pIdx), 1));
    this.geometry.setAttribute('aCurvature', new THREE.BufferAttribute(curvatureArr.subarray(0, pIdx), 1));
    this.geometry.setAttribute('aSkinIndex', new THREE.BufferAttribute(siArr.subarray(0, pIdx * 4), 4));
    this.geometry.setAttribute('aSkinWeight', new THREE.BufferAttribute(swArr.subarray(0, pIdx * 4), 4));
    this.geometry.setAttribute('aMeshId', new THREE.BufferAttribute(meshIdArr.subarray(0, pIdx), 1));

    // ── 8. 材质与 Points ──
    const makeUniforms = (glowMode) => ({
      uTime: { value: 0 },
      uMoodIntensity: { value: 0 },
      uMoodColor: { value: new THREE.Color(0xffeedd) },
      uParticleSize: { value: this.baseSize },
      uDisperse: { value: 0 },
      uLightDir: { value: this.lightDir },
      uLightColor: { value: this.lightColor },
      uAmbientColor: { value: this.ambientColor },
      uRimPower: { value: 2.0 },
      uGlowMode: { value: glowMode },
      uBoneMatrices: { value: Array.from({ length: MAX_BONES }, () => new THREE.Matrix4()) },
      uBoneCount: { value: 0 },
      uPreMatrices: { value: Array.from({ length: MAX_MESHES }, () => new THREE.Matrix4()) },
    });

    // 采样源网格引用（每帧更新它们的 bind→world 前缀矩阵）
    this._preMeshes = meshes;

    this.coreMaterial = new THREE.ShaderMaterial({
      uniforms: makeUniforms(0),
      vertexShader, fragmentShader: coreFragmentShader,
      // 核心层写深度：前景粒子会正确遮挡后面的细节，而不是透明地叠一层亮雾
      transparent: true, depthWrite: true, depthTest: true,
      blending: THREE.NormalBlending,
    });

    this.glowMaterial = new THREE.ShaderMaterial({
      uniforms: makeUniforms(1),
      vertexShader, fragmentShader: glowFragmentShader,
      transparent: true, depthWrite: false, depthTest: true,
      blending: THREE.AdditiveBlending,
    });

    this.corePoints = new THREE.Points(this.geometry, this.coreMaterial);
    this.corePoints.frustumCulled = false;
    this.corePoints.visible = false;
    this.glowPoints = new THREE.Points(this.geometry, this.glowMaterial);
    this.glowPoints.frustumCulled = false;
    this.glowPoints.visible = false;
    this.glowPoints.renderOrder = -1;   // 先画辉光，再由核心层盖住，只在外轮廓处泛光
    this.corePoints.renderOrder = 0;

    // 首帧骨骼矩阵
    this._uploadBoneMatrices();

    console.log(`[ParticleChar V9] ✅ Merged init OK: ${pIdx} particles / ${meshes.length} meshes / ${mergedBones.length} bones`);
    return true;
  }

  /**
   * 上传骨骼矩阵（绑定姿态世界 → 当前世界）与各网格的 bind→world 前缀矩阵
   */
  _uploadBoneMatrices() {
    const bones = this._mergedBones;
    if (!bones || !this.coreMaterial || !this.glowMaterial) return;
    const n = Math.min(bones.length, MAX_BONES);
    const coreBones = this.coreMaterial.uniforms.uBoneMatrices.value;
    const glowBones = this.glowMaterial.uniforms.uBoneMatrices.value;
    const tmp = this._tmpBoneMat || (this._tmpBoneMat = new THREE.Matrix4());
    for (let i = 0; i < n; i++) {
      const B = bones[i];
      tmp.multiplyMatrices(B.bone.matrixWorld, B.inv);
      coreBones[i].copy(tmp);
      glowBones[i].copy(tmp);
    }
    this.coreMaterial.uniforms.uBoneCount.value = n;
    this.glowMaterial.uniforms.uBoneCount.value = n;

    // 每个网格：Q = mesh.matrixWorld * bindMatrixInverse（把蒙皮结果搬回真实世界）
    const meshes = this._preMeshes;
    if (!meshes) return;
    const mCount = Math.min(meshes.length, MAX_MESHES);
    const corePre = this.coreMaterial.uniforms.uPreMatrices.value;
    const glowPre = this.glowMaterial.uniforms.uPreMatrices.value;
    for (let i = 0; i < mCount; i++) {
      const m = meshes[i];
      tmp.multiplyMatrices(m.matrixWorld, m.bindMatrixInverse);
      corePre[i].copy(tmp);
      glowPre[i].copy(tmp);
    }
  }

  /**
   * 从SkinnedMesh表面采样粒子
   * @param {THREE.SkinnedMesh} skinnedMesh
   * @param {number} count
   * @param {THREE.Object3D} parentModel - 父模型，粒子作为其子对象
   */
  initFromSkinnedMesh(skinnedMesh, count = null, parentModel = null) {
    // 统一走多网格合并采样（单网格是它的特例）
    return this.initFromSkinnedMeshes([skinnedMesh], count, parentModel);

    if (count) this.particleCount = count;
    this.skinnedMesh = skinnedMesh;
    this.skeleton = skinnedMesh.skeleton;
    this.parentModel = parentModel;

    // 计算绑定姿态下每根骨骼的 mesh 局部空间矩阵
    // 骨骼的 mesh 局部矩阵 = skinnedMesh.matrixWorld^{-1} * bone.matrixWorld
    // 这样得到的矩阵与 mesh 的缩放/位移/旋转无关，是纯骨骼层级的绑定姿态
    this.skinnedMesh.updateMatrixWorld(true);
    const invMeshWorld = new THREE.Matrix4().copy(this.skinnedMesh.matrixWorld).invert();
    this._bindPoseMatrices = this.skeleton.bones.map(bone => {
      bone.updateMatrixWorld();
      const m = new THREE.Matrix4();
      m.multiplyMatrices(invMeshWorld, bone.matrixWorld);
      return m;
    });
    console.log('[ParticleChar V6] Computed bind pose matrices for', this._bindPoseMatrices.length, 'bones');

    const geo = skinnedMesh.geometry;

    // 提取原始材质颜色 + 纹理采样（关键：还原模型实际外观）
    let baseColorR = 1.0, baseColorG = 0.9, baseColorB = 0.85;
    let textureImageData = null;
    let textureUvAttr = null;
    let textureW = 0, textureH = 0;

    const mats = Array.isArray(skinnedMesh.material) ? skinnedMesh.material : [skinnedMesh.material];
    // 收集所有材质的 map 纹理，用于还原模型实际外观
    for (const mat of mats) {
      if (!mat) continue;
      if (mat.color) {
        baseColorR = mat.color.r;
        baseColorG = mat.color.g;
        baseColorB = mat.color.b;
      }
      if (mat.map) {
        const img = mat.map.image;
        if (img && img.width > 0) {
          try {
            const canvas = document.createElement('canvas');
            const maxSize = 512;
            const scale = Math.min(1, maxSize / Math.max(img.width, img.height));
            canvas.width = Math.round(img.width * scale);
            canvas.height = Math.round(img.height * scale);
            const ctx = canvas.getContext('2d');
            ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
            textureImageData = ctx.getImageData(0, 0, canvas.width, canvas.height);
            textureW = canvas.width;
            textureH = canvas.height;
            console.log('[ParticleChar] Texture sampled:', img.width + 'x' + img.height, '→', canvas.width + 'x' + canvas.height);
            break;
          } catch(e) {
            console.warn('[ParticleChar] Failed to sample texture:', e.message);
            textureImageData = null;
          }
        }
      }
    }

    // 交错属性提取
    function extractAttr(attr) {
      if (!attr) return null;
      if (!attr.isInterleavedBufferAttribute) return attr;
      const itemSize = attr.itemSize;
      const count = attr.count;
      const arr = new Float32Array(count * itemSize);
      for (let i = 0; i < count; i++) {
        for (let j = 0; j < itemSize; j++) {
          arr[i * itemSize + j] = attr.array[i * attr.data.stride + attr.offset + j];
        }
      }
      return new THREE.BufferAttribute(arr, itemSize);
    }

    const posAttr = extractAttr(geo.attributes.position) || geo.attributes.position;
    const normAttr = extractAttr(geo.attributes.normal) || geo.attributes.normal;
    const siAttr = extractAttr(geo.attributes.skinIndex) || geo.attributes.skinIndex;
    const swAttr = extractAttr(geo.attributes.skinWeight) || geo.attributes.skinWeight;
    const colorAttr = extractAttr(geo.attributes.color) || geo.attributes.color;
    const uvAttr = extractAttr(geo.attributes.uv) || geo.attributes.uv || extractAttr(geo.attributes.uv0) || geo.attributes.uv0;
    const indexAttr = geo.index;

    // 如果有纹理但没有颜色属性，准备 UV 采样
    if (textureImageData && uvAttr) {
      textureUvAttr = uvAttr;
      console.log('[ParticleChar] Will sample colors from texture using UV');
    } else if (textureImageData && !uvAttr) {
      console.warn('[ParticleChar] Has texture but no UV attribute — cannot sample texture colors');
      textureImageData = null;
    }

    if (!indexAttr || !siAttr || !swAttr) {
      console.warn('[ParticleChar] Missing index/skin data');
      return false;
    }

    function getComp(attr, index, component) {
      if (attr.getComponent) return attr.getComponent(index, component);
      return attr.array[index * (attr.itemSize || 4) + component];
    }

    // 1. 按三角面面积加权采样
    const triCount = indexAttr.count / 3;
    const areas = new Float32Array(triCount);
    let totalArea = 0;

    const vA = new THREE.Vector3();
    const vB = new THREE.Vector3();
    const vC = new THREE.Vector3();
    const AB = new THREE.Vector3();
    const AC = new THREE.Vector3();

    function getPos(attr, idx, vec) {
      vec.set(getComp(attr, idx, 0), getComp(attr, idx, 1), getComp(attr, idx, 2));
    }

    for (let i = 0; i < triCount; i++) {
      const ai = indexAttr.getX(i * 3);
      const bi = indexAttr.getX(i * 3 + 1);
      const ci = indexAttr.getX(i * 3 + 2);
      getPos(posAttr, ai, vA);
      getPos(posAttr, bi, vB);
      getPos(posAttr, ci, vC);
      AB.subVectors(vB, vA);
      AC.subVectors(vC, vA);
      AB.cross(AC);
      areas[i] = AB.length() * 0.5;
      totalArea += areas[i];
    }

    // 2. 按面积分配采样数（82% 表层 + 18% 内层）
    const surfaceCount = Math.floor(this.particleCount * 0.82);
    const innerCount = this.particleCount - surfaceCount;

    const triSampleCounts = new Int32Array(triCount);
    let assigned = 0;
    for (let i = 0; i < triCount; i++) {
      const n = Math.floor(areas[i] / totalArea * surfaceCount);
      triSampleCounts[i] = n;
      assigned += n;
    }
    // 余数用最大余数法补齐（按余数从大到小），避免随机补点造成局部团簇
    const remaSingle = new Float64Array(triCount);
    for (let i = 0; i < triCount; i++) remaSingle[i] = areas[i] / totalArea * surfaceCount - triSampleCounts[i];
    let needS = surfaceCount - assigned;
    if (needS > 0) {
      const triOrder = Array.from({ length: triCount }, (_, i) => i).sort((a, b) => remaSingle[b] - remaSingle[a]);
      for (let i = 0; i < needS && triOrder.length; i++) triSampleCounts[triOrder[i % triOrder.length]]++;
    }

    // 3. 采样
    const nP = this.particleCount;
    const posArr = new Float32Array(nP * 3);
    const normArr = new Float32Array(nP * 3);
    const siArr = new Uint16Array(nP * 4);
    const swArr = new Float32Array(nP * 4);
    const colorArr = new Float32Array(nP * 3);
    const randomArr = new Float32Array(nP);
    const heightArr = new Float32Array(nP);
    const sizeVarArr = new Float32Array(nP);
    const depthLayerArr = new Float32Array(nP);
    const curvatureArr = new Float32Array(nP);

    // 高度范围
    let minY = Infinity, maxY = -Infinity;
    for (let i = 0; i < posAttr.count; i++) {
      const y = getComp(posAttr, i, 1);
      if (y < minY) minY = y;
      if (y > maxY) maxY = y;
    }
    const heightRange = maxY - minY || 1;

    // 预计算每个三角面的邻接信息（用于曲率估算）
    // 简化：用相邻顶点法线差异近似曲率
    // 为了性能，我们用顶点索引的"邻接面数量"近似
    const vertexFaceCount = new Uint16Array(posAttr.count);
    for (let i = 0; i < triCount; i++) {
      vertexFaceCount[indexAttr.getX(i * 3)]++;
      vertexFaceCount[indexAttr.getX(i * 3 + 1)]++;
      vertexFaceCount[indexAttr.getX(i * 3 + 2)]++;
    }
    // 面越多的顶点 → 越可能在边缘/高曲率区域
    let maxFaceCount = 0;
    for (let i = 0; i < vertexFaceCount.length; i++) {
      if (vertexFaceCount[i] > maxFaceCount) maxFaceCount = vertexFaceCount[i];
    }

    const nA = new THREE.Vector3();
    const nB = new THREE.Vector3();
    const nC = new THREE.Vector3();
    let pIdx = 0;
    let _ldkSingle = 0;
    const _barySingle = [0, 0, 0];
    for (let ti = 0; ti < triCount; ti++) {
      const nSamples = triSampleCounts[ti];
      if (nSamples === 0) continue;

      const ai = indexAttr.getX(ti * 3);
      const bi = indexAttr.getX(ti * 3 + 1);
      const ci = indexAttr.getX(ti * 3 + 2);

      getPos(posAttr, ai, vA);
      getPos(posAttr, bi, vB);
      getPos(posAttr, ci, vC);
      getPos(normAttr, ai, nA);
      getPos(normAttr, bi, nB);
      getPos(normAttr, ci, nC);

      // 计算三角面的"边缘度"（用顶点邻接面数量近似）
      const faceCountAvg = (vertexFaceCount[ai] + vertexFaceCount[bi] + vertexFaceCount[ci]) / 3;
      const triCurvature = Math.min(1, faceCountAvg / Math.max(1, maxFaceCount));

      // 预获取 UV（如果有纹理采样）
      let uvA0 = 0, uvA1 = 0, uvB0 = 0, uvB1 = 0, uvC0 = 0, uvC1 = 0;
      if (textureUvAttr) {
        uvA0 = getComp(textureUvAttr, ai, 0); uvA1 = getComp(textureUvAttr, ai, 1);
        uvB0 = getComp(textureUvAttr, bi, 0); uvB1 = getComp(textureUvAttr, bi, 1);
        uvC0 = getComp(textureUvAttr, ci, 0); uvC1 = getComp(textureUvAttr, ci, 1);
      }

      for (let s = 0; s < nSamples && pIdx < surfaceCount; s++) {
        // 三角形内低差异采样
        _baryLowDiscrepancy(_ldkSingle++, _barySingle);
        const r1 = _barySingle[0], r2 = _barySingle[1], r3 = _barySingle[2];

        // 位置
        const px = vA.x*r1 + vB.x*r2 + vC.x*r3;
        const py = vA.y*r1 + vB.y*r2 + vC.y*r3;
        const pz = vA.z*r1 + vB.z*r2 + vC.z*r3;
        posArr[pIdx*3] = px;
        posArr[pIdx*3+1] = py;
        posArr[pIdx*3+2] = pz;

        // 法线
        const nx = nA.x*r1 + nB.x*r2 + nC.x*r3;
        const ny = nA.y*r1 + nB.y*r2 + nC.y*r3;
        const nz = nA.z*r1 + nB.z*r2 + nC.z*r3;
        const nl = Math.hypot(nx, ny, nz) || 1;
        normArr[pIdx*3] = nx / nl;
        normArr[pIdx*3+1] = ny / nl;
        normArr[pIdx*3+2] = nz / nl;

        // 蒙皮数据
        for (let j = 0; j < 4; j++) {
          const sA = getComp(siAttr, ai, j);
          const sB = getComp(siAttr, bi, j);
          const sC = getComp(siAttr, ci, j);
          siArr[pIdx * 4 + j] = Math.round(sA * r1 + sB * r2 + sC * r3);

          const wA = getComp(swAttr, ai, j);
          const wB = getComp(swAttr, bi, j);
          const wC = getComp(swAttr, ci, j);
          swArr[pIdx * 4 + j] = wA * r1 + wB * r2 + wC * r3;
        }

        // 归一化权重
        let wSum = 0;
        for (let j = 0; j < 4; j++) wSum += swArr[pIdx * 4 + j];
        if (wSum > 0) {
          for (let j = 0; j < 4; j++) swArr[pIdx * 4 + j] /= wSum;
        } else {
          swArr[pIdx * 4] = 1;
        }

        // 颜色（优先纹理采样 → 顶点颜色 → 统一基色）
        const shade = 0.85 + Math.random() * 0.3;
        let cr, cg, cb;
        if (textureImageData && textureUvAttr) {
          // 纹理采样：双线性插值 UV，从预读 ImageData 快速取样
          const uu = uvA0*r1 + uvB0*r2 + uvC0*r3;
          const vv = uvA1*r1 + uvB1*r2 + uvC1*r3;
          const u = Math.max(0, Math.min(0.9999, uu));
          const v = Math.max(0, Math.min(0.9999, vv));
          const px = Math.floor(u * textureW);
          const py = Math.floor((1 - v) * textureH); // V 翻转（Three.js UV原点在左上）
          const idx = (py * textureW + px) * 4;
          const data = textureImageData.data;
          cr = (data[idx] / 255) * shade;
          cg = (data[idx + 1] / 255) * shade;
          cb = (data[idx + 2] / 255) * shade;
          // 如果纹理 alpha 为 0，回退到基色
          if (data[idx + 3] < 10) { cr = baseColorR * shade; cg = baseColorG * shade; cb = baseColorB * shade; }
        } else if (colorAttr) {
          cr = getComp(colorAttr, ai, 0) * r1 + getComp(colorAttr, bi, 0) * r2 + getComp(colorAttr, ci, 0) * r3;
          cg = getComp(colorAttr, ai, 1) * r1 + getComp(colorAttr, bi, 1) * r2 + getComp(colorAttr, ci, 1) * r3;
          cb = getComp(colorAttr, ai, 2) * r1 + getComp(colorAttr, bi, 2) * r2 + getComp(colorAttr, ci, 2) * r3;
          cr *= shade; cg *= shade; cb *= shade;
        } else {
          cr = baseColorR * shade;
          cg = baseColorG * shade;
          cb = baseColorB * shade;
        }
        colorArr[pIdx*3] = cr;
        colorArr[pIdx*3+1] = cg;
        colorArr[pIdx*3+2] = cb;

        randomArr[pIdx] = Math.random();
        heightArr[pIdx] = (py - minY) / heightRange;
        sizeVarArr[pIdx] = 0.65 + Math.random() * 0.7; // 0.65 ~ 1.35
        depthLayerArr[pIdx] = 0;
        curvatureArr[pIdx] = triCurvature * (0.5 + Math.random() * 0.5);

        pIdx++;
      }
    }

    // ── 采样内层粒子 ──
    for (let i = 0; i < innerCount && pIdx < nP; i++) {
      const srcIdx = Math.floor(Math.random() * surfaceCount);
      const sx = posArr[srcIdx*3], sy = posArr[srcIdx*3+1], sz = posArr[srcIdx*3+2];
      const nx = normArr[srcIdx*3], ny = normArr[srcIdx*3+1], nz = normArr[srcIdx*3+2];

      const offset = 0.025 + Math.random() * 0.07;
      posArr[pIdx*3] = sx - nx * offset;
      posArr[pIdx*3+1] = sy - ny * offset;
      posArr[pIdx*3+2] = sz - nz * offset;

      normArr[pIdx*3] = nx;
      normArr[pIdx*3+1] = ny;
      normArr[pIdx*3+2] = nz;

      for (let j = 0; j < 4; j++) {
        siArr[pIdx*4+j] = siArr[srcIdx*4+j];
        swArr[pIdx*4+j] = swArr[srcIdx*4+j];
      }

      // 内层稍暗
      colorArr[pIdx*3] = colorArr[srcIdx*3] * 0.7;
      colorArr[pIdx*3+1] = colorArr[srcIdx*3+1] * 0.75;
      colorArr[pIdx*3+2] = colorArr[srcIdx*3+2] * 0.85;

      randomArr[pIdx] = Math.random();
      heightArr[pIdx] = heightArr[srcIdx];
      sizeVarArr[pIdx] = 0.4 + Math.random() * 0.5;
      depthLayerArr[pIdx] = 1;
      curvatureArr[pIdx] = 0;

      pIdx++;
    }

    // 保存原始数据
    this._origPositions = new Float32Array(posArr);
    this._origNormals = new Float32Array(normArr);
    this._skinIndices = siArr;
    this._skinWeights = swArr;

    console.log(`[ParticleChar V3] Sampled ${pIdx} particles (${surfaceCount} surface + ${innerCount} inner) from ${triCount} triangles`);

    // 4. 创建几何体（核心层和辉光层共享同一份几何体）
    this.geometry = new THREE.BufferGeometry();
    this.geometry.setAttribute('position', new THREE.BufferAttribute(posArr, 3));
    this.geometry.setAttribute('aNormal', new THREE.BufferAttribute(normArr, 3));
    this.geometry.setAttribute('aColor', new THREE.BufferAttribute(colorArr, 3));
    this.geometry.setAttribute('aRandom', new THREE.BufferAttribute(randomArr, 1));
    this.geometry.setAttribute('aHeight', new THREE.BufferAttribute(heightArr, 1));
    this.geometry.setAttribute('aSizeVar', new THREE.BufferAttribute(sizeVarArr, 1));
    this.geometry.setAttribute('aDepthLayer', new THREE.BufferAttribute(depthLayerArr, 1));
    this.geometry.setAttribute('aCurvature', new THREE.BufferAttribute(curvatureArr, 1));
    this.geometry.setAttribute('aSkinIndex', new THREE.BufferAttribute(siArr, 4));
    this.geometry.setAttribute('aSkinWeight', new THREE.BufferAttribute(swArr, 4));

    // 5. 创建核心层材质（Normal混合 + 定义清晰轮廓）
    this.coreMaterial = new THREE.ShaderMaterial({
      uniforms: {
        uTime: { value: 0 },
        uMoodIntensity: { value: 0 },
        uMoodColor: { value: new THREE.Color(0xffeedd) },
        uParticleSize: { value: this.baseSize },
        uDisperse: { value: 0 },
        uLightDir: { value: this.lightDir },
        uLightColor: { value: this.lightColor },
        uAmbientColor: { value: this.ambientColor },
        uRimPower: { value: 2.0 },
        uGlowMode: { value: 0 },
        // GPU 骨骼蒙皮
        uBoneMatrices: { value: new Array(100).fill(null).map(() => new THREE.Matrix4()) },
        uBindMatrix: { value: new THREE.Matrix4() },
        uBindMatrixInverse: { value: new THREE.Matrix4() },
        uModelMatrix: { value: new THREE.Matrix4() },
        uBoneCount: { value: 0 },
      },
      vertexShader,
      fragmentShader: coreFragmentShader,
      transparent: true,
      depthWrite: false,
      depthTest: true,
      blending: THREE.NormalBlending,
    });

    // 6. 创建辉光层材质（Additive混合 + 发光感）
    this.glowMaterial = new THREE.ShaderMaterial({
      uniforms: {
        uTime: { value: 0 },
        uMoodIntensity: { value: 0 },
        uMoodColor: { value: new THREE.Color(0xffeedd) },
        uParticleSize: { value: this.baseSize },
        uDisperse: { value: 0 },
        uLightDir: { value: this.lightDir },
        uLightColor: { value: this.lightColor },
        uAmbientColor: { value: this.ambientColor },
        uRimPower: { value: 2.0 },
        uGlowMode: { value: 1 },
        // GPU 骨骼蒙皮
        uBoneMatrices: { value: new Array(100).fill(null).map(() => new THREE.Matrix4()) },
        uBindMatrix: { value: new THREE.Matrix4() },
        uBindMatrixInverse: { value: new THREE.Matrix4() },
        uModelMatrix: { value: new THREE.Matrix4() },
        uBoneCount: { value: 0 },
      },
      vertexShader,
      fragmentShader: glowFragmentShader,
      transparent: true,
      depthWrite: false,
      depthTest: true,
      blending: THREE.AdditiveBlending,
    });

    // 7. 创建两个 Points 对象
    this.corePoints = new THREE.Points(this.geometry, this.coreMaterial);
    this.corePoints.frustumCulled = false;
    this.corePoints.visible = false;

    this.glowPoints = new THREE.Points(this.geometry, this.glowMaterial);
    this.glowPoints.frustumCulled = false;
    this.glowPoints.visible = false;
    // 辉光层在核心层后面渲染（先渲染辉光，再渲染核心）
    this.glowPoints.renderOrder = -1;
    this.corePoints.renderOrder = 0;

    // 初始化骨骼矩阵 uniform（GPU 蒙皮）
    if (this.skeleton && this.skinnedMesh) {
      this.skeleton.update();
      this.skinnedMesh.updateMatrixWorld(true);

      const boneMatrices = this.skeleton.boneMatrices;
      const boneCount = Math.min(this.skeleton.bones.length, 100);

      const coreBones = this.coreMaterial.uniforms.uBoneMatrices.value;
      const glowBones = this.glowMaterial.uniforms.uBoneMatrices.value;

      for (let i = 0; i < boneCount; i++) {
        coreBones[i].fromArray(boneMatrices, i * 16);
        glowBones[i].fromArray(boneMatrices, i * 16);
      }

      this.coreMaterial.uniforms.uBindMatrix.value.copy(this.skinnedMesh.bindMatrix);
      this.coreMaterial.uniforms.uBindMatrixInverse.value.copy(this.skinnedMesh.bindMatrixInverse);
      this.coreMaterial.uniforms.uModelMatrix.value.copy(this.skinnedMesh.matrixWorld);
      this.coreMaterial.uniforms.uBoneCount.value = boneCount;

      this.glowMaterial.uniforms.uBindMatrix.value.copy(this.skinnedMesh.bindMatrix);
      this.glowMaterial.uniforms.uBindMatrixInverse.value.copy(this.skinnedMesh.bindMatrixInverse);
      this.glowMaterial.uniforms.uModelMatrix.value.copy(this.skinnedMesh.matrixWorld);
      this.glowMaterial.uniforms.uBoneCount.value = boneCount;
    }

    console.log(`[ParticleChar V8] ✅ Init OK: ${pIdx} particles (GPU skinning, ${this.skeleton?.bones.length || 0} bones)`);

    console.log('[ParticleChar V3] Initialized with', pIdx, 'particles (dual-layer rendering)');
    return true;
  }

  /**
   * 从静态 Mesh（无骨骼蒙皮）表面采样粒子
   * 用于羽绒服等静态模型，通过 shader 动画弥补没有骨骼动画的不足
   * @param {THREE.Mesh} mesh - 普通 Mesh
   * @param {number} count - 粒子数量
   * @param {THREE.Object3D} parentModel - 父模型
   */
  initFromStaticMesh(mesh, count = null, parentModel = null) {
    if (count) this.particleCount = count;
    this.staticMesh = mesh;
    this.parentModel = parentModel;
    this._isStatic = true;

    // 更新世界矩阵
    mesh.updateMatrixWorld(true);

    const geo = mesh.geometry;

    // 提取材质颜色
    let baseColorR = 0.95, baseColorG = 0.92, baseColorB = 0.88;
    if (mesh.material) {
      const mat = Array.isArray(mesh.material) ? mesh.material[0] : mesh.material;
      if (mat.color) {
        baseColorR = mat.color.r;
        baseColorG = mat.color.g;
        baseColorB = mat.color.b;
      }
    }

    // 交错属性提取
    function extractAttr(attr) {
      if (!attr) return null;
      if (!attr.isInterleavedBufferAttribute) return attr;
      const itemSize = attr.itemSize;
      const count = attr.count;
      const arr = new Float32Array(count * itemSize);
      for (let i = 0; i < count; i++) {
        for (let j = 0; j < itemSize; j++) {
          arr[i * itemSize + j] = attr.array[i * attr.data.stride + attr.offset + j];
        }
      }
      return new THREE.BufferAttribute(arr, itemSize);
    }

    const posAttr = extractAttr(geo.attributes.position) || geo.attributes.position;
    const normAttr = extractAttr(geo.attributes.normal) || geo.attributes.normal;
    const colorAttr = extractAttr(geo.attributes.color) || geo.attributes.color;
    const indexAttr = geo.index;

    if (!indexAttr) {
      console.warn('[ParticleChar] Static mesh has no index');
      return false;
    }

    function getComp(attr, index, component) {
      if (attr.getComponent) return attr.getComponent(index, component);
      return attr.array[index * (attr.itemSize || 3) + component];
    }

    // 按三角面面积加权采样
    const triCount = indexAttr.count / 3;
    const areas = new Float32Array(triCount);
    let totalArea = 0;

    const vA = new THREE.Vector3();
    const vB = new THREE.Vector3();
    const vC = new THREE.Vector3();
    const AB = new THREE.Vector3();
    const AC = new THREE.Vector3();

    function getPos(attr, idx, vec) {
      vec.set(getComp(attr, idx, 0), getComp(attr, idx, 1), getComp(attr, idx, 2));
    }

    for (let i = 0; i < triCount; i++) {
      const ai = indexAttr.getX(i * 3);
      const bi = indexAttr.getX(i * 3 + 1);
      const ci = indexAttr.getX(i * 3 + 2);
      getPos(posAttr, ai, vA);
      getPos(posAttr, bi, vB);
      getPos(posAttr, ci, vC);
      AB.subVectors(vB, vA);
      AC.subVectors(vC, vA);
      AB.cross(AC);
      areas[i] = AB.length() * 0.5;
      totalArea += areas[i];
    }

    // 75% 表层 + 25% 内层（静态模型更蓬松）
    const surfaceCount = Math.floor(this.particleCount * 0.75);
    const innerCount = this.particleCount - surfaceCount;

    const triSampleCounts = new Int32Array(triCount);
    let assigned = 0;
    for (let i = 0; i < triCount; i++) {
      const n = Math.floor(areas[i] / totalArea * surfaceCount);
      triSampleCounts[i] = n;
      assigned += n;
    }
    // 余数分配
    let rem = surfaceCount - assigned;
    while (rem > 0) {
      const idx = Math.floor(Math.random() * triCount);
      triSampleCounts[idx]++;
      rem--;
    }

    // 计算模型高度范围
    let minY = Infinity, maxY = -Infinity;
    for (let i = 0; i < posAttr.count; i++) {
      const y = getComp(posAttr, i, 1);
      if (y < minY) minY = y;
      if (y > maxY) maxY = y;
    }
    const heightRange = maxY - minY || 1;

    // 粒子属性数组
    const positions = new Float32Array(this.particleCount * 3);
    const normals = new Float32Array(this.particleCount * 3);
    const colors = new Float32Array(this.particleCount * 3);
    const randoms = new Float32Array(this.particleCount);
    const heights = new Float32Array(this.particleCount);
    const sizeVars = new Float32Array(this.particleCount);
    const depthLayers = new Float32Array(this.particleCount);
    const curvatures = new Float32Array(this.particleCount);
    const driftDirs = new Float32Array(this.particleCount * 2); // xz 方向偏移
    const phases = new Float32Array(this.particleCount); // 漂浮相位

    const nA = new THREE.Vector3();
    const nB = new THREE.Vector3();
    const nC = new THREE.Vector3();

    function getNorm(attr, idx, vec) {
      if (!attr) { vec.set(0, 1, 0); return; }
      vec.set(getComp(attr, idx, 0), getComp(attr, idx, 1), getComp(attr, idx, 2));
    }

    function getColor(colorAttr, idx) {
      if (!colorAttr) return [baseColorR, baseColorG, baseColorB];
      return [getComp(colorAttr, idx, 0), getComp(colorAttr, idx, 1), getComp(colorAttr, idx, 2)];
    }

    let pIdx = 0;

    // 采样表层粒子
    for (let t = 0; t < triCount; t++) {
      const n = triSampleCounts[t];
      if (n === 0) continue;
      const ai = indexAttr.getX(t * 3);
      const bi = indexAttr.getX(t * 3 + 1);
      const ci = indexAttr.getX(t * 3 + 2);
      getPos(posAttr, ai, vA); getPos(posAttr, bi, vB); getPos(posAttr, ci, vC);
      getNorm(normAttr, ai, nA); getNorm(normAttr, bi, nB); getNorm(normAttr, ci, nC);
      const cA = getColor(colorAttr, ai);

      for (let s = 0; s < n && pIdx < this.particleCount; s++) {
        const u = Math.random();
        const v = Math.random() * (1 - u);
        const w = 1 - u - v;

        const px = u * vA.x + v * vB.x + w * vC.x;
        const py = u * vA.y + v * vB.y + w * vC.y;
        const pz = u * vA.z + v * vB.z + w * vC.z;

        const nx = u * nA.x + v * nB.x + w * nC.x;
        const ny = u * nA.y + v * nB.y + w * nC.y;
        const nz = u * nA.z + v * nB.z + w * nC.z;

        positions[pIdx * 3] = px;
        positions[pIdx * 3 + 1] = py;
        positions[pIdx * 3 + 2] = pz;

        normals[pIdx * 3] = nx;
        normals[pIdx * 3 + 1] = ny;
        normals[pIdx * 3 + 2] = nz;

        colors[pIdx * 3] = cA[0];
        colors[pIdx * 3 + 1] = cA[1];
        colors[pIdx * 3 + 2] = cA[2];

        randoms[pIdx] = Math.random();
        heights[pIdx] = (py - minY) / heightRange;
        sizeVars[pIdx] = 0.7 + Math.random() * 0.6;
        depthLayers[pIdx] = 0;
        curvatures[pIdx] = 0;
        driftDirs[pIdx * 2] = (Math.random() - 0.5) * 2;
        driftDirs[pIdx * 2 + 1] = (Math.random() - 0.5) * 2;
        phases[pIdx] = Math.random() * Math.PI * 2;

        pIdx++;
      }
    }

    // 采样内层粒子（更蓬松，模拟羽绒服填充感）
    const innerPerTri = Math.ceil(innerCount / triCount);
    for (let t = 0; t < triCount && pIdx < this.particleCount; t++) {
      const ai = indexAttr.getX(t * 3);
      const bi = indexAttr.getX(t * 3 + 1);
      const ci = indexAttr.getX(t * 3 + 2);
      getPos(posAttr, ai, vA); getPos(posAttr, bi, vB); getPos(posAttr, ci, vC);
      getNorm(normAttr, ai, nA); getNorm(normAttr, bi, nB); getNorm(normAttr, ci, nC);
      const cA = getColor(colorAttr, ai);

      // 三角面中心
      const cx = (vA.x + vB.x + vC.x) / 3;
      const cy = (vA.y + vB.y + vC.y) / 3;
      const cz = (vA.z + vB.z + vC.z) / 3;
      const cnx = (nA.x + nB.x + nC.x) / 3;
      const cny = (nA.y + nB.y + nC.y) / 3;
      const cnz = (nA.z + nB.z + nC.z) / 3;

      for (let s = 0; s < innerPerTri && pIdx < this.particleCount; s++) {
        // 沿法线向内偏移 + 随机扰动
        const depth = 0.02 + Math.random() * 0.08;
        const jitter = 0.01 + Math.random() * 0.02;

        positions[pIdx * 3] = cx - cnx * depth + (Math.random() - 0.5) * jitter;
        positions[pIdx * 3 + 1] = cy - cny * depth + (Math.random() - 0.5) * jitter;
        positions[pIdx * 3 + 2] = cz - cnz * depth + (Math.random() - 0.5) * jitter;

        normals[pIdx * 3] = cnx;
        normals[pIdx * 3 + 1] = cny;
        normals[pIdx * 3 + 2] = cnz;

        // 内层颜色稍浅
        colors[pIdx * 3] = cA[0] * 1.1;
        colors[pIdx * 3 + 1] = cA[1] * 1.05;
        colors[pIdx * 3 + 2] = cA[2];

        randoms[pIdx] = Math.random();
        heights[pIdx] = (cy - minY) / heightRange;
        sizeVars[pIdx] = 0.5 + Math.random() * 0.4;
        depthLayers[pIdx] = 0.3 + Math.random() * 0.5;
        curvatures[pIdx] = 0;
        driftDirs[pIdx * 2] = (Math.random() - 0.5);
        driftDirs[pIdx * 2 + 1] = (Math.random() - 0.5);
        phases[pIdx] = Math.random() * Math.PI * 2;

        pIdx++;
      }
    }

    // 计算曲率（边缘度）— 简单版本：比较每个粒子法线与相邻粒子
    // 简化：用高度梯度近似边缘
    for (let i = 0; i < pIdx; i++) {
      // 基于随机值模拟曲率分布（边缘粒子更明显）
      curvatures[i] = Math.pow(randoms[i], 3) * 0.8;
    }

    // 裁剪到实际数量
    const actualCount = pIdx;

    // 构建 geometry
    this.geometry = new THREE.BufferGeometry();
    this.geometry.setAttribute('position', new THREE.BufferAttribute(positions.slice(0, actualCount * 3), 3));
    this.geometry.setAttribute('aNormal', new THREE.BufferAttribute(normals.slice(0, actualCount * 3), 3));
    this.geometry.setAttribute('aColor', new THREE.BufferAttribute(colors.slice(0, actualCount * 3), 3));
    this.geometry.setAttribute('aRandom', new THREE.BufferAttribute(randoms.slice(0, actualCount), 1));
    this.geometry.setAttribute('aHeight', new THREE.BufferAttribute(heights.slice(0, actualCount), 1));
    this.geometry.setAttribute('aSizeVar', new THREE.BufferAttribute(sizeVars.slice(0, actualCount), 1));
    this.geometry.setAttribute('aDepthLayer', new THREE.BufferAttribute(depthLayers.slice(0, actualCount), 1));
    this.geometry.setAttribute('aCurvature', new THREE.BufferAttribute(curvatures.slice(0, actualCount), 1));
    this.geometry.setAttribute('aDriftDir', new THREE.BufferAttribute(driftDirs.slice(0, actualCount * 2), 2));
    this.geometry.setAttribute('aPhase', new THREE.BufferAttribute(phases.slice(0, actualCount), 1));

    // 创建静态模型专用材质
    this._createStaticMaterials();

    // 创建 Points
    this.corePoints = new THREE.Points(this.geometry, this.coreMaterial);
    this.corePoints.frustumCulled = false;
    this.corePoints.visible = false;

    this.glowPoints = new THREE.Points(this.geometry, this.glowMaterial);
    this.glowPoints.frustumCulled = false;
    this.glowPoints.visible = false;
    this.glowPoints.renderOrder = -1;
    this.corePoints.renderOrder = 0;

    console.log(`[ParticleChar Static] ✅ Init OK: ${actualCount} particles (static mesh, fluffy mode)`);
    return true;
  }

  /**
   * 创建静态模型专用材质
   * 特色：漂浮、呼吸、雪花飘散、温暖发光、缓慢旋转
   */
  _createStaticMaterials() {
    const staticVertexShader = /* glsl */ `
uniform float uTime;
uniform float uMoodIntensity;
uniform vec3 uMoodColor;
uniform float uParticleSize;
uniform float uDisperse;
uniform vec3 uLightDir;
uniform vec3 uLightColor;
uniform vec3 uAmbientColor;
uniform float uRimPower;
uniform float uGlowMode;
uniform mat4  uModelMatrix;
uniform float uFloatAmount;
uniform vec3  uMouseWorld;
uniform float uMouseRadius;
uniform float uMouseStrength;
uniform float uFlowSpeed;

attribute vec3 aNormal;
attribute vec3 aColor;
attribute float aRandom;
attribute float aHeight;
attribute float aSizeVar;
attribute float aDepthLayer;
attribute float aCurvature;
attribute vec2  aDriftDir;
attribute float aPhase;

varying vec3 vColor;
varying float vAlpha;
varying float vRandom;
varying float vHeight;
varying float vDepthLayer;
varying float vLightFactor;
varying float vCurvature;
varying float vMouseDist;

vec3 computeTangent(vec3 normal, float seed) {
  vec3 up = abs(normal.y) < 0.99 ? vec3(0.0, 1.0, 0.0) : vec3(1.0, 0.0, 0.0);
  vec3 t = normalize(cross(normal, up));
  vec3 b = cross(normal, t);
  float twist = sin(seed * 6.2831) * 0.6;
  return normalize(t + b * twist);
}

void main() {
  // 从 mesh 局部空间转到世界空间
  vec4 worldPos = uModelMatrix * vec4(position, 1.0);
  vec3 pos = worldPos.xyz;

  // 法线变换
  vec3 normal = normalize(mat3(uModelMatrix) * aNormal);

  // 切向方向（用于表面流动）
  vec3 tangent = computeTangent(normal, aRandom + aPhase);
  vec3 bitangent = cross(normal, tangent);

  // ===== 表面流动：沿切向+副法线螺旋流动 =====
  float flowT = uTime * uFlowSpeed + aPhase * 3.0;
  vec3 flowOffset = tangent * sin(flowT * 0.8) * 0.05 * (0.3 + aRandom * 0.7);
  flowOffset += bitangent * cos(flowT * 0.6 + aPhase) * 0.04 * (0.2 + aRandom * 0.5);
  pos += flowOffset;

  // 流动循环淡入淡出（粒子自然出现/消失）
  float flowCycle = fract(flowT * 0.25 + aRandom * 0.7);

  // 情绪驱动的法线方向扩散
  float dispAmount = uDisperse * (0.3 + aRandom * 0.7);
  pos += normal * dispAmount;

  // 漂浮动画（更慢、更柔和，像云）
  float t = uTime * 0.4 + aPhase;
  float floatY = sin(t * (0.4 + aRandom * 0.3)) * uFloatAmount * (0.3 + aRandom * 0.4);
  float floatX = sin(t * (0.25 + aRandom * 0.2) + aPhase) * uFloatAmount * 0.25 * aDriftDir.x;
  float floatZ = cos(t * (0.3 + aRandom * 0.25) + aPhase) * uFloatAmount * 0.25 * aDriftDir.y;
  pos.y += floatY;
  pos.x += floatX;
  pos.z += floatZ;

  // 呼吸缩放（更慢更柔）
  float breath = sin(uTime * 0.4 + aPhase * 0.5) * 0.5 + 0.5;
  pos += normal * breath * uFloatAmount * 0.25 * (0.15 + aRandom * 0.25);

  // 情绪驱动的脉动
  float pulse = sin(uTime * (1.0 + aRandom * 1.5) + aRandom * 6.28) * 0.5 + 0.5;
  pos += normal * uMoodIntensity * pulse * 0.06;

  // ===== 鼠标斥力 =====
  vec3 toMouse = pos - uMouseWorld;
  float mouseDist = length(toMouse);
  float mouseInfluence = 1.0 - smoothstep(0.0, uMouseRadius, mouseDist);
  vec3 pushDir = normalize(toMouse + normal * 0.3);
  float pushStrength = mouseInfluence * uMouseStrength * (0.5 + aRandom * 0.8);
  pos += pushDir * pushStrength;
  vMouseDist = mouseDist;

  // 光照计算
  float diff = max(dot(normal, normalize(uLightDir)), 0.0);
  float halfLambert = diff * 0.5 + 0.5;

  // 边缘光
  vec4 mvPosition = viewMatrix * vec4(pos, 1.0);
  vec3 viewDir = normalize(-mvPosition.xyz);
  float rim = 1.0 - max(dot(normal, viewDir), 0.0);
  rim = pow(rim, uRimPower);

  float ambient = 0.65;
  float diffuseTerm = halfLambert * 0.35;
  float rimTerm = rim * 0.5 * (0.5 + uMoodIntensity * 0.6);

  vLightFactor = ambient + diffuseTerm + rimTerm;

  // 粒子尺寸：更小更细腻
  float sizeMul = aSizeVar * 0.7;
  sizeMul *= 1.0 + uMoodIntensity * 0.5;
  sizeMul *= 0.85 + aHeight * 0.3;
  sizeMul *= 1.0 - aDepthLayer * 0.35;
  sizeMul *= 1.0 + aCurvature * 0.5;

  // 呼吸影响尺寸
  sizeMul *= 0.93 + breath * 0.14 * (0.3 + uMoodIntensity * 0.3);

  // 鼠标附近粒子变大变亮
  sizeMul *= 1.0 + mouseInfluence * 0.5;

  if (uGlowMode > 0.5) {
    sizeMul *= 3.0;
  }

  gl_Position = projectionMatrix * mvPosition;

  float size = uParticleSize * sizeMul;
  gl_PointSize = size * (300.0 / -mvPosition.z);

  // 颜色：暖白色调 + 情绪色
  vec3 baseCol = mix(aColor, uMoodColor, uMoodIntensity * 0.35);
  vec3 litColor = baseCol * uAmbientColor * 0.5 + baseCol * uLightColor * (diffuseTerm + rimTerm * 0.7);
  vColor = mix(litColor, uMoodColor, uMoodIntensity * 0.4 * rim);

  // 鼠标附近更亮
  vColor += uMoodColor * mouseInfluence * 0.4;

  // 边缘更亮
  vColor += aCurvature * 0.2;

  // 透明度
  vAlpha = (0.8 - uDisperse * 0.15) * (1.0 - aDepthLayer * 0.4);
  vAlpha *= 0.7 + uMoodIntensity * 0.4;
  // 流动循环淡入淡出
  float fadeIn = smoothstep(0.0, 0.15, flowCycle);
  float fadeOut = smoothstep(1.0, 0.85, flowCycle);
  vAlpha *= min(fadeIn, fadeOut) * 0.5 + 0.5;

  if (uGlowMode > 0.5) {
    vAlpha *= 0.22;
  }

  vRandom = aRandom;
  vHeight = aHeight;
  vDepthLayer = aDepthLayer;
  vCurvature = aCurvature;
}
`;

    const staticCoreFrag = /* glsl */ `
uniform float uTime;
uniform float uMoodIntensity;
uniform vec3 uMoodColor;
uniform float uMouseStrength;

varying vec3 vColor;
varying float vAlpha;
varying float vRandom;
varying float vHeight;
varying float vDepthLayer;
varying float vLightFactor;
varying float vCurvature;
varying float vMouseDist;

void main() {
  vec2 uv = gl_PointCoord - vec2(0.5);
  float dist = length(uv);

  if (dist > 0.5) discard;

  // 更柔和的高斯轮廓
  float core = exp(-dist * dist * 14.0);
  float soft = exp(-dist * dist * 4.0);
  float alpha = smoothstep(0.5, 0.08, dist);

  // 柔和闪烁
  float twinkle = sin(uTime * (1.0 + vRandom * 1.5) + vRandom * 12.566) * 0.5 + 0.5;
  float twinkleAmount = 0.08 + uMoodIntensity * 0.2;

  // 高度渐变
  float heightGlow = 0.75 + vHeight * 0.4;

  // 组合强度
  float intensity = (core * 0.85 + soft * 0.25) * vLightFactor * heightGlow;
  intensity *= 0.92 + twinkle * twinkleAmount;

  // 暖白核心
  vec3 warmWhite = vec3(1.0, 0.97, 0.92);
  vec3 finalColor = mix(vColor, warmWhite, core * 0.45);
  finalColor *= intensity;

  // 情绪辉光
  finalColor += uMoodColor * uMoodIntensity * 0.18 * soft;

  float finalAlpha = vAlpha * (core * 0.7 + alpha * 0.3);
  finalAlpha = min(finalAlpha, 1.0);

  gl_FragColor = vec4(finalColor, finalAlpha);
}
`;

    const staticGlowFrag = /* glsl */ `
uniform float uTime;
uniform float uMoodIntensity;
uniform vec3 uMoodColor;
uniform float uMouseStrength;

varying vec3 vColor;
varying float vAlpha;
varying float vRandom;
varying float vHeight;
varying float vDepthLayer;
varying float vLightFactor;
varying float vCurvature;
varying float vMouseDist;

void main() {
  vec2 uv = gl_PointCoord - vec2(0.5);
  float dist = length(uv);

  if (dist > 0.5) discard;

  // 超柔和高斯光晕
  float glow = exp(-dist * dist * 4.5);
  float outer = smoothstep(0.5, 0.0, dist);
  float intensity = glow * 0.7 + outer * 0.3;

  // 缓慢闪烁
  float twinkle = sin(uTime * (0.8 + vRandom * 1.2) + vRandom * 9.0) * 0.5 + 0.5;
  intensity *= 0.75 + twinkle * 0.5 * (0.3 + uMoodIntensity * 0.5);

  // 高度渐变
  intensity *= 0.75 + vHeight * 0.35;

  // 光照因子
  intensity *= vLightFactor * 0.55 + 0.45;

  // 暖色 + 情绪色
  vec3 warmTint = vec3(1.0, 0.95, 0.85);
  vec3 glowColor = mix(vColor * warmTint, uMoodColor, 0.3 + uMoodIntensity * 0.4);

  vec3 finalColor = glowColor * intensity;

  // 情绪额外辉光
  finalColor += uMoodColor * uMoodIntensity * 0.3 * glow;

  float finalAlpha = vAlpha * (glow * 0.6 + outer * 0.4);
  finalAlpha = min(finalAlpha, 0.8);

  gl_FragColor = vec4(finalColor, finalAlpha);
}
`;

    this.coreMaterial = new THREE.ShaderMaterial({
      uniforms: {
        uTime: { value: 0 },
        uMoodIntensity: { value: 0 },
        uMoodColor: { value: new THREE.Color(0xffeedd) },
        uParticleSize: { value: this.baseSize },
        uDisperse: { value: 0 },
        uLightDir: { value: this.lightDir },
        uLightColor: { value: this.lightColor },
        uAmbientColor: { value: this.ambientColor },
        uRimPower: { value: 2.0 },
        uGlowMode: { value: 0 },
        uModelMatrix: { value: new THREE.Matrix4() },
        uFloatAmount: { value: 0.025 },
        uMouseWorld: { value: new THREE.Vector3(0, 0, -10) },
        uMouseRadius: { value: 0.35 },
        uMouseStrength: { value: 0.08 },
        uFlowSpeed: { value: 1.0 },
      },
      vertexShader: staticVertexShader,
      fragmentShader: staticCoreFrag,
      transparent: true,
      depthWrite: false,
      depthTest: true,
      blending: THREE.NormalBlending,
    });

    this.glowMaterial = new THREE.ShaderMaterial({
      uniforms: {
        uTime: { value: 0 },
        uMoodIntensity: { value: 0 },
        uMoodColor: { value: new THREE.Color(0xffeedd) },
        uParticleSize: { value: this.baseSize },
        uDisperse: { value: 0 },
        uLightDir: { value: this.lightDir },
        uLightColor: { value: this.lightColor },
        uAmbientColor: { value: this.ambientColor },
        uRimPower: { value: 2.0 },
        uGlowMode: { value: 1 },
        uModelMatrix: { value: new THREE.Matrix4() },
        uFloatAmount: { value: 0.025 },
        uMouseWorld: { value: new THREE.Vector3(0, 0, -10) },
        uMouseRadius: { value: 0.35 },
        uMouseStrength: { value: 0.08 },
        uFlowSpeed: { value: 1.0 },
      },
      vertexShader: staticVertexShader,
      fragmentShader: staticGlowFrag,
      transparent: true,
      depthWrite: false,
      depthTest: true,
      blending: THREE.AdditiveBlending,
    });
  }

  /**
   * CPU 蒙皮 V5：完全复现 GPU 着色器公式
   *
   * GPU 着色器公式（Three.js r160 skinning_vertex.glsl）：
   *   transformed = skinMat * vertex
   *   worldPos = modelMatrix * transformed
   *   = skinnedMesh.matrixWorld * skinMat * vertex
   *
   * 其中 skinMat = Σ w_i * boneMatrices[i]
   *   boneMatrices[i] = bone.matrixWorld * boneInverses[i]  (由 skeleton.update() 计算)
   *   boneInverses[i] = inverse(bone.matrixWorld_atGLBLoadTime)
   *
   * 之前 CPU 蒙皮缺少 skinnedMesh.matrixWorld 前缀，导致粒子位置
   * 在 mesh 局部空间而非世界空间，出现巨大偏移。
   */
  /**
   * CPU 蒙皮 V6：手动计算骨骼矩阵，完全可控
   *
   * 核心思路：
   *   1. 在 init 时保存绑定姿态下每根骨骼的 mesh 局部矩阵（bindPose）
   *   2. 每帧计算当前姿态下每根骨骼的 mesh 局部矩阵（currentPose）
   *   3. skinMat[i] = currentPose[i] * bindPose[i].invert()
   *      —— 将顶点从绑定姿态变换到当前姿态（mesh 局部空间内）
   *   4. 加权混合所有骨骼的 skinMat
   *   5. 应用到顶点，得到当前姿态的 mesh 局部位置
   *   6. 最后乘以 skinnedMesh.matrixWorld 转到世界空间
   *
   * 优势：完全不依赖 skeleton.boneMatrices，避免了 boneInverses 空间歧义问题
   */
  /**
   * CPU 蒙皮 V7：完全复现 Three.js 官方着色器公式
   *
   * Three.js r160 skinning_vertex.glsl 完整流程：
   *   skinVertex  = bindMatrix * position
   *   skinned     = Σ w_i * boneMat_i * skinVertex
   *   transformed = bindMatrixInverse * skinned
   *   worldPos    = modelMatrix * transformed
   *
   * 其中：
   *   bindMatrix        = skinnedMesh.bindMatrix
   *   bindMatrixInverse = skinnedMesh.bindMatrixInverse
   *   boneMat[i]        = skeleton.boneMatrices[i]
   *                     = bone.matrixWorld * boneInverses[i]
   *   modelMatrix       = skinnedMesh.matrixWorld
   *
   * 之前 V5/V6 都缺少了 bindMatrix 变换步骤，导致粒子位置/缩放不正确。
   */
  _skinParticles() {
    if (!this.skeleton || !this.skinnedMesh) return;

    // 更新骨骼矩阵（与 GPU 使用同一份数据）
    this.skeleton.update();
    this.skinnedMesh.updateMatrixWorld(true);

    const boneMatrices = this.skeleton.boneMatrices;
    if (!boneMatrices || boneMatrices.length === 0) return;
    const boneCount = this.skeleton.bones.length;

    const bindMat = this.skinnedMesh.bindMatrix;
    const bindInv = this.skinnedMesh.bindMatrixInverse;
    const modelMat = this.skinnedMesh.matrixWorld;

    // 如果粒子有父对象，计算逆矩阵用于坐标空间转换
    let parentInvMat = null;
    if (this.parentModel) {
      this.parentModel.updateMatrixWorld(true);
      parentInvMat = new THREE.Matrix4().copy(this.parentModel.matrixWorld).invert();
    }

    const posArr = this.geometry.attributes.position.array;
    const normArr = this.geometry.attributes.aNormal.array;
    const origPos = this._origPositions;
    const origNorm = this._origNormals;
    const si = this._skinIndices;
    const sw = this._skinWeights;
    const n = this.particleCount;

    const skinMat = this._skinMat;
    const m0 = this._m0;
    const v = this._v;
    const nrm = this._n;

    // 从 Float32Array 读取骨骼矩阵到临时 Matrix4
    function readBone(idx, target) {
      target.fromArray(boneMatrices, idx * 16);
    }

    for (let i = 0; i < n; i++) {
      const i0 = Math.min(si[i * 4],     boneCount - 1);
      const i1 = Math.min(si[i * 4 + 1], boneCount - 1);
      const i2 = Math.min(si[i * 4 + 2], boneCount - 1);
      const i3 = Math.min(si[i * 4 + 3], boneCount - 1);
      const w0 = sw[i * 4];
      const w1 = sw[i * 4 + 1];
      const w2 = sw[i * 4 + 2];
      const w3 = sw[i * 4 + 3];

      // 加权混合骨骼矩阵（与 GPU 的 skinMat 完全一致）
      readBone(i0, skinMat);
      const se = skinMat.elements;
      for (let c = 0; c < 16; c++) se[c] *= w0;

      if (w1 > 0.001) {
        readBone(i1, m0);
        const e1 = m0.elements;
        for (let c = 0; c < 16; c++) se[c] += e1[c] * w1;
      }
      if (w2 > 0.001) {
        readBone(i2, m0);
        const e2 = m0.elements;
        for (let c = 0; c < 16; c++) se[c] += e2[c] * w2;
      }
      if (w3 > 0.001) {
        readBone(i3, m0);
        const e3 = m0.elements;
        for (let c = 0; c < 16; c++) se[c] += e3[c] * w3;
      }

      // ── 位置变换（完整复现 GPU 着色器流程）──
      // 1. bindMatrix * position
      v.set(origPos[i*3], origPos[i*3+1], origPos[i*3+2]);
      v.applyMatrix4(bindMat);
      // 2. skinMat * skinVertex
      v.applyMatrix4(skinMat);
      // 3. bindMatrixInverse * skinned
      v.applyMatrix4(bindInv);
      // 4. modelMatrix * transformed (→ world space)
      v.applyMatrix4(modelMat);

      if (parentInvMat) {
        v.applyMatrix4(parentInvMat);
      }

      posArr[i*3]   = v.x;
      posArr[i*3+1] = v.y;
      posArr[i*3+2] = v.z;

      // ── 法线变换（简化：只用 skinMat 的 3x3 部分）──
      nrm.set(origNorm[i*3], origNorm[i*3+1], origNorm[i*3+2]);
      let nx = se[0]*nrm.x + se[4]*nrm.y + se[8]*nrm.z;
      let ny = se[1]*nrm.x + se[5]*nrm.y + se[9]*nrm.z;
      let nz = se[2]*nrm.x + se[6]*nrm.y + se[10]*nrm.z;
      const nl = Math.hypot(nx, ny, nz) || 1;
      normArr[i*3]   = nx / nl;
      normArr[i*3+1] = ny / nl;
      normArr[i*3+2] = nz / nl;
    }

    this.geometry.attributes.position.needsUpdate = true;
    this.geometry.attributes.aNormal.needsUpdate = true;
  }

  /**
   * 设置光照方向
   */
  setLightDirection(dir) {
    this.lightDir.copy(dir).normalize();
    if (this.coreMaterial) {
      this.coreMaterial.uniforms.uLightDir.value.copy(this.lightDir);
      this.glowMaterial.uniforms.uLightDir.value.copy(this.lightDir);
    }
  }

  /**
   * 设置情绪
   */
  setMood(mood) {
    const moodMap = {
      happy:        { color: 0xffd700, intensity: 0.7, disperse: 0.15 },
      affectionate: { color: 0xff9eb5, intensity: 0.5, disperse: 0.1 },
      excited:      { color: 0xffa500, intensity: 0.9, disperse: 0.25 },
      sad:          { color: 0x6688aa, intensity: 0.4, disperse: -0.05 },
      angry:        { color: 0xff4444, intensity: 0.6, disperse: 0.1 },
      surprised:    { color: 0xffff88, intensity: 0.8, disperse: 0.3 },
      fearful:      { color: 0x8888aa, intensity: 0.5, disperse: -0.1 },
      thinking:     { color: 0x88aacc, intensity: 0.3, disperse: 0 },
      embarrassed:  { color: 0xffb6c1, intensity: 0.4, disperse: 0.05 },
      calm:         { color: 0xaaddcc, intensity: 0.2, disperse: 0 },
      neutral:      { color: 0xffeedd, intensity: 0, disperse: 0 },
      absent:       { color: 0x444466, intensity: 0, disperse: 0 },
    };

    const m = moodMap[mood] || moodMap.neutral;
    this.targetMoodColor.setHex(m.color);
    this.targetMoodIntensity = m.intensity;
    this._targetDisperse = m.disperse;
  }

  /**
   * 切换粒子模式
   */
  setMode(on) {
    if (on === this.active) return;
    this.transitionTarget = on ? 1 : 0;
    this.active = on;

    if (on) {
      // 开启粒子模式：显示粒子，隐藏原始网格
      if (this.corePoints) {
        this.corePoints.visible = true;
        this.glowPoints.visible = true;
      }
      this._hideOriginalMeshes();
    } else {
      // 关闭粒子模式：显示原始网格，粒子在过渡结束后隐藏
      this._showOriginalMeshes();
    }
  }

  /**
   * 隐藏模型下所有 Mesh（递归）
   */
  _hideOriginalMeshes() {
    const refMesh = this.skinnedMesh || this.staticMesh;
    if (!refMesh) return;
    // 找到根 model 对象
    let root = refMesh;
    while (root.parent && root.parent.type !== 'Scene') root = root.parent;
    root.traverse(obj => {
      if (obj.isMesh && obj !== this.corePoints && obj !== this.glowPoints) {
        obj.visible = false;
      }
    });
  }

  /**
   * 显示模型下所有 Mesh（递归）
   */
  _showOriginalMeshes() {
    const refMesh = this.skinnedMesh || this.staticMesh;
    if (!refMesh) return;
    let root = refMesh;
    while (root.parent && root.parent.type !== 'Scene') root = root.parent;
    root.traverse(obj => {
      if (obj.isMesh) {
        obj.visible = true;
      }
    });
  }

  toggleMode() {
    this.setMode(!this.active);
  }

  /**
   * 每帧更新
   */
  update(dt, time) {
    if (!this.corePoints || !this.coreMaterial) {
      if (!this.corePoints) console.warn('[ParticleChar.update] early return: no corePoints');
      if (!this.coreMaterial) console.warn('[ParticleChar.update] early return: no coreMaterial');
      return;
    }

    // 诊断：第一次跑时打印状态
    if (!this._updateLoggedOnce) {
      this._updateLoggedOnce = true;
      console.log('[ParticleChar.update FIRST]', JSON.stringify({
        transition: this.transition,
        transitionTarget: this.transitionTarget,
        transitionSpeed: this.transitionSpeed,
        active: this.active,
        coreVisible: this.corePoints.visible,
        glowVisible: this.glowPoints.visible,
        hasSkeleton: !!this.skeleton,
        hasSkinnedMesh: !!this.skinnedMesh,
        dt: dt,
      }));
    }

    // 过渡动画（控制粒子扩散/透明度，Mesh显隐由setMode直接控制）
    if (this.transition !== this.transitionTarget) {
      const dir = this.transitionTarget > this.transition ? 1 : -1;
      this.transition += dir * this.transitionSpeed * dt;
      this.transition = Math.max(0, Math.min(1, this.transition));

      // 过渡结束后隐藏粒子
      if (this.transition === 0 && this.corePoints.visible) {
        this.corePoints.visible = false;
        this.glowPoints.visible = false;
      }
    }

    // GPU 蒙皮：合并骨架的骨骼矩阵每帧重新上传（粒子始终跟随动画）
    if (this._mergedBones && this._mergedBones.length) {
      this._uploadBoneMatrices();
    }

    // 静态模型：更新 modelMatrix（粒子跟随模型变换）
    if (this._isStatic && this.staticMesh) {
      this.staticMesh.updateMatrixWorld(true);
      if (this.coreMaterial.uniforms.uModelMatrix) {
        this.coreMaterial.uniforms.uModelMatrix.value.copy(this.staticMesh.matrixWorld);
      }
      if (this.glowMaterial.uniforms.uModelMatrix) {
        this.glowMaterial.uniforms.uModelMatrix.value.copy(this.staticMesh.matrixWorld);
      }
    }

    if (!this.corePoints.visible && !this.glowPoints.visible && this.transition <= 0) return;

    // 鼠标位置缓动（丝滑的斥力效果）
    if (this._mouseActive) {
      this._currentMouseWorld.lerp(this._targetMouseWorld, Math.min(1, dt * 8));
    } else {
      // 鼠标不在附近时，缓慢移到远处（斥力消失）
      this._currentMouseWorld.lerp(new THREE.Vector3(0, 0, -50), Math.min(1, dt * 4));
    }
    if (this.coreMaterial.uniforms.uMouseWorld) {
      this.coreMaterial.uniforms.uMouseWorld.value.copy(this._currentMouseWorld);
      this.glowMaterial.uniforms.uMouseWorld.value.copy(this._currentMouseWorld);
    }

    // 情绪缓动
    this.moodIntensity += (this.targetMoodIntensity - this.moodIntensity) * Math.min(1, dt * 3);
    this.moodColor.lerp(this.targetMoodColor, Math.min(1, dt * 3));

    const disp = Math.max(0, (this._targetDisperse || 0) + this.transition * 0.05);

    // 更新核心层
    this.coreMaterial.uniforms.uTime.value = time;
    this.coreMaterial.uniforms.uMoodIntensity.value = this.moodIntensity;
    this.coreMaterial.uniforms.uMoodColor.value.copy(this.moodColor);
    this.coreMaterial.uniforms.uDisperse.value += (disp - this.coreMaterial.uniforms.uDisperse.value) * Math.min(1, dt * 2);

    // 更新辉光层
    this.glowMaterial.uniforms.uTime.value = time;
    this.glowMaterial.uniforms.uMoodIntensity.value = this.moodIntensity;
    this.glowMaterial.uniforms.uMoodColor.value.copy(this.moodColor);
    this.glowMaterial.uniforms.uDisperse.value = this.coreMaterial.uniforms.uDisperse.value;
  }

  setSize(size) {
    this.baseSize = size;
    if (this.coreMaterial) {
      this.coreMaterial.uniforms.uParticleSize.value = size;
      this.glowMaterial.uniforms.uParticleSize.value = size;
    }
  }

  /**
   * 设置鼠标世界坐标（用于粒子斥力交互）
   * @param {THREE.Vector3} worldPos - 鼠标射线击中模型的点（或最近点）
   * @param {boolean} active - 鼠标是否在模型附近（不在时斥力归零）
   */
  setMouseWorld(worldPos, active = true) {
    this._targetMouseWorld = worldPos.clone();
    this._mouseActive = active;
  }

  /**
   * 设置流动速度
   */
  setFlowSpeed(speed) {
    if (this.coreMaterial && this.coreMaterial.uniforms.uFlowSpeed) {
      this.coreMaterial.uniforms.uFlowSpeed.value = speed;
      this.glowMaterial.uniforms.uFlowSpeed.value = speed;
    }
  }

  dispose() {
    if (this.corePoints) {
      if (this.corePoints.parent) this.corePoints.parent.remove(this.corePoints);
      this.corePoints.geometry = null;
      this.corePoints.material = null;
      this.corePoints = null;
    }
    if (this.glowPoints) {
      if (this.glowPoints.parent) this.glowPoints.parent.remove(this.glowPoints);
      this.glowPoints.geometry = null;
      this.glowPoints.material = null;
      this.glowPoints = null;
    }
    if (this.geometry) this.geometry.dispose();
    if (this.coreMaterial) this.coreMaterial.dispose();
    if (this.glowMaterial) this.glowMaterial.dispose();
    this.geometry = null;
    this.coreMaterial = null;
    this.glowMaterial = null;
    this.skinnedMesh = null;
    this.skeleton = null;
    this.staticMesh = null;
    this.parentModel = null;
    this._isStatic = false;
    this._origPositions = null;
    this._origNormals = null;
    this._skinIndices = null;
    this._skinWeights = null;
    this._bindPoseMatrices = null;
    this.active = false;
  }
}
