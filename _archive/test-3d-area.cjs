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

      // Check particle state and 3D area
      setTimeout(() => {
        send('Runtime.evaluate', {
          expression: `
            // Check particle state
            const scene = window.__THREE?.scene;
            let pts = null, skinned = null;
            scene.traverse(n => {
              if (n.isPoints) pts = n;
            });
            const m = window.__model;
            m.traverse(n => { if (n.isSkinnedMesh && !skinned) skinned = n; });

            const result = {
              particleMode: window.isParticleMode(),
              ptsVisible: pts ? pts.visible : 'no pts',
              ptsCount: pts ? pts.geometry.attributes.position.count : 0,
              skinnedVisible: skinned ? skinned.visible : 'no skinned',
              ptsMaterial: pts ? pts.material.type : 'none',
              ptsSize: pts ? pts.material.uniforms?.uParticleSize?.value : 'none'
            };

            // Check first 5 particle positions
            if (pts) {
              const pos = pts.geometry.attributes.position.array;
              const positions = [];
              for (let i = 0; i < 5; i++) {
                positions.push([pos[i*3].toFixed(2), pos[i*3+1].toFixed(2), pos[i*3+2].toFixed(2)]);
              }
              result.firstPositions = positions;
            }

            console.log('[CHECK] ' + JSON.stringify(result));

            // Make sure particle mode is ON with bigger particles
            window.setParticleMode(true);
            if (pts && pts.material.uniforms) {
              pts.material.uniforms.uParticleSize.value = 0.05; // 3x bigger
            }
          `
        });
      }, 500);

      // Take screenshot after 2s
      setTimeout(() => {
        console.log('[CDP] Screenshot...');
        send('Page.captureScreenshot', { format: 'png' });
      }, 3000);
    });

    ws.addEventListener('message', e => {
      try {
        const msg = JSON.parse(e.data);
        if (msg.method === 'Runtime.consoleAPICalled') {
          const a = msg.params.args.map(x => x.value || x.description || '').join(' ');
          if (!a.includes('Content-Security')) console.log('[' + msg.params.type + '] ' + a);
        }
        if (msg.result && msg.result.data) {
          fs.writeFileSync('F:\\echo-of-her\\particle-3d.png', Buffer.from(msg.result.data, 'base64'));
          console.log('[CDP] Screenshot saved!');
        }
      } catch (err) {}
    });

    setTimeout(() => { ws.close(); process.exit(0); }, 6000);
  });
});
