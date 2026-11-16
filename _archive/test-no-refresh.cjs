const http = require('http');
const fs = require('fs');

http.get('http://localhost:9223/json', (res) => {
  let data = '';
  res.on('data', d => data += d);
  res.on('end', () => {
    const pages = JSON.parse(data);
    const page = pages.find(p => p.url.includes('index.html'));
    if (!page) { console.log('No page found'); process.exit(1); }

    const ws = new WebSocket(page.webSocketDebuggerUrl);
    let id = 1;
    function send(m, p = {}) { ws.send(JSON.stringify({ id: id++, method: m, params: p })); }

    ws.addEventListener('open', () => {
      console.log('[CDP] Connected');
      send('Runtime.enable');

      // Step 1: Skip setup and go to chat page
      setTimeout(() => {
        send('Runtime.evaluate', {
          expression: `
            // Check if setup modal is visible
            const setup = document.getElementById('setupModal') || document.querySelector('.setup-modal');
            const skipBtn = document.querySelector('button[data-action="skip"]') ||
                           Array.from(document.querySelectorAll('button')).find(b => b.textContent.includes('跳过'));
            if (skipBtn) {
              skipBtn.click();
              console.log('[STEP1] Clicked skip button');
            } else {
              // Try to go to chat page directly
              const chatNav = document.querySelector('[data-page="chat"]');
              if (chatNav) chatNav.click();
              console.log('[STEP1] No skip button, clicked chat nav');
            }
          `
        });
      }, 500);

      // Step 2: Load model
      setTimeout(() => {
        send('Runtime.evaluate', {
          expression: `
            window.loadAvatar('../model.glb');
            console.log('[STEP2] Loading model...');
          `
        });
      }, 1500);

      // Step 3: Activate particle mode
      setTimeout(() => {
        send('Runtime.evaluate', {
          expression: `
            window.setParticleMode(true);
            window.setMood('happy');
            console.log('[STEP3] Particle mode: ' + window.isParticleMode());

            // Check
            const scene = window.__THREE?.scene;
            let pts = null;
            scene.traverse(n => { if (n.isPoints) pts = n; });
            let skinned = null;
            const m = window.__model;
            m.traverse(n => { if (n.isSkinnedMesh && !skinned) skinned = n; });
            if (pts) {
              const pos = pts.geometry.attributes.position.array;
              let nan = 0;
              for (let i = 0; i < 100; i++) {
                if (isNaN(pos[i*3])) { nan++; break; }
              }
              console.log('[STEP3] Points visible:' + pts.visible + ' | NaN:' + nan + ' | Skinned visible:' + (skinned ? skinned.visible : 'no'));
            } else {
              console.log('[STEP3] No Points found');
            }
          `
        });
      }, 4000);

      // Step 4: Wait for transition, then screenshot
      setTimeout(() => {
        console.log('[CDP] Taking screenshot...');
        send('Page.captureScreenshot', { format: 'png' });
      }, 6500);
    });

    ws.addEventListener('message', e => {
      try {
        const msg = JSON.parse(e.data);
        if (msg.method === 'Runtime.consoleAPICalled') {
          const a = msg.params.args.map(x => x.value || x.description || '').join(' ');
          if (!a.includes('Content-Security')) console.log('[' + msg.params.type + '] ' + a);
        }
        if (msg.result && msg.result.data) {
          fs.writeFileSync('F:\\echo-of-her\\particle-effect2.png', Buffer.from(msg.result.data, 'base64'));
          console.log('[CDP] Screenshot saved!');
        }
      } catch (err) {}
    });

    setTimeout(() => { ws.close(); process.exit(0); }, 9000);
  });
});
