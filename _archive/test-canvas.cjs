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
            // Find canvas
            const canvas = document.querySelector('canvas');
            const sc = document.getElementById('sc');
            const result = {
              canvas: canvas ? {
                w: canvas.width, h: canvas.height,
                display: getComputedStyle(canvas).display,
                visible: canvas.offsetParent !== null,
                rect: canvas.getBoundingClientRect ? JSON.stringify({x: canvas.getBoundingClientRect().x, y: canvas.getBoundingClientRect().y, w: canvas.getBoundingClientRect().width, h: canvas.getBoundingClientRect().height}) : 'no rect'
              } : 'no canvas',
              sc: sc ? {display: getComputedStyle(sc).display, h: sc.offsetHeight} : 'no #sc',
              model: !!window.__model,
              particleMode: typeof window.isParticleMode === 'function' ? window.isParticleMode() : 'N/A',
              THREE: !!window.__THREE
            };
            console.log('[CANVAS] ' + JSON.stringify(result));

            // Force activate particle mode with bigger size
            if (window.__THREE && window.__model) {
              window.setParticleMode(true);
              const scene = window.__THREE.scene;
              let pts = null;
              scene.traverse(n => { if (n.isPoints) pts = n; });
              let sk = null;
              window.__model.traverse(n => { if (n.isSkinnedMesh && !sk) sk = n; });
              if (pts) {
                pts.visible = true;
                pts.material.uniforms.uParticleSize.value = 0.06;
                if (sk) sk.visible = false;
                const pos = pts.geometry.attributes.position.array;
                console.log('[CANVAS] pts visible:' + pts.visible + ' count:' + (pos.length/3) + ' sk visible:' + (sk ? sk.visible : 'no'));
              } else {
                console.log('[CANVAS] no pts found');
              }
            }
          `,
          returnByValue: true
        });
      }, 1000);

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
          fs.writeFileSync('F:\\echo-of-her\\particle-canvas.png', Buffer.from(msg.result.data, 'base64'));
          console.log('[CDP] Screenshot saved!');
        }
      } catch (err) {}
    });

    setTimeout(() => { ws.close(); process.exit(0); }, 6000);
  });
});
