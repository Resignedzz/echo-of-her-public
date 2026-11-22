/**
 * BodyController — 具身控制的分层仲裁入口（P3.1）
 *
 * 目标：把原先散落在 scene.js / mimic.js / chat.js 里的骨骼写入收拢到一处，
 * 用统一的分层权重决定"谁有权写这部分身体"，同时保留 window.playAction 兼容。
 *
 * 分层（低 → 高）：
 *   base        0  基准姿态
 *   reflex      1  呼吸、微摆、眨眼
 *   emotion     2  情绪驱动的小动作
 *   speech      3  说话口型与手势（句子边界触发）
 *   action      4  主动预设动作
 *   interaction 5  用户交互（摄像头/手势/点击）
 *
 * 本阶段只做"登记与查询"，不改变任何动作的插值数学：
 * 场景每帧调用 update(t)，各部件由 owner(part) 查询当前该由哪一层负责。
 */
(function (global) {
  const LAYERS = {
    base: 0,
    reflex: 1,
    emotion: 2,
    speech: 3,
    action: 4,
    interaction: 5,
  };

  // 兼容旧的数字优先级：1=camera，2=chat-mood，3=chat-keyword
  const LEGACY_PRIORITY_TO_LAYER = {
    1: 'reflex',
    2: 'emotion',
    3: 'interaction',
  };

  let _hooks = null;   // { update(t), request(name, opts), owners: { part: () => layerName } }
  let _frames = 0;

  function init(hooks) {
    _hooks = hooks || null;
    _frames = 0;
  }

  function layerWeight(name) {
    return Object.prototype.hasOwnProperty.call(LAYERS, name) ? LAYERS[name] : LAYERS.base;
  }

  /** 把外部传入的 layer 名或旧 priority 数字统一成层名 */
  function normalizeLayer(opts) {
    if (opts && typeof opts.layer === 'string' && Object.prototype.hasOwnProperty.call(LAYERS, opts.layer)) {
      return opts.layer;
    }
    if (opts && typeof opts.priority === 'number') {
      return LEGACY_PRIORITY_TO_LAYER[opts.priority] || 'action';
    }
    return 'action';
  }

  /**
   * 请求播放一个身体动作。
   * 外部调用方（chat.js / mimic.js）继续用 { priority, source }，内部换算成层。
   */
  function request(name, opts) {
    if (!_hooks || typeof _hooks.request !== 'function') return false;
    const options = Object.assign({}, opts);
    const layer = normalizeLayer(options);
    options.layer = layer;
    options.priority = options.priority ?? layerWeight(layer);
    return _hooks.request(name, options);
  }

  /** 每帧唯一入口：内部仍按 姿态 → 动作 → 待机 的原顺序推进 */
  function update(t) {
    if (!_hooks || typeof _hooks.update !== 'function') return;
    _frames += 1;
    _hooks.update(t);
  }

  /** 查询某个部件当前由哪一层负责；未登记时回退到 base */
  function owner(part) {
    if (!_hooks || !_hooks.owners || typeof _hooks.owners[part] !== 'function') return 'base';
    try {
      return _hooks.owners[part]() || 'base';
    } catch (e) {
      return 'base';
    }
  }

  /** part 是否被不低于 layer 的层占用 */
  function holds(part, layer) {
    return layerWeight(owner(part)) >= layerWeight(layer);
  }

  function stats() {
    return {
      frames: _frames,
      updated: !!(_hooks && _hooks.update),
      owners: {
        head: owner('head'),
        arms: owner('arms'),
        mouth: owner('mouth'),
      },
    };
  }

  global.BodyController = {
    LAYERS,
    init,
    request,
    update,
    owner,
    holds,
    stats,
    layerWeight,
  };
})(typeof window !== 'undefined' ? window : globalThis);
