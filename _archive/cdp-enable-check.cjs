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

async function evaluate(wsUrl, expression) {
  const ws = new WebSocket(wsUrl);
  await new Promise((resolve, reject) => {
    ws.on('open', resolve);
    ws.on('error', reject);
  });

  const result = await new Promise((resolve, reject) => {
    const id = Math.floor(Math.random() * 100000);
    ws.send(JSON.stringify({ id, method: 'Runtime.evaluate', params: { expression, returnByValue: true } }));
    ws.on('message', (data) => {
      const resp = JSON.parse(data);
      if (resp.id === id) { ws.close(); resolve(resp); }
    });
    ws.on('error', reject);
    setTimeout(() => { ws.close(); reject(new Error('timeout')); }, 10000);
  });
  return result;
}

(async () => {
  try {
    const targets = await getTargets();
    const mainTarget = targets.find(t => t.url.includes('index.html'));

    // Enable particle mode
    const enableResult = await evaluate(mainTarget.webSocketDebuggerUrl, `
      (function() {
        if (window.setParticleMode) { window.setParticleMode(true); return 'enabled'; }
        if (window.toggleParticleMode) { return window.toggleParticleMode() ? 'toggled on' : 'toggled off'; }
        return 'no particle API';
      })()
    `);
    console.log('Enable:', enableResult.result?.result?.value);

    // Wait a few frames for skinning to update
    await new Promise(r => setTimeout(r, 3000));

    // Now check positions
    const checkResult = await evaluate(mainTarget.webSocketDebuggerUrl, `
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

        var mBox = new THREE.Box3().setFromObject(skm);
        var mCenter = mBox.getCenter(new THREE.Vector3());
        var mSize = mBox.getSize(new THREE.Vector3());
        var mNDC = mCenter.clone().project(cam);

        var corePts = null, glowPts = null;
        scene.traverse(function(o) {
          if (o.isPoints && o.geometry && o.geometry.attributes.position) {
            if (o.renderOrder === 0 && o.geometry.attributes.position.count > 1000) corePts = o;
            else if (o.renderOrder === -1 && o.geometry.attributes.position.count > 1000) glowPts = o;
          }
        });

        if (!corePts) return JSON.stringify({error: 'no corePts'});

        corePts.updateMatrixWorld(true);
        var pBox = new THREE.Box3().setFromObject(corePts);
        var pCenter = pBox.getCenter(new THREE.Vector3());
        var pSize = pBox.getSize(new THREE.Vector3());
        var pNDC = pCenter.clone().project(cam);

        // Also check model's full BBox (all meshes)
        var fullBox = new THREE.Box3().setFromObject(model);
        var fullCenter = fullBox.getCenter(new THREE.Vector3());
        var fullSize = fullBox.getSize(new THREE.Vector3());

        // Check particle material uniform size
        var uSize = corePts.material.uniforms ? corePts.material.uniforms.uParticleSize.value : 'no uniform';

        var meshCount = 0, hiddenCount = 0;
        model.traverse(function(o) { if (o.isMesh) { meshCount++; if (!o.visible) hiddenCount++; } });

        return JSON.stringify({
          particleCount: corePts.geometry.attributes.position.count,
          particleSize: uSize,
          model: { center: [+mCenter.x.toFixed(2),+mCenter.y.toFixed(2),+mCenter.z.toFixed(2)], size: [+mSize.x.toFixed(2),+mSize.y.toFixed(2),+mSize.z.toFixed(2)], ndc: [+mNDC.x.toFixed(3),+mNDC.y.toFixed(3),+mNDC.z.toFixed(3)] },
          modelFull: { center: [+fullCenter.x.toFixed(2),+fullCenter.y.toFixed(2),+fullCenter.z.toFixed(2)], size: [+fullSize.x.toFixed(2),+fullSize.y.toFixed(2),+fullSize.z.toFixed(2)] },
          particles: { center: [+pCenter.x.toFixed(2),+pCenter.y.toFixed(2),+pCenter.z.toFixed(2)], size: [+pSize.x.toFixed(2),+pSize.y.toFixed(2),+pSize.z.toFixed(2)], ndc: [+pNDC.x.toFixed(3),+pNDC.y.toFixed(3),+pNDC.z.toFixed(3)] },
          coreVisible: corePts.visible,
          glowVisible: glowPts ? glowPts.visible : 'none',
          meshCount: meshCount,
          hiddenCount: hiddenCount,
          parent: corePts.parent.type
        });
      })()
    `);

    if (checkResult.result?.result?.value) {
      const obj = JSON.parse(checkResult.result.result.value);
      console.log(JSON.stringify(obj, null, 2));

      if (obj.particles && obj.model) {
        const dy = Math.abs(obj.particles.center[1] - obj.modelFull.center[1]);
        const dx = Math.abs(obj.particles.center[0] - obj.modelFull.center[0]);
        const dNDCy = Math.abs(obj.particles.ndc[1] - obj.model.ndc[1]);
        console.log('\n--- Position Comparison ---');
        console.log('World offset (vs full model): dx=' + dx.toFixed(3) + ' dy=' + dy.toFixed(3));
        console.log('NDC Y diff: ' + dNDCy.toFixed(3));
        if (dy < 0.5 && dNDCy < 0.5) console.log('✅ ALIGNED!');
        else console.log('⚠️ MISMATCH!');
      }
    }

    // Take a screenshot
    const ws2 = new WebSocket(mainTarget.webSocketDebuggerUrl);
    await new Promise((resolve, reject) => {
      ws2.on('open', resolve);
      ws2.on('error', reject);
    });

    const screenshotResult = await new Promise((resolve, reject) => {
      const id = Math.floor(Math.random() * 100000);
      ws2.send(JSON.stringify({ id, method: 'Page.captureScreenshot', params: { format: 'png' } }));
      ws2.on('message', (data) => {
        const resp = JSON.parse(data);
        if (resp.id === id) { ws2.close(); resolve(resp); }
      });
      ws2.on('error', reject);
      setTimeout(() => { ws2.close(); reject(new Error('timeout')); }, 10000);
    });

    if (screenshotResult.result && screenshotResult.result.data) {
      const fs = require('fs');
      fs.writeFileSync('F:/echo-of-her/particle-screenshot.png', Buffer.from(screenshotResult.result.data, 'base64'));
      console.log('\nScreenshot saved to F:/echo-of-her/particle-screenshot.png');
    }

  } catch (e) {
    console.error('Error:', e.message);
  }
})();
