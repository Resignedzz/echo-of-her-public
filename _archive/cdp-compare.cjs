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
  return await sendCDP(wsUrl, 'Runtime.evaluate', { expression, returnByValue: true });
}

(async () => {
  try {
    const targets = await getTargets();
    const mainTarget = targets.find(t => t.url.includes('index.html'));

    // Disable particle mode to see the model
    const disableResult = await evaluate(mainTarget.webSocketDebuggerUrl, `
      (function() {
        if (window.setParticleMode) window.setParticleMode(false);
        return 'particle mode disabled';
      })()
    `);
    console.log('Disable:', disableResult.result?.result?.value);

    await new Promise(r => setTimeout(r, 1000));

    // Take screenshot of model only
    const screenshot1 = await sendCDP(mainTarget.webSocketDebuggerUrl, 'Page.captureScreenshot', { format: 'png' });
    if (screenshot1.result?.data) {
      require('fs').writeFileSync('F:/echo-of-her/model-only-screenshot.png', Buffer.from(screenshot1.result.data, 'base64'));
      console.log('Model screenshot saved');
    }

    // Now check bone inverse correctness
    const boneResult = await evaluate(mainTarget.webSocketDebuggerUrl, `
      (function() {
        var THREE = window.__THREE;
        var model = window.__model;
        if (!model) return JSON.stringify({error: 'no model'});
        model.updateMatrixWorld(true);

        var skm = null;
        model.traverse(function(o) { if (o.isSkinnedMesh && !skm) skm = o; });
        if (!skm) return JSON.stringify({error: 'no skm'});

        var skeleton = skm.skeleton;
        skeleton.update();
        skm.updateMatrixWorld(true);

        // Check: is boneInverse[0] == inverse(bone[0].matrixWorld)?
        var bone0 = skeleton.bones[0];
        var boneWorld0 = bone0.matrixWorld;
        var boneInv0 = skeleton.boneInverses[0];

        // Compute inverse of boneWorld0
        var worldInv = new THREE.Matrix4().copy(boneWorld0).invert();

        // Check if boneInv0 == worldInv
        var matchWorld = true;
        for (var i = 0; i < 16; i++) {
          if (Math.abs(boneInv0.elements[i] - worldInv.elements[i]) > 0.001) { matchWorld = false; break; }
        }

        // Check: is boneInverse[0] == inverse(bone[0].matrix) (local)?
        var boneLocal0 = bone0.matrix;
        var localInv = new THREE.Matrix4().copy(boneLocal0).invert();
        var matchLocal = true;
        for (var i = 0; i < 16; i++) {
          if (Math.abs(boneInv0.elements[i] - localInv.elements[i]) > 0.001) { matchLocal = false; break; }
        }

        // Get bone 0 parent info
        var parent = bone0.parent;
        var parentInfo = parent ? {
          type: parent.type,
          name: parent.name || '',
          scale: [+parent.scale.x.toFixed(3), +parent.scale.y.toFixed(3), +parent.scale.z.toFixed(3)]
        } : 'none';

        // Get bone 26 info (the one vertex 0 is skinned to)
        var bone26 = skeleton.bones[26];
        var bone26World = bone26 ? bone26.matrixWorld.elements : null;
        var bone26WorldTrans = bone26 ? [+bone26World[12].toFixed(3), +bone26World[13].toFixed(3), +bone26World[14].toFixed(3)] : null;

        // Compute what the correct boneInverse[0] should be
        var correctInv = worldInv;

        // Compute correct boneMatrix for bone 0
        var correctBM = new THREE.Matrix4().multiplyMatrices(boneWorld0, correctInv);
        var actualBM = new THREE.Matrix4().fromArray(skeleton.boneMatrices, 0);

        // Check scale difference
        var correctScale = Math.sqrt(correctBM.elements[0]**2 + correctBM.elements[1]**2 + correctBM.elements[2]**2);
        var actualScale = Math.sqrt(actualBM.elements[0]**2 + actualBM.elements[1]**2 + actualBM.elements[2]**2);

        return JSON.stringify({
          boneInvMatchesWorldInv: matchWorld,
          boneInvMatchesLocalInv: matchLocal,
          bone0Parent: parentInfo,
          bone26WorldTrans: bone26WorldTrans,
          correctBMScale: +correctScale.toFixed(4),
          actualBMScale: +actualScale.toFixed(4),
          scaleRatio: +(actualScale / correctScale).toFixed(4),
          bone0WorldTrans: [+boneWorld0.elements[12].toFixed(3), +boneWorld0.elements[13].toFixed(3), +boneWorld0.elements[14].toFixed(3)],
          bone0LocalTrans: [+bone0.matrix.elements[12].toFixed(3), +bone0.matrix.elements[13].toFixed(3), +bone0.matrix.elements[14].toFixed(3)]
        }, null, 2);
      })()
    `);
    console.log('\nBone analysis:', boneResult.result?.result?.value);

  } catch (e) {
    console.error('Error:', e.message);
  }
})();
