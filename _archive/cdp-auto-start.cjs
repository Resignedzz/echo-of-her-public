const http = require('http');
const WebSocket = require('ws');

async function getTargets() {
  return new Promise((resolve, reject) => {
    http.get('http://localhost:9222/json', (res) => {
      let data = '';
      res.on('data', chunk => data += chunk);
      res.on('end', () => resolve(JSON.parse(data)));
    }).on('error', reject);
  });
}

async function sendCDP(wsUrl, method, params = {}) {
  const ws = new WebSocket(wsUrl);
  await new Promise((resolve, reject) => {
    ws.on('open', resolve);
    ws.on('error', reject);
  });

  const result = await new Promise((resolve, reject) => {
    const id = Math.floor(Math.random() * 100000);
    ws.send(JSON.stringify({ id, method, params }));
    ws.on('message', (data) => {
      const resp = JSON.parse(data);
      if (resp.id === id) { ws.close(); resolve(resp); }
    });
    ws.on('error', reject);
    setTimeout(() => { ws.close(); reject(new Error('timeout')); }, 10000);
  });
  return result;
}

async function evaluate(wsUrl, expression) {
  const result = await sendCDP(wsUrl, 'Runtime.evaluate', {
    expression, returnByValue: true, awaitPromise: false
  });
  return result;
}

(async () => {
  try {
    const targets = await getTargets();
    const mainTarget = targets.find(t => t.url.includes('index.html'));
    if (!mainTarget) {
      console.log('No index.html target');
      return;
    }

    // Check if setup overlay is visible
    const checkResult = await evaluate(mainTarget.webSocketDebuggerUrl, `
      (function() {
        var so = document.getElementById('so');
        var app = document.getElementById('app');
        return JSON.stringify({
          setupVisible: so ? so.style.display !== 'none' && !so.classList.contains('hidden') : 'no-so',
          appVisible: app ? !app.classList.contains('hidden') : 'no-app',
          hasScene: !!window.__scene,
          hasModel: !!window.__model,
          readyState: document.readyState
        });
      })()
    `);

    if (checkResult.result && checkResult.result.result) {
      console.log('Page state:', checkResult.result.result.value);
    }

    // If setup is visible, click the "skip" button
    const skipResult = await evaluate(mainTarget.webSocketDebuggerUrl, `
      (function() {
        var so = document.getElementById('so');
        if (so && !so.classList.contains('hidden')) {
          // Find and click the skip button
          var btns = so.querySelectorAll('button');
          for (var b of btns) {
            if (b.textContent.includes('跳过') || b.textContent.includes('默认')) {
              b.click();
              return 'clicked skip button';
            }
          }
          // Try calling begin() directly
          if (typeof begin === 'function') { begin(); return 'called begin()'; }
          return 'no skip button found, buttons: ' + Array.from(btns).map(b=>b.textContent).join('|');
        }
        return 'setup not visible';
      })()
    `);
    console.log('Skip result:', skipResult.result?.result?.value);

    // Wait for app to initialize
    await new Promise(r => setTimeout(r, 5000));

    // Check again
    const checkResult2 = await evaluate(mainTarget.webSocketDebuggerUrl, `
      (function() {
        return JSON.stringify({
          hasScene: !!window.__scene,
          hasModel: !!window.__model,
          hasTHREE: !!window.__THREE,
          hasCamera: !!window.__camera,
          particleMode: window._particleMode || (window.isParticleMode ? window.isParticleMode() : 'unknown')
        });
      })()
    `);
    console.log('After skip:', checkResult2.result?.result?.value);

  } catch (e) {
    console.error('Error:', e.message);
  }
})();
