/* EmotionCalibration —— 个体情绪基线校准流程（人脸 + 语音）
 *
 * 流程：自然表情 → 微笑 → 皱眉 → 自然说话 8 秒
 * 结果：写入 EmotionProfile（localStorage），并应用到 FaceMeshModule / 语音归一化
 * 依赖：FaceMeshModule、EmotionProfile、window.EmotionVoiceCalibration（chat.js）
 */
(function (global) {
  'use strict';

  const STYLE_ID = 'eoh-calib-style';
  const OVERLAY_ID = 'eoh-calib-overlay';
  let _aborted = false;
  let _running = false;

  function _ensureStyle() {
    if (document.getElementById(STYLE_ID)) return;
    const s = document.createElement('style');
    s.id = STYLE_ID;
    s.textContent = `
      #${OVERLAY_ID}{position:fixed;inset:0;z-index:12000;background:rgba(0,0,0,.62);
        display:flex;align-items:center;justify-content:center;backdrop-filter:blur(6px)}
      #${OVERLAY_ID} .eoh-calib-card{width:min(420px,92vw);background:var(--bg-secondary,#1c1c26);
        color:var(--text-primary,#eee);border:1px solid rgba(255,255,255,.12);border-radius:16px;
        padding:22px 22px 18px;box-shadow:0 18px 50px rgba(0,0,0,.5);font-size:.86rem}
      #${OVERLAY_ID} h3{margin:0 0 10px;font-size:1.02rem;color:#e8c9a0}
      #${OVERLAY_ID} .eoh-calib-desc{color:var(--text-secondary,#aaa);line-height:1.6;margin:0 0 14px}
      #${OVERLAY_ID} .eoh-calib-step{font-weight:600;margin:12px 0 6px;min-height:1.3em}
      #${OVERLAY_ID} .eoh-calib-progress{height:8px;background:rgba(255,255,255,.08);border-radius:5px;overflow:hidden}
      #${OVERLAY_ID} .eoh-calib-progress i{display:block;height:100%;width:0;background:linear-gradient(90deg,#d4a373,#e8c9a0);transition:width .1s}
      #${OVERLAY_ID} .eoh-calib-note{margin-top:8px;font-size:.75rem;color:var(--text-secondary,#999);min-height:1.2em}
      #${OVERLAY_ID} .eoh-calib-btns{display:flex;gap:10px;margin-top:16px}
      #${OVERLAY_ID} button{flex:1;padding:9px 12px;border-radius:9px;border:1px solid rgba(255,255,255,.16);
        background:rgba(255,255,255,.08);color:#eee;cursor:pointer;font-size:.84rem}
      #${OVERLAY_ID} button.primary{background:linear-gradient(135deg,#c9905e,#a9713f);border-color:transparent;font-weight:600}
      #${OVERLAY_ID} button:disabled{opacity:.45;cursor:not-allowed}
      .eoh-calib-toast{position:fixed;left:50%;bottom:36px;transform:translateX(-50%);z-index:13000;
        background:rgba(20,20,28,.94);color:#eee;padding:9px 16px;border-radius:10px;font-size:.8rem;
        border:1px solid rgba(255,255,255,.14);box-shadow:0 8px 24px rgba(0,0,0,.4)}
    `;
    document.head.appendChild(s);
  }

  function _refreshState() {
    const el = document.getElementById('emotionCalibState');
    if (!el) return;
    let p = null;
    try { p = global.EmotionProfile && global.EmotionProfile.load(); } catch (e) {}
    const face = p && p.face && p.face.calibratedAt;
    const voice = p && p.voice && p.voice.calibratedAt;
    el.textContent = (face ? '人脸 ✓' : '人脸 —') + ' · ' + (voice ? '语音 ✓' : '语音 —');
    el.style.color = (face && voice) ? 'var(--success,#7bc48b)' : 'var(--text-secondary,#999)';
  }

  function _toast(msg) {
    const t = document.createElement('div');
    t.className = 'eoh-calib-toast';
    t.textContent = msg;
    document.body.appendChild(t);
    setTimeout(() => { try { t.remove(); } catch (e) {} }, 2200);
  }

  function _ui(overlay) {
    const step = overlay.querySelector('.eoh-calib-step');
    const bar = overlay.querySelector('.eoh-calib-progress i');
    const note = overlay.querySelector('.eoh-calib-note');
    const startBtn = overlay.querySelector('#eoh-calib-start');
    const cancelBtn = overlay.querySelector('#eoh-calib-cancel');
    return {
      step: (t) => { if (step) step.textContent = t; },
      note: (t) => { if (note) note.textContent = t; },
      bar: (p) => { if (bar) bar.style.width = Math.round(p * 100) + '%'; },
      startBtn, cancelBtn,
    };
  }

  function _sleep(ms) {
    return new Promise(r => setTimeout(r, ms));
  }

  function _waitProgress(ui, ms) {
    return new Promise(resolve => {
      const t0 = performance.now();
      const tick = () => {
        if (_aborted) return resolve();
        const p = Math.min(1, (performance.now() - t0) / ms);
        ui.bar(p);
        if (p < 1) requestAnimationFrame(tick); else resolve();
      };
      tick();
    });
  }

  async function _captureStep(ui, title, desc, ms) {
    ui.step(title);
    ui.note(desc);
    ui.bar(0);
    const capture = global.FaceMeshModule.captureStep(ms);
    await _waitProgress(ui, ms);
    if (_aborted) return null;
    try {
      return await capture;
    } catch (e) {
      ui.note('采集失败：' + (e && e.message ? e.message : e));
      return null;
    }
  }

  function _computeFaceProfile(neutral, smile, frown) {
    const rest = {}, span = {};
    const keys = new Set();
    for (const src of [neutral.mean, smile.max, frown.max, neutral.max]) {
      if (src) Object.keys(src).forEach(k => keys.add(k));
    }
    for (const k of keys) {
      const r = (neutral.mean && neutral.mean[k]) || 0;
      const hi = Math.max(
        (smile.max && smile.max[k]) || 0,
        (frown.max && frown.max[k]) || 0,
        (neutral.max && neutral.max[k]) || 0
      );
      rest[k] = r;
      span[k] = Math.max(0.15, Math.min(0.9, hi - r));
    }
    return { rest, span };
  }

  async function _run(ui) {
    _running = true;
    _aborted = false;
    if (ui.startBtn) ui.startBtn.disabled = true;
    const results = [];

    // ── 人脸 ──
    const fm = global.FaceMeshModule;
    let startedFace = false;
    if (fm && typeof fm.captureStep === 'function') {
      try {
        const wasRunning = !!(fm.getStatus && fm.getStatus().running);
        if (!wasRunning) {
          ui.step('正在启动摄像头…');
          ui.note('首次使用需要允许摄像头权限');
          const ok = await fm.start({ skipCalib: true });
          startedFace = !!ok;
        }
        if (fm.getStatus && fm.getStatus().running) {
          await _sleep(1200); // 等首帧稳定
          if (_aborted) return;
          const neutral = await _captureStep(ui, '第 1 步：自然放松', '保持平时放松的表情，看屏幕即可（约 4 秒）', 4200);
          if (!neutral) throw new Error('未采集到自然表情');
          const smile = await _captureStep(ui, '第 2 步：微笑', '自然地笑一下，保持住（约 3 秒）', 3000);
          if (!smile) throw new Error('未采集到微笑');
          const frown = await _captureStep(ui, '第 3 步：皱眉 / 难过', '稍微皱眉或做出难过表情（约 3 秒）', 3000);
          if (!frown) throw new Error('未采集到皱眉');
          if (_aborted) return;

          if ((neutral.samples || 0) >= 6) {
            const { rest, span } = _computeFaceProfile(neutral, smile, frown);
            global.EmotionProfile.update({ face: { rest, span, calibratedAt: Date.now() } });
            fm.applyProfile(rest, span);
            results.push('人脸');
          } else {
            ui.note('人脸帧数不足，跳过人脸基线');
          }
        }
      } catch (e) {
        console.warn('[Calib] face calibration skipped:', e);
        ui.note('人脸校准未完成：' + (e && e.message ? e.message : e) + '（继续语音）');
      } finally {
        if (startedFace) {
          try { fm.stop(); } catch (e) {}
        }
      }
    }

    if (_aborted) return;

    // ── 语音 ──
    if (global.EmotionVoiceCalibration) {
      try {
        ui.step('第 4 步：语音校准');
        ui.note('请用平时的音量自然说一段话，例如“今天过得还不错，晚上想吃点好吃的”（约 8 秒）');
        ui.bar(0);
        const p = global.EmotionVoiceCalibration.start(8000);
        await _waitProgress(ui, 8000);
        const r = await p;
        if (r && r.ok) {
          results.push('语音');
          ui.note('语音基线：F0 ' + Math.round(r.f0Ref) + 'Hz · 音量 ' + r.rmsRef.toFixed(3));
        } else {
          ui.note('语音校准未完成：' + ((r && r.error) || '未知原因'));
        }
      } catch (e) {
        ui.note('语音校准失败：' + (e && e.message ? e.message : e));
      }
    }

    _refreshState();
    if (results.length) {
      ui.step('校准完成');
      ui.note('已保存：' + results.join(' + ') + '。之后会按你本人的基线判断情绪。');
      ui.bar(1);
      setTimeout(_close, 1600);
    } else {
      ui.step('未完成校准');
      ui.note('可以稍后重试；未校准时使用默认基线。');
      if (ui.startBtn) ui.startBtn.disabled = false;
    }
    _running = false;
  }

  function _close() {
    _aborted = true;
    const ov = document.getElementById(OVERLAY_ID);
    if (ov) { try { ov.remove(); } catch (e) {} }
    _running = false;
  }

  function open() {
    if (_running) return;
    _ensureStyle();
    _refreshState();
    if (document.getElementById(OVERLAY_ID)) return;

    const ov = document.createElement('div');
    ov.id = OVERLAY_ID;
    ov.innerHTML = `
      <div class="eoh-calib-card">
        <h3>🎯 情绪校准</h3>
        <p class="eoh-calib-desc">校准后，情绪判断会以你本人的“常态”为基准，而不是固定的绝对阈值。全程在本地处理，不会上传照片或录音。</p>
        <div class="eoh-calib-step">准备开始</div>
        <div class="eoh-calib-progress"><i></i></div>
        <div class="eoh-calib-note">将依次进行：自然表情 → 微笑 → 皱眉 → 自然说话。</div>
        <div class="eoh-calib-btns">
          <button class="primary" id="eoh-calib-start">开始校准</button>
          <button id="eoh-calib-cancel">取消</button>
        </div>
      </div>`;
    document.body.appendChild(ov);

    const ui = _ui(ov);
    const start = () => {
      if (_running) return;
      _run(ui).catch(e => {
        console.warn('[Calib] failed:', e);
        ui.step('校准失败');
        ui.note((e && e.message) || '未知错误');
        if (ui.startBtn) ui.startBtn.disabled = false;
        _running = false;
      });
    };
    ui.startBtn.addEventListener('click', start);
    ui.cancelBtn.addEventListener('click', _close);
  }

  function reset() {
    try { global.EmotionProfile && global.EmotionProfile.clear(); } catch (e) {}
    try { global.FaceMeshModule && global.FaceMeshModule.resetCalibration(); } catch (e) {}
    _refreshState();
    _toast('已清除情绪基线，将使用默认自适应');
  }

  // 渲染设置页里的状态文字
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', _refreshState);
  } else {
    setTimeout(_refreshState, 0);
  }

  global.EmotionCalibration = { open, reset, _computeFaceProfile, refreshState: _refreshState };
})('undefined' !== typeof window ? window : globalThis);
