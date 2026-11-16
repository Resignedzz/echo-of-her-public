const PAGE_ID = 'A3A79EC31625D12C0EE85C2EB4CC117F';
const ws = new WebSocket(`ws://localhost:9223/devtools/page/${PAGE_ID}`);

const logs = [];
let msgId = 1;
function send(method, params = {}) {
  const id = msgId++;
  return new Promise((resolve) => {
    const handler = (event) => {
      const d = JSON.parse(event.data);
      if (d.id === id) { ws.removeEventListener('message', handler); resolve(d); }
    };
    ws.addEventListener('message', handler);
    ws.send(JSON.stringify({ id, method, params }));
  });
}

ws.onopen = async () => {
  console.log('Connected');
  await send('Runtime.enable');
  ws.addEventListener('message', (event) => {
    const d = JSON.parse(event.data);
    if (d.method === 'Runtime.consoleAPICalled') {
      const text = d.params.args.map(a => a.value || a.description || '').join(' ');
      logs.push({ type: d.params.type, text });
    }
  });

  // Switch to default model (model.glb)
  console.log('Switching to default model...');
  await send('Runtime.evaluate', {
    expression: `(function() {
      // Clean up old particles from scene
      var scene = window.__scene;
      if (scene) {
        var toRemove = [];
        scene.traverse(function(o) { if (o.isPoints) toRemove.push(o); });
        toRemove.forEach(function(p) { p.parent.remove(p); });
      }
      // Set particle mode off
      window._particleMode = false;
      window.particleChar = null;
      return 'Cleaned up';
    })()`
  });

  // Switch to the default model by calling the avatar switcher
  await send('Runtime.evaluate', {
    expression: `(function() {
      var sel = document.getElementById('avatarSelect');
      if (sel) {
        sel.value = '../model.glb';
        sel.dispatchEvent(new Event('change'));
        return 'Switched to model.glb';
      }
      // Try alternate method
      if (typeof window.switchAvatar === 'function') { window.switchAvatar('../model.glb'); return 'switchAvatar called'; }
      return 'No avatar selector found';
    })()`
  });

  console.log('Waiting 12s for model to load...');
  await new Promise(r => setTimeout(r, 12000));

  // Enable particle mode
  console.log('Enabling particle mode...');
  await send('Runtime.evaluate', {
    expression: `(function() {
      if (typeof window.setParticleMode === 'function') { window.setParticleMode(true); return 'setParticleMode(true)'; }
      return 'No setParticleMode';
    })()`
  });

  await new Promise(r => setTimeout(r, 3000));

  // Check status
  const res = await send('Runtime.evaluate', {
    expression: `(function() {
      var THREE = window.__THREE;
      var scene = window.__scene;
      var model = window.__model;
      var cam = window.__camera;
      if (!scene) return JSON.stringify({error: 'no scene'});

      // Check model structure
      var hasSkinnedMesh = false;
      if (model) model.traverse(function(o) { if (o.isSkinnedMesh) hasSkinnedMesh = true; });

      // Get particle BBox
      var corePts = null;
      scene.traverse(function(o) { if (o.isPoints && o.geometry && o.geometry.attributes.position.count > 1000 && o.renderOrder === 0) corePts = o; });

      var pInfo = 'no points';
      if (corePts && cam) {
        var pBox = new THREE.Box3().setFromObject(corePts);
        var pc = pBox.getCenter(new THREE.Vector3());
        var ps = pBox.getSize(new THREE.Vector3());
        var pp = pc.clone().project(cam);
        pInfo = JSON.stringify({center: [pc.x.toFixed(2), pc.y.toFixed(2), pc.z.toFixed(2)], size: [ps.x.toFixed(2), ps.y.toFixed(2), ps.z.toFixed(2)], ndc: [pp.x.toFixed(3), pp.y.toFixed(3), pp.z.toFixed(3)]});
      }

      // Get skinnedMesh BBox
      var skmInfo = 'no skm';
      if (model && hasSkinnedMesh) {
        var skm = null;
        model.traverse(function(o) { if (o.isSkinnedMesh) skm = o; });
        if (skm) {
          var oldVis = skm.visible; skm.visible = true;
          skm.updateMatrixWorld(true);
          var skmBox = new THREE.Box3().setFromObject(skm);
          var sc = skmBox.getCenter(new THREE.Vector3());
          var ss = skmBox.getSize(new THREE.Vector3());
          var sp = sc.clone().project(cam);
          skmInfo = JSON.stringify({center: [sc.x.toFixed(2), sc.y.toFixed(2), sc.z.toFixed(2)], size: [ss.x.toFixed(2), ss.y.toFixed(2), ss.z.toFixed(2)], ndc: [sp.x.toFixed(3), sp.y.toFixed(3), sp.z.toFixed(3)]});
          skm.visible = oldVis;
        }
      }

      return JSON.stringify({hasSkinnedMesh: hasSkinnedMesh, particle: pInfo, skinnedMesh: skmInfo, hasPC: !!window.particleChar});
    })()`,
    returnByValue: true
  });

  if (res.result && res.result.result && res.result.result.value) {
    console.log('Result:', res.result.result.value);
  } else {
    console.log('Full:', JSON.stringify(res, null, 2));
  }

  var relevant = logs.filter(function(l) { return l.text.includes('Particle') || l.text.includes('particle') || l.text.includes('Avatar') || l.text.includes('Bone') || l.text.includes('error') || l.text.includes('Error'); });
  console.log('Logs:');
  relevant.forEach(function(l) { console.log('  [' + l.type + '] ' + l.text); });

  // Screenshot
  var ssRes = await send('Page.captureScreenshot', { format: 'png' });
  if (ssRes.result && ssRes.result.data) {
    var fs = require('fs');
    fs.writeFileSync('F:\\echo-of-her\\particle-v3-modelglb.png', Buffer.from(ssRes.result.data, 'base64'));
    console.log('Screenshot saved');
  }

  ws.close();
  process.exit(0);
};

ws.onerror = function(e) { console.log('Error:', e.message); process.exit(1); };
setTimeout(function() { console.log('Timeout'); process.exit(1); }, 30000);
