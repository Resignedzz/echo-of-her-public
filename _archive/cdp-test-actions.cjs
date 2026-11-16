/**
 * CDP 动作测试脚本
 * 测试所有预设动作的触发、过渡和复位
 */
const http = require('http');
const WebSocket = require('ws');
const fs = require('fs');

const CDP_PORT = 9222;

function getTargets() {
  return new Promise((resolve, reject) => {
    http.get(`http://127.0.0.1:${CDP_PORT}/json`, res => {
      let data = ''; res.on('data', c => data += c); res.on('end', () => resolve(JSON.parse(data)));
    }).on('error', reject);
  });
}

function connectCDP(wsUrl) {
  return new Promise((resolve, reject) => {
    const ws = new WebSocket(wsUrl);
    let msgId = 0; const pending = new Map();
    ws.addEventListener('open', () => resolve({
      send(method, params = {}) { return new Promise((res, rej) => { const id = ++msgId; pending.set(id, {res, rej}); ws.send(JSON.stringify({id, method, params})); }); },
      evaluate(expr) { return this.send('Runtime.evaluate', { expression: expr, returnByValue: true, awaitPromise: true }).then(r => { if (r.result.exceptionDetails) throw new Error(r.result.exceptionDetails.text + '\n' + JSON.stringify(r.result.exceptionDetails)); return r.result.value; }); },
      ws
    }));
    ws.addEventListener('error', reject);
    ws.addEventListener('message', ev => { const data = JSON.parse(ev.data); if (data.id && pending.has(data.id)) { const {res, rej} = pending.get(data.id); pending.delete(data.id); if (data.error) rej(new Error(JSON.stringify(data.error))); else res(data.result); } });
  });
}

async function sleep(ms) { return new Promise(r => setTimeout(r, ms)); }

