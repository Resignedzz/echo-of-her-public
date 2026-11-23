/**
 * Echo of Her · 设备模仿学习（Motion Capture）
 * ==============================================
 * 通过全局 CameraManager 共享摄像头流，叠加 MediaPipe Pose + Kalidokit
 * 识别用户的手势/姿态，触发数字人的预设动作（不再把用户姿态复制到 VRM 骨骼）。
 *
 * 架构：
 *   videoEl (CameraManager 共享摄像头流)
 *     → MediaPipe Pose (33 landmarks)
 *     → Kalidokit.Pose.solve(worldPose, poseLM) → 12 个 VRM 骨骼 rotation
 *     → rigRotation() 平滑阻尼 + 同侧直映射 + 绝对写入（HOME + delta）
 *     → 可见度门控（遮挡部位不驱动，防噪声变形）
 *     → _mimicOverlay 层（叠加到 bones.rotation，被 AnimationPresets 抢占）
 *
 * 仲裁规则：模仿 P0（最低），动作系统 P1-P3 可抢占，动作结束自动切回。
 */
(function () {
  'use strict';

  // ─────────────────────── 状态 ───────────────────────
  let _poseLandmarker = null; // Tasks Vision PoseLandmarker
  let _handLandmarker = null; // Tasks Vision HandLandmarker（左右手 21 点）
  let _handCount = 0;         // 累计识别到的手（用于日志）
  let _kalidokit = null;      // 加载后的 window.Kalidokit
  let _initialized = false;
  let _running = false;
  let _lastPoseLM = null;     // 最新 MediaPipe Pose landmarks
  let _lastWorldLM = null;
  let _poseReadyResolve = null;
  let _poseReadyPromise = null;

  // rigRotation 平滑缓存：每帧目标 rotation 和当前 rotation 之差 spring 收敛
  const _smoothing = new Map();  // key: boneName, value: { target: {x,y,z}, current: {x,y,z} }
  const _baseRot = new Map();    // key: bone 对象, value: 首次见到时的 HOME rotation（绝对写入基准）
  const _LERP_RATE = 0.15;       // 60fps 基准：每帧 current 向 target 靠近的比例（越小越稳）
  const _DEADZONE = 0.012;       // rad：小于该值的抖动直接归零，抑制微颤
  const _MAX_TARGET_STEP = 0.4;  // rad：单帧目标跳变上限，防识别突变导致抽搐
  const _STALE_MS = 1500;        // Pose 数据超过该时长未更新 → 四肢软回 HOME

  let _curDt = 1 / 60;           // 当前帧间隔（秒），由 _applyMimic 每帧更新
  let _lastApplyTime = 0;
  let _wasBlocked = false;       // 动作抢占状态的上一边沿，用于重建 HOME 基准
  let _baseReadyAt = 0;          // 允许采集 HOME 基准的时间戳（动作淡出中禁止采集）
  let _legSeen = false;          // 是否曾成功识别到腿（没见过就完全不碰腿骨骼）

  // 头部单独走 Face Mesh（MediaPipe Pose 不追踪头部）
  // 复用 face-mesh.js 里的 head pose 数据：_faceCamEnabled && _faceCamActive
  // scene.js animate() L994-996 已经写了 bones.head.rotation.y/x/z 从 headPoseMap 来

  // ─────────────────────── CDN 加载 ───────────────────────
  // unpkg 通、jsDelivr 部分通，所以 Kalidokit 强制 unpkg
  // MediaPipe 模型与 Tasks Vision 运行时全部本地化，避免 CDN 波动
  const _CDN = {
    kalidokit: '/assets/kalidokit/kalidokit.umd.js',
    // 用官方 Tasks Vision（新架构）替代 legacy @mediapipe/pose：
    // legacy 版的 wasm 与页面上已加载的 FaceMesh wasm 冲突，
    // 报 "Module.arguments has been replaced with plain arguments_" 后直接 abort。
    // 已把 vision_bundle.mjs + wasm 下载到本地：CDN(jsDelivr) 有时连接被重置，
    // 动态 import() 失败会导致整个人体识别初始化失败。
    tasksVision: '/assets/mediapipe/tasks_vision/vision_bundle.mjs',
    tasksWasm: '/assets/mediapipe/tasks_vision/wasm',
    // 模型已下载到本地，避免 storage.googleapis.com 网络波动
    poseModel: '/assets/mediapipe/pose_landmark_full/pose_landmarker.task',
    handModel: '/assets/mediapipe/hand_landmark/hand_landmarker.task',
  };

  function _loadScript(src) {
    return new Promise((resolve, reject) => {
      if (document.querySelector(`script[data-mimic="${src}"]`)) { resolve(); return; }
      const s = document.createElement('script');
      s.src = src;
      s.setAttribute('data-mimic', src);
      s.onload = resolve;
      s.onerror = () => reject(new Error('Mimic CDN FAIL: ' + src));
      document.head.appendChild(s);
    });
  }

  // ─────────────────────── MediaPipe Pose 初始化 ───────────────────────
  async function _initPose() {
    if (_initialized) return true;
    _initialized = true;

    try {
      // 1. 加载 Kalidokit
      await _loadScript(_CDN.kalidokit);
      _kalidokit = window.Kalidokit;
      if (!_kalidokit || !_kalidokit.Pose) throw new Error('Kalidokit.Pose not found');
      console.log('[Mimic] Kalidokit loaded ✅  keys:', Object.keys(_kalidokit).join(','));

      // 2. Tasks Vision PoseLandmarker（不用 legacy window.Pose，避免 wasm 冲突）
      const vision = await import(_CDN.tasksVision);
      if (!vision || !vision.PoseLandmarker) throw new Error('tasks-vision PoseLandmarker not found');
      const fileset = await vision.FilesetResolver.forVisionTasks(_CDN.tasksWasm);
      _poseLandmarker = await vision.PoseLandmarker.createFromOptions(fileset, {
        baseOptions: { modelAssetPath: _CDN.poseModel, delegate: 'CPU' },
        runningMode: 'VIDEO',
        numPoses: 1,
        minPoseDetectionConfidence: 0.5,
        minPosePresenceConfidence: 0.5,
        minTrackingConfidence: 0.5,
      });
      console.log('[Mimic] PoseLandmarker (Tasks Vision) initialized ✅  mode=VIDEO delegate=CPU');

      // 3. 手部（左右手）：同一个 fileset，独立实例
      if (vision.HandLandmarker) {
        _handLandmarker = await vision.HandLandmarker.createFromOptions(fileset, {
          baseOptions: { modelAssetPath: _CDN.handModel, delegate: 'CPU' },
          runningMode: 'VIDEO',
          numHands: 2,
          minHandDetectionConfidence: 0.5,
          minHandPresenceConfidence: 0.5,
          minTrackingConfidence: 0.5,
        });
        console.log('[Mimic] HandLandmarker initialized ✅  numHands=2');
      } else {
        console.warn('[Mimic] HandLandmarker 不可用 — 手部捕捉跳过');
      }
      return true;
    } catch (e) {
      console.warn('[Mimic] init failed:', e.message);
      _initialized = false;
      return false;
    }
  }

  let _firstPoseLogged = false;
  let _firstRigLogged = false;  // 首次打印 Kalidokit rigged 原始输出
  let _poseResultCount = 0;
  let _sendErrCount = 0;      // pose.send 累计错误数
  let _lastResultTime = 0;    // 最后一次收到 Pose 结果的时间戳

  // ─────────────── 手势识别 → 动作交互（取代原来的姿态模仿）───────────────
  // 只做"看懂用户在做什么 → 她做出对应动作"，关键点全部按肩宽归一化，站着远近都能用
  const GESTURE_COOLDOWN = 2500;   // 同一动作冷却，避免连发
  const GESTURE_WINDOW = 1200;     // 判定挥手/点头/摇头的时间窗（ms）
  let _gestureSamples = [];
  let _lastGestureAt = 0;
  let _lastGestureName = '';

  function _countReversals(vals, minAmp = 0.06) {
    let dir = 0, n = 0, extreme = vals[0];
    for (let i = 1; i < vals.length; i++) {
      const d = vals[i] - extreme;
      if (Math.abs(d) < minAmp) continue;
      const nd = d > 0 ? 1 : -1;
      if (dir !== 0 && nd !== dir) n++;
      dir = nd; extreme = vals[i];
    }
    return n;
  }

  function _fireGesture(name, t) {
    if (name === _lastGestureName && t - _lastGestureAt < GESTURE_COOLDOWN * 2) return;
    _lastGestureAt = t;
    _lastGestureName = name;
    _gestureSamples = [];
    if (!window.playAction) return;
    console.log('[Gesture] 识别到 ' + name + ' → 她做出对应动作');
    // P3.5：摄像头手势属于用户交互，走最高层，可抢占她自己的对话动作
    window.playAction(name, { layer: 'interaction', priority: 5, source: 'gesture' });
  }

  function _detectGesture(lm) {
    const t = performance.now();
    _gestureSamples = _gestureSamples.filter(s => t - s.t <= GESTURE_WINDOW);

    const ls = lm[11], rs = lm[12], nose = lm[0], wl = lm[15], wr = lm[16];
    if (!ls || !rs || !nose) return;
    const vis = p => p && (p.visibility ?? 1) > 0.5;
    if (!vis(ls) || !vis(rs) || !vis(nose)) return;

    const sy = (ls.y + rs.y) / 2, sx = (ls.x + rs.x) / 2;
    const w = Math.max(0.05, Math.abs(ls.x - rs.x));   // 肩宽，作为尺度基准

    _gestureSamples.push({
      t,
      nx: (nose.x - sx) / w,
      ny: (nose.y - sy) / w,
      lx: wl && vis(wl) ? (wl.x - sx) / w : null,
      rx: wr && vis(wr) ? (wr.x - sx) / w : null,
      lUp: wl && vis(wl) ? (sy - wl.y) / w : -9,   // >0 表示手腕高于肩线
      rUp: wr && vis(wr) ? (sy - wr.y) / w : -9,
    });

    if (t - _lastGestureAt < GESTURE_COOLDOWN) return;
    const s = _gestureSamples;
    if (s.length < 4) return;
    const last = s[s.length - 1];

    // 1) 双手举到肩以上 → 双手挥
    if (last.lUp > 0.15 && last.rUp > 0.15) return _fireGesture('waveBoth', t);
    // 2) 单手握到肩以上并左右摆动 → 挥手
    if (last.lUp > 0.2 || last.rUp > 0.2) {
      const xs = s.map(x => (last.lUp > 0.2 ? x.lx : x.rx)).filter(v => v !== null);
      if (xs.length >= 4 && _countReversals(xs) >= 1) return _fireGesture('wave', t);
      return;
    }
    // 3) 双手在肩线以下靠拢 → 鼓掌
    if (last.lx !== null && last.rx !== null && Math.abs(last.lx - last.rx) < 0.25) return _fireGesture('clap', t);
    // 4) 头上下往返 → 点头
    if (_countReversals(s.map(x => x.ny)) >= 2) return _fireGesture('nod', t);
    // 5) 头左右往返 → 摇头
    if (_countReversals(s.map(x => x.nx)) >= 2) return _fireGesture('shake', t);
  }

  function _onPoseResults(results) {
    if (!results) return;
    _poseResultCount++;
    _lastResultTime = performance.now();
    _lastPoseLM = results.poseLandmarks || null;
    _lastWorldLM = results.poseWorldLandmarks || null;

    if (_lastPoseLM) { try { _detectGesture(_lastPoseLM); } catch (e) {} }

    if (_lastPoseLM && _lastWorldLM && !_firstPoseLogged) {
      _firstPoseLogged = true;
      const vis = _lastPoseLM.filter(p => p && (p.visibility ?? 1) > 0.5).length;
      console.log('[Mimic] ✅ 已捕获人体姿态 landmarks — 可见关键点 ' + vis + '/33，仅用于手势识别');
    }
  }

  // ─────────────────────── 手部（左右手）───────────────────────
  let _lastHands = null;   // { Left: kalidokitHand, Right: kalidokitHand }

  // Kalidokit 手指关节索引 → 本模型骨骼索引（Thumb 从 0 起，其余从 1 起）
  const _FINGERS = [
    ['Thumb',  0, 1, 2],
    ['Index',  1, 2, 3],
    ['Middle', 1, 2, 3],
    ['Ring',   1, 2, 3],
    ['Little', 1, 2, 3],
  ];

  function _onHandResults(hres) {
    if (!_kalidokit || !_kalidokit.Hand) return;
    const out = {};
    try {
      const lms = hres.landmarks || [];
      const hds = hres.handedness || [];
      for (let i = 0; i < lms.length; i++) {
        const cat = hds[i] && hds[i][0];
        const label = cat && cat.categoryName;   // 按解剖学的手别（Left/Right）
        if (!label || !lms[i]) continue;
        out[label] = _kalidokit.Hand.solve(lms[i], label);
      }
    } catch (e) {
      return;
    }
    if (Object.keys(out).length) {
      _lastHands = out;
      _handCount++;
      if (_handCount === 1) {
        console.log('[Mimic] ✋ 首次识别到手 — ' + Object.keys(out).join('+'));
      }
    }
  }

  /** 把手腕 + 手指旋转写入骨骼（在 _applyMimic 内调用，保证与躯干同一帧） */
  function _applyHands(bones) {
    const hands = _lastHands;
    if (!hands) return;
    for (const side of ['Left', 'Right']) {
      const rig = hands[side];
      if (!rig) continue;
      // 镜像映射：你的右手 → 她的左手（她面向你，屏幕上是镜像效果）
      const prefix = side === 'Left' ? 'right' : 'left';

      // 手腕朝向
      const handBone = bones[prefix + 'Hand'];
      if (handBone && rig.Wrist) {
        rigRotation(handBone, rig.Wrist, { dampener: 0.8, rotationClamp: 1.0, boneName: prefix + 'Hand_mimic' });
      }

      // 手指三节
      for (const [fname, b0, b1, b2] of _FINGERS) {
        const joints = rig[fname] || rig[fname === 'Little' ? 'Pinky' : fname];
        if (!joints) continue;
        const boneIdx = [b0, b1, b2];
        for (let j = 0; j < 3; j++) {
          const jr = joints[j];
          const bone = bones[prefix + fname + boneIdx[j]];
          if (!bone || !jr) continue;
          rigRotation(bone, jr, { dampener: 0.7, rotationClamp: 1.2, boneName: prefix + fname + boneIdx[j] + '_mimic' });
        }
      }
    }
  }

  let _lastPoseSend = 0;
  const _POSE_SEND_INTERVAL = 120;  // ~8fps，给 Pose 模型足够时间

  async function _tickPoseSend() {
    if (!_running || !_poseLandmarker) return;
    const video = _findVideoEl();
    if (!video || video.readyState < 2) return;
    if (!video.videoWidth) return;  // 流存在但无帧（USB 单消费者冲突典型症状）
    const now = performance.now();
    if (now - _lastPoseSend < _POSE_SEND_INTERVAL) return;
    _lastPoseSend = now;
    try {
      // Tasks Vision：同步检测，返回 { landmarks, worldLandmarks }
      // 时间戳必须单调递增，用 performance.now()
      const res = _poseLandmarker.detectForVideo(video, now);
      if (res && res.landmarks && res.landmarks.length) {
        // 适配成 legacy 的字段名，其余代码零改动
        _onPoseResults({
          poseLandmarks: res.landmarks[0],
          poseWorldLandmarks: res.worldLandmarks && res.worldLandmarks[0],
        });
      }

      // ── 手部（左右手 21 点）──
      // 同一个 video、不同实例，时间戳需与 Pose 用不同值避免内部缓存冲突
      if (_handLandmarker) {
        const hres = _handLandmarker.detectForVideo(video, now + 1);
        if (hres && hres.landmarks && hres.landmarks.length) {
          _onHandResults(hres);
        }
      }
    } catch (e) {
      _sendErrCount++;
      // 前 5 次全打，之后每 20 次打一次，避免刷屏
      if (_sendErrCount <= 5 || _sendErrCount % 20 === 0) {
        console.warn('[Mimic] pose detect FAIL #' + _sendErrCount + ': ' + (e && e.message || e) +
                     ' | video readyState=' + video.readyState + ' ' + video.videoWidth + 'x' + video.videoHeight +
                     ' shared=' + !!(video.dataset && video.dataset.echoCamera));
      }
    }
  }

  // ─────────────────────── video 元素管理 ───────────────────────
  // 摄像头流由全局 CameraManager 统一持有（与 face-mesh-blendshapes.js 共享）。
  // 不再自建 getUserMedia：USB UVC 摄像头只允许一个消费者，
  // 页面里已有 live 流时再申请会一直挂起（超时且无报错）。
  let _ownVideoEl = null;  // 已废弃：不再自建 video，保留仅为日志兼容

  /**
   * 找当前可用的 video —— 优先 CameraManager 的共享流，其次页面上任何 live 流
   */
  function _findVideoEl() {
    const shared = window.CameraManager ? window.CameraManager.getExistingVideo() : null;
    if (shared && shared.readyState >= 2 && shared.videoWidth > 0) return shared;
    for (const v of document.querySelectorAll('video')) {
      if (!v.srcObject || !v.srcObject.getVideoTracks) continue;
      const track = v.srcObject.getVideoTracks()[0];
      if (track && track.readyState === 'live' && v.videoWidth > 0) return v;
    }
    return shared || null;
  }

  /**
   * 取得共享 video —— 开流/超时/设备兜底全部交给 CameraManager 单例
   */
  async function _acquireOwnVideo() {
    if (!window.CameraManager) {
      console.warn('[Mimic] ❌ CameraManager 未加载（检查 camera-manager.js 是否先于此脚本加载）');
      return null;
    }
    const v = await window.CameraManager.acquire('mimic');
    if (!v) {
      console.warn('[Mimic] ❌ 摄像头不可用 —— 请关闭其它占用摄像头的程序（相机应用/OBS/会议软件）后重试');
      return null;
    }
    console.log('[Mimic] ✅ 共享摄像头就绪 ' + v.videoWidth + 'x' + v.videoHeight + ' readyState=' + v.readyState);
    return v;
  }

  function _cleanupOwnVideo() {
    // 只释放 mimic 的引用；facemesh 仍在用同一路流时摄像头不会关闭
    if (window.CameraManager) window.CameraManager.relinquish('mimic');
    _ownVideoEl = null;
  }

  // ─────────────────────── rigRotation（平滑 + 绝对写入） ───────────────────────
  /**
   * 把 Kalidokit 输出的 rotation 写入 VRM bone.rotation。
   * 写入方式：bone.rotation = 首次记录的 HOME 基准 + 平滑后的 delta（绝对写入）
   * —— 不能用 += 累加：无动画时每帧没人重置骨骼，会无限漂移导致变形。
   *
   * @param {THREE.Object3D|null} bone   scene.js bones 对象的字段（如 bones.rightArm）
   * @param {Object} targetRot           Kalidokit 输出 {x,y,z} —— 欧拉角（弧度）
   * @param {Object} options
   * @param {number} options.dampener      整体缩放（0~1，让模仿不过于夸张）
   * @param {number} options.rotationClamp 每轴最大值（rad）
   * @param {string} options.boneName      平滑缓存 key
   */
  function rigRotation(bone, targetRot, options = {}) {
    if (!bone) return;
    const { dampener = 0.5, rotationClamp = 0.5, boneName = 'unknown' } = options;

    // 基准：第一次见到该骨骼时的 rotation（此时无动画、处于 HOME）
    // 动作淡出期间禁止采集，否则会把半途姿态当成 HOME → 后续全部错位
    if (!_baseRot.has(bone)) {
      if (performance.now() < _baseReadyAt) return;
      _baseRot.set(bone, bone.rotation.clone());
    }
    const base = _baseRot.get(bone);

    const clamp = (v, mn, mx) => Math.max(mn, Math.min(mx, v));

    // 目标 delta（相对 HOME）；targetRot 为 null 表示软回 HOME
    const raw = {
      x: targetRot ? clamp(targetRot.x || 0, -rotationClamp, rotationClamp) * dampener : 0,
      y: targetRot ? clamp(targetRot.y || 0, -rotationClamp, rotationClamp) * dampener : 0,
      z: targetRot ? clamp(targetRot.z || 0, -rotationClamp, rotationClamp) * dampener : 0,
    };

    // 平滑缓存：target 是"限速后的目标"，current 是"实际输出"
    let sm = _smoothing.get(boneName);
    if (!sm) {
      sm = { target: { x: 0, y: 0, z: 0 }, current: { x: 0, y: 0, z: 0 } };
      _smoothing.set(boneName, sm);
    }

    // 帧率无关平滑：60fps 下等同 _LERP_RATE，掉帧时自动补偿
    const k = 1 - Math.pow(1 - _LERP_RATE, Math.max(_curDt, 1e-3) * 60);

    for (const ax of ['x', 'y', 'z']) {
      // 跳变限速：识别突变（遮挡恢复/误检）每次最多走 _MAX_TARGET_STEP
      let next = sm.target[ax] + clamp(raw[ax] - sm.target[ax], -_MAX_TARGET_STEP, _MAX_TARGET_STEP);
      if (Math.abs(next) < _DEADZONE) next = 0;  // 死区：抑制高频微颤
      sm.target[ax] = next;
      sm.current[ax] += (next - sm.current[ax]) * k;
    }

    // 绝对写入 = HOME + delta（防漂移、防变形）
    bone.rotation.x = base.x + sm.current.x;
    bone.rotation.y = base.y + sm.current.y;
    bone.rotation.z = base.z + sm.current.z;
  }

  /** 某个部位当前不可用（出画/低可见度/数据过期）→ 平滑回 HOME，而不是冻结在最后姿态 */
  function _softHome(bone, boneName) {
    rigRotation(bone, null, { dampener: 1, rotationClamp: 1, boneName });
  }

  /** 全部被模仿的骨骼软回 HOME（数据过期 / 丢人时调用） */
  function _homeAll(bones) {
    if (!bones) return;
    _softHome(bones.rightArm,     'RArm_mimic');
    _softHome(bones.rightForeArm, 'RForeArm_mimic');
    _softHome(bones.leftArm,      'LArm_mimic');
    _softHome(bones.leftForeArm,  'LForeArm_mimic');
    _softHome(bones.spine,        'Spine_mimic');
    _softHome(bones.chest,        'Chest_mimic');
    _softHome(bones.hips,         'Hips_mimic');
    if (_legSeen) {
      _softHome(bones.rightUpLeg, 'RUpLeg_mimic');
      _softHome(bones.leftUpLeg,  'LUpLeg_mimic');
    }
    // 手部：手腕 + 手指全部松开回 rest
    for (const side of ['left', 'right']) {
      _softHome(bones[side + 'Hand'], side + 'Hand_mimic');
      for (const [fname, b0, b1, b2] of _FINGERS) {
        for (const bi of [b0, b1, b2]) {
          _softHome(bones[side + fname + bi], side + fname + bi + '_mimic');
        }
      }
    }
  }

  // ─────────────────────── landmark 可见度门控 ───────────────────────
  // 桌面摄像头往往拍不到手腕/腿，低可见度 landmark 是噪声，跳过对应骨骼
  // 按侧、按节段细化：手腕出画只关小臂，不影响大臂
  function _visAvg(indices) {
    if (!_lastPoseLM) return 0;
    let sum = 0, n = 0;
    for (const i of indices) {
      const p = _lastPoseLM[i];
      if (p) { sum += (p.visibility ?? 0.5); n++; }
    }
    return n ? sum / n : 0;
  }
  function _visOk(indices, min = 0.3) { return _visAvg(indices) >= min; }

  // ─────────────────────── 应用模仿到骨骼 ───────────────────────
  let _mimicApplyCount = 0;
  let _lastApplyLog = 0;

  /**
   * 每帧从 _lastPoseLM + _lastWorldLM 算 Kalidokit，叠加到 bones.rotation。
   * 只在 AnimationPresets 无活跃动作时执行（模仿 P0 最低优先级）。
   */
  function _applyMimic(bones, gb, baseRot) {
    // 帧间隔（限幅：异常长帧不猛冲，避免切后台回来时骨骼瞬移）
    const now = performance.now();
    const dtRaw = _lastApplyTime ? (now - _lastApplyTime) / 1000 : 1 / 60;
    _lastApplyTime = now;
    _curDt = Math.max(1 / 120, Math.min(dtRaw, 0.1));

    // 仲裁：如果 AnimationPresets 有活跃动作，跳过模仿
    const blocked = !!window._mimicBlocked;
    if (blocked) {
      _wasBlocked = true;
      return false;
    }
    if (_wasBlocked) {
      // 动作刚结束：旧 HOME 基准可能是在动作进行中采集的，全部丢弃重建
      _wasBlocked = false;
      _baseRot.clear();
      _smoothing.clear();
      _baseReadyAt = now + 300;   // 等动画淡出结束再采集基准
    }

    if (!_kalidokit || !_lastPoseLM || !_lastWorldLM) return false;

    // Pose 数据过期（摄像头掉帧/被占用）→ 四肢软回 HOME，不留最后姿态僵在半空
    if (_lastResultTime && now - _lastResultTime > _STALE_MS) {
      _homeAll(bones);
      return true;
    }

    // Pose.solve 需要 worldPose + poseLandmarks 两个参数
    let rigged;
    try {
      rigged = _kalidokit.Pose.solve(_lastWorldLM, _lastPoseLM, {
        runtime: 'mediapipe',
        video: _findVideoEl() || document.createElement('video'),
        imageSize: { width: 480, height: 360 },
        enableLegs: true,
      });
    } catch (e) {
      return false;
    }

    if (!rigged) return false;

    // ── 手臂：绕过 solve() 内置的"手腕低于髋部/不可见→强制 RestingDefault"门控 ──
    // Kalidokit solve() 内部：手腕(15/16) worldY>0.1 或 vis<0.23 或 2D y>0.995
    // → 该侧手臂直接钉死默认值 {x:0,y:0,z:∓1.25}。桌面取景手腕常年出画 → 手臂永远冻结。
    // calcArms 是未门控的裸输出（大臂只用肩+肘 11-14，小臂用肘+腕 13-16），交给我们自己的门控。
    let arms = null;
    try { arms = _kalidokit.Pose.calcArms(_lastWorldLM); } catch (e) { /* 回退 solve 输出 */ }
    const rawRUpperArm = (arms && arms.UpperArm && arms.UpperArm.r) || rigged.RightUpperArm;
    const rawRLowerArm = (arms && arms.LowerArm && arms.LowerArm.r) || rigged.RightLowerArm;
    const rawLUpperArm = (arms && arms.UpperArm && arms.UpperArm.l) || rigged.LeftUpperArm;
    const rawLLowerArm = (arms && arms.LowerArm && arms.LowerArm.l) || rigged.LeftLowerArm;

    // ── 坐标系归一：Kalidokit 输出是"绝对 rotation"（T-pose 为基准，手臂下垂时 z=∓1.25）
    //    而 VRM raw bone 的 rest 是 A-pose（手臂已下垂，z=∓0.85）。
    //    两者直接相加 = double count → 手臂穿进身体。必须减去 Kalidokit 的下垂基准。
    const REST = (_kalidokit.Utils && _kalidokit.Utils.RestingDefault && _kalidokit.Utils.RestingDefault.Pose) || {
      RightUpperArm: { x: 0, y: 0, z: -1.25 },
      LeftUpperArm:  { x: 0, y: 0, z:  1.25 },
      RightLowerArm: { x: 0, y: 0, z: 0 },
      LeftLowerArm:  { x: 0, y: 0, z: 0 },
    };
    const sub = (got, rest) => got ? {
      x: (got.x || 0) - ((rest && rest.x) || 0),
      y: (got.y || 0) - ((rest && rest.y) || 0),
      z: (got.z || 0) - ((rest && rest.z) || 0),
    } : null;

    const rigRUpperArm = sub(rawRUpperArm, REST.RightUpperArm);
    const rigRLowerArm = sub(rawRLowerArm, REST.RightLowerArm);
    const rigLUpperArm = sub(rawLUpperArm, REST.LeftUpperArm);
    const rigLLowerArm = sub(rawLLowerArm, REST.LeftLowerArm);

    // ── 可见度门控（按侧/按节段；手腕出画只跳过小臂，大臂照常跟随） ──
    const visRArm  = _visOk([12, 14]);   // 右肩+右肘 → 她的大臂（右）
    const visRFore = _visOk([14, 16]);   // 右肘+右腕 → 她的小臂（右）
    const visLArm  = _visOk([11, 13]);   // 左肩+左肘
    const visLFore = _visOk([13, 15]);   // 左肘+左腕
    const legOK = _visOk([23, 24, 25, 26, 27, 28], 0.35);

    // ── 手臂：镜像映射（你的右臂 → 她的左臂）──
    // 交叉映射必须同时做镜像变换：左右臂骨骼的局部旋转方向是镜像的，
    // 直接把右臂数据写给左臂会让手臂朝身体内侧甩 → 穿模。
    // 镜像绕 Y/Z 取反、X 不变。
    const mirror = (r) => r ? { x: r.x || 0, y: -(r.y || 0), z: -(r.z || 0) } : null;
    const foreMirror = (r) => r ? { x: 0, y: -(r.y || 0), z: 0 } : null;

    const mRUpper = mirror(rigRUpperArm);   // 用户右臂
    const mLUpper = mirror(rigLUpperArm);   // 用户左臂
    const mRLower = foreMirror(rigRLowerArm);
    const mLLower = foreMirror(rigLLowerArm);

    if (visLArm)  rigRotation(bones.rightArm, mLUpper, { dampener: 1.0, rotationClamp: 2.6, boneName: 'RArm_mimic' });
    else          _softHome(bones.rightArm, 'RArm_mimic');
    if (visLFore) rigRotation(bones.rightForeArm, mLLower, { dampener: 1.0, rotationClamp: 1.8, boneName: 'RForeArm_mimic' });
    else          _softHome(bones.rightForeArm, 'RForeArm_mimic');
    if (visRArm)  rigRotation(bones.leftArm,  mRUpper, { dampener: 1.0, rotationClamp: 2.6, boneName: 'LArm_mimic' });
    else          _softHome(bones.leftArm, 'LArm_mimic');
    if (visRFore) rigRotation(bones.leftForeArm, mRLower, { dampener: 1.0, rotationClamp: 1.8, boneName: 'LForeArm_mimic' });
    else          _softHome(bones.leftForeArm, 'LForeArm_mimic');

    // 首次输出 Kalidokit 原始值，便于诊断"数据为零"还是"映射为零"
    if (!_firstRigLogged) {
      _firstRigLogged = true;
      console.log('[Mimic] 🔍 首次 rigged — rawR=' + JSON.stringify(rawRUpperArm) +
                  ' ΔR=' + JSON.stringify(rigRUpperArm) +
                  ' rawL=' + JSON.stringify(rawLUpperArm) +
                  ' ΔL=' + JSON.stringify(rigLUpperArm) +
                  ' Spine=' + JSON.stringify(rigged.Spine) +
                  ' armV=' + _visAvg([11,12,13,14,15,16]).toFixed(2) + ' legV=' + _visAvg([23,24,25,26,27,28]).toFixed(2));
    }

    // ── 躯干 ──
    if (rigged.Spine && bones.spine) {
      rigRotation(bones.spine, rigged.Spine, { dampener: 0.4, rotationClamp: 0.35, boneName: 'Spine_mimic' });
    }
    if (rigged.Spine && bones.chest) {
      rigRotation(bones.chest, rigged.Spine, { dampener: 0.2, rotationClamp: 0.2, boneName: 'Chest_mimic' });
    }
    if (rigged.Hips && bones.hips) {
      const hRot = { ...rigged.Hips };
      hRot.y = (hRot.y || 0) - Math.PI;  // Kalidokit Hips.y 基准输出 π，需归零
      rigRotation(bones.hips, hRot, { dampener: 0.3, rotationClamp: 0.3, boneName: 'Hips_mimic' });
    }

    // ── 腿（仅可见时驱动；桌面摄像头一般拍不到腿 → 完全不干预） ──
    if (legOK) {
      _legSeen = true;
      rigRotation(bones.rightUpLeg, rigged.RightUpperLeg, { dampener: 0.5, rotationClamp: 0.6, boneName: 'RUpLeg_mimic' });
      rigRotation(bones.leftUpLeg,  rigged.LeftUpperLeg,  { dampener: 0.5, rotationClamp: 0.6, boneName: 'LUpLeg_mimic' });
    } else if (_legSeen) {
      _softHome(bones.rightUpLeg, 'RUpLeg_mimic');
      _softHome(bones.leftUpLeg,  'LUpLeg_mimic');
    }

    // ── 手部（手腕朝向 + 手指）──
    _applyHands(bones);

    // 快照当前帧的门控与骨骼输出，供"身体识别"面板显示
    _lastGateSnapshot = { visRArm, visRFore, visLArm, visLFore, legOK };
    _lastRigSnapshot = { rUp: rigRUpperArm, lUp: rigLUpperArm, rLo: rigRLowerArm, lLo: rigLLowerArm };

    // 每 3 秒打一条心跳日志，让用户确认骨骼确实在被修改
    _mimicApplyCount++;
    if (now - _lastApplyLog > 3000) {
      _lastApplyLog = now;
      const rAr = bones.rightArm?.rotation;
      console.log('[Mimic] 💓 心跳 — 已应用 ' + _mimicApplyCount + ' 帧，Pose 结果 ' + _poseResultCount + ' 次，_mimicBlocked=' + window._mimicBlocked +
                  '，armV=' + _visAvg([11,12,13,14,15,16]).toFixed(2) + ' legV=' + _visAvg([23,24,25,26,27,28]).toFixed(2) +
                  ' gate[R/L]=' + visRArm + '/' + visLArm +
                  '，rightArm.rotation=' + (rAr ? '{x:' + rAr.x.toFixed(3) + ',y:' + rAr.y.toFixed(3) + ',z:' + rAr.z.toFixed(3) + '}' : 'null'));
    }

    return true;
  }

  // ─────────────────────── "身体识别"可视化面板 ───────────────────────
  // 与 face-mesh.js 的"表情检测"面板同款：摄像头预览 + 33 关节点 + 骨架线
  // 绿色=正常追踪，橙色=低可见度（可能被门控拦下），灰色=未检测到
  let _bodyPanel = null;
  let _bodyCanvas = null;
  let _bodyStatusEl = null;
  let _bodyGateEl = null;
  let _bodyActionEl = null;
  let _bodyAnimId = null;
  let _lastGateSnapshot = null;   // 每帧门控结果（_applyMimic 写入）
  let _lastRigSnapshot = null;    // 每帧 Kalidokit 手臂输出
  let _bodyStartBtn = null;
  let _bodyStarting = false;

  // MediaPipe Pose 33 点骨架连线
  const POSE_SKELETON = [
    [0,1],[1,2],[2,3],[3,7],
    [0,4],[4,5],[5,6],[6,8],
    [9,10],
    [11,12],[11,13],[13,15],[15,17],[15,19],[15,21],[17,19],
    [12,14],[14,16],[16,18],[16,20],[16,22],[18,20],
    [11,23],[12,24],[23,24],[23,25],[24,26],[25,27],[26,28],
    [27,29],[28,30],[29,31],[30,32],[27,31],[28,32],
  ];

  // 需要标注的关键点（中文名）
  const POSE_KEY_LABELS = {
    0: '鼻', 7: '左耳', 8: '右耳',
    11: '左肩', 12: '右肩', 13: '左肘', 14: '右肘', 15: '左腕', 16: '右腕',
    23: '左髋', 24: '右髋', 25: '左膝', 26: '右膝', 27: '左踝', 28: '右踝',
  };

  function _visOf(i) {
    const p = _lastPoseLM && _lastPoseLM[i];
    return p ? (p.visibility ?? 0.5) : 0;
  }

  function _drawBodyPreview() {
    if (!_bodyCanvas) return;
    const v = _findVideoEl();
    if (!v || v.readyState < 2) {
      const c0 = _bodyCanvas.getContext('2d');
      c0.fillStyle = '#000';
      c0.fillRect(0, 0, _bodyCanvas.width, _bodyCanvas.height);
      c0.fillStyle = 'rgba(255,255,255,0.6)';
      c0.font = '11px sans-serif';
      c0.textAlign = 'center';
      // canvas 整体 CSS 镜像，文字需本地再翻转一次才正着显示
      c0.save();
      c0.translate(_bodyCanvas.width / 2, 20);
      c0.scale(-1, 1);
      c0.fillText('摄像头未开启', 0, 0);
      c0.restore();
      return;
    }

    const ctx = _bodyCanvas.getContext('2d');
    const vw = v.videoWidth || 640;
    const vh = v.videoHeight || 480;

    // 画布高度按视频比例自适应（避免拉伸变形）
    const cw = _bodyCanvas.width;
    const ch = Math.round(cw * vh / vw);
    if (_bodyCanvas.height !== ch) _bodyCanvas.height = ch;

    try { ctx.drawImage(v, 0, 0, cw, ch); } catch (e) { return; }

    if (!_lastPoseLM) {
      ctx.fillStyle = 'rgba(255,255,255,0.6)';
      ctx.font = '11px sans-serif';
      ctx.textAlign = 'center';
      ctx.save();
      ctx.translate(cw / 2, 20);
      ctx.scale(-1, 1);
      ctx.fillText('等待人体姿态数据…', 0, 0);
      ctx.restore();
      return;
    }

    // 骨架线：按两端最低可见度着色
    ctx.save();
    ctx.lineWidth = 1.8;
    for (const [a, b] of POSE_SKELETON) {
      const pa = _lastPoseLM[a], pb = _lastPoseLM[b];
      if (!pa || !pb) continue;
      const vmin = Math.min(_visOf(a), _visOf(b));
      if (vmin < 0.2) continue;            // 基本不可见 → 不画
      ctx.strokeStyle = vmin >= 0.5 ? 'rgba(0,255,136,0.9)' : 'rgba(255,170,51,0.9)';
      ctx.beginPath();
      ctx.moveTo(pa.x * cw, pa.y * ch);
      ctx.lineTo(pb.x * cw, pb.y * ch);
      ctx.stroke();
    }

    // 关节点
    for (let i = 0; i < 33; i++) {
      const p = _lastPoseLM[i];
      if (!p) continue;
      const vi = _visOf(i);
      if (vi < 0.2) { ctx.globalAlpha = 0.25; ctx.fillStyle = '#888'; }
      else if (vi < 0.5) { ctx.globalAlpha = 1; ctx.fillStyle = '#ffaa33'; }
      else { ctx.globalAlpha = 1; ctx.fillStyle = '#00ff88'; }
      ctx.beginPath();
      ctx.arc(p.x * cw, p.y * ch, vi >= 0.5 ? 2.6 : 1.8, 0, Math.PI * 2);
      ctx.fill();
    }
    ctx.globalAlpha = 1;

    // 关键点中文标签（本地翻转文字，抵消 canvas 的镜像显示）
    ctx.font = '9px sans-serif';
    ctx.fillStyle = 'rgba(255,255,255,0.85)';
    ctx.textAlign = 'center';
    for (const [idx, name] of Object.entries(POSE_KEY_LABELS)) {
      const p = _lastPoseLM[Number(idx)];
      if (!p || _visOf(Number(idx)) < 0.4) continue;
      ctx.save();
      ctx.translate(p.x * cw, p.y * ch - 7);
      ctx.scale(-1, 1);
      ctx.fillText(name, 0, 0);
      ctx.restore();
    }
    ctx.restore();
  }

  function _gateLine(label, ok, secondary) {
    const mark = ok ? '✅' : '❌';
    const color = ok ? '#00ff88' : '#ff6666';
    return `<div style="display:flex;justify-content:space-between;gap:8px;">
      <span style="color:#bbb;">${label}</span>
      <span style="color:${color};font-weight:600;">${mark}${secondary ? ' ' + secondary : ''}</span>
    </div>`;
  }

  function _updateBodyPanelText() {
    if (!_bodyStatusEl) return;

    if (!_running) {
      _bodyStatusEl.textContent = window.__model ? '未启动' : '未启动 · 角色未加载';
      _bodyStatusEl.style.color = '#888';
    } else if (!_lastPoseLM) {
      _bodyStatusEl.textContent = '等待数据…';
      _bodyStatusEl.style.color = '#ffaa33';
    } else {
      _bodyStatusEl.textContent = `识别中 · ${_poseResultCount} 帧`;
      _bodyStatusEl.style.color = '#00ff88';
    }

    if (_bodyGateEl) {
      const g = _lastGateSnapshot;
      if (!g) {
        _bodyGateEl.innerHTML = '<div style="color:#666;">暂无骨骼驱动数据</div>';
      } else {
        const avgV = (arr) => (arr.reduce((s, i) => s + _visOf(i), 0) / arr.length).toFixed(2);
        _bodyGateEl.innerHTML =
          _gateLine('右大臂', g.visRArm, 'v=' + avgV([12, 14])) +
          _gateLine('右小臂', g.visRFore, 'v=' + avgV([14, 16])) +
          _gateLine('左大臂', g.visLArm, 'v=' + avgV([11, 13])) +
          _gateLine('左小臂', g.visLFore, 'v=' + avgV([13, 15])) +
          _gateLine('双腿', g.legOK, 'v=' + avgV([23,24,25,26,27,28]));
      }
    }

    if (_bodyStartBtn) {
      if (_bodyStarting) {
        _bodyStartBtn.textContent = '启动中…';
      } else if (_running) {
        _bodyStartBtn.textContent = '■ 停止身体追踪';
      } else {
        _bodyStartBtn.textContent = '▶ 启动身体追踪';
      }
    }

    if (_bodyActionEl) {
      const r = _lastRigSnapshot;
      if (!r) {
        _bodyActionEl.textContent = '—';
        _bodyActionEl.style.color = '#888';
      } else {
        // snapshot 里存的是"相对下垂基准的 delta"：0=自然下垂，±1.25=平举
        const raise = (arm) => (arm ? Math.min(1, Math.abs(arm.z || 0) / 1.25) : 0);
        const rr = raise(r.rUp), lr = raise(r.lUp);
        const parts = [];
        if (rr > 0.55) parts.push('右臂抬起');
        if (lr > 0.55) parts.push('左臂抬起');
        if (rr > 0.95 && lr > 0.95) parts.push('双臂平举');
        if (!parts.length) parts.push('手臂下垂');
        _bodyActionEl.textContent = parts.join(' · ');
        _bodyActionEl.style.color = '#66ccff';
      }
    }
  }

  function _bodyLoop() {
    _bodyAnimId = requestAnimationFrame(_bodyLoop);
    _drawBodyPreview();
    _updateBodyPanelText();
  }

  function showDebugPanel() {
    if (_bodyPanel) return;

    _bodyPanel = document.createElement('div');
    _bodyPanel.id = 'mimic-debug-panel';
    _bodyPanel.style.cssText = `
      position: fixed;
      top: 80px;
      left: 20px;
      width: 230px;
      background: rgba(20, 20, 30, 0.9);
      border: 1px solid rgba(255, 255, 255, 0.15);
      border-radius: 10px;
      padding: 14px;
      color: #fff;
      font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
      font-size: 12px;
      z-index: 10000;
      backdrop-filter: blur(8px);
      user-select: none;
      box-shadow: 0 4px 20px rgba(0, 0, 0, 0.4);
    `;

    // ── 拖拽 ──
    let _dragState = null;
    const _dragHandle = document.createElement('div');
    _dragHandle.style.cssText = `
      position: absolute; top: 0; left: 0; right: 0; height: 36px;
      cursor: grab; border-radius: 10px 10px 0 0; z-index: 1;
    `;
    _bodyPanel.appendChild(_dragHandle);

    _dragHandle.addEventListener('mousedown', (e) => {
      if (e.button !== 0) return;
      const rect = _bodyPanel.getBoundingClientRect();
      _dragState = { startX: e.clientX - rect.left, startY: e.clientY - rect.top };
      _dragHandle.style.cursor = 'grabbing';
      e.preventDefault();
      e.stopPropagation();
    });
    const _onMove = (e) => {
      if (!_dragState) return;
      const x = e.clientX - _dragState.startX;
      const y = e.clientY - _dragState.startY;
      const maxX = window.innerWidth - _bodyPanel.offsetWidth;
      const maxY = window.innerHeight - _bodyPanel.offsetHeight;
      _bodyPanel.style.left = Math.max(0, Math.min(x, maxX)) + 'px';
      _bodyPanel.style.top = Math.max(0, Math.min(y, maxY)) + 'px';
    };
    const _onUp = () => {
      if (!_dragState) return;
      _dragState = null;
      _dragHandle.style.cursor = 'grab';
    };
    document.addEventListener('mousemove', _onMove);
    document.addEventListener('mouseup', _onUp);

    // 面板销毁时解绑 document 监听
    const _origRemove = _bodyPanel.remove.bind(_bodyPanel);
    _bodyPanel.remove = function () {
      document.removeEventListener('mousemove', _onMove);
      document.removeEventListener('mouseup', _onUp);
      _origRemove();
    };

    // 标题
    const header = document.createElement('div');
    header.style.cssText = 'display:flex;justify-content:space-between;align-items:center;margin-bottom:12px;margin-top:30px;position:relative;z-index:2;';
    header.innerHTML = `
      <span style="font-weight:600;font-size:13px;">🕺 身体识别</span>
      <span id="mimic-debug-status" style="font-size:11px;color:#888;">未启动</span>
    `;
    _bodyPanel.appendChild(header);
    _bodyStatusEl = header.querySelector('#mimic-debug-status');

    // 预览 canvas（镜像，符合用户直觉）
    const previewBox = document.createElement('div');
    previewBox.style.cssText = 'margin-bottom:10px;border-radius:8px;overflow:hidden;background:#000;position:relative;';
    _bodyCanvas = document.createElement('canvas');
    _bodyCanvas.width = 202;
    _bodyCanvas.height = 152;
    _bodyCanvas.style.cssText = 'width:100%;height:auto;display:block;transform:scaleX(-1);';
    previewBox.appendChild(_bodyCanvas);

    const hint = document.createElement('div');
    hint.style.cssText = 'position:absolute;top:6px;left:6px;font-size:10px;color:rgba(255,255,255,0.7);background:rgba(0,0,0,0.5);padding:2px 6px;border-radius:4px;';
    hint.textContent = '📷 骨架追踪';
    previewBox.appendChild(hint);
    _bodyPanel.appendChild(previewBox);

    // 当前识别动作
    _bodyActionEl = document.createElement('div');
    _bodyActionEl.style.cssText = 'text-align:center;padding:8px;background:rgba(255,255,255,0.08);border-radius:6px;margin-bottom:10px;font-size:13px;font-weight:600;';
    _bodyActionEl.textContent = '—';
    _bodyPanel.appendChild(_bodyActionEl);

    // 各部位门控状态
    _bodyGateEl = document.createElement('div');
    _bodyGateEl.style.cssText = 'display:flex;flex-direction:column;gap:5px;padding:10px;background:rgba(255,255,255,0.05);border-radius:6px;margin-bottom:10px;font-size:11px;';
    _bodyPanel.appendChild(_bodyGateEl);

    // 启动/停止按钮（避免只能靠控制台启动）
    _bodyStartBtn = document.createElement('button');
    _bodyStartBtn.style.cssText = 'width:100%;padding:8px;margin-bottom:8px;border-radius:6px;border:1px solid rgba(255,255,255,0.2);background:rgba(0,255,136,0.16);color:#fff;font-size:12px;font-weight:600;cursor:pointer;font-family:inherit;';
    _bodyStartBtn.textContent = '▶ 启动身体追踪';
    _bodyStartBtn.addEventListener('click', async (e) => {
      e.stopPropagation();
      if (_running) { stop(); return; }
      if (_bodyStarting) return;
      _bodyStarting = true;
      try {
        const ok = await start();
        if (!ok) console.warn('[Mimic] 手动启动失败');
      } catch (err) {
        console.warn('[Mimic] 手动启动异常:', err.message);
      } finally {
        _bodyStarting = false;
      }
    });
    _bodyPanel.appendChild(_bodyStartBtn);

    // 底部提示
    const foot = document.createElement('div');
    foot.style.cssText = 'font-size:10px;color:#777;line-height:1.5;';
    foot.innerHTML = '绿色=已追踪　橙色=可见度低<br>肩膀手肘进画面，手臂才会跟随';
    _bodyPanel.appendChild(foot);

    document.body.appendChild(_bodyPanel);
    _bodyLoop();
  }

  function hideDebugPanel() {
    if (_bodyAnimId) {
      cancelAnimationFrame(_bodyAnimId);
      _bodyAnimId = null;
    }
    if (_bodyPanel) {
      _bodyPanel.remove();
      _bodyPanel = null;
      _bodyCanvas = null;
      _bodyStatusEl = null;
      _bodyGateEl = null;
      _bodyActionEl = null;
      _bodyStartBtn = null;
    }
  }

  function toggleDebugPanel() {
    if (_bodyPanel) hideDebugPanel();
    else showDebugPanel();
  }

  // 快捷键：Ctrl+Shift+B 切换"身体识别"面板
  document.addEventListener('keydown', (e) => {
    if (e.ctrlKey && e.shiftKey && e.key.toLowerCase() === 'b') {
      toggleDebugPanel();
    }
  });

  // ─────────────────────── Watchdog：Pose 结果停滞自愈 ───────────────────────
  let _watchdogTimer = null;
  let _lastWDCount = 0;
  let _wdRecoveries = 0;

  function _startWatchdog() {
    _stopWatchdog();
    _lastWDCount = _poseResultCount;
    _watchdogTimer = setInterval(() => {
      if (!_running) return;
      // 有新结果 → 一切正常
      if (_poseResultCount !== _lastWDCount) {
        _lastWDCount = _poseResultCount;
        return;
      }
      // 5 秒无新结果 → 打诊断
      const v = _findVideoEl();
      const info = v
        ? ('readyState=' + v.readyState + ' ' + v.videoWidth + 'x' + v.videoHeight +
           ' active=' + !!(v.srcObject && v.srcObject.active) +
           ' shared=' + !!(v.dataset && v.dataset.echoCamera))
        : 'null';
      console.warn('[Mimic] ⚠ watchdog — Pose 结果停滞于 ' + _poseResultCount + ' 次，sendErr=' + _sendErrCount + '，video: ' + info);

      // 自愈：共享流无帧 → 让 CameraManager 重启摄像头后重新取流
      if (!v || !v.srcObject || !v.srcObject.active || !v.videoWidth) {
        _wdRecoveries++;
        console.log('[Mimic] watchdog 自愈 #' + _wdRecoveries + ': 共享摄像头无帧，重启摄像头');
        if (window.CameraManager) {
          window.CameraManager.restart().then(() => _acquireOwnVideo());
        }
      }
    }, 5000);
  }

  function _stopWatchdog() {
    if (_watchdogTimer) { clearInterval(_watchdogTimer); _watchdogTimer = null; }
  }

  // ─────────────────────── 生命周期 ───────────────────────
  async function start() {
    if (_running) return true;

    // ⚡ 关键：一进来就设 _running = true，让 scene.js animate 循环立刻看到
    _running = true;

    // ── 立刻打权限状态诊断（不等任何异步） ──
    console.log('[Mimic] ▶ start() — 先查权限状态...');
    console.log('[Mimic] isSecureContext:', window.isSecureContext, 'location:', location.href);
    try {
      const perm = await navigator.permissions.query({ name: 'camera' });
      console.log('[Mimic] camera permission state:', perm.state, '(granted=已允许/denied=已拒绝/prompt=会弹窗)');
      perm.onchange = () => console.log('[Mimic] camera permission changed →', perm.state);
    } catch (e) {
      console.warn('[Mimic] permissions.query 不可用:', e.message);
    }
    const allVids = document.querySelectorAll('video');
    console.log('[Mimic] 页面现有 video 元素:', allVids.length,
      Array.from(allVids).map(v => {
        const t = v.srcObject && v.srcObject.getVideoTracks ? v.srcObject.getVideoTracks()[0] : null;
        return '[rs=' + v.readyState + ' src=' + !!v.srcObject + ' track=' + (t ? t.readyState : 'none') +
               ' ' + v.videoWidth + 'x' + v.videoHeight + ']';
      }).join(' '));

    // CDN 加载
    if (!_initialized) {
      const ok = await _initPose();
      if (!ok) {
        console.warn('[Mimic] Pose CDN 加载失败，stop()');
        _running = false;
        return false;
      }
      console.log('[Mimic] ✅ MediaPipe Pose CDN 就绪');
    }

    // video 获取：先找页面上有没有，没有就自己开 getUserMedia
    let video = _findVideoEl();
    if (!video || video.readyState < 2) {
      console.log('[Mimic] 🔍 页面没有可用 video — 自己启动 getUserMedia');
      video = await _acquireOwnVideo();
    }
    if (!video || video.readyState < 2) {
      // 最后兜底：再等 5 秒 poll 一次（万一 FaceMeshModule 后来好了）
      const waitStart = performance.now();
      while (performance.now() - waitStart < 5000) {
        await new Promise(r => setTimeout(r, 500));
        video = _findVideoEl();
        if (video && video.readyState >= 2) break;
      }
    }

    if (!video || video.readyState < 2) {
      console.warn('[Mimic] ❌ 无法获取可用 video — 请确认摄像头权限已允许、设备正常');
      _running = false;
      return false;
    }

    console.log('[Mimic] ✅ video 就绪 readyState=' + video.readyState + ' shared=' + !!(video.dataset && video.dataset.echoCamera) + ' — 模仿管道启动');
    _startWatchdog();

    // 10 秒后自检一次完整链路
    setTimeout(() => {
      if (!_running) { console.warn('[Mimic] 自检：_running 已变 false'); return; }
      const hasLM = !!( _lastPoseLM && _lastWorldLM );
      const blocked = window._mimicBlocked;
      console.log('[Mimic] 自检 ▶ Pose结果=' + _poseResultCount + '次 _applyMimic=' + _mimicApplyCount + '帧 hasData=' + hasLM + ' _mimicBlocked=' + blocked);
    }, 10000);

    return true;
  }

  function stop() {
    _running = false;
    _stopWatchdog();
    _firstPoseLogged = false;
    _firstRigLogged = false;
    _smoothing.clear();
    _baseRot.clear();
    _lastApplyTime = 0;
    _wasBlocked = false;
    _legSeen = false;
    _baseReadyAt = 0;
    _lastPoseLM = null;
    _lastWorldLM = null;
    _lastResultTime = 0;
    _lastHands = null;
    _handCount = 0;
    _cleanupOwnVideo();
    console.log('[Mimic] ■ stop — 模仿学习已关闭');
  }

  function isRunning() { return _running; }
  function hasData() { return !!( _lastPoseLM && _lastWorldLM ); }
  /** 一键诊断：模型是否就绪、各链路计数 */
  function status() {
    return {
      running: _running,
      poseReady: !!_poseLandmarker,
      handReady: !!_handLandmarker,
      poseResults: _poseResultCount,
      handCount: _handCount,
      hands: _lastHands ? Object.keys(_lastHands) : [],
      appliedFrames: _mimicApplyCount,
    };
  }

  // ─────────────────────── 外部 API ───────────────────────
  const API = {
    start,
    stop,
    isRunning,
    hasData,
    status,
    _tickPoseSend,     // 由 scene.js animate() 调用
    _applyMimic,       // 由 scene.js animate() 调用
    // 调试面板
    showDebugPanel,
    hideDebugPanel,
    toggleDebugPanel,
  };

  // 挂载 window（scene.js 用 window.EchoMimic 访问）
  window.EchoMimic = API;
  console.log('[Mimic] ✅ module ready — call window.EchoMimic.start() to begin');
})();
