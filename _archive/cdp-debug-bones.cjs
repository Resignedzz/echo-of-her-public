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

    const result = await evaluate(mainTarget.webSocketDebuggerUrl, `
      (function() {
        var THREE = window.__THREE;
        var scene = window.__scene;
        var model = window.__model;

        if (!model) return JSON.stringify({error: 'no model'});

        model.updateMatrixWorld(true);

        var skm = null;
        model.traverse(function(o) { if (o.isSkinnedMesh && !skm) skm = o; });
        if (!skm) return JSON.stringify({error: 'no skm'});

        var skeleton = skm.skeleton;
        if (!skeleton) return JSON.stringify({error: 'no skeleton'});

        skm.updateMatrixWorld(true);
        skeleton.update();

        var boneCount = skeleton.bones.length;
        var boneMatrices = skeleton.boneMatrices;

        // Read first bone matrix (16 floats)
        var bm0 = [];
        for (var i = 0; i < 16; i++) bm0.push(+boneMatrices[i].toFixed(3));

        // Read boneInverses[0]
        var bi0 = skeleton.boneInverses[0] ? skeleton.boneInverses[0].elements : null;
        var bi0Arr = [];
        if (bi0) for (var i = 0; i < 16; i++) bi0Arr.push(+bi0[i].toFixed(3));

        // Read bone 0 matrixWorld
        var bw0 = skeleton.bones[0] ? skeleton.bones[0].matrixWorld.elements : null;
        var bw0Arr = [];
        if (bw0) for (var i = 0; i < 16; i++) bw0Arr.push(+bw0[i].toFixed(3));

        // Read a mid bone (e.g., bone 10)
        var bm10 = [];
        if (boneCount > 10) {
          for (var i = 0; i < 16; i++) bm10.push(+boneMatrices[10*16+i].toFixed(3));
        }

        // Check model hierarchy
        var hierarchy = [];
        var p = skm;
        while (p) {
          var scale = p.scale;
          var pos = p.position;
          hierarchy.push({
            type: p.type,
            name: p.name || '',
            scale: [+scale.x.toFixed(3), +scale.y.toFixed(3), +scale.z.toFixed(3)],
            pos: [+pos.x.toFixed(3), +pos.y.toFixed(3), +pos.z.toFixed(3)],
            matrixWorld: (function() {
              var e = p.matrixWorld.elements;
              return [+e[12].toFixed(3), +e[13].toFixed(3), +e[14].toFixed(3)]; // translation part
            })()
          });
          p = p.parent;
          if (p === scene) { hierarchy.push({type: 'Scene'}); break; }
        }

        // SkinnedMesh's bindMatrix
        var bindMatrix = skm.bindMatrix ? skm.bindMatrix.elements : null;
        var bindArr = [];
        if (bindMatrix) for (var i = 0; i < 16; i++) bindArr.push(+bindMatrix[i].toFixed(3));

        // Check first few particle positions
        var corePts = null;
        scene.traverse(function(o) {
          if (o.isPoints && o.geometry && o.geometry.attributes.position && o.renderOrder === 0 && o.geometry.attributes.position.count > 1000) corePts = o;
        });

        var particlePos = [];
        if (corePts) {
          var arr = corePts.geometry.attributes.position.array;
          for (var i = 0; i < 5; i++) {
            particlePos.push([+arr[i*3].toFixed(3), +arr[i*3+1].toFixed(3), +arr[i*3+2].toFixed(3)]);
          }
        }

        // Check original positions (before skinning)
        // Read from the particle character's _origPositions
        var origPos = [];
        // We can't access particleChar directly, but we can check geometry's position attribute
        // which was set during init and then updated by _skinParticles
        // The original positions are stored in _origPositions

        // Model geometry first vertex
        var geoPos = skm.geometry.attributes.position;
        var modelFirstVertex = [];
        if (geoPos) {
          if (geoPos.isInterleavedBufferAttribute) {
            for (var i = 0; i < 3; i++) modelFirstVertex.push(+geoPos.array[geoPos.offset + i].toFixed(3));
          } else {
            for (var i = 0; i < 3; i++) modelFirstVertex.push(+geoPos.array[i].toFixed(3));
          }
        }

        return JSON.stringify({
          boneCount: boneCount,
          boneMatrix0: bm0,
          boneInverse0: bi0Arr,
          boneWorld0: bw0Arr,
          boneMatrix10: bm10,
          hierarchy: hierarchy,
          bindMatrix: bindArr,
          particlePositions: particlePos,
          modelFirstVertex: modelFirstVertex,
          skmWorld: (function() {
            var e = skm.matrixWorld.elements;
            return [+e[12].toFixed(3), +e[13].toFixed(3), +e[14].toFixed(3)];
          })()
        }, null, 2);
      })()
    `);

    if (result.result?.result?.value) {
      console.log(result.result.result.value);
    } else {
      console.log('Result:', JSON.stringify(result, null, 2));
    }

  } catch (e) {
    console.error('Error:', e.message);
  }
})();