async function main() {
  console.log('=== CDP Action Test ===\n');
  const targets = await getTargets();
  const mainTarget = targets.find(t => t.url.includes('index.html'));
  if (!mainTarget) { console.error('Main window not found!'); console.log('Targets:', targets.map(t => ({url: t.url, type: t.type}))); process.exit(1); }
  console.log('Found target:', mainTarget.url);
  const cdp = await connectCDP(mainTarget.webSocketDebuggerUrl);

  // Enable page events
  await cdp.send('Page.enable');

  // Check if setup is visible
  const setupVisible = await cdp.evaluate(`!document.getElementById('so').classList.contains('hidden')`);
  if (setupVisible) {
    console.log('[1] Skipping setup...');
    await cdp.evaluate(`begin()`);
    await sleep(2000);
  } else {
    console.log('[1] Already past setup');
  }

  // Wait for model to load
  console.log('[2] Waiting for model to load...');
  let modelReady = false;
  for (let i = 0; i < 20; i++) {
    await sleep(1000);
    const ready = await cdp.evaluate(`
      (function() {
        if (typeof currentVRM === 'undefined' || !currentVRM) return false;
        if (typeof bones === 'undefined' || !bones.hips) return false;
        return true;
      })()
    `);
    if (ready) { modelReady = true; console.log('  Model ready after ' + (i+1) + 's'); break; }
    console.log('  Waiting... ' + (i+1) + 's');
  }
  if (!modelReady) { console.error('  Model failed to load!'); process.exit(1); }

  // Check bones for NaN (baseline)
  console.log('\n[3] Baseline NaN check...');
  const nanCount = await cdp.evaluate(`
    (function() {
      let count = 0;
      let badBones = [];
      for (const key in bones) {
        const b = bones[key];
        if (!b) continue;
        const r = b.rotation;
        if (!Number.isFinite(r.x) || !Number.isFinite(r.y) || !Number.isFinite(r.z)) {
          count++;
          if (badBones.length < 5) badBones.push(key);
        }
      }
      return JSON.stringify({ count, badBones });
    })()
  `);
  console.log('  NaN bones:', nanCount);

  // Check action functions
  console.log('\n[4] Checking action functions...');
  const actionInfo = await cdp.evaluate(`
    (function() {
      const fns = [];
      for (const key of Object.keys(window)) {
        if (typeof window[key] === 'function' && 
            (key.startsWith('play') || key.startsWith('trigger') || key.includes('Action'))) {
          fns.push(key);
        }
      }
      
      // Check action config
      const configs = [];
      if (typeof _actionConfig !== 'undefined') {
        configs.push(...Object.keys(_actionConfig));
      }
      
      return JSON.stringify({ functions: fns.sort(), actionConfigs: configs.sort() });
    })()
  `);
  console.log('  Action functions:', JSON.parse(actionInfo).functions);
  console.log('  Action configs:', JSON.parse(actionInfo).actionConfigs);

  // Test each action
  const actions = ['wave', 'nod', 'shake', 'clap', 'think', 'shy'];
  const results = {};

  for (const actionName of actions) {
    console.log(`\n[5] Testing action: ${actionName}`);
    
    try {
      // Trigger the action
      const triggerResult = await cdp.evaluate(`
        (async () => {
          try {
            if (typeof triggerAction === 'function') {
              triggerAction('${actionName}');
            } else if (typeof playAction === 'function') {
              playAction('${actionName}');
            } else {
              return JSON.stringify({ error: 'No trigger function found' });
            }
            return JSON.stringify({ triggered: true });
          } catch(e) {
            return JSON.stringify({ error: e.message, stack: e.stack });
          }
        })()
      `);
      console.log('  Trigger:', triggerResult);

      // Wait for action to play
      await sleep(2000);

      // Check for NaN bones during action
      const nanDuring = await cdp.evaluate(`
        (function() {
          let count = 0;
          let badBones = [];
          for (const key in bones) {
            const b = bones[key];
            if (!b) continue;
            const r = b.rotation;
            if (!Number.isFinite(r.x) || !Number.isFinite(r.y) || !Number.isFinite(r.z)) {
              count++;
              if (badBones.length < 5) badBones.push(key);
            }
          }
          return JSON.stringify({ count, badBones });
        })()
      `);
      const nanParsed = JSON.parse(nanDuring);
      console.log('  NaN bones during action:', nanParsed.count, nanParsed.count > 0 ? ('(' + nanParsed.badBones.join(', ') + ')') : '');

      // Check transition state
      const transState = await cdp.evaluate(`
        (function() {
          return JSON.stringify({
            transitionMode: typeof _transitionMode !== 'undefined' ? _transitionMode : 'undefined',
            currentAction: typeof _currentAction !== 'undefined' ? _currentAction : 'undefined',
            transProgress: typeof _transProgress !== 'undefined' ? _transProgress : 'undefined'
          });
        })()
      `);
      console.log('  Transition state:', transState);

      results[actionName] = {
        triggered: JSON.parse(triggerResult).triggered || false,
        nanBones: nanParsed.count,
        error: JSON.parse(triggerResult).error || null
      };

      // Wait for action to finish
      await sleep(3000);

      // Check if bones returned to normal (no NaN)
      const nanAfter = await cdp.evaluate(`
        (function() {
          let count = 0;
          for (const key in bones) {
            const b = bones[key];
            if (!b) continue;
            const r = b.rotation;
            if (!Number.isFinite(r.x) || !Number.isFinite(r.y) || !Number.isFinite(r.z)) {
              count++;
            }
          }
          return count;
        })()
      `);
      console.log('  NaN bones after action:', nanAfter);
      results[actionName].nanAfter = nanAfter;

    } catch(e) {
      console.error('  Error:', e.message);
      results[actionName] = { error: e.message };
    }
  }

  // Summary
  console.log('\n========== TEST SUMMARY ==========');
  let allPassed = true;
  for (const actionName of actions) {
    const r = results[actionName];
    const passed = r.triggered && r.nanBones === 0 && !r.error;
    console.log(`  ${actionName.padEnd(10)}: ${passed ? '✅ PASS' : '❌ FAIL'} ${r.error ? ('- ' + r.error) : (r.nanBones + ' NaN bones')}`);
    if (!passed) allPassed = false;
  }
  console.log('==================================');
  console.log(allPassed ? '\n✅ All actions passed!' : '\n❌ Some actions failed!');

  // Screenshot
  try {
    const sc = await cdp.send('Page.captureScreenshot', { format: 'png' });
    fs.writeFileSync('F:\\echo-of-her\\action-test-result.png', Buffer.from(sc.data, 'base64'));
    console.log('\nScreenshot saved to action-test-result.png');
  } catch(e) {
    console.log('\nScreenshot failed:', e.message);
  }

  cdp.ws.close();
  process.exit(allPassed ? 0 : 1);
}

main().catch(e => { console.error('Fatal error:', e.message); process.exit(1); });
