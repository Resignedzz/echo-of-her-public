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
        var model = window.__model;
        if (!model) return JSON.stringify({error: 'no model'});

        model.updateMatrixWorld(true);

        var skm = null;
        model.traverse(function(o) { if (o.isSkinnedMesh && !skm) skm = o; });
        if (!skm) return JSON.stringify({error: 'no skm'});

        var skeleton = skm.skeleton;
        skeleton.update();
        skm.updateMatrixWorld(true);

        // Verify: boneMatrices[0] should = bones[0].matrixWorld * boneInverses[0]
        var boneMat0 = new THREE.Matrix4().fromArray(skeleton.boneMatrices, 0);
        var manualCalc = new THREE.Matrix4().multiplyMatrices(skeleton.bones[0].matrixWorld, skeleton.boneInverses[0]);

        var bmElements = Array.from(boneMat0.elements).map(function(v) { return +v.toFixed(4); });
        var mcElements = Array.from(manualCalc.elements).map(function(v) { return +v.toFixed(4); });

        // Check if they match
        var match = true;
        for (var i = 0; i < 16; i++) {
          if (Math.abs(bmElements[i] - mcElements[i]) > 0.001) { match = false; break; }
        }

        // Now test: apply boneMatrix to first vertex and check result
        var posAttr = skm.geometry.attributes.position;
        var v0;
        if (posAttr.isInterleavedBufferAttribute) {
          v0 = new THREE.Vector3(
            posAttr.array[0 * posAttr.data.stride + posAttr.offset + 0],
            posAttr.array[0 * posAttr.data.stride + posAttr.offset + 1],
            posAttr.array[0 * posAttr.data.stride + posAttr.offset + 2]
          );
        } else {
          v0 = new THREE.Vector3(posAttr.array[0], posAttr.array[1], posAttr.array[2]);
        }

        // Apply boneMatrix0 to v0 (with weight 1.0)
        var skinnedV0 = v0.clone().applyMatrix4(boneMat0);

        // Also apply skm.matrixWorld to v0 (bind pose, no skinning)
        var bindV0 = v0.clone().applyMatrix4(skm.matrixWorld);

        // Check bone 0's skin index/weight for vertex 0
        var siAttr = skm.geometry.attributes.skinIndex;
        var swAttr = skm.geometry.attributes.skinWeight;

        function getComp(attr, idx, comp) {
          if (attr.isInterleavedBufferAttribute) {
            return attr.array[idx * attr.data.stride + attr.offset + comp];
          }
          return attr.array[idx * attr.itemSize + comp];
        }

        var si0 = [getComp(siAttr,0,0), getComp(siAttr,0,1), getComp(siAttr,0,2), getComp(siAttr,0,3)];
        var sw0 = [getComp(swAttr,0,0), getComp(swAttr,0,1), getComp(swAttr,0,2), getComp(swAttr,0,3)];

        // Compute properly skinned position for vertex 0
        var properlySkinned = new THREE.Vector3();
        for (var j = 0; j < 4; j++) {
          if (sw0[j] > 0.001) {
            var bm = new THREE.Matrix4().fromArray(skeleton.boneMatrices, si0[j] * 16);
            var tmp = v0.clone().applyMatrix4(bm);
            properlySkinned.add(tmp.multiplyScalar(sw0[j]));
          }
        }

        // Check geometry bounding box
        if (!skm.geometry.boundingBox) skm.geometry.computeBoundingBox();
        var gBox = skm.geometry.boundingBox;
        var gMin = gBox.min, gMax = gBox.max;

        // SkinnedMesh bind pose world BBox
        var worldBox = new THREE.Box3().setFromObject(skm);
        var wCenter = worldBox.getCenter(new THREE.Vector3());
        var wSize = worldBox.getSize(new THREE.Vector3());

        return JSON.stringify({
          boneMatrixMatchesManual: match,
          vertex0: [+v0.x.toFixed(3), +v0.y.toFixed(3), +v0.z.toFixed(3)],
          skinIndex0: si0,
          skinWeight0: sw0.map(function(v) { return +v.toFixed(3); }),
          boneMatrixSkinnedV0: [+skinnedV0.x.toFixed(3), +skinnedV0.y.toFixed(3), +skinnedV0.z.toFixed(3)],
          properlySkinnedV0: [+properlySkinned.x.toFixed(3), +properlySkinned.y.toFixed(3), +properlySkinned.z.toFixed(3)],
          bindPoseV0: [+bindV0.x.toFixed(3), +bindV0.y.toFixed(3), +bindV0.z.toFixed(3)],
          geometryBBox: { min: [+gMin.x.toFixed(1),+gMin.y.toFixed(1),+gMin.z.toFixed(1)], max: [+gMax.x.toFixed(1),+gMax.y.toFixed(1),+gMax.z.toFixed(1)] },
          worldBBox: { center: [+wCenter.x.toFixed(2),+wCenter.y.toFixed(2),+wCenter.z.toFixed(2)], size: [+wSize.x.toFixed(2),+wSize.y.toFixed(2),+wSize.z.toFixed(2)] },
          skmMatrixWorld: (function() {
            var e = skm.matrixWorld.elements;
            return 'scale=' + Math.sqrt(e[0]*e[0]+e[1]*e[1]+e[2]*e[2]).toFixed(4) + ' trans=(' + +e[12].toFixed(3) + ',' + +e[13].toFixed(3) + ',' + +e[14].toFixed(3) + ')';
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
