// CDP: inspect bones using the correct page ID
const pageId = process.argv[2] || 'F70403FE4EC93B8F1D236A9BF3241436';
const cdpUrl = `ws://localhost:9223/devtools/page/${pageId}`;
console.log('[CDP] Connecting to', cdpUrl);

const ws = new WebSocket(cdpUrl);
let msgId = 1;

function send(method, params = {}) {
  const id = msgId++;
  ws.send(JSON.stringify({ id, method, params }));
}

ws.addEventListener('open', () => {
  console.log('[CDP] Connected, enabling runtime...');
  send('Runtime.enable');

  setTimeout(() => {
    const inspectCode = `
(() => {
  const model = window.__model;
  if (!model) { console.log('[BI] window.__model is null - checking scene...');
    // Try to find model in scene
    if (window.__THREE) {
      console.log('[BI] THREE available at window.__THREE');
    }
    console.log('[BI] window keys:', Object.keys(window).filter(k => k.includes('model') || k.includes('mesh') || k.includes('scene')).join(','));
    return;
  }

  let skinnedMesh = null;
  model.traverse(n => { if (n.isSkinnedMesh && !skinnedMesh) skinnedMesh = n; });
  if (!skinnedMesh) {
    console.log('[BI] No SkinnedMesh found');
    model.traverse(n => { if (n.isMesh) console.log('[BI] Mesh:', n.name, '| morph:', !!n.morphTargetDictionary, '| pos:', n.geometry.attributes.position.count); });
    return;
  }

  const geo = skinnedMesh.geometry;
  const skeleton = skinnedMesh.skeleton;
  console.log('[BI] === SkinnedMesh ===');
  console.log('[BI] name:', skinnedMesh.name);
  console.log('[BI] vertices:', geo.attributes.position.count);
  console.log('[BI] triangles:', geo.index ? geo.index.count / 3 : 'no index');
  console.log('[BI] skinIndex:', !!geo.attributes.skinIndex, '| count:', geo.attributes.skinIndex ? geo.attributes.skinIndex.count : 0);
  console.log('[BI] skinWeight:', !!geo.attributes.skinWeight);
  console.log('[BI] morphTargetDict:', skinnedMesh.morphTargetDictionary ? Object.keys(skinnedMesh.morphTargetDictionary).join(',') : 'none');
  console.log('[BI] morphTargetInfluences:', skinnedMesh.morphTargetInfluences ? JSON.stringify(Array.from(skinnedMesh.morphTargetInfluences)) : 'none');
  console.log('[BI] === Skeleton ===');
  console.log('[BI] bone count:', skeleton.bones.length);
  console.log('[BI] boneTexture:', skeleton.boneTexture ? 'YES ' + skeleton.boneTexture.image.width + 'x' + skeleton.boneTexture.image.height : 'NO');
  console.log('[BI] boneTextureSize:', skeleton.boneTextureSize);
  console.log('[BI] boneMatrices:', skeleton.boneMatrices ? 'YES len=' + skeleton.boneMatrices.length : 'NO');
  skeleton.bones.forEach((bone, i) => {
    console.log('[BI] bone[' + i + ']: ' + bone.name);
  });
  if (geo.attributes.skinIndex) {
    console.log('[BI] === Sample skin data ===');
    for (let i = 0; i < 3; i++) {
      let si = [], sw = [];
      for (let j = 0; j < 4; j++) {
        si.push(Math.round(geo.attributes.skinIndex.getComponent(i, j)));
        sw.push(geo.attributes.skinWeight.getComponent(i, j).toFixed(3));
      }
      console.log('[BI] vert[' + i + '] idx:[' + si + '] wgt:[' + sw + ']');
    }
  }
})();
    `;
    console.log('[CDP] Injecting bone inspector...');
    send('Runtime.evaluate', { expression: inspectCode });
  }, 3000);  // Wait 3s for model to load
});

ws.addEventListener('message', (event) => {
  try {
    const msg = JSON.parse(event.data);
    if (msg.method === 'Runtime.consoleAPICalled') {
      const args = msg.params.args.map(a => a.value || a.description || '').join(' ');
      if (args.includes('[BI]') || args.includes('[CDP]')) console.log(args);
    }
    if (msg.method === 'Runtime.exceptionThrown') {
      console.log('[EXCEPTION]', msg.params.exceptionDetails.text);
    }
  } catch (e) {}
});

ws.addEventListener('error', (err) => { console.error('[CDP] Error:', err.message || err); });
ws.addEventListener('close', () => { console.log('[CDP] Disconnected'); });
setTimeout(() => { ws.close(); process.exit(0); }, 10000);
