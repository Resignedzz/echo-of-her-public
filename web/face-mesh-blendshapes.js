/**
 * Face Mesh 情绪识别 - MediaPipe Face Landmarker + 52 Blendshapes + v3 delta 规则
 *
 * 替换原 face-mesh.js（基于 468 LM 手写规则 → 准确率约 15%）
 * 新实现基于 MediaPipe Face Landmarker 官方 52 系数 + Python 验证好的 v3 delta 规则（真实脸约 27%+，理想规则 60%+）
 *
 * 依赖（已本地化到 assets/）：
 *   assets/mediapipe/tasks_vision/vision_bundle.mjs   MediaPipe Tasks Vision WASM bundle
 *   assets/mediapipe/tasks_vision/wasm/               vision_wasm_internal.wasm 等
 *   assets/mediapipe/tasks_vision/face_landmarker.task  模型文件（3.6MB）
 *
 * API 与原 face-mesh.js 完全兼容：
 *   FaceMeshModule.start() / stop()
 *   FaceMeshModule.onMoodChange(cb)        cb(mood, confidence)
 *   FaceMeshModule.onEmotionUpdate(cb)     cb({happy,sad,angry,surprised,fear,disgust,contempt,neutral,facePresent})
 *   FaceMeshModule.toggleDebugPanel()
 *   FaceMeshModule.isCalibrated() / FaceMeshModule.resetCalibration() / FaceMeshModule.startCalibration(n)
 *   FaceMeshModule.getStatus() / FaceMeshModule.isCalibrating()
 */
