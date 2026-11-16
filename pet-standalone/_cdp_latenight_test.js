// 深夜时段催睡逻辑完整测试
// 验证: (1)注入0-5点时段触发首次问候 (2)手动调快催睡间隔验证三轮递进 (3)消息内容/动作/面板状态
const http = require('http');
function getJSON(url) {
  return new Promise((resolve, reject) => {
    http.get(url, (res) => { let d = ''; res.on('data', (c) => (d += c)); res.on('end', () => resolve(JSON.parse(d))); }).on('error', reject);
  });
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function main() {
  const targets = await getJSON('http://127.0.0.1:9223/json');
  const page = targets.find((t) => t.type === 'page' && t.url.includes('pet.html'));
  const ws = new WebSocket(page.webSocketDebuggerUrl);
  await new Promise((res, rej) => { ws.onopen = res; ws.onerror = rej; });
  let msgId = 0;
  const pending = new Map();
  let logs = [];
  ws.onmessage = (ev) => {
    const m = JSON.parse(ev.data);
    if (m.id && pending.has(m.id)) { pending.get(m.id)(m); pending.delete(m.id); }
    if (m.method === 'Runtime.consoleAPICalled') {
      const txt = m.params.args.map(a => a.value || '').join('');
      if (txt.includes('[Pet]')) logs.push(txt);
    }
  };
  const send = (method, params = {}) => new Promise((res) => { const id = ++msgId; pending.set(id, res); ws.send(JSON.stringify({ id, method, params })); });
  const evaluate = async (expr) => {
    const r = await send('Runtime.evaluate', { expression: expr, returnByValue: true, awaitPromise: true });
    return r.result?.result?.value;
  };
  await send('Runtime.enable');
  await send('Page.enable');
  await send('Page.reload');
  await sleep(5000); // 等渲染完毕

  console.log('=== 1. 注入深夜时段(模拟0:30) ===');
  // 伪造Date.now让_checkLateNightNudge的25分钟间隔检查通过, 直接调用内部函数
  // 由于闭包变量不可外部访问, 用注入方式: 覆写Date再触发检查函数
  const injectResult = await evaluate(`(() => {
    // 1. 把当前小时改为1点(深夜)
    const _origDate = Date;
    const fakeNow = new _origDate();
    fakeNow.setHours(1, 30, 0, 0);
    // 临时覆写Date构造器
    const _FakeDate = function(...args) {
      if (args.length === 0) return fakeNow;
      return new _origDate(...args);
    };
    _FakeDate.now = _origDate.now;
    _FakeDate.prototype = _origDate.prototype;
    window.Date = _FakeDate;
    
    // 2. 重置问候状态, 触发首次深夜问候
    _greetedDate = '';
    _greetedPeriods.clear();
    _lastNudgeTime = 0;
    
    // 3. 调用检查函数
    _checkTimeGreeting();
    return 'injected';
  })()`);
  console.log('注入结果:', injectResult);
  await sleep(2000);

  // 读取消息
  let msgs1 = await evaluate(`Array.from(document.querySelectorAll('#ai-messages .ai-msg.bot')).map(e => e.textContent?.slice(0, 60))`);
  let state1 = await evaluate('window.getPetState()');
  let panel1 = await evaluate('document.getElementById("ai-panel").classList.contains("open")');
  console.log('首次问候消息:', JSON.stringify(msgs1));
  console.log('宠物状态:', state1, '(应think)');
  console.log('面板展开:', panel1);

  console.log('\n=== 2. 第一轮催睡(等25分钟间隔, 用时间跳越模拟) ===');
  // 直接调用催睡函数(绕过25分钟间隔检查)
  await evaluate(`(() => {
    _lastNudgeTime = 0; // 重置使其通过间隔检查
    _checkLateNightNudge();
  })()`);
  await sleep(1000);
  let msgs2 = await evaluate(`Array.from(document.querySelectorAll('#ai-messages .ai-msg.bot')).map(e => e.textContent?.slice(0, 60))`);
  let state2 = await evaluate('window.getPetState()');
  console.log('催睡#1消息:', JSON.stringify(msgs2));
  console.log('宠物状态:', state2, '(应sad)');

  console.log('\n=== 3. 第二轮催睡 ===');
  await evaluate(`(() => { _lastNudgeTime = 0; _checkLateNightNudge(); })()`);
  await sleep(1000);
  let msgs3 = await evaluate(`Array.from(document.querySelectorAll('#ai-messages .ai-msg.bot')).map(e => e.textContent?.slice(0, 60))`);
  console.log('催睡#2消息:', JSON.stringify(msgs3));

  console.log('\n=== 4. 第三轮催睡(循环回第一轮) ===');
  await evaluate(`(() => { _lastNudgeTime = 0; _checkLateNightNudge(); })()`);
  await sleep(1000);
  let msgs4 = await evaluate(`Array.from(document.querySelectorAll('#ai-messages .ai-msg.bot')).map(e => e.textContent?.slice(0, 60))`);
  console.log('催睡#3消息:', JSON.stringify(msgs4));

  console.log('\n=== 5. 日志汇总 ===');
  const timeLogs = logs.filter(l => l.includes('时间问候') || l.includes('深夜催睡'));
  console.log('时间相关日志:', timeLogs.join('; '));

  // 恢复Date
  await evaluate(`window.Date = Date.__proto__.constructor;`);

  ws.close();
}
main().catch((e) => { console.error('FAIL:', e.message); process.exit(1); });
