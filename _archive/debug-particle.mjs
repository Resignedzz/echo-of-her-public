// Debug: check particle state and activate
const http = require('http');

http.get('http://localhost:9223/json', (res) => {
  let data = '';
  res.on('data', d => data += d);
  res.on('end', () => {
    const pages = JSON.parse(data);
    const page = pages.find(p => p.title.includes('Echo of Her'));
    if (!page) { console.log('No page found'); return; }

    const ws = new WebSocket(page.webSocketDebuggerUrl);
    let id = 1;
    function send(m, p = {}) { ws.send(JSON.stringify({ id: id++, method: m, params: p })); }

    ws.addEventListener('open', () => {
      console.log('[CDP] Connected');
      send('Runtime.enable');

      setTimeout(() => {
        // Check current state
        send('Runtime.evaluate', {
          expression: `
            const m = window.__model;
            let skinned = null;
            if (m) m.traverse(n => { if (n.isSkinnedMesh && !skinned) skinned = n; });

            const result = {
              modelLoaded: !!m,
              particleMode: window.isParticleMode ? window.isParticleMode() : 'N/A',
              toggleAvail: typeof window.toggleParticleMode,
              skinnedVisible: skinned ? skinned.visible : 'no mesh',
              particleCharExists: false
            };

            // Check if particleChar exists in scene
            if (window.__THREE) {
              const scene = window.__THREE?.scene;
              if (scene) {
                scene.traverse(n => {
                  if (n.isPoints) result.particleCharExists = true;
                });
              }
            }

            console.log('[DEBUG] ' + JSON.stringify(result));
          `
        });
      }, 500);

      // After 1s, activate particle mode
      setTimeout(() => {
        console.log('[CDP] Activating particle mode...');
        send('Runtime.evaluate', {
          expression: `
            if (window.setParticleMode) {
              window.setParticleMode(true);
              console.log('[DEBUG] Particle mode activated: ' + window.isParticleMode());
            } else {
              console.log('[DEBUG] setParticleMode not available');
            }
          `
        });
      }, 1500);

      // After 3s, check state again
      setTimeout(() => {
        send('Runtime.evaluate', {
          expression: `
            const m = window.__model;
            let skinned = null;
            if (m) m.traverse(n => { if (n.isSkinnedMesh && !skinned) skinned = n; });
            console.log('[DEBUG] After activation - skinned visible: ' + (skinned ? skinned.visible : 'no'));
            console.log('[DEBUG] Particle mode: ' + (window.isParticleMode ? window.isParticleMode() : 'N/A'));

            // Check points visibility
            const scene = window.__THREE?.scene;
            if (scene) {
              scene.traverse(n => {
                if (n.isPoints) {
                  console.log('[DEBUG] Points found: visible=' + n.visible + ' vertCount=' + n.geometry.attributes.position.count);
                }
              });
            }
          `
        });
      }, 4000);

      // Take screenshot after 5s
      setTimeout(() => {
        console.log('[CDP] Taking screenshot...');
        send('Page.captureScreenshot', { format: 'png' });
      }, 5500);
    });

    ws.addEventListener('message', e => {
      try {
        const msg = JSON.parse(e.data);
        if (msg.method === 'Runtime.consoleAPICalled') {
          const a = msg.params.args.map(x => x.value || x.description || '').join(' ');
          if (!a.includes('Content-Security')) console.log('[' + msg.params.type + '] ' + a);
        }
        if (msg.result && msg.result.data) {
          // Screenshot data
          require('fs').writeFileSync('F:\\\\echo-of-her\\\\particle-screenshot.png', Buffer.from(msg.result.data, 'base64'));
          console.log('[CDP] Screenshot saved');
        }
      } catch (err) {}
    });

    setTimeout(() => { ws.close(); process.exit(0); }, 7000);
  });
});
