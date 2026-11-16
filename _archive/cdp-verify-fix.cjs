/**
 * CDP验证脚本 V4：等待 scale-in 完成，更详细调试
 */
const http = require('http');
const fs = require('fs');

const CDP_PORT = 9222;

function getTargets() {
  return new Promise((resolve, reject) => {
    http.get(`http://127.0.0.1:${CDP_PORT}/json`, res => {
      let data = ''; res.on('data', c => data += c); res.on('end', () => resolve(JSON.parse(data)));
    }).on('error', reject);
  });
}

function connectCDP(wsUrl) {
  return new Promise((resolve, reject) => {
    const ws = new WebSocket(wsUrl);
    let msgId = 0; const pending = new Map();
    ws.addEventListener('open', () => resolve({
      send(method, params = {}) { return new Promise((res, rej) => { const id = ++msgId; pending.set(id, {res, rej}); ws.send(JSON.stringify({id, method, params})); }); },
      evaluate(expr) { return this.send('Runtime.evaluate', { expression: expr, returnByValue: true, awaitPromise: true }).then(r => { if (r.result.exceptionDetails) throw new Error(r.result.exceptionDetails.text); return r.result.value; }); },
      ws
    }));
    ws.addEventListener('error', reject);
    ws.addEventListener('message', ev => { const data = JSON.parse(ev.data); if (data.id && pending.has(data.id)) { const {res, rej} = pending.get(data.id); pending.delete(data.id); if (data.error) rej(new Error(JSON.stringify(data.error))); else res(data.result); } });
  });
}

async function sleep(ms) { return new Promise(r => setTimeout(r, ms)); }

async function main() {
  console.log('=== CDP Verify V4 ===\n');
  const targets = await getTargets();
  const mainTarget = targets.find(t => t.url.includes('index.html'));
  if (!mainTarget) { console.error('Main window not found!'); process.exit(1); }
  const cdp = await connectCDP(mainTarget.webSocketDebuggerUrl);

  console.log('[1] Reload...');
  await cdp.send('Page.enable');
  await cdp.send('Page.reload');
  await sleep(3000);

  console.log('[2] Skip setup...');
  await cdp.evaluate(`begin()`);
  await sleep(2000);

  // Wait for model to be ready AND scale-in to complete
  console.log('[3] Wait for model + scale-in...');
  for (let i = 0; i < 15; i++) {
    await sleep(1000);
    const status = await cdp.evaluate(`
      (function() {
        var model = window.__model;
        if (!model) return 'no model';
        return JSON.stringify({scale: +model.scale.x.toFixed(4), autoScale: model.userData.autoScale ? +model.userData.autoScale.toFixed(4) : null});
      })()
    `);
    console.log(`  [${i+1}s] ${status}`);
    try {
      const parsed = JSON.parse(status);
      if (parsed.autoScale && parsed.scale > parsed.autoScale * 0.95) {
        console.log('  Scale-in complete!');
        break;
      }
    } catch {}
  }

  // Enable particle mode
  console.log('\n[4] Enable particle mode...');
  await cdp.evaluate(`window.setParticleMode(true)`);
  await sleep(500);

  // Check alignment
  console.log('\n[5] Check alignment...');
  const result = await cdp.evaluate(`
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

      var corePts = null;
      scene.traverse(function(o) { if (o.isPoints && o.geometry && o.geometry.attributes.position && o.renderOrder === 0) corePts = o; });
      if (!corePts) return JSON.stringify({error: 'no corePts', mSize: [+mSize.x.toFixed(2),+mSize.y.toFixed(2),+mSize.z.toFixed(2)]});

      corePts.updateMatrixWorld(true);
      var pBox = new THREE.Box3().setFromObject(corePts);
      var pCenter = pBox.getCenter(new THREE.Vector3());
      var pSize = pBox.getSize(new THREE.Vector3());

      var centerDist = pCenter.distanceTo(mCenter);
      var scaleRatio = pSize.length() / (mSize.length() || 1);

      var mwScale = new THREE.Vector3().setFromMatrixScale(skm.matrixWorld);

      return JSON.stringify({
        modelScale: [+model.scale.x.toFixed(4),+model.scale.y.toFixed(4),+model.scale.z.toFixed(4)],
        meshWorldScale: [+mwScale.x.toFixed(4),+mwScale.y.toFixed(4),+mwScale.z.toFixed(4)],
        model: { center: [+mCenter.x.toFixed(2),+mCenter.y.toFixed(2),+mCenter.z.toFixed(2)], size: [+mSize.x.toFixed(2),+mSize.y.toFixed(2),+mSize.z.toFixed(2)] },
        particles: { center: [+pCenter.x.toFixed(2),+pCenter.y.toFixed(2),+pCenter.z.toFixed(2)], size: [+pSize.x.toFixed(2),+pSize.y.toFixed(2),+pSize.z.toFixed(2)] },
        centerDist: +centerDist.toFixed(3),
        scaleRatio: +scaleRatio.toFixed(3),
        aligned: centerDist < 0.3 && Math.abs(scaleRatio - 1) < 0.3
      });
    })()
  `);
  console.log('  ', result);

  // Screenshot
  const sc = await cdp.send('Page.captureScreenshot', { format: 'png' });
  fs.writeFileSync('F:\\echo-of-her\\particle-verify.png', Buffer.from(sc.data, 'base64'));
  console.log('\nScreenshot saved');

  const parsed = JSON.parse(result);
  if (parsed.aligned) {
    console.log('\n✅ SUCCESS! Particles aligned with model!');
  } else if (parsed.error) {
    console.log('\n❌ Error:', parsed.error);
  } else {
    console.log('\n⚠️  Mismatch:');
    console.log('  centerDist:', parsed.centerDist, '(target <0.3)');
    console.log('  scaleRatio:', parsed.scaleRatio, '(target ~1.0)');
    console.log('  model:', parsed.model.size, '| particles:', parsed.particles.size);
  }

  cdp.ws.close();
  process.exit(0);
}

main().catch(e => { console.error('Error:', e.message); process.exit(1); });
