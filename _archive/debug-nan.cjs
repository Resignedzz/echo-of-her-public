const http = require('http');
const fs = require('fs');

http.get('http://localhost:9223/json', (res) => {
  let data = '';
  res.on('data', d => data += d);
  res.on('end', () => {
    const pages = JSON.parse(data);
    const page = pages.find(p => p.title.includes('Echo of Her'));
    if (!page) { console.log('No page found'); process.exit(1); }

    const ws = new WebSocket(page.webSocketDebuggerUrl);
    let id = 1;
    function send(m, p = {}) { ws.send(JSON.stringify({ id: id++, method: m, params: p })); }

    ws.addEventListener('open', () => {
      console.log('[CDP] Connected');
      send('Runtime.enable');

      // First load model.glb (has SkinnedMesh)
      setTimeout(() => {
        send('Runtime.evaluate', {
          expression: `
            console.log('[DBG] Loading model.glb...');
            window.loadAvatar('../model.glb');
          `
        });
      }, 500);

      // After model loads, check particle data
      setTimeout(() => {
        send('Runtime.evaluate', {
          expression: `
            // Access particleChar through scene
            const scene = window.__THREE?.scene;
            if (!scene) { console.log('[DBG] No scene'); return; }

            let pointsObj = null;
            scene.traverse(n => { if (n.isPoints) pointsObj = n; });

            if (!pointsObj) { console.log('[DBG] No Points object'); return; }

            const pos = pointsObj.geometry.attributes.position.array;
            console.log('[DBG] Points count:', pos.length / 3);

            // Check for NaN
            let nanCount = 0;
            let first10 = [];
            for (let i = 0; i < pos.length / 3; i++) {
              const x = pos[i * 3], y = pos[i * 3 + 1], z = pos[i * 3 + 2];
              if (isNaN(x) || isNaN(y) || isNaN(z)) {
                nanCount++;
                if (first10.length < 5) first10.push(i);
              }
            }
            console.log('[DBG] NaN count:', nanCount, 'out of', pos.length / 3);
            if (first10.length > 0) console.log('[DBG] First NaN indices:', first10.join(','));

            // Print first 3 valid particles
            let validCount = 0;
            for (let i = 0; i < pos.length / 3 && validCount < 3; i++) {
              const x = pos[i * 3], y = pos[i * 3 + 1], z = pos[i * 3 + 2];
              if (!isNaN(x) && !isNaN(y) && !isNaN(z)) {
                console.log('[DBG] vert[' + i + ']:', x.toFixed(3), y.toFixed(3), z.toFixed(3));
                validCount++;
              }
            }

            // Check skeleton boneMatrices
            const m = window.__model;
            let sk = null;
            m.traverse(n => { if (n.isSkinnedMesh && !sk) sk = n; });
            if (sk && sk.skeleton) {
              const bm = sk.skeleton.boneMatrices;
              console.log('[DBG] boneMatrices length:', bm.length);
              console.log('[DBG] bones count:', sk.skeleton.bones.length);

              // Check if boneMatrices has NaN
              let bmNaN = 0;
              for (let i = 0; i < bm.length; i++) {
                if (isNaN(bm[i])) bmNaN++;
              }
              console.log('[DBG] boneMatrices NaN count:', bmNaN);

              // Print first bone matrix
              let bmStr = [];
              for (let i = 0; i < 16; i++) bmStr.push(bm[i].toFixed(3));
              console.log('[DBG] bone[0] matrix:', bmStr.join(','));
            }
          `
        });
      }, 3000);
    });

    ws.addEventListener('message', e => {
      try {
        const msg = JSON.parse(e.data);
        if (msg.method === 'Runtime.consoleAPICalled') {
          const a = msg.params.args.map(x => x.value || x.description || '').join(' ');
          if (!a.includes('Content-Security')) console.log('[' + msg.params.type + '] ' + a);
        }
        if (msg.method === 'Runtime.exceptionThrown') {
          console.log('[EXC] ' + msg.params.exceptionDetails.text);
        }
      } catch (err) {}
    });

    setTimeout(() => { ws.close(); process.exit(0); }, 6000);
  });
});
