/**
 * Echo of Her · 全局摄像头单例
 * ==============================================
 * 背景：USB 摄像头通常只允许一个消费者。此前 face-mesh-blendshapes.js 与
 * mimic.js 各自调用 getUserMedia，会在同一时刻争抢设备，表现为
 * "getUserMedia timeout" 或 "已有 getUM 在途，复用该请求"。
 *
 * 方案：全页只保留一路 MediaStream 和一个隐藏的 <video>，按消费者引用计数
 * 管理生命周期：
 *   - CameraManager.acquire('facemesh') / acquire('mimic')  → 取共享 video
 *   - CameraManager.relinquish('facemesh')                  → 释放引用
 *   - 引用计数归零时才真正停止轨道（摄像头指示灯熄灭）
 *
 * 与旧逻辑的差异：
 *   - 分辨率统一为 640x480@24（原来 face-mesh 用 320x240，mimic 用默认值）
 *   - getUserMedia 单飞（single-flight）：并发调用复用同一个 Promise
 *   - 超时后若流"迟到"，立即停止该流，避免占用设备
 */
(function (global) {
  'use strict';

  const DEFAULT_CONSTRAINTS = {
    video: {
      width: { ideal: 640 },
      height: { ideal: 480 },
      frameRate: { ideal: 24, max: 30 },
    },
    audio: false,
  };
  const GUM_TIMEOUT_MS = 12000;   // 获取流超时
  const READY_TIMEOUT_MS = 8000;  // 等待首帧（videoWidth > 0）超时

  let _stream = null;
  let _video = null;
  let _pending = null;            // 单飞中的 getUserMedia Promise
  let _hangCount = 0;             // 连续失败计数（用于提示浏览器媒体栈卡死）
  const _holders = new Set();     // 消费者引用集合

  function log(msg) {
    console.log('[CameraManager]', msg);
  }

  // 把常见 DOMException 翻译成可操作的中文提示，便于定位"打不开摄像头"
  function _hint(e) {
    const n = e && e.name;
    if (n === 'NotReadableError' || n === 'TrackStartError')
      return '（设备被占用：请关闭相机应用/OBS/录屏/会议软件，以及其它浏览器里正在用摄像头的标签页）';
    if (n === 'NotAllowedError') return '（权限被拒绝：检查 Windows 相机隐私开关与站点权限）';
    if (n === 'NotFoundError' || n === 'DevicesNotFoundError') return '（未检测到摄像头设备）';
    if (n === 'OverconstrainedError') return '（设备不支持该分辨率约束，已尝试降级）';
    return '';
  }

  function _stopTracks() {
    if (!_stream) return;
    try { _stream.getTracks().forEach(t => t.stop()); } catch (_) {}
    _stream = null;
  }

  function _ensureVideoEl() {
    if (_video) return _video;
    _video = document.createElement('video');
    _video.id = 'echo-camera';
    _video.dataset.echoCamera = '1';
    _video.autoplay = true;
    _video.muted = true;
    _video.playsInline = true;
    _video.setAttribute('playsinline', '');
    _video.setAttribute('webkit-playsinline', '');
    // 1px 隐藏但仍在渲染，保证 MediaPipe 能持续取帧
    _video.style.cssText =
      'position:fixed;left:0;bottom:0;width:1px;height:1px;opacity:0;pointer-events:none;z-index:-1';
    document.body.appendChild(_video);
    return _video;
  }

  function _waitFirstFrame(el, timeoutMs) {
    if (el.videoWidth > 0 && el.readyState >= 2) return Promise.resolve(el);
    return new Promise((resolve, reject) => {
      const t0 = Date.now();
      const timer = setInterval(() => {
        if (el.videoWidth > 0 && el.readyState >= 2) {
          cleanup();
          resolve(el);
        } else if (Date.now() - t0 > timeoutMs) {
          cleanup();
          reject(new Error('等待首帧超时（' + timeoutMs + 'ms）'));
        }
      }, 100);
      const onError = () => {
        cleanup();
        reject(new Error('video 元素错误'));
      };
      function cleanup() {
        clearInterval(timer);
        el.removeEventListener('error', onError);
      }
      el.addEventListener('error', onError);
    });
  }

  function _getUserMediaOnce(constraints, timeoutMs) {
    if (_pending) {
      log('已有 getUserMedia 在途，复用该请求');
      return _pending;
    }

    let timedOut = false;
    const raw = navigator.mediaDevices.getUserMedia(constraints);

    const p = new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        timedOut = true;
        // 关键：超时后必须解除占用，否则后续重试只会复用这个永不 settle 的 Promise
        if (_pending === p) _pending = null;
        reject(new Error('getUserMedia 超时 ' + timeoutMs + 'ms'));
      }, timeoutMs);

      raw.then(
        s => {
          clearTimeout(timer);
          if (_pending === p) _pending = null;
          if (timedOut) {
            // 超时后流才到达 → 立即释放，避免偷偷占用摄像头
            log('超时后晚到的流已释放');
            try { s.getTracks().forEach(t => t.stop()); } catch (_) {}
          } else {
            resolve(s);
          }
        },
        e => {
          clearTimeout(timer);
          if (_pending === p) _pending = null;
          if (!timedOut) reject(e);
        }
      );
    });

    _pending = p;
    return p;
  }

  async function _acquireStream(constraints) {
    const opts = constraints || DEFAULT_CONSTRAINTS;

    // 1) 先按"真实设备 ID"申请。
    //    部分 UVC 驱动在"默认设备"仲裁时会一直挂起（日志表现为 12s 超时），
    //    但直接指定 deviceId 通常可以立刻打开。
    try {
      const devices = await navigator.mediaDevices.enumerateDevices();
      const cams = devices.filter(d => d.kind === 'videoinput' && d.deviceId);
      log('摄像头列表: ' + (cams.map(d => d.label || d.deviceId.slice(0, 8)).join(' | ') || '(空)'));
      const real = cams.find(d => !/virtual|obs|manycam|snap|droid/i.test(d.label || '')) || cams[0] || null;
      if (real) {
        const videoOpts = Object.assign(
          {},
          (opts.video && typeof opts.video === 'object') ? opts.video : {},
          { deviceId: { exact: real.deviceId } }
        );
        const s = await _getUserMediaOnce({ video: videoOpts, audio: false }, GUM_TIMEOUT_MS);
        log('已用指定设备打开: ' + (real.label || real.deviceId.slice(0, 8)));
        return s;
      }
    } catch (e) {
      log('指定设备打开失败: ' + (e.message || e.name) + _hint(e));
    }

    // 2) 退回默认约束
    try {
      const s = await _getUserMediaOnce(opts, GUM_TIMEOUT_MS);
      log('已用默认约束打开');
      return s;
    } catch (e) {
      log('默认约束获取失败: ' + (e.message || e.name) + _hint(e));
    }

    // 3) 最简约束再试一次
    try {
      return await _getUserMediaOnce({ video: true, audio: false }, GUM_TIMEOUT_MS);
    } catch (e) {
      log('最简约束也失败: ' + (e.message || e.name) + _hint(e));
    }
    return null;
  }

  /** 取得共享 video（必要时自动开流），失败返回 null */
  async function acquire(consumerId, constraints) {
    _holders.add(consumerId);
    const el = _ensureVideoEl();

    if (_stream && _stream.active && el.videoWidth > 0) {
      return el;
    }

    if (!_stream || !_stream.active) {
      const stream = await _acquireStream(constraints);
      if (!stream) {
        _holders.delete(consumerId);
        _hangCount++;
        log('摄像头不可用（连续第 ' + _hangCount + ' 次）—— 请关闭其它占用摄像头的程序后重试');
        if (_hangCount >= 2) {
          log('连续失败，浏览器媒体栈可能卡死 —— 建议完全关闭并重新打开应用');
        }
        return null;
      }
      _hangCount = 0;
      _stream = stream;
      el.srcObject = _stream;
    }

    try {
      await el.play();
    } catch (e) {
      log('video.play() 失败: ' + e.message);
    }

    try {
      await _waitFirstFrame(el, READY_TIMEOUT_MS);
    } catch (e) {
      log('首帧等待失败: ' + e.message);
      _stopTracks();
      _holders.delete(consumerId);
      return null;
    }

    log('就绪 ' + el.videoWidth + 'x' + el.videoHeight +
        ' readyState=' + el.readyState + ' consumers=' + Array.from(_holders).join(','));
    return el;
  }

  /** 仅解绑某个消费者的引用；全部释放后才真正关摄像头 */
  function relinquish(consumerId) {
    _holders.delete(consumerId);
    if (_holders.size > 0) {
      log('释放 ' + consumerId + ' — 仍有使用者: ' + Array.from(_holders).join(','));
      return;
    }
    log('释放 ' + consumerId + ' — 关闭摄像头');
    _stopTracks();
    if (_video) {
      try { _video.pause(); } catch (_) {}
      _video.srcObject = null;
    }
  }

  /** 摄像头异常时重启（保留当前引用集合） */
  async function restart(constraints) {
    log('重启摄像头…');
    _stopTracks();
    if (_video) _video.srcObject = null;
    if (_holders.size === 0) return null;
    const first = Array.from(_holders)[0];
    return acquire(first, constraints);
  }

  /** 同步取得当前可用 video（没有则 null），供检测循环使用 */
  function getExistingVideo() {
    return (_video && _video.videoWidth > 0) ? _video : null;
  }

  function getStream() {
    return _stream;
  }

  function getHolders() {
    return Array.from(_holders);
  }

  global.CameraManager = {
    acquire,
    relinquish,
    restart,
    getExistingVideo,
    getStream,
    getHolders,
  };
})(typeof window !== 'undefined' ? window : globalThis);
