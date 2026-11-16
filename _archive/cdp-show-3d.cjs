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
  const result = await sendCDP(wsUrl, 'Runtime.evaluate', { expression, returnByValue: true });
  return result;
}

(async () => {
  try {
    const targets = await getTargets();
    const mainTarget = targets.find(t => t.url.includes('index.html'));

    // Show the 3D panel
    const showResult = await evaluate(mainTarget.webSocketDebuggerUrl, `
      (function() {
        var panel = document.getElementById('scene3d-panel');
        if (panel) {
          panel.classList.remove('hidden');
          // Force a resize event so the canvas updates
          window.dispatchEvent(new Event('resize'));
          return 'shown scene3d-panel, classes: ' + panel.className;
        }
        return 'no scene3d-panel found';
      })()
    `);
    console.log('Show 3D:', showResult.result?.result?.value);

    // Wait for resize to take effect
    await new Promise(r => setTimeout(r, 2000));

    // Check canvas dimensions
    const canvasResult = await evaluate(mainTarget.webSocketDebuggerUrl, `
      (function() {
        var sc = document.getElementById('sc');
        var canvas = sc ? sc.querySelector('canvas') : null;
        if (!canvas) return JSON.stringify({error: 'no canvas'});
        var rect = canvas.getBoundingClientRect();
        return JSON.stringify({
          canvasW: canvas.width,
          canvasH: canvas.height,
          rectW: Math.round(rect.width),
          rectH: Math.round(rect.height),
          visible: rect.width > 0 && rect.height > 0,
          scRect: sc ? (function() { var r = sc.getBoundingClientRect(); return {w: Math.round(r.width), h: Math.round(r.height)}; })() : null
        });
      })()
    `);
    console.log('Canvas:', canvasResult.result?.result?.value);

    // Take screenshot
    await new Promise(r => setTimeout(r, 1000));
    const screenshotResult = await sendCDP(mainTarget.webSocketDebuggerUrl, 'Page.captureScreenshot', { format: 'png' });
    if (screenshotResult.result && screenshotResult.result.data) {
      const fs = require('fs');
      fs.writeFileSync('F:/echo-of-her/particle-visible-screenshot.png', Buffer.from(screenshotResult.result.data, 'base64'));
      console.log('Screenshot saved to F:/echo-of-her/particle-visible-screenshot.png');
    }

    // Also check particle vs model positions now
    const posResult = await evaluate(mainTarget.webSocketDebuggerUrl, `
      (function() {
        var THREE = window.__THREE;
        var scene = window.__scene;
        var model = window.__model;
        var cam = window.__camera;
        if (!scene || !model || !cam) return JSON.stringify({error: 'missing'});

        model.updateMatrixWorld(true);

        var skm = null;
        model.traverse(function(o) { if (o.isSkinnedMesh && !skm) skm = o; });
        if (!skm) return JSON.stringify({error: 'no skm'});
        skm.updateMatrixWorld(true);

        // GPU render check: project a few known vertices through the proper skinning
        var skeleton = skm.skeleton;
        skeleton.update();

        // Get geometry BBox (actual vertex range)
        if (!skm.geometry.boundingBox) skm.geometry.computeBoundingBox();
        var gBox = skm.geometry.boundingBox;

        // Check particle positions (sample 10 particles spread across the array)
        var corePts = null;
        scene.traverse(function(o) {
          if (o.isPoints && o.geometry && o.geometry.attributes.position && o.renderOrder === 0 && o.geometry.attributes.position.count > 1000) corePts = o;
        });

        if (!corePts) return JSON.stringify({error: 'no corePts'});

        var pArr = corePts.geometry.attributes.position.array;
        var pCount = corePts.geometry.attributes.position.count;
        var samples = [];
        for (var i = 0; i < 10; i++) {
          var idx = Math.floor(i * pCount / 10);
          samples.push([+pArr[idx*3].toFixed(2), +pArr[idx*3+1].toFixed(2), +pArr[idx*3+2].toFixed(2)]);
        }

        // Particle BBox
        corePts.updateMatrixWorld(true);
        var pBox = new THREE.Box3().setFromObject(corePts);
        var pCenter = pBox.getCenter(new THREE.Vector3());
        var pSize = pBox.getSize(new THREE.Vector3());
        var pNDC = pCenter.clone().project(cam);

        // Check if particles are within camera view
        var inView = pNDC.x >= -1 && pNDC.x <= 1 && pNDC.y >= -1 && pNDC.y <= 1;

        return JSON.stringify({
          particleCount: pCount,
          coreVisible: corePts.visible,
          samples: samples,
          particleBBox: { center: [+pCenter.x.toFixed(2),+pCenter.y.toFixed(2),+pCenter.z.toFixed(2)], size: [+pSize.x.toFixed(2),+pSize.y.toFixed(2),+pSize.z.toFixed(2)] },
          particleNDC: [+pNDC.x.toFixed(3), +pNDC.y.toFixed(3), +pNDC.z.toFixed(3)],
          inView: inView,
          camPos: [+cam.position.x.toFixed(2), +cam.position.y.toFixed(2), +cam.position.z.toFixed(2)],
          camFov: cam.fov,
          geometryBBox: { min: [+gBox.min.x.toFixed(1),+gBox.min.y.toFixed(1),+gBox.min.z.toFixed(1)], max: [+gBox.max.x.toFixed(1),+gBox.max.y.toFixed(1),+gBox.max.z.toFixed(1)] }
        }, null, 2);
      })()
    `);
    console.log('\nPositions:', posResult.result?.result?.value);

  } catch (e) {
    console.error('Error:', e.message);
  }
})();
