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

      // Step 1: Load model and activate particle mode
      setTimeout(() => {
        send('Runtime.evaluate', {
          expression: `
            // Make sure we're on the chat page
            const chatPage = document.getElementById('pg-chat');
            if (chatPage && chatPage.style.display === 'none') {
              document.querySelectorAll('.nav-item').forEach(n => n.classList.remove('active'));
              const chatNav = document.querySelector('[data-page="chat"]') || document.querySelector('.nav-item');
              if (chatNav) chatNav.click();
            }

            // Load model
            window.loadAvatar('../model.glb');
            console.log('[STEP1] Loading model...');
          `
        });
      }, 500);

      // Step 2: After model loads, activate particle mode
      setTimeout(() => {
        send('Runtime.evaluate', {
          expression: `
            window.setParticleMode(true);
            window.setMood('happy');
            console.log('[STEP2] Particle mode: ' + window.isParticleMode());

            // Check state
            const scene = window.__THREE?.scene;
            let pts = null;
            scene.traverse(n => { if (n.isPoints) pts = n; });
            let skinned = null;
            const m = window.__model;
            m.traverse(n => { if (n.isSkinnedMesh && !skinned) skinned = n; });
            if (pts) {
              const pos = pts.geometry.attributes.position.array;
              let nan = 0;
              for (let i = 0; i < 30; i++) {
                if (isNaN(pos[i*3]) || isNaN(pos[i*3+1]) || isNaN(pos[i*3+2])) nan++;
              }
              console.log('[STEP2] Points visible:' + pts.visible + ' NaN(first30):' + nan + ' SkinnedMesh visible:' + (skinned ? skinned.visible : 'no'));
            }
          `
        });
      }, 3000);

      // Step 3: Wait 2s for transition, then screenshot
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
          fs.writeFileSync('F:\\echo-of-her\\particle-effect.png', Buffer.from(msg.result.data, 'base64'));
          console.log('[CDP] Screenshot saved!');
        }
      } catch (err) {}
    });

    setTimeout(() => { ws.close(); process.exit(0); }, 8000);
  });
});
