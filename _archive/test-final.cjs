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

      // Wait for page to load, then activate particle mode
      setTimeout(() => {
        send('Runtime.evaluate', {
          expression: `
            window.loadAvatar('../model.glb');
            setTimeout(() => {
              window.setParticleMode(true);
              window.setMood('happy');
              console.log('[TEST] Particle mode: ' + window.isParticleMode());
            }, 1500);
          `
        });
      }, 1000);

      // After 4s, take screenshot
      setTimeout(() => {
        console.log('[CDP] Taking screenshot...');
        send('Page.captureScreenshot', { format: 'png' });
      }, 5000);

      // After 6s, check state
      setTimeout(() => {
        send('Runtime.evaluate', {
          expression: `
            const scene = window.__THREE?.scene;
            let pts = null;
            scene.traverse(n => { if (n.isPoints) pts = n; });
            let skinned = null;
            const m = window.__model;
            m.traverse(n => { if (n.isSkinnedMesh && !skinned) skinned = n; });
            if (pts) {
              const pos = pts.geometry.attributes.position.array;
              let nan = 0;
              for (let i = 0; i < pos.length / 3; i++) {
                if (isNaN(pos[i*3]) || isNaN(pos[i*3+1]) || isNaN(pos[i*3+2])) nan++;
              }
              console.log('[CHECK] Points visible: ' + pts.visible + ' | NaN: ' + nan + '/' + (pos.length/3));
              console.log('[CHECK] SkinnedMesh visible: ' + skinned.visible);
            } else {
              console.log('[CHECK] No Points found');
            }
          `
        });
      }, 6000);
    });

    ws.addEventListener('message', e => {
      try {
        const msg = JSON.parse(e.data);
        if (msg.method === 'Runtime.consoleAPICalled') {
          const a = msg.params.args.map(x => x.value || x.description || '').join(' ');
          if (!a.includes('Content-Security')) console.log('[' + msg.params.type + '] ' + a);
        }
        if (msg.result && msg.result.data) {
          fs.writeFileSync('F:\\echo-of-her\\particle-final.png', Buffer.from(msg.result.data, 'base64'));
          console.log('[CDP] Screenshot saved!');
        }
      } catch (err) {}
    });

    setTimeout(() => { ws.close(); process.exit(0); }, 8000);
  });
});
