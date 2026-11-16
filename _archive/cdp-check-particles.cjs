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
    const msg = JSON.stringify({
      id: 1,
      method: 'Runtime.evaluate',
      params: { expression, returnByValue: true, awaitPromise: false }
    });
    ws.send(msg);
    ws.on('message', (data) => {
      const resp = JSON.parse(data);
      if (resp.id === 1) {
        ws.close();
        resolve(resp);
      }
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
    if (!mainTarget) {
      console.log('No index.html target found');
      console.log('Available targets:', targets.map(t => t.url));
      return;
    }

    console.log('Target:', mainTarget.url);

    const expression = `(function() {
      var THREE = window.__THREE;
      var scene = window.__scene;
      var model = window.__model;
      var cam = window.__camera;
      if (!scene || !model || !cam) return JSON.stringify({error: 'missing scene/model/camera'});

      model.updateMatrixWorld(true);

      var skm = null;
      model.traverse(function(o) { if (o.isSkinnedMesh && !skm) skm = o; });
      if (!skm) return JSON.stringify({error: 'no skinnedMesh'});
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

      if (!corePts) return JSON.stringify({error: 'no corePoints', model: {center: [mCenter.x.toFixed(2),mCenter.y.toFixed(2),mCenter.z.toFixed(2)], size: [mSize.x.toFixed(2),mSize.y.toFixed(2),mSize.z.toFixed(2)], ndc: [mNDC.x.toFixed(3),mNDC.y.toFixed(3),mNDC.z.toFixed(3)]}});

      corePts.updateMatrixWorld(true);
      var pBox = new THREE.Box3().setFromObject(corePts);
      var pCenter = pBox.getCenter(new THREE.Vector3());
      var pSize = pBox.getSize(new THREE.Vector3());
      var pNDC = pCenter.clone().project(cam);

      var pCount = corePts.geometry.attributes.position.count;

      var modelMeshVisible = true;
      var meshCount = 0, hiddenCount = 0;
      model.traverse(function(o) { if (o.isMesh) { meshCount++; if (!o.visible) hiddenCount++; } });

      return JSON.stringify({
        particleCount: pCount,
        model: { center: [mCenter.x.toFixed(2),mCenter.y.toFixed(2),mCenter.z.toFixed(2)], size: [mSize.x.toFixed(2),mSize.y.toFixed(2),mSize.z.toFixed(2)], ndc: [mNDC.x.toFixed(3),mNDC.y.toFixed(3),mNDC.z.toFixed(3)] },
        particles: { center: [pCenter.x.toFixed(2),pCenter.y.toFixed(2),pCenter.z.toFixed(2)], size: [pSize.x.toFixed(2),pSize.y.toFixed(2),pSize.z.toFixed(2)], ndc: [pNDC.x.toFixed(3),pNDC.y.toFixed(3),pNDC.z.toFixed(3)] },
        coreVisible: corePts.visible,
        glowVisible: glowPts ? glowPts.visible : 'no glow',
        meshCount: meshCount,
        hiddenCount: hiddenCount,
        parent: corePts.parent ? corePts.parent.type + (corePts.parent.name ? '(' + corePts.parent.name + ')' : '') : 'none',
        parentIsScene: corePts.parent === scene
      });
    })()`;

    const result = await evaluate(mainTarget.webSocketDebuggerUrl, expression);
    if (result.result && result.result.result) {
      const val = result.result.result.value;
      if (val) {
        const obj = JSON.parse(val);
        console.log(JSON.stringify(obj, null, 2));

        if (obj.particles && obj.model) {
          const dy = Math.abs(obj.particles.center[1] - obj.model.center[1]);
          const dx = Math.abs(obj.particles.center[0] - obj.model.center[0]);
          const dz = Math.abs(obj.particles.center[2] - obj.model.center[2]);
          const dNDCy = Math.abs(obj.particles.ndc[1] - obj.model.ndc[1]);
          console.log('\\n--- Position Comparison ---');
          console.log('World offset: dx=' + dx.toFixed(3) + ' dy=' + dy.toFixed(3) + ' dz=' + dz.toFixed(3));
          console.log('NDC Y diff: ' + dNDCy.toFixed(3));
          if (dy < 0.5 && dNDCy < 0.5) {
            console.log('✅ Positions ALIGNED!');
          } else {
            console.log('⚠️  Positions MISMATCH!');
          }
        }
      } else {
        console.log('Result value is null');
        console.log(JSON.stringify(result.result, null, 2));
      }
    } else {
      console.log('Unexpected result:', JSON.stringify(result, null, 2));
    }
  } catch (e) {
    console.error('Error:', e.message);
  }
})();