(function(global) {
  'use strict';

  // ================================================================
  // 常量
  // ================================================================
  const BS_NAMES = [
    'neutral','browDownLeft','browDownRight','browInnerUp','browOuterUpLeft','browOuterUpRight',
    'eyeBlinkLeft','eyeBlinkRight','eyeLookDownLeft','eyeLookDownRight',
    'eyeLookInLeft','eyeLookInRight','eyeLookOutLeft','eyeLookOutRight',
    'eyeLookUpLeft','eyeLookUpRight','eyeSquintLeft','eyeSquintRight',
    'eyeWideLeft','eyeWideRight',
    'jawForward','jawLeft','jawRight','jawOpen','mouthClose','mouthDimpleLeft','mouthDimpleRight',
    'mouthFrownLeft','mouthFrownRight','mouthPucker','mouthLeft','mouthRight',
    'mouthSmileLeft','mouthSmileRight','mouthStretchLeft','mouthStretchRight',
    'mouthRollLower','mouthRollUpper','mouthShrugLower','mouthShrugUpper',
    'mouthPressLeft','mouthPressRight','mouthLowerDownLeft','mouthLowerDownRight',
    'mouthUpperUpLeft','mouthUpperUpRight',
    'cheekPuff','cheekSquintLeft','cheekSquintRight','noseSneerLeft','noseSneerRight','tongueOut',
  ];
  const LABELS = {
    happy:'开心',sad:'悲伤',angry:'愤怒',surprised:'惊讶',
    fear:'恐惧',disgust:'厌恶',contempt:'轻蔑',neutral:'中性',
  };
  const ORDER = ['happy','sad','angry','surprised','fear','disgust','contempt','neutral'];

  // ================================================================
  // v4 规则：逐维自适应归一化（替代一次性 baseline）
  // ----------------------------------------------------------------
  // 旧做法的问题：一次性校准得到的 baseline 会把"天生嘴角上扬 / 眯眼"等
  // 个体特征吃满，做表情时 current 反而低于 baseline → delta 恒为 0
  // → 永远判"中性 100%"。
  //
  // 新做法：每一维 blendshape 各自维护
  //   rest = 静息值（缓慢跟踪，仅在几乎没表情时上移）
  //   span = 动态范围（快速扩张、极慢收缩）
  //   act  = clamp((cur - rest) / max(SPAN_MIN, span))
  // 换人 / 换光线 / 换坐姿都能自动适应，手动校准只作为初始种子。
  // ================================================================
  // 速率统一为"每秒"，按真实 dt 换算，帧率高低不影响行为
  const ADAPT_REST_FAST = 4.0;    // 低于静息时的跟随速度（吸收光线/姿态漂移）
  const ADAPT_REST_SLOW = 0.12;   // 静息值上追速度（极慢，避免把持久表情吃成静息）
  const ADAPT_SPAN_UP   = 3.0;    // 动态范围扩张速度
  const ADAPT_SPAN_DOWN = 0.05;   // 动态范围收缩速度
  const SPAN_MIN        = 0.15;   // 动态范围下限（防止把噪声放大成表情）
  const _rest = {};                // 每维静息值
  const _span = {};                // 每维动态范围
  let _adaptSamples = 0;

  function _resetAdaptive() {
    for (const k of BS_NAMES) { _rest[k] = 0; _span[k] = SPAN_MIN; }
    _adaptSamples = 0;
  }

  /** 每帧更新自适应统计（必须在 classify 之前调用）；dtS 为距上一帧的秒数 */
  function updateAdaptive(bs, dtS) {
    const dt = Math.max(0.02, Math.min(0.5, dtS || 0.12));
    if (_adaptSamples === 0) {
      for (const k of BS_NAMES) { _rest[k] = bs[k] || 0; _span[k] = SPAN_MIN; }
      _adaptSamples = 1;
      return;
    }
    for (const k of BS_NAMES) {
      const cur = bs[k] || 0;
      const excess = cur - _rest[k];
      if (excess <= 0.02) {
        // 处于或低于静息：快速跟随（光线、姿势的缓慢漂移）
        _rest[k] += (1 - Math.exp(-ADAPT_REST_FAST * dt)) * excess;
      } else {
        const act = excess / Math.max(SPAN_MIN, _span[k]);
        // 只有"几乎没表情"时静息值才缓慢上移，避免持久微笑被同化成静息
        if (act < 0.12) _rest[k] += (1 - Math.exp(-ADAPT_REST_SLOW * dt)) * excess;
      }
      // 动态范围：超过即扩张，否则极慢收缩
      const e2 = cur - _rest[k];
      const rate = e2 > _span[k] ? ADAPT_SPAN_UP : ADAPT_SPAN_DOWN;
      _span[k] += (1 - Math.exp(-rate * dt)) * (e2 - _span[k]);
      _span[k] = Math.max(SPAN_MIN, Math.min(0.9, _span[k]));
    }
    _adaptSamples++;
  }

  /** 单维激活度 0~1（相对个体静息值归一化） */
  function normAct(bs, key) {
    const cur = bs[key] || 0;
    const rest = _rest[key] || 0;
    const span = Math.max(SPAN_MIN, _span[key] || SPAN_MIN);
    return Math.max(0, Math.min(1, (cur - rest) / span));
  }

  /** 从本地基线档案恢复 rest/span（显式校准过才生效，作为自适应初始种子） */
  function _applySavedProfile() {
    let p = null;
    try { p = global.EmotionProfile ? global.EmotionProfile.load() : null; } catch (e) {}
    const f = p && p.face;
    if (!f || !f.rest || !f.span) return false;
    for (const k of BS_NAMES) {
      if (typeof f.rest[k] === 'number') _rest[k] = f.rest[k];
      if (typeof f.span[k] === 'number') _span[k] = Math.max(SPAN_MIN, Math.min(0.9, f.span[k]));
    }
    _adaptSamples = 1;
    log('profile restored (face rest/span)');
    return true;
  }

  /** 人脸质量分：侧脸/低头/闭眼时降权，避免这些帧污染自适应基线 */
  function calcQuality(aux) {
    const yaw = Math.abs((aux.headPose && aux.headPose.yaw) || 0);
    const pitch = Math.abs((aux.headPose && aux.headPose.pitch) || 0);
    let q = 1;
    if (yaw > 0.9) q *= 0.15; else if (yaw > 0.6) q *= 0.55;
    if (pitch > 1.0) q *= 0.3; else if (pitch > 0.7) q *= 0.7;
    if (typeof aux.eyeOpen === 'number' && aux.eyeOpen < 0.12) q *= 0.6;
    return Math.max(0, Math.min(1, q));
  }

  // 打分方式：对"该情绪的核心特征组"取加权平均（权重和 = 1）。
  // 早前用"加权和 / 全部权重和"，正常表情只激活部分特征时会被大量稀释，
  // 明明在笑却只有 20~30 分，越不过判定阈值 —— 这是"识别不准"的主因之一。
  function classify(bs, baseline) {
    const d = (k) => normAct(bs, k);
    const clamp = (v) => Math.max(0, Math.min(1, v));
    const avg = (...ks) => ks.reduce((a, k) => a + d(k), 0) / ks.length;
    const asym = (a, b) => Math.abs(d(a) - d(b));
    const mix = (parts) => clamp(parts.reduce((a, p) => a + p[0] * p[1], 0));

    const happy = mix([
      [avg('mouthSmileLeft', 'mouthSmileRight'), 0.62],
      [avg('cheekSquintLeft', 'cheekSquintRight'), 0.20],
      [avg('mouthDimpleLeft', 'mouthDimpleRight'), 0.18],
    ]);
    const sad = mix([
      [avg('mouthFrownLeft', 'mouthFrownRight'), 0.55],
      [d('browInnerUp'), 0.30],
      [avg('eyeSquintLeft', 'eyeSquintRight'), 0.15],
    ]);
    const angry = mix([
      [avg('browDownLeft', 'browDownRight'), 0.55],
      [avg('noseSneerLeft', 'noseSneerRight'), 0.25],
      [avg('mouthFrownLeft', 'mouthFrownRight'), 0.20],
    ]);
    const surprised = mix([
      [d('jawOpen'), 0.40],
      [avg('browOuterUpLeft', 'browOuterUpRight'), 0.32],
      [avg('eyeWideLeft', 'eyeWideRight'), 0.28],
    ]);
    // 恐惧与惊讶共享 AU1+2+5，核心放在"嘴唇拉伸"（mouthStretch），jawOpen 只给低权重
    const fear = mix([
      [avg('mouthStretchLeft', 'mouthStretchRight'), 0.45],
      [d('browInnerUp'), 0.30],
      [avg('eyeWideLeft', 'eyeWideRight'), 0.15],
      [d('jawOpen'), 0.10],
    ]);
    const disgust = mix([
      [avg('noseSneerLeft', 'noseSneerRight'), 0.60],
      [avg('mouthUpperUpLeft', 'mouthUpperUpRight'), 0.25],
      [avg('mouthFrownLeft', 'mouthFrownRight'), 0.15],
    ]);
    // 轻蔑：左右不对称度
    const contempt = mix([
      [asym('mouthSmileLeft', 'mouthSmileRight'), 0.55],
      [asym('eyeSquintLeft', 'eyeSquintRight'), 0.20],
      [asym('browOuterUpLeft', 'browOuterUpRight'), 0.13],
      [asym('mouthUpperUpLeft', 'mouthUpperUpRight'), 0.12],
    ]);

    const scores = { happy, sad, angry, surprised, fear, disgust, contempt };

    // 自适应热身完成后打印一次 TOP10，便于现场排查
    if (!_diagDeltaPrinted && _adaptSamples >= 60) {
      _diagDeltaPrinted = true;
      const top = BS_NAMES
        .map(k => ({ k, act: normAct(bs, k), raw: bs[k] || 0, rest: _rest[k] || 0 }))
        .sort((a, b) => b.act - a.act).slice(0, 10);
      console.log('[FaceMeshBS] 自适应归一化 TOP10(act/raw/rest): ' +
        top.map(x => x.k + ' ' + x.act.toFixed(2) + '/' + x.raw.toFixed(2) + '/' + x.rest.toFixed(2)).join(', '));
    }

    const maxOther = Math.max(...Object.values(scores));
    let neutral = clamp(1.0 - maxOther * 1.15);
    if (maxOther < 0.15) neutral = Math.max(neutral, 0.85);
    scores.neutral = neutral;
    return scores;
  }

  // 迟滞：避免表情边界处每帧在两个情绪之间来回跳
  let _lastDominant = 'neutral';
  function dominant(scores, lowConf = 0.30) {
    const nonNeutral = Object.entries(scores).filter(([k]) => k !== 'neutral');
    const top = nonNeutral.reduce((a, b) => b[1] > a[1] ? b : a, ['neutral', 0]);
    let winner = (top[1] < lowConf && scores.neutral >= top[1]) ? ['neutral', scores.neutral] : top;
    const prev = scores[_lastDominant] || 0;
    if (winner[0] !== _lastDominant && _lastDominant !== 'neutral' &&
        winner[1] - prev < 0.08 && prev >= lowConf * 0.8) {
      winner = [_lastDominant, prev];
    }
    _lastDominant = winner[0];
    return winner;
  }

  // ================================================================
  // Landmark 工具（用于辅助特征：eyeOpen/mouthOpen/headPose）
  // MediaPipe Face Landmarker 的 landmark 索引与旧 FaceMesh 468 LM 完全兼容
  // ================================================================
  const LM = {
    mouthLeft: 61, mouthRight: 291, mouthTop: 13, mouthBottom: 14,
    leftEyeTop: 159, leftEyeBottom: 145, leftEyeLeft: 33, leftEyeRight: 133,
    rightEyeTop: 386, rightEyeBottom: 374, rightEyeLeft: 362, rightEyeRight: 263,
    noseTip: 1, noseBridge: 6, faceLeft: 234, faceRight: 454, chin: 152, forehead: 10,
  };
  function dist(a, b) { return Math.hypot(a.x - b.x, a.y - b.y); }

  // 精简头部姿态估计（yaw/pitch/roll，-1~1）
  function estimateHeadPose(lm) {
    const nT = lm[LM.noseTip], nB = lm[LM.noseBridge];
    const fL = lm[LM.faceLeft], fR = lm[LM.faceRight];
    const lE = lm[LM.leftEyeLeft], rE = lm[LM.rightEyeRight];
    const ch = lm[LM.chin], fh = lm[LM.forehead];

    const dL = dist(nT, fL), dR = dist(nT, fR);
    let yaw = Math.max(-1, Math.min(1, (dR - dL) / (dL + dR) * 2.5));

    let roll = Math.atan2(rE.y - lE.y, rE.x - lE.x) * (180 / Math.PI) / 30;
    roll = Math.max(-1, Math.min(1, roll));

    const nRatio = dist(nT, nB) / dist(fh, ch);
    let pitch = Math.max(-1, Math.min(1, (nRatio - 0.27) / 0.08));

    return { yaw, pitch, roll };
  }

  // 眼睛睁开度（0~1，基准~0.05 faceW 距离）
  function calcEyeOpen(lm) {
    const faceW = dist(lm[LM.faceLeft], lm[LM.faceRight]) || 1;
    const lH = dist(lm[LM.leftEyeTop], lm[LM.leftEyeBottom]) / faceW;
    const rH = dist(lm[LM.rightEyeTop], lm[LM.rightEyeBottom]) / faceW;
    return Math.max(0, Math.min(1, (lH + rH) / 2 / 0.05));
  }

  // 嘴巴张开度（归一化，嘴高/嘴宽）
  function calcMouthOpen(lm) {
    const mT = lm[LM.mouthTop], mB = lm[LM.mouthBottom];
    const mL = lm[LM.mouthLeft], mR = lm[LM.mouthRight];
    const w = dist(mL, mR) || 1;
    const h = dist(mT, mB);
    return Math.max(0, Math.min(1, h / w));
  }

  // ================================================================
  // 状态
  // ================================================================
  let landmarker = null;
  let videoEl = null;
  let rafId = null;
  let baseline = null;
  const SMOOTH_TAU_MS = 200;   // EMA 时间常数：按真实 dt 换算，帧率变化时手感一致
  let lastSmoothTime = 0;
  let running = false;
  let initialized = false;

  const moodCallbacks = [];
  const emotionCallbacks = [];
  let debug = false;
  const smoothing = {};  // EMA 平滑状态

  // 校准采集：由主循环按真实检测帧累积，避免和 detectForVideo 并发
  let _captureReq = null;  // {endAt,accum,max,samples,resolve,reject}

  function log(s) {
    console.log('[FaceMeshBS]', s);
  }

  // ================================================================
  // 初始化：加载 MediaPipe Vision bundle + Face Landmarker 模型
  // 路径优先级：本地 assets → Electron resources → CDN fallback
  // ================================================================
  async function initLandmarker() {
    if (landmarker) return landmarker;
    initialized = true;

    // Electron 打包后 resources 目录
    const resourcesPath = (typeof process !== 'undefined' && process.resourcesPath)
      ? process.resourcesPath : '';

    const modelCandidates = [
      `${resourcesPath}/assets/mediapipe/tasks_vision/face_landmarker.task`,
      '/assets/mediapipe/tasks_vision/face_landmarker.task',
      'face_landmarker.task',
    ].filter(Boolean);
    // 全部本地资源：wasm / bundle / 模型都随应用分发，断网也能初始化
    const wasmCandidates = [
      `${resourcesPath}/assets/mediapipe/tasks_vision/wasm/`,
      '/assets/mediapipe/tasks_vision/wasm/',
    ];
    const bundleCandidates = [
      '/assets/mediapipe/tasks_vision/vision_bundle.mjs',
    ];

    // 找 bundle
    let modPath = null;
    for (const p of bundleCandidates) {
      try {
        const r = await fetch(p, { method: 'HEAD' });
        if (r.ok) { modPath = p; break; }
      } catch {}
    }
    if (!modPath) throw new Error('找不到 MediaPipe Vision bundle');
    log('bundle: ' + modPath);

    const vision = await import(modPath);
    const { FilesetResolver, FaceLandmarker } = vision;

    // 找模型（HEAD 探测）
    let modelPath = modelCandidates[0];
    for (const p of modelCandidates) {
      try {
        const r = await fetch(p, { method: 'HEAD' });
        if (r.ok) { modelPath = p; break; }
      } catch {}
    }
    log('model: ' + modelPath);

    // FilesetResolver 只用本地 wasm，不再依赖 CDN
    let fileset;
    for (const wasmDir of wasmCandidates) {
      try {
        fileset = await FilesetResolver.forVisionTasks(wasmDir);
        log('wasm: ' + wasmDir);
        break;
      } catch (e) {
        log('wasm fail ' + wasmDir + ': ' + e.message);
      }
    }
    if (!fileset) throw new Error('MediaPipe FilesetResolver init failed');

    log('FaceLandmarker.createFromOptions...');
    landmarker = await FaceLandmarker.createFromOptions(fileset, {
      baseOptions: { modelAssetPath: modelPath },
      outputFaceBlendshapes: true,
      numFaces: 1,
      runningMode: 'VIDEO',
    });
    log('FaceLandmarker ready');
    return landmarker;
  }

  // ================================================================
  // 摄像头
  // ================================================================
  async function openCamera() {
    // 摄像头由全局 CameraManager 统一持有，与 mimic.js 共享同一路流
    // （USB 摄像头只允许一个消费者，重复 getUserMedia 会超时）
    if (!window.CameraManager) throw new Error('CameraManager 未加载（检查 camera-manager.js 是否先于此脚本加载）');
    const v = await window.CameraManager.acquire('facemesh');
    if (!v) throw new Error('摄像头不可用');
    videoEl = v;
    log('camera opened: ' + videoEl.videoWidth + 'x' + videoEl.videoHeight + ' readyState=' + videoEl.readyState);
    return videoEl;
  }
  function closeCamera() {
    // 只释放本模块的引用；mimic 仍在用同一路流时摄像头不会关闭
    if (videoEl) {
      if (window.CameraManager) window.CameraManager.relinquish('facemesh');
      videoEl = null;
      log('camera released (facemesh)');
    }
  }

  // ================================================================
  // 主循环
  // IMAGE 模式：MediaPipe FaceLandmarker 可以直接吃 HTMLVideoElement
  // 检测频率：约 2.5 FPS 足够了（不需要每帧）
  // ================================================================
  let lastDetectTime = 0;
  let lastTimestampMs = 0;  // VIDEO 模式 timestamp 必须单调递增
  let _diagLogged = false;
  let _diagBSLogged = false;
  let _diagDeltaPrinted = false;
  function _videoReady(v) {
    if (!v || !v.srcObject) return false;
    if (v.videoWidth === 0 || v.videoHeight === 0) return false;
    if (v.readyState < 2) return false;  // HAVE_CURRENT_DATA
    if (v.paused || v.ended) return false;
    return true;
  }
  function _nextTimestampMs() {
    // VIDEO 模式 timestamp 必须严格单调递增，不能跳回
    const now = performance.now();
    if (now > lastTimestampMs) {
      lastTimestampMs = now;
    } else {
      lastTimestampMs += 1;
    }
    return lastTimestampMs;
  }

  // 把 FaceLandmarker 的 blendshape 结果统一成 { name: score }
  // 官方 JS 结构：result.faceBlendshapes[0] = { categories:[{categoryName, score}], headIndex, headName }
  // 兼容：数组 [{categoryName,score}]、对象 {name:score}、{name:{score}}
  function extractBlendshapeMap(result) {
    const first = result && result.faceBlendshapes && result.faceBlendshapes[0];
    if (!first) return null;
    const out = {};
    const cats = first.categories || (Array.isArray(first) ? first : null);
    if (cats) {
      for (const c of cats) {
        const name = c && (c.categoryName || c.name);
        if (!name) continue;
        if (typeof c.score === 'number') out[name] = c.score;
        else if (c.score && typeof c.score.score === 'number') out[name] = c.score.score;
      }
    } else if (typeof first === 'object') {
      for (const k of Object.keys(first)) {
        const v = first[k];
        if (typeof v === 'number') out[k] = v;
        else if (v && typeof v === 'object' && typeof v.score === 'number') out[k] = v.score;
      }
    }
    return Object.keys(out).length ? out : null;
  }

  async function loop() {
    if (!running || !landmarker || !videoEl) return;
    // 完整防御：video 必须 ready 且 playing
    if (!_videoReady(videoEl)) {
      rafId = requestAnimationFrame(loop);
      return;
    }
    const now = performance.now();
    if (now - lastDetectTime < 110) {
      rafId = requestAnimationFrame(loop);
      return;
    }
    lastDetectTime = now;

    try {
      // VIDEO 模式：detectForVideo(videoElement, timestampMs) —— 单调递增
      const result = landmarker.detectForVideo(videoEl, _nextTimestampMs());
      // 首次诊断：打印 result 结构
      if (!_diagLogged) {
        _diagLogged = true;
        console.log('[FaceMeshBS] FIRST detect result:', JSON.stringify({
          hasResult: !!result,
          keys: result ? Object.keys(result) : null,
          faceBlendshapesLen: result?.faceBlendshapes?.length,
          faceLandmarksLen: result?.faceLandmarks?.length,
          rawBS0Type: result?.faceBlendshapes?.[0] ? typeof result.faceBlendshapes[0] + (Array.isArray(result.faceBlendshapes[0]) ? ' array' : ' obj') : null,
          videoReady: videoEl?.readyState,
          videoW: videoEl?.videoWidth,
          videoH: videoEl?.videoHeight,
        }));
      }
      const bs = extractBlendshapeMap(result);
      if (bs) {
        if (!_diagBSLogged) {
          _diagBSLogged = true;
          log('BS ok: ' + Object.keys(bs).length + ' 维, e.g. ' +
              Object.keys(bs).slice(0, 5).map(k => k + '=' + (bs[k] || 0).toFixed(3)).join(', '));
        }

        // 辅助特征：landmarks → headPose / eyeOpen / mouthOpen
        const lm = (result.faceLandmarks && result.faceLandmarks[0]) || null;
        let aux = { headPose: { yaw: 0, pitch: 0, roll: 0 }, eyeOpen: 0.5, mouthOpen: 0 };
        if (lm && lm.length > 10) {
          try {
            aux.headPose = estimateHeadPose(lm);
            aux.eyeOpen  = calcEyeOpen(lm);
            aux.mouthOpen = calcMouthOpen(lm);
          } catch (e) { /* landmark 特征失败不影响情绪分类 */ }
        }

        // 校准采集模式：只累积原始 blendshape，不更新自适应/不判情绪
        if (_captureReq) {
          const req = _captureReq;
          for (const k of Object.keys(bs)) {
            req.accum[k] = (req.accum[k] || 0) + bs[k];
            req.max[k] = Math.max(req.max[k] || 0, bs[k]);
          }
          req.samples++;
          if (performance.now() >= req.endAt) {
            _captureReq = null;
            const mean = {};
            for (const k of Object.keys(req.accum)) mean[k] = req.accum[k] / Math.max(1, req.samples);
            req.resolve({ mean, max: req.max, samples: req.samples });
          }
          rafId = requestAnimationFrame(loop);
          return;
        }

        // 质量门控：侧脸/低头/闭眼时不给情绪结论，也不污染自适应基线
        const quality = calcQuality(aux);
        if (quality < 0.35) {
          emotionCallbacks.forEach(cb => cb({ facePresent: false, quality }));
          if (debug) console.log('[FaceMeshBS] low quality frame skipped q=' + quality.toFixed(2));
          rafId = requestAnimationFrame(loop);
          return;
        }

        // 时间型 EMA：帧率变化时响应速度保持一致
        const tSmooth = performance.now();
        const dtS = lastSmoothTime ? Math.min(0.5, (tSmooth - lastSmoothTime) / 1000) : 0.12;
        lastSmoothTime = tSmooth;
        const alpha = 1 - Math.exp(-dtS * 1000 / SMOOTH_TAU_MS);

        updateAdaptive(bs, dtS);         // 先更新自适应静息值/动态范围
        const raw = classify(bs, baseline);

        // EMA 平滑 + 归一化
        const smoothed = {};
        for (const k of ORDER) {
          const prev = smoothing[k] ?? raw[k];
          smoothed[k] = prev * (1 - alpha) + raw[k] * alpha;
          smoothing[k] = smoothed[k];  // 回写 EMA 状态
        }
        const tot = Object.values(smoothed).reduce((a, b) => a + b, 0) || 1;
        for (const k of ORDER) smoothed[k] = Math.max(0, Math.min(1, smoothed[k] / tot));

        const [mood, conf] = dominant(smoothed);
        const qConf = conf * quality;
        moodCallbacks.forEach(cb => cb(mood, qConf));
        emotionCallbacks.forEach(cb => cb({ ...smoothed, facePresent: true, quality, ...aux }));

        if (debug) {
          console.log('[FaceMeshBS] mood=' + LABELS[mood] + ' conf=' + (qConf*100).toFixed(0) +
            ' ' + ORDER.map(e => LABELS[e] + ':' + (smoothed[e]*100).toFixed(0)).join(' ') +
            ' q:' + quality.toFixed(2) + ' eyeO:' + aux.eyeOpen.toFixed(2) + ' mO:' + aux.mouthOpen.toFixed(2));
        }
      } else {
        emotionCallbacks.forEach(cb => cb({ facePresent: false }));
      }
    } catch (e) {
      if (debug) console.warn('[FaceMeshBS] detect error:', e);
    }

    rafId = requestAnimationFrame(loop);
  }

  // ================================================================
  // 校准
  // ================================================================
  async function calibrate(n = 30) {
    if (!landmarker || !videoEl) throw new Error('not started');
    // 等 video 完整 ready（不仅仅是有 width）
    if (!_videoReady(videoEl)) {
      log('calibrate: waiting for video ready...');
      const deadline = Date.now() + 10000;
      while (Date.now() < deadline && !_videoReady(videoEl)) {
        await new Promise(r => setTimeout(r, 100));
      }
      if (!_videoReady(videoEl)) throw new Error('video not ready after 10s: w=' + videoEl.videoWidth + ' rs=' + videoEl.readyState + ' paused=' + videoEl.paused);
    }
    log('calibrating ' + n + ' frames (w=' + videoEl.videoWidth + ' h=' + videoEl.videoHeight + ')...');
    const accum = {};
    BS_NAMES.forEach(k => accum[k] = 0);
    let got = 0;
    const start = Date.now();
    while (got < n && Date.now() - start < 15000) {
      await new Promise(r => setTimeout(r, 100));
      if (!_videoReady(videoEl)) continue;
      try {
        const result = landmarker.detectForVideo(videoEl, _nextTimestampMs());
        const bs = extractBlendshapeMap(result);
        if (bs) {
          for (const k of Object.keys(bs)) accum[k] = (accum[k] || 0) + bs[k];
          got++;
        }
      } catch (e) { if (debug) console.warn('[FaceMeshBS] calib frame err:', e); }
    }
    if (got < 15) {
      log('calibrate only ' + got + ' frames, skip');
      baseline = null;
      return false;
    }
    baseline = {};
    BS_NAMES.forEach(k => {
      baseline[k] = accum[k] / got;
      // 把校准均值作为自适应静息值的初始种子
      _rest[k] = baseline[k];
      _span[k] = Math.max(SPAN_MIN, _span[k] || SPAN_MIN);
    });
    _adaptSamples = Math.max(_adaptSamples, 1);
    log('calibrated ok (' + got + ' frames) → 已作为自适应初始种子');
    return true;
  }

  // ================================================================
  // 调试面板（可拖拽、实时情绪条、摄像头预览、校准、诊断）
  // ================================================================
  let _panel = null, _panelBars = {}, _panelMood, _panelInfo, _panelCam;
  const EMOTION_CN = {
    happy:'开心', sad:'悲伤', angry:'愤怒', surprised:'惊讶',
    fear:'恐惧', disgust:'厌恶', contempt:'轻蔑', neutral:'中性'
  };
  const EMOTION_COLORS = {
    happy:'#ffcc66', sad:'#6699cc', angry:'#ff6666', surprised:'#ffaa33',
    fear:'#9966cc', disgust:'#66aa66', contempt:'#cc6699', neutral:'#888888'
  };

  function showPanel() {
    if (_panel) return;
    const p = document.createElement('div');
    p.id = 'fmbs-debug-panel';
    p.style.cssText = `position:fixed;top:80px;right:20px;width:230px;background:rgba(20,20,30,.92);border:1px solid rgba(255,255,255,.15);border-radius:10px;padding:14px;color:#fff;font-family:-apple-system,Segoe UI,sans-serif;font-size:12px;z-index:10000;backdrop-filter:blur(8px);user-select:none;box-shadow:0 4px 20px rgba(0,0,0,.4)`;

    // 拖拽头
    const head = document.createElement('div');
    head.style.cssText = `position:absolute;top:0;left:0;right:0;height:32px;cursor:grab;border-radius:10px 10px 0 0;display:flex;align-items:center;padding:0 12px;font-weight:600;font-size:12px;color:#c4a882`;
    head.textContent = '🎭 FaceMeshBS v4';
    head.onmousedown = (e) => {
      if (e.button !== 0) return;
      const rect = p.getBoundingClientRect();
      const ox = e.clientX - rect.left, oy = e.clientY - rect.top;
      const mm = (ev) => {
        p.style.left = Math.max(0, Math.min(ev.clientX - ox, window.innerWidth - p.offsetWidth)) + 'px';
        p.style.top  = Math.max(0, Math.min(ev.clientY - oy, window.innerHeight - p.offsetHeight)) + 'px';
        p.style.right = 'auto';
      };
      const mu = () => { document.removeEventListener('mousemove', mm); document.removeEventListener('mouseup', mu); };
      document.addEventListener('mousemove', mm); document.addEventListener('mouseup', mu);
    };
    p.appendChild(head);

    // 关闭按钮
    const close = document.createElement('span');
    close.textContent = '✕';
    close.style.cssText = `position:absolute;top:8px;right:10px;cursor:pointer;color:#888;font-size:13px`;
    close.onclick = () => hidePanel();
    p.appendChild(close);

    // 摄像头预览（镜像）
    const camWrap = document.createElement('div');
    camWrap.style.cssText = `margin-top:30px;border-radius:6px;overflow:hidden;background:#000;aspect-ratio:4/3;position:relative`;
    _panelCam = document.createElement('video');
    _panelCam.autoplay = _panelCam.muted = _panelCam.playsInline = true;
    _panelCam.style.cssText = `width:100%;height:100%;object-fit:cover;transform:scaleX(-1)`;
    camWrap.appendChild(_panelCam);
    const camHint = document.createElement('div');
    camHint.textContent = '📷 摄像头预览';
    camHint.style.cssText = `position:absolute;top:4px;left:6px;font-size:10px;color:rgba(255,255,255,.7);background:rgba(0,0,0,.5);padding:2px 6px;border-radius:4px`;
    camWrap.appendChild(camHint);
    p.appendChild(camWrap);

    // 主导表情
    _panelMood = document.createElement('div');
    _panelMood.style.cssText = `text-align:center;padding:8px;background:rgba(255,255,255,.08);border-radius:6px;margin:10px 0;font-size:14px;font-weight:600`;
    _panelMood.textContent = '—';
    p.appendChild(_panelMood);

    // 8 条情绪进度条
    const barsWrap = document.createElement('div');
    barsWrap.style.cssText = 'display:flex;flex-direction:column;gap:5px';
    for (const emo of ORDER) {
      const info = EMOTION_CN[emo] || emo;
      const c = EMOTION_COLORS[emo] || '#888';
      const row = document.createElement('div');
      row.style.cssText = 'display:flex;align-items:center;gap:6px';
      const lb = document.createElement('span');
      lb.style.cssText = `width:42px;font-size:11px;color:${c};text-align:right;flex-shrink:0`;
      lb.textContent = info;
      const bg = document.createElement('div');
      bg.style.cssText = `flex:1;height:12px;background:rgba(255,255,255,.08);border-radius:4px;overflow:hidden`;
      const fill = document.createElement('div');
      fill.style.cssText = `height:100%;width:0%;background:${c};border-radius:4px;transition:width .1s;opacity:.85`;
      bg.appendChild(fill);
      const val = document.createElement('span');
      val.style.cssText = `width:30px;font-size:10px;color:#aaa;text-align:right;font-variant-numeric:tabular-nums;flex-shrink:0`;
      val.textContent = '0%';
      row.appendChild(lb); row.appendChild(bg); row.appendChild(val);
      barsWrap.appendChild(row);
      _panelBars[emo] = { fill, val };
    }
    p.appendChild(barsWrap);

    // 诊断信息
    _panelInfo = document.createElement('div');
    _panelInfo.style.cssText = `margin-top:10px;padding:8px;background:rgba(0,0,0,.3);border-radius:6px;font-size:10px;color:#888;line-height:1.5;font-family:monospace`;
    _panelInfo.innerHTML = '状态：未启动';
    p.appendChild(_panelInfo);

    // 操作按钮
    const btns = document.createElement('div');
    btns.style.cssText = 'display:flex;gap:6px;margin-top:10px';
    const mkBtn = (txt, fn) => {
      const b = document.createElement('button');
      b.textContent = txt;
      b.style.cssText = `flex:1;padding:6px 8px;background:rgba(255,255,255,.1);border:1px solid rgba(255,255,255,.15);border-radius:6px;color:#fff;font-size:11px;cursor:pointer`;
      b.onclick = fn; return b;
    };
    btns.appendChild(mkBtn('▶ 启动', async () => { await FaceMeshModule.start(); syncCam(); updatePanelInfo(); }));
    btns.appendChild(mkBtn('■ 停止', () => { FaceMeshModule.stop(); updatePanelInfo(); }));
    p.appendChild(btns);

    const btns2 = document.createElement('div');
    btns2.style.cssText = 'display:flex;gap:6px;margin-top:6px';
    btns2.appendChild(mkBtn('📏 校准', () => FaceMeshModule.startCalibration(30)));
    btns2.appendChild(mkBtn('↺ 重置', () => { FaceMeshModule.resetCalibration(); updatePanelInfo(); }));
    p.appendChild(btns2);

    document.body.appendChild(p);
    _panel = p;
    debug = true;
    log('panel shown');

    // 把隐藏的摄像头流接到预览
    syncCam();
  }

  function hidePanel() {
    if (_panel) { _panel.remove(); _panel = null; _panelBars = {}; debug = false; log('panel hidden'); }
  }

  function syncCam() {
    if (_panelCam && videoEl && videoEl.srcObject) {
      _panelCam.srcObject = videoEl.srcObject;
      _panelCam.play().catch(() => {});
    }
  }

  function updatePanel(scores, mood, conf, payload) {
    if (!_panel) return;
    for (const emo of ORDER) {
      const v = Math.max(0, Math.min(1, (scores && scores[emo]) || 0));
      if (_panelBars[emo]) {
        _panelBars[emo].fill.style.width = (v * 100).toFixed(0) + '%';
        _panelBars[emo].val.textContent = (v * 100).toFixed(0) + '%';
      }
    }
    if (_panelMood && mood) {
      const c = EMOTION_COLORS[mood] || '#fff';
      _panelMood.textContent = (EMOTION_CN[mood] || mood) + ' · ' + (conf * 100).toFixed(0) + '%';
      _panelMood.style.color = c;
      _panelMood.style.borderColor = c + '44';
    }
    updatePanelInfo(payload);
  }

  function updatePanelInfo(payload) {
    if (!_panelInfo) return;
    const st = FaceMeshModule.getStatus();
    const parts = [];
    parts.push('状态：' + (running ? '运行中' : '未启动'));
    parts.push('校准：' + (st.calibrated ? '✅ 已校准' : '❌ 未校准'));
    if (payload) {
      parts.push('人脸：' + (payload.facePresent !== false ? '✅' : '❌'));
      if (payload.eyeOpen != null) parts.push('eyeOpen: ' + payload.eyeOpen.toFixed(2));
      if (payload.mouthOpen != null) parts.push('mouthOpen: ' + payload.mouthOpen.toFixed(2));
      if (payload.headPose) {
        parts.push('headPose: y=' + payload.headPose.yaw.toFixed(2) + ' p=' + payload.headPose.pitch.toFixed(2));
      }
    }
    parts.push('detect: ~2.5 FPS');
    _panelInfo.innerHTML = parts.join('<br>');
  }

  // 注册面板回调到 emotionCallbacks
  emotionCallbacks.push((data) => {
    if (!_panel) return;
    const scores = {};
    ORDER.forEach(k => scores[k] = data[k] || 0);
    const dominant = ORDER.filter(k => k !== 'neutral').reduce((a, b) => (scores[b] > scores[a] ? b : a), 'neutral');
    updatePanel(scores, dominant, scores[dominant] || 0, data);
  });
  moodCallbacks.push((mood, conf) => {
    if (!_panel) return;
    const scores = {}; ORDER.forEach(k => scores[k] = smoothing[k] || 0);
    updatePanel(scores, mood, conf);
  });

  // ================================================================
  // 对外 API（兼容原 face-mesh.js）
  // ================================================================
  const FaceMeshModule = {
    async start(opts = {}) {
      if (running) { log('start ignored — already running'); return true; }
      try {
        await initLandmarker();
        await openCamera();
        running = true;
        if (!opts.skipCalib) setTimeout(() => calibrate(30), 1500);
        rafId = requestAnimationFrame(loop);
        log('started');
        syncCam();  // 调试面板如果开着，接上摄像头
        updatePanelInfo();
        return true;
      } catch (e) {
        console.error('[FaceMeshBS] start failed:', e);
        return false;
      }
    },

    stop() {
      running = false;
      if (rafId) cancelAnimationFrame(rafId);
      closeCamera();
      log('stopped');
    },

    onMoodChange(cb)   { moodCallbacks.push(cb); },
    onEmotionUpdate(cb){ emotionCallbacks.push(cb); },

    // 旧版 mock 接口（保留签名）
    onCalibrationStart(cb)    {},
    onCalibrationComplete(cb) {},
    toggleDebugPanel() {
      if (_panel) { hidePanel(); return false; }
      else { showPanel(); return true; }
    },
    isCalibrated()     { return baseline != null; },
    resetCalibration() {
      baseline = null;
      _resetAdaptive();
      _diagDeltaPrinted = false;
      _lastDominant = 'neutral';
      lastSmoothTime = 0;
      ORDER.forEach(k => delete smoothing[k]);
      log('baseline reset');
    },
    startCalibration(n = 30) { return running ? calibrate(n) : Promise.resolve(false); },
    isCalibrating()    { return false; },

    /** 采集一段时间内的原始 blendshape 均值/峰值（多步校准用） */
    captureStep(ms = 3000) {
      if (!running || !videoEl) return Promise.reject(new Error('face detector not running'));
      if (_captureReq) return Promise.reject(new Error('capture already running'));
      return new Promise((resolve, reject) => {
        const req = {
          accum: {}, max: {}, samples: 0, resolve, reject,
          endAt: performance.now() + Math.max(800, ms),
        };
        _captureReq = req;
        setTimeout(() => {
          if (_captureReq !== req) return;
          _captureReq = null;
          reject(new Error('capture timeout (' + req.samples + ' frames)'));
        }, Math.max(800, ms) + 5000);
      });
    },

    /** 应用个体基线（校准流程保存后调用） */
    applyProfile(rest, span) {
      if (!rest || !span) return false;
      for (const k of BS_NAMES) {
        if (typeof rest[k] === 'number') _rest[k] = rest[k];
        if (typeof span[k] === 'number') _span[k] = Math.max(SPAN_MIN, Math.min(0.9, span[k]));
      }
      baseline = null;
      _adaptSamples = 1;
      _diagDeltaPrinted = false;
      _lastDominant = 'neutral';
      lastSmoothTime = 0;
      ORDER.forEach(k => delete smoothing[k]);
      log('profile applied (face rest/span)');
      return true;
    },
    getStatus() {
      return {
        running: running,
        mood: null, confidence: 0,
        facePresent: !!videoEl,
        calibrated: baseline != null,
        baseline: baseline,
      };
    },
  };

  global.FaceMeshModule = FaceMeshModule;

  // 页面启动时恢复已保存的个体基线（没有档案则使用自适应默认值）
  _applySavedProfile();

  // ===== 全局快捷键 =====
  // Ctrl+Shift+F 打开/关闭调试面板
  // Ctrl+Shift+S 启动/停止检测
  // Ctrl+Shift+C 重新校准
  document.addEventListener('keydown', (e) => {
    if (!(e.ctrlKey && e.shiftKey)) return;
    const k = e.key.toLowerCase();
    if (k === 'f') {
      e.preventDefault();
      FaceMeshModule.toggleDebugPanel();
    } else if (k === 's') {
      e.preventDefault();
      if (FaceMeshModule.getStatus().mood === null && !running) {
        FaceMeshModule.start().then(ok => log(ok ? '快捷键启动成功' : '快捷键启动失败'));
      } else {
        FaceMeshModule.stop();
      }
    } else if (k === 'c') {
      e.preventDefault();
      FaceMeshModule.startCalibration(30);
    }
  });
})('undefined' !== typeof window ? window : globalThis);
