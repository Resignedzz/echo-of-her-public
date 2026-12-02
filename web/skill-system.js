/**
 * 技能系统前端 — Skill System Frontend
 * 她的技能调用、状态展示、结果呈现
 */

const SkillSystem = (() => {
  // ─── 状态 ──────────────────────────────────
  let _skills = [];            // 可用技能列表
  let _isExecuting = false;    // 是否正在执行技能
  let _currentState = null;    // 当前执行状态
  let _skillChainEl = null;    // 技能链UI元素
  let _growthLevels = {};      // 技能等级信息 { skill_name: level_info }
  let _levelUpToast = null;    // 升级提示元素

  // ─── 等级 / 成长 ──────────────────────────────────

  /**
   * 加载所有技能的成长等级
   */
  async function loadGrowthLevels() {
    try {
      const resp = await fetch('/api/skills/growth');
      const data = await resp.json();
      if (data.ok) {
        _growthLevels = data.levels || {};
        console.log(`[SkillSystem] 📈 成长数据加载: ${Object.keys(_growthLevels).length} 个技能有等级`);
      }
    } catch (e) {
      console.warn('[SkillSystem] 加载成长数据失败:', e);
    }
  }

  /**
   * 获取技能的等级信息
   */
  function getSkillLevel(skillName) {
    return _growthLevels[skillName] || {
      level: 1,
      level_name: '初学者',
      exp: 0,
      exp_to_next: 50,
      exp_progress: 0,
    };
  }

  /**
   * 显示升级提示（浮动动画）
   */
  function showLevelUpToast(skillName, oldLevel, newLevel, levelName) {
    // 创建提示元素
    if (!_levelUpToast) {
      _levelUpToast = document.createElement('div');
      _levelUpToast.className = 'level-up-toast';
      document.body.appendChild(_levelUpToast);
    }

    const skill = _skills.find(s => s.name === skillName);
    const icon = skill?.icon || '✨';

    _levelUpToast.innerHTML = `
      <div class="level-up-content">
        <div class="level-up-icon">${icon}</div>
        <div class="level-up-text">
          <div class="level-up-title">技能升级！</div>
          <div class="level-up-skill">${skill?.display_name || skillName}</div>
          <div class="level-up-levels">
            <span class="level-old">Lv.${oldLevel}</span>
            <span class="level-arrow">→</span>
            <span class="level-new">Lv.${newLevel}</span>
          </div>
          <div class="level-up-rank">${levelName}</div>
        </div>
      </div>
    `;

    // 触发动画
    _levelUpToast.classList.add('show');

    // 3D 场景联动：升级特效
    if (window.triggerLevelUpEffect) {
      window.triggerLevelUpEffect();
    }

    // 3 秒后消失
    setTimeout(() => {
      _levelUpToast.classList.remove('show');
    }, 3000);
  }

  /**
   * 显示获得经验的小提示
   */
  function showExpGain(skillName, exp, note) {
    // 在技能链的当前步骤上显示经验飘字
    if (!_skillChainEl) return;

    const activeStep = _skillChainEl.querySelector('.skill-chain-step.active');
    if (!activeStep) return;

    const expFloat = document.createElement('div');
    expFloat.className = 'exp-float';
    expFloat.textContent = `+${exp} EXP`;
    activeStep.appendChild(expFloat);

    // 触发动画
    requestAnimationFrame(() => {
      expFloat.classList.add('show');
    });

    // 动画结束后移除
    setTimeout(() => {
      expFloat.remove();
    }, 1500);
  }

  /**
   * 更新本地等级缓存（从执行结果中）
   */
  function _updateLevelFromGrowth(skillName, growth) {
    if (!growth) return;

    _growthLevels[skillName] = {
      ..._growthLevels[skillName],
      level: growth.new_level,
      level_name: growth.new_level_name,
      exp: growth.exp_gained + (_growthLevels[skillName]?.exp || 0),
      // 注意：这里的 exp 是粗略估算，准确值以 API 为准
    };

    // 检查是否升级
    if (growth.leveled_up) {
      showLevelUpToast(
        skillName,
        growth.old_level,
        growth.new_level,
        growth.new_level_name
      );
    }
  }

  // ─── 技能链 UI ──────────────────────────────────

  /**
   * 创建技能链进度条 UI（步骤指示器）
   */
  function _createSkillChainUI() {
    const el = document.createElement('div');
    el.id = 'skill-chain';
    el.className = 'skill-chain hidden';
    el.innerHTML = `
      <div class="skill-chain-header">
        <span class="skill-chain-title">思考中...</span>
      </div>
      <div class="skill-chain-steps"></div>
    `;

    // 插入到聊天区域上方
    const chatContainer = document.getElementById('chat-messages') || document.body;
    if (chatContainer && chatContainer !== document.body) {
      chatContainer.parentElement.insertBefore(el, chatContainer);
    } else {
      document.body.appendChild(el);
    }

    return el;
  }

  /**
   * 显示技能链
   * @param {Array} steps 步骤列表
   * @param {string} summary 计划概述
   */
  function showSkillChain(steps, summary) {
    if (!_skillChainEl) {
      _skillChainEl = _createSkillChainUI();
    }

    const titleEl = _skillChainEl.querySelector('.skill-chain-title');
    const stepsEl = _skillChainEl.querySelector('.skill-chain-steps');

    if (titleEl) titleEl.textContent = summary || '执行中...';

    // 构建步骤
    stepsEl.innerHTML = '';
    steps.forEach((step, i) => {
      const stepEl = document.createElement('div');
      stepEl.className = `skill-chain-step step-${i}`;
      stepEl.dataset.index = i;
      stepEl.dataset.skill = step.skill || '';

      // 图标 + 等级徽章
      const icon = _getSkillIcon(step.skill);
      const level = getSkillLevel(step.skill);
      stepEl.innerHTML = `
        <div class="step-dot">
          ${icon}
          <span class="step-level-badge">Lv.${level.level}</span>
        </div>
        <div class="step-label">${step.description || step.skill || ''}</div>
      `;

      // 连接线（除了最后一个）
      if (i < steps.length - 1) {
        const connector = document.createElement('div');
        connector.className = 'step-connector';
        stepEl.appendChild(connector);
      }

      stepsEl.appendChild(stepEl);
    });

    _skillChainEl.classList.remove('hidden');

    // 3D 场景联动
    if (window.setSkillChain) {
      window.setSkillChain(steps, -1);
    }
  }

  /**
   * 更新当前步骤
   * @param {number} index 当前步骤索引
   * @param {string} status 状态: pending / running / completed / failed
   */
  function setCurrentStep(index, status = 'running') {
    if (!_skillChainEl) return;

    const steps = _skillChainEl.querySelectorAll('.skill-chain-step');
    steps.forEach((stepEl, i) => {
      stepEl.classList.remove('pending', 'running', 'completed', 'failed', 'active');

      if (i < index) {
        stepEl.classList.add('completed');
      } else if (i === index) {
        stepEl.classList.add('active', status);
      } else {
        stepEl.classList.add('pending');
      }
    });

    // 3D 场景联动
    if (window.setSkillChain) {
      const chainState = window.getSkillChainState?.() || { steps: [] };
      window.setSkillChain(chainState.steps, index);
    }
  }

  /**
   * 隐藏技能链
   */
  function hideSkillChain() {
    if (_skillChainEl) {
      _skillChainEl.classList.add('hidden');
    }
  }

  /**
   * 获取技能图标
   */
  function _getSkillIcon(skillName) {
    const skill = _skills.find(s => s.name === skillName);
    if (skill?.icon) return skill.icon;

    const iconMap = {
      researcher: '🔍',
      writer: '✍️',
      default: '✨',
    };
    return iconMap[skillName] || iconMap.default;
  }

  // ─── 公共 API ──────────────────────────────────

  /**
   * 初始化：加载可用技能列表
   */
  async function init() {
    try {
      const resp = await fetch('/api/skills');
      const data = await resp.json();
      if (data.ok) {
        _skills = data.skills;
        console.log(`[SkillSystem] ✅ 加载了 ${_skills.length} 个技能:`, 
                    _skills.map(s => `${s.icon}${s.display_name}`).join(', '));
      }
    } catch (e) {
      console.warn('[SkillSystem] 加载技能列表失败:', e);
    }

    // 加载成长数据
    try {
      await loadGrowthLevels();
    } catch (e) {
      console.warn('[SkillSystem] 加载成长数据失败:', e);
    }
  }

  /**
   * 获取所有可用技能
   */
  function getSkills() {
    return [..._skills];
  }

  /**
   * 判断用户输入是否需要调用技能
   * 返回最匹配的技能，没有则返回 null
   */
  function matchSkill(userInput) {
    if (!_skills.length) return null;

    const input = userInput.toLowerCase();
    // 关于助手自身/寒暄的元问题交给普通对话，不触发检索、写作、代码技能
    const META_ONLY = /(介绍一下你自己|介绍下你自己|介绍一下你|自我介绍一下|你是谁|你叫什么|你能做什么|你会做什么|你有什么功能)/;
    if (META_ONLY.test(input)) return null;
    let bestMatch = null;
    let bestScore = 0;

    for (const skill of _skills) {
      let score = 0;

      // 标签匹配
      for (const tag of skill.tags || []) {
        if (input.includes(tag.toLowerCase())) {
          score += 0.15;
        }
      }

      // 显示名匹配
      if (input.includes(skill.display_name)) {
        score += 0.3;
      }

      // 名称匹配
      if (input.includes(skill.name.toLowerCase())) {
        score += 0.2;
      }

      // 描述中的关键词
      const descWords = skill.description.toLowerCase().split(/[，。、\s]+/);
      for (const w of descWords) {
        if (w.length > 2 && input.includes(w)) {
          score += 0.05;
        }
      }

      // 疑问词 + 知识类关键词（什么是/为什么/怎么/如何） → 研究员技能
      if (skill.name === 'researcher') {
        const questionPatterns = ['什么是', '为什么', '怎么', '如何', '解释', '请问', '查一下', '研究', '调研'];
        for (const p of questionPatterns) {
          if (input.includes(p)) {
            score += 0.2;
            break;
          }
        }
      }

      // 明确的动手意图才交给代码/写作技能，避免泛化关键词误触发
      if (skill.name === 'coder' && /(计算|算一下|求和|统计|图表|画图|写.{0,6}代码|用.{0,6}python|运行.{0,6}代码|调试|debug|实现.{0,6}算法)/.test(input)) {
        score += 0.3;
      }
      if (skill.name === 'writer' && /(写|撰写|起草|润色|生成).{0,6}(文章|报告|周报|总结|文案|邮件|稿|科普)/.test(input)) {
        score += 0.3;
      }

      if (score > bestScore) {
        bestScore = score;
        bestMatch = skill;
      }
    }

    // 阈值：超过 0.25 才认为匹配
    return bestScore >= 0.25 ? { skill: bestMatch, score: bestScore } : null;
  }

  /**
   * 执行完整的技能任务（规划 + 执行 + 动画化展示）
   * @param {string} userInput 用户输入
   * @param {object} options 选项
   * @param {function} options.onStatusChange 状态变化回调
   * @returns {Promise<object>} 执行结果
   */
  async function runTask(userInput, options = {}) {
    if (_isExecuting) {
      console.warn('[SkillSystem] 已有任务在执行中');
      return null;
    }

    _isExecuting = true;
    _currentState = null;

    try {
      const resp = await fetch('/api/skills/run', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          sid: getSessionId(),
          user_input: userInput,
        }),
      });

      const data = await resp.json();
      _isExecuting = false;
      return data;

    } catch (e) {
      console.error('[SkillSystem] 执行任务失败:', e);
      _isExecuting = false;
      return { ok: false, error: String(e) };
    }
  }

  /**
   * 带进度动画的任务执行
   * 即使后端同步返回，也在前端播放步骤切换动画
   */
  async function runTaskWithAnimation(userInput, onProgress) {
    if (_isExecuting) return null;
    _isExecuting = true;

    let result = null;

    try {
      // 先发起请求
      const requestPromise = fetch('/api/skills/run', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          sid: getSessionId(),
          user_input: userInput,
        }),
      }).then(r => r.json());

      // 先显示"规划中"状态
      if (onProgress) {
        onProgress({ status: 'planning', progress: 0, summary: '让我想想该怎么做...' });
      }

      // 等待结果
      result = await requestPromise;

      if (result.ok && result.plan && result.plan.nodes && result.plan.nodes.length > 0) {
        const steps = result.plan.nodes;
        const summary = result.plan.summary;

        // 显示技能链
        showSkillChain(steps, summary);

        // 模拟逐步执行的动画（每步最少 800ms，营造切换感）
        for (let i = 0; i < steps.length; i++) {
          setCurrentStep(i, 'running');

          if (onProgress) {
            onProgress({
              status: 'running',
              progress: (i + 0.5) / steps.length,
              summary: steps[i].description,
              current_step: steps[i].skill,
              step_index: i,
              total_steps: steps.length,
            });
          }

          // 每步至少展示一下（技能切换动画）
          await new Promise(resolve => setTimeout(resolve, 900));

          // 步骤完成时显示经验飘字
          const stepGrowth = result.growth?.[steps[i].id];
          if (stepGrowth) {
            showExpGain(steps[i].skill, stepGrowth.exp_gained, stepGrowth.note);
            _updateLevelFromGrowth(steps[i].skill, stepGrowth);
          }
        }

        // 标记全部完成
        setCurrentStep(steps.length, 'completed');

        if (onProgress) {
          onProgress({
            status: 'completed',
            progress: 1,
            summary: result.plan.summary,
            result: result.execution,
          });
        }

        // 再展示一会儿完成状态，然后淡出
        setTimeout(() => {
          hideSkillChain();
          if (window.setSkillActive) {
            window.setSkillActive(null, false);
          }
        }, 1500);
      } else {
        // 单步或无计划
        if (onProgress) {
          onProgress({ status: 'completed', progress: 1, result });
        }
      }

    } catch (e) {
      console.error('[SkillSystem] 执行任务失败:', e);
      if (onProgress) {
        onProgress({ status: 'failed', error: String(e) });
      }
      result = { ok: false, error: String(e) };
    } finally {
      _isExecuting = false;
    }

    return result;
  }

  /**
   * 生成她用技能时的开场白
   */
  function getIntroText(skillName, stepCount = 1) {
    const skill = _skills.find(s => s.name === skillName);
    const icon = skill?.icon || '✨';
    
    // 多技能协作的开场白
    if (stepCount > 1) {
      const collabIntros = [
        '这个任务分几步来做吧～',
        '好的，我先查资料再整理给你',
        '嗯，让我先研究一下，然后写成文章',
        '好嘞，我来安排一下～',
      ];
      const text = collabIntros[Math.floor(Math.random() * collabIntros.length)];
      return `✨ ${text}`;
    }
    
    const introMap = {
      researcher: [
        '好，我来查查～',
        '让我研究一下这个问题...',
        '嗯，我找些资料看看',
        '好的，我来整理一下相关信息',
      ],
      writer: [
        '好的，我来写写看～',
        '让我来组织一下文字',
        '嗯，我来整理成一篇文章',
      ],
      default: [
        '好的，我来试试～',
        '让我用这个技能帮你吧',
        '嗯，我来处理一下',
      ],
    };

    const list = introMap[skillName] || introMap.default;
    const text = list[Math.floor(Math.random() * list.length)];
    return `${icon} ${text}`;
  }

  /**
   * 生成技能执行完成后的过渡语
   */
  function getDoneText(skillName, success, stepCount = 1) {
    if (!success) {
      return '唔...好像没找到太有用的信息，我再想想...';
    }

    // 多技能协作的结束语
    if (stepCount > 1) {
      const collabDone = [
        '好啦，写完了～你看看：',
        '整理好了，这是最终的文章：',
        '查完资料也写完了，你看看：',
      ];
      return collabDone[Math.floor(Math.random() * collabDone.length)];
    }

    const doneMap = {
      researcher: [
        '查好啦～我整理了一下：',
        '嗯，大概是这样的：',
        '我找到一些资料，你看看：',
      ],
      writer: [
        '写好啦～你看看：',
        '嗯，这是我写的：',
        '你看这样可以吗：',
      ],
      default: [
        '做好啦～',
        '嗯，完成了：',
        '你看这样可以吗：',
      ],
    };

    const list = doneMap[skillName] || doneMap.default;
    return list[Math.floor(Math.random() * list.length)];
  }

  // ─── 技能成长面板 ──────────────────────────────

  let _growthOverview = null;
  let _growthDetails = {}; // skillName -> detail data
  let _selectedSkill = null;

  async function loadGrowthOverview() {
    try {
      const [growthRes, skillsRes] = await Promise.all([
        fetch('/api/skills/growth'),
        fetch('/api/skills')
      ]);
      const data = await growthRes.json();
      const skillsData = await skillsRes.json();
      
      if (data.ok) {
        // 适配 API 返回结构：summary + levels 对象
        const summary = data.summary || {};
        const levels = data.levels || {};
        // 进化信息映射：skillName -> {current_stage, evolution_path}
        const evoMap = {};
        if (skillsData.ok) {
          for (const s of skillsData.skills) {
            evoMap[s.name] = {
              current_stage: s.current_stage,
              evolution_path: s.evolution_path,
            };
          }
        }

        // 构造统一的格式
        _growthOverview = {
          total_skills: summary.skills_count || 0,
          total_level: summary.max_level || 0,
          total_exp: summary.total_exp || 0,
          total_uses: summary.total_use_count || 0,
          skills: [],
        };

        // 从 levels 对象和技能列表构造 skills 数组
        const skillList = getSkills() || [];
        let highest = null;
        let mostUsed = null;

        for (const s of skillList) {
          const level = levels[s.name] || { level: 1, level_name: '初学者', exp: 0, exp_to_next: 48.5, exp_progress: 0, use_count: 0, success_rate: 0, avg_iterations: 1 };
          const evo = evoMap[s.name] || {};
          const skillData = {
            ...s,
            level: level.level,
            level_name: level.level_name,
            exp: level.exp,
            exp_to_next: level.exp_to_next,
            exp_progress: level.exp_progress,
            use_count: level.use_count || 0,
            success_rate: level.success_rate || 0,
            avg_iterations: level.avg_iterations || 1,
            current_stage: evo.current_stage,
            evolution_path: evo.evolution_path,
          };
          _growthOverview.skills.push(skillData);

          if (!highest || (level.level || 0) > (highest.level || 0)) {
            highest = { ...skillData };
          }
          if (!mostUsed || (level.use_count || 0) > (mostUsed.use_count || 0)) {
            mostUsed = { ...skillData };
          }
        }

        _growthOverview.highest_skill = highest;
        _growthOverview.most_used_skill = mostUsed;

        _renderGrowthOverview();

        // 同时加载所有技能的详情
        for (const s of _growthOverview.skills) {
          try {
            const detailRes = await fetch(`/api/skills/growth/${s.name}`);
            const detailData = await detailRes.json();
            if (detailData.ok) {
              // 合并进化信息
              detailData.skill = detailData.skill || {};
              detailData.skill.current_stage = s.current_stage;
              detailData.skill.evolution_path = s.evolution_path;
              _growthDetails[s.name] = detailData;
            }
          } catch (e) {
            console.warn(`加载技能 ${s.name} 成长详情失败:`, e);
          }
        }
        _renderSkillsGrid();
      }
    } catch (e) {
      console.error('加载成长总览失败:', e);
    }
  }

  function _renderGrowthOverview() {
    const overview = _growthOverview;
    if (!overview) return;

    // 顶部统计 chips
    const headerStats = document.getElementById('skillsHeaderStats');
    if (headerStats) {
      headerStats.innerHTML = `
        <span class="stat-chip">总技能 <strong>${overview.total_skills || 0}</strong></span>
        <span class="stat-chip">总等级 <strong>Lv.${overview.total_level || 0}</strong></span>
        <span class="stat-chip">总使用 <strong>${overview.total_uses || 0}</strong> 次</span>
      `;
    }

    // 总览卡片
    const overviewEl = document.getElementById('skillsOverview');
    if (!overviewEl) return;

    const highest = overview.highest_skill || {};
    const mostUsed = overview.most_used_skill || {};

    overviewEl.innerHTML = `
      <div class="overview-card">
        <div class="oc-icon">🏆</div>
        <div class="oc-value">Lv.${overview.total_level || 0}</div>
        <div class="oc-label">总等级</div>
      </div>
      <div class="overview-card">
        <div class="oc-icon">⭐</div>
        <div class="oc-value">${overview.total_exp ? overview.total_exp.toFixed(0) : 0}</div>
        <div class="oc-label">总经验值</div>
      </div>
      <div class="overview-card">
        <div class="oc-icon">${highest.icon || '🥇'}</div>
        <div class="oc-value">${highest.display_name || '-'}</div>
        <div class="oc-label">最高等级技能</div>
      </div>
      <div class="overview-card">
        <div class="oc-icon">${mostUsed.icon || '🔥'}</div>
        <div class="oc-value">${mostUsed.use_count || 0}</div>
        <div class="oc-label">最常用技能使用次数</div>
      </div>
    `;
  }

  function _renderSkillsGrid() {
    const grid = document.getElementById('skillsGrid');
    if (!grid || !_growthOverview) return;

    const skills = _growthOverview.skills || [];
    grid.innerHTML = skills.map(s => {
      const progress = Math.round((s.exp_progress || 0) * 100);
      const stage = s.current_stage;
      const stageHtml = stage ? `
        <div class="skill-card-stage" style="border-color: ${stage.color || '#e0e0e0'}">
          <span class="skill-card-stage-icon">${stage.icon}</span>
          <span class="skill-card-stage-name">${stage.name}</span>
        </div>
      ` : '';

      return `
        <div class="skill-card ${_selectedSkill === s.name ? 'active' : ''}" data-skill="${s.name}">
          <div class="skill-card-header">
            <div class="skill-card-icon">${s.icon || '💡'}</div>
            <div class="skill-card-info">
              <div class="skill-card-name">${s.display_name || s.name}</div>
              <div class="skill-card-level">Lv.${s.level || 1} ${s.level_name || ''}</div>
            </div>
          </div>
          ${stageHtml}
          <div class="exp-bar"><div class="exp-bar-fill" style="width: ${progress}%"></div></div>
          <div class="skill-card-exp-text">
            <span>EXP</span>
            <span>${(s.exp || 0).toFixed(1)} / ${s.exp_to_next || 0}</span>
          </div>
          <div class="skill-card-stats">
            <div class="skill-card-stat">
              <div class="skill-card-stat-value">${s.use_count || 0}</div>
              <div class="skill-card-stat-label">使用</div>
            </div>
            <div class="skill-card-stat">
              <div class="skill-card-stat-value">${s.success_rate ? Math.round(s.success_rate * 100) : 0}%</div>
              <div class="skill-card-stat-label">成功率</div>
            </div>
            <div class="skill-card-stat">
              <div class="skill-card-stat-value">${(s.avg_iterations || 1).toFixed(1)}</div>
              <div class="skill-card-stat-label">迭代</div>
            </div>
          </div>
        </div>
      `;
    }).join('');

    // 绑定点击事件
    grid.querySelectorAll('.skill-card').forEach(card => {
      card.addEventListener('click', () => {
        const skillName = card.dataset.skill;
        _selectSkill(skillName);
      });
    });
  }

  function _selectSkill(skillName) {
    _selectedSkill = skillName;

    // 更新卡片选中状态
    document.querySelectorAll('.skill-card').forEach(card => {
      card.classList.toggle('active', card.dataset.skill === skillName);
    });

    // 渲染详情
    _renderSkillDetail(skillName);
  }

  function _renderSkillDetail(skillName) {
    const detail = _growthDetails[skillName];
    const emptyEl = document.getElementById('skillDetailEmpty');
    const contentEl = document.getElementById('skillDetailContent');

    if (!detail) {
      if (emptyEl) emptyEl.style.display = 'flex';
      if (contentEl) contentEl.style.display = 'none';
      return;
    }

    if (emptyEl) emptyEl.style.display = 'none';
    if (contentEl) contentEl.style.display = 'flex';

    const skill = detail.skill || {};
    const level = detail.level || {};
    const progress = Math.round((level.exp_progress || 0) * 100);

    // 头部
    document.getElementById('detailIcon').textContent = skill.icon || '💡';
    document.getElementById('detailName').textContent = skill.display_name || skillName;
    document.getElementById('detailLevel').textContent = `Lv.${level.level} ${level.level_name || ''}`;

    // 经验条
    document.getElementById('detailExpFill').style.width = `${progress}%`;
    document.getElementById('detailExpText').textContent = `${level.exp?.toFixed(1) || 0} / ${level.exp_to_next || 0} EXP`;

    // 统计
    document.getElementById('detailUseCount').textContent = level.use_count || 0;
    document.getElementById('detailSuccessRate').textContent = level.success_rate ? `${Math.round(level.success_rate * 100)}%` : '0%';
    document.getElementById('detailAvgIter').textContent = level.avg_iterations?.toFixed(1) || '0';

    // 进化路径
    _renderEvolutionPath(skill);

    // 学到的技巧
    const tipsEl = document.getElementById('detailTips');
    const tips = detail.learned_tips || [];
    if (tips.length === 0) {
      tipsEl.innerHTML = `<div class="tip-empty">还没有学到技巧，多用用她就会越来越熟练~</div>`;
    } else {
      tipsEl.innerHTML = tips.map(tip => `<div class="tip-item">${tip}</div>`).join('');
    }

    // 成长历史时间线
    const timelineEl = document.getElementById('detailTimeline');
    const history = detail.history || [];
    if (history.length === 0) {
      timelineEl.innerHTML = `<div class="timeline-empty">还没有成长记录</div>`;
    } else {
      // 倒序显示（最新的在上面），最多显示 20 条
      const recent = history.slice(-20).reverse();
      timelineEl.innerHTML = recent.map(item => {
        const time = new Date(item.timestamp * 1000);
        const timeStr = `${time.getMonth() + 1}/${time.getDate()} ${time.getHours().toString().padStart(2, '0')}:${time.getMinutes().toString().padStart(2, '0')}`;
        let cls = 'success';
        if (item.leveled_up) cls = 'levelup';
        else if (!item.success) cls = 'failed';

        const expText = item.exp_gained ? `+${item.exp_gained.toFixed(1)} EXP` : '';
        return `
          <div class="timeline-item ${cls}">
            <div class="timeline-dot"></div>
            <div class="timeline-time">${timeStr}</div>
            <div class="timeline-note">${item.note || (item.success ? '任务完成' : '任务失败')}</div>
            ${expText ? `<div class="timeline-exp">${expText}</div>` : ''}
          </div>
        `;
      }).join('');
    }
  }

  function _renderEvolutionPath(skill) {
    const el = document.getElementById('detailEvolutionPath');
    if (!el) return;
    const path = skill.evolution_path || [];
    if (path.length === 0) {
      el.innerHTML = '<div class="tip-empty">暂无进化信息</div>';
      return;
    }
    el.innerHTML = path.map((st, i) => {
      const unlocked = st.unlocked;
      const isLast = i === path.length - 1;
      const abilitiesHtml = st.abilities && st.abilities.length > 0
        ? `<div class="evo-abilities">${st.abilities.slice(-3).map(a => `<span class="evo-ability">${a}</span>`).join('')}</div>`
        : '';
      return `
        <div class="evo-stage ${unlocked ? 'unlocked' : 'locked'}">
          <div class="evo-stage-node" style="${unlocked ? `background:${st.color}` : ''}">
            <span class="evo-stage-icon">${st.icon}</span>
          </div>
          ${!isLast ? '<div class="evo-stage-line"></div>' : ''}
          <div class="evo-stage-body">
            <div class="evo-stage-name">${st.name} <span class="evo-stage-title">${st.title}</span></div>
            <div class="evo-stage-meta">Lv.${st.unlock_level} 解锁 · ${st.description}</div>
            ${abilitiesHtml}
          </div>
        </div>
      `;
    }).join('');
  }

  function initGrowthPanel() {
    loadGrowthOverview();
    loadUserPreferences();
  }

  // 暴露一个刷新方法
  function refreshGrowthPanel() {
    loadGrowthOverview();
    loadUserPreferences();
  }
  
  // ─── 用户偏好 ──────────────────────────────────
  
  let _userPreferences = null;
  
  async function loadUserPreferences() {
    try {
      const res = await fetch('/api/preferences');
      const data = await res.json();
      if (data.ok) {
        _userPreferences = data.preferences;
        _renderPreferences();
      }
    } catch (e) {
      console.warn('加载用户偏好失败:', e);
    }
  }
  
  function _renderPreferences() {
    const grid = document.getElementById('preferenceGrid');
    if (!grid || !_userPreferences) return;
    
    const dims = ['detail_level', 'tone_style', 'depth', 'interactivity', 'emotional'];
    let html = '';
    
    for (const dim of dims) {
      const pref = _userPreferences[dim];
      if (!pref) continue;
      
      const biasText = pref.level ? `${pref.level}偏${pref.bias}` : pref.bias;
      
      html += `
        <div class="pref-item">
          <div class="pref-item-header">
            <span class="pref-item-name">${pref.icon} ${pref.name}</span>
            <span class="pref-item-bias">${biasText}</span>
          </div>
          <div class="pref-bar-container">
            <div class="pref-bar-fill" style="width: ${pref.value}%"></div>
          </div>
          <div class="pref-labels">
            <span>${pref.left}</span>
            <span>${pref.right}</span>
          </div>
        </div>
      `;
    }
    
    grid.innerHTML = html;
  }

  // ─── 工具方法 ──────────────────────────────────

  function getSessionId() {
    return localStorage.getItem('eoh_sid') || '';
  }

  function isExecuting() {
    return _isExecuting;
  }

  function getCurrentState() {
    return _currentState;
  }

  return {
    init,
    getSkills,
    matchSkill,
    runTask,
    runTaskWithAnimation,
    getIntroText,
    getDoneText,
    isExecuting,
    getCurrentState,
    showSkillChain,
    setCurrentStep,
    hideSkillChain,
    getSkillLevel,
    loadGrowthLevels,
    showLevelUpToast,
    initGrowthPanel,
    refreshGrowthPanel,
    loadUserPreferences,
  };
})();

// 暴露到全局
window.SkillSystem = SkillSystem;
