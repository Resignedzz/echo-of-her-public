const http = require('http');

http.get('http://localhost:9223/json', (res) => {
  let data = '';
  res.on('data', d => data += d);
  res.on('end', () => {
    const pages = JSON.parse(data);
    // Find the page with index.html (not pet.html)
    const page = pages.find(p => p.url.includes('index.html'));
    if (!page) { console.log('No index page found'); process.exit(1); }

    console.log('[CDP] Connecting to:', page.url);
    const ws = new WebSocket(page.webSocketDebuggerUrl);
    let id = 1;
    function send(m, p = {}) { ws.send(JSON.stringify({ id: id++, method: m, params: p })); }

    ws.addEventListener('open', () => {
      console.log('[CDP] Connected');
      send('Runtime.enable');

      // Wait for model to load
      setTimeout(() => {
        send('Runtime.evaluate', {
          expression: `
            if (window.loadAvatar) {
              window.loadAvatar('../model.glb');
            }
          `
        });
      }, 500);

      // After 3s, check debug logs
      setTimeout(() => {
        send('Runtime.evaluate', {
          expression: `
            const scene = window.__THREE?.scene;
            if (!scene) { console.log('[DBG] No scene'); return; }
            let pts = null;
            scene.traverse(n => { if (n.isPoints) pts = n; });
            if (!pts) { console.log('[DBG] No Points'); return; }
            const pos = pts.geometry.attributes.position.array;
            let nan = 0, valid = 0;
            for (let i = 0; i < pos.length / 3; i++) {
              if (isNaN(pos[i*3]) || isNaN(pos[i*3+1]) || isNaN(pos[i*3+2])) nan++;
              else valid++;
            }
            console.log('[DBG] Particles: ' + (pos.length/3) + ' total, ' + nan + ' NaN, ' + valid + ' valid');
          `
        });
      }, 4000);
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
