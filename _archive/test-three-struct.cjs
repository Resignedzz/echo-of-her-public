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

      setTimeout(() => {
        send('Runtime.evaluate', {
          expression: `
            // Check __THREE structure
            const t = window.__THREE;
            const keys = t ? Object.keys(t) : 'no __THREE';
            console.log('[DBG] __THREE keys: ' + JSON.stringify(keys));
            if (t) {
              for (const k of keys) {
                console.log('[DBG] __THREE.' + k + ' = ' + (typeof t[k]) + ' ' + (t[k] ? (t[k].type || t[k].constructor?.name || 'val') : 'null'));
              }
            }

            // Try to find scene from __THREE
            let scene = null;
            if (t) {
              if (t.scene) scene = t.scene;
              else if (t.getScene) scene = t.getScene();
            }

            if (!scene) {
              // Try to find from renderer
              const canvas = document.querySelector('canvas');
              if (canvas && canvas.__three && canvas.__three.scene) {
                scene = canvas.__three.scene;
              }
            }

            if (!scene) {
              console.log('[DBG] No scene found from __THREE');
            } else {
              console.log('[DBG] Scene found: ' + scene.type);

              // Count objects
              let points = [];
              let meshes = [];
              scene.traverse(n => {
                if (n.isPoints) points.push(n);
                if (n.isSkinnedMesh) meshes.push(n);
              });
              console.log('[DBG] Points count: ' + points.length);
              console.log('[DBG] SkinnedMesh count: ' + meshes.length);

              if (points.length > 0) {
                const p = points[0];
                console.log('[DBG] Points0 visible: ' + p.visible + ' material: ' + p.material.type);
                console.log('[DBG] Points0 position: ' + p.position.x + ',' + p.position.y + ',' + p.position.z);
                console.log('[DBG] Points0 parent: ' + (p.parent ? p.parent.type : 'none'));

                // Force visible and bigger
                p.visible = true;
                p.material.uniforms.uParticleSize.value = 0.08;
                p.material.uniforms.uDisperse.value = 0;

                if (meshes.length > 0) {
                  meshes[0].visible = false;
                  console.log('[DBG] Hidden SkinnedMesh');
                }
              }
            }
          `
        });
      }, 500);

      // Screenshot after 3s
      setTimeout(() => {
        send('Page.captureScreenshot', { format: 'png' });
      }, 3500);
    });

    ws.addEventListener('message', e => {
      try {
        const msg = JSON.parse(e.data);
        if (msg.method === 'Runtime.consoleAPICalled') {
          const a = msg.params.args.map(x => x.value || x.description || '').join(' ');
          if (!a.includes('Content-Security')) console.log('[' + msg.params.type + '] ' + a);
        }
        if (msg.result && msg.result.data) {
          fs.writeFileSync('F:\\echo-of-her\\particle-forced.png', Buffer.from(msg.result.data, 'base64'));
          console.log('[CDP] Screenshot saved!');
        }
      } catch (err) {}
    });

    setTimeout(() => { ws.close(); process.exit(0); }, 6000);
  });
});
