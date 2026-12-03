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
 *   ik          4.5 接触目标求解（作用于动作层写入之后）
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
    ik: 4.5,
    interaction: 5,
  };

  // 兼容旧的数字优先级：1=camera（反射），2=chat-mood（情绪），3=chat-keyword（主动动作）
  // 交互层（5）只留给真实的用户交互：点击 / 摄像头手势 / 表情反应，避免对话动作冒充交互
  const LEGACY_PRIORITY_TO_LAYER = {
    1: 'reflex',
    2: 'emotion',
    3: 'action',
  };

  let _hooks = null;   // { update(t), physics(t), solveIK(t, weight), request(name, opts), owners: {...}, current: () => actionName }
  let _frames = 0;
  let _lastIK = null;  // 最近一帧 IK 层的求解结果，供调试查询

  // 抢占/恢复记录（P3.5）：_active 表示当前真正在播的动作来源
  let _active = null;
  let _lastRequest = null;
  let _lastPreempt = null;
  let _lastRelease = null;

  function init(hooks) {
    _hooks = hooks || null;
    _frames = 0;
    _active = null;
    _lastRequest = null;
    _lastPreempt = null;
    _lastRelease = null;
    _lastIK = null;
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

    // 记录请求前的在位动作，用于判定"抢占"
    const before = _active && _hooks.current && _hooks.current() === _active.name ? _active : null;

    const result = _hooks.request(name, options);

    const playing = _hooks.current ? _hooks.current() : null;
    const started = playing === name;
    const at = Date.now();
    _lastRequest = {
      name,
      layer,
      source: options.source || '',
      priority: options.priority,
      at,
      started,
    };
    if (started) {
      // 高层请求顶掉了低层动作 → 记一条抢占，供调试与闭环查询
      if (before && before.name !== name && layerWeight(layer) > layerWeight(before.layer)) {
        _lastPreempt = {
          at,
          from: Object.assign({}, before),
          by: { name, layer, source: options.source || '' },
        };
        console.log('[BodyController] 抢占:', before.layer + ':' + before.name, '→', layer + ':' + name);
      }
      _active = { name, layer, source: options.source || '', at };
    }
    return result;
  }

  /**
   * 每帧唯一入口：姿态 → 动作 → 待机 → 限位采样 → 碰撞修正 → IK 求解。
   * IK 作为独立层放在最后，确保接触目标不会被姿态/限位/碰撞结果覆盖。
   */
  function update(t) {
    if (!_hooks || typeof _hooks.update !== 'function') return;
    _frames += 1;
    // 动作自然结束 → 释放占用，低层（注视/呼吸/说话手势）自动恢复
    if (_active && _hooks.current && _hooks.current() !== _active.name) {
      _lastRelease = { at: Date.now(), from: Object.assign({}, _active) };
      _active = null;
    }
    _hooks.update(t);

    // 物理后处理：自碰撞等持久化修正
    if (typeof _hooks.physics === 'function') _hooks.physics(t);

    // IK 层：仅当它的权重不低于当前手臂占有层时才生效
    if (typeof _hooks.solveIK === 'function') {
      const armsOwner = owner('arms');
      const weight = layerWeight('ik') >= layerWeight(armsOwner) ? 1 : 0;
      const info = weight > 0 ? _hooks.solveIK(t, weight) : null;
      _lastIK = Object.assign(
        { at: Date.now(), weight, blockedBy: weight > 0 ? null : armsOwner, applied: 0 },
        info || {},
      );
    }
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

  /** 当前正在播放的动作名；没有则为 null */
  function current() {
    if (!_hooks || typeof _hooks.current !== 'function') return null;
    try {
      return _hooks.current() || null;
    } catch (e) {
      return null;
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
        hands: owner('hands'),
        mouth: owner('mouth'),
      },
      // P3.5：交互收口后的抢占/释放记录
      active: _active ? Object.assign({}, _active) : null,
      lastRequest: _lastRequest ? Object.assign({}, _lastRequest) : null,
      lastPreempt: _lastPreempt ? JSON.parse(JSON.stringify(_lastPreempt)) : null,
      lastRelease: _lastRelease ? JSON.parse(JSON.stringify(_lastRelease)) : null,
      // IK 层最近一帧的求解摘要（动作名 / 接触数 / 权重）
      ik: _lastIK ? Object.assign({}, _lastIK) : null,
    };
  }

  global.BodyController = {
    LAYERS,
    init,
    request,
    update,
    owner,
    current,
    holds,
    stats,
    layerWeight,
  };
})(typeof window !== 'undefined' ? window : globalThis);
