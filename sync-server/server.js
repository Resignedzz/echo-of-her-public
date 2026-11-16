/**
 * EchoPet 同步服务器
 * 轻量 HTTP 服务，支持:
 *   - 配对码绑定（A生成码，B输入码绑定）
 *   - 状态同步（亲密度跨设备共享）
 *   - 心意传递（A发送心→B收到提示）
 *
 * 启动: node server.js [port]
 * 默认端口: 17600
 *
 * API:
 *   POST /api/pair/create          创建配对 → 返回6位码
 *   POST /api/pair/join            加入配对（传code）→ 绑定设备
 *   GET  /api/sync/pull            拉取同步状态
 *   POST /api/sync/push            推送同步状态
 *   POST /api/heart/send           发送心意
 *   GET  /api/heart/poll           轮询心意
 *   GET  /api/pair/status          查询配对状态
 *   POST /api/pair/unbind          解绑
 */
const http = require('http');
const crypto = require('crypto');

const PORT = parseInt(process.argv[2]) || 17600;

// ── 数据存储（内存，进程重启清空；持久化可后续加 SQLite） ──
const pairs = new Map();    // code → { code, createdAt, devices: Set<deviceId], partnerName }
const devices = new Map(); // deviceId → { pairCode, name, lastSeen }
const states = new Map();   // pairCode → { pts, level, streakDays, lastLoginDate, updatedAt, updatedBy }
const hearts = new Map();  // pairCode → [{ from, msg, ts, delivered }]

const MIME_JSON = { 'Content-Type': 'application/json', 'Access-Control-Allow-Origin': '*', 'Cache-Control': 'no-cache' };

function genPairCode() {
  let code;
  do {
    code = String(Math.floor(100000 + Math.random() * 900000));
  } while (pairs.has(code));
  return code;
}

function genDeviceId() {
  return crypto.randomBytes(8).toString('hex');
}

function jsonBody(req) {
  return new Promise((resolve) => {
    let d = '';
    req.on('data', c => d += c);
    req.on('end', () => {
      try { resolve(JSON.parse(d || '{}')); }
      catch { resolve({}); }
    });
  });
}

function send(res, code, data) {
  res.writeHead(code, MIME_JSON);
  res.end(JSON.stringify(data));
}

function cleanupStale() {
  const now = Date.now();
  // 配对码 10 分钟未完成绑定自动过期
  for (const [code, p] of pairs) {
    if (p.devices.size === 0 && now - p.createdAt > 10 * 60 * 1000) {
      pairs.delete(code);
    }
  }
  // 设备 24 小时未活跃标记离线（不删除，保留绑定关系）
  for (const [id, d] of devices) {
    if (now - d.lastSeen > 24 * 60 * 60 * 1000) {
      d.online = false;
    }
  }
}

setInterval(cleanupStale, 5 * 60 * 1000);

const server = http.createServer(async (req, res) => {
  const url = req.url.split('?')[0];
  const method = req.method;

  // CORS preflight
  if (method === 'OPTIONS') {
    res.writeHead(204, {
      'Access-Control-Allow-Origin': '*',
      'Access-Control-Allow-Methods': 'GET,POST,OPTIONS',
      'Access-Control-Allow-Headers': 'Content-Type',
    });
    res.end();
    return;
  }

  try {
    // ── 创建配对码 ──
    if (url === '/api/pair/create' && method === 'POST') {
      const body = await jsonBody(req);
      const code = genPairCode();
      const deviceId = body.deviceId || genDeviceId();
      pairs.set(code, {
        code,
        createdAt: Date.now(),
        devices: new Map([[deviceId, { name: body.name || '设备A', joinedAt: Date.now() }]]),
      });
      devices.set(deviceId, { pairCode: code, name: body.name || '设备A', lastSeen: Date.now(), online: true });
      states.set(code, { pts: body.pts || 0, level: body.level || 1, streakDays: body.streakDays || 0, lastLoginDate: '', updatedAt: Date.now(), updatedBy: deviceId });
      hearts.set(code, []);
      console.log(`[pair] 创建配对 ${code}, 设备 ${deviceId}`);
      send(res, 200, { ok: true, code, deviceId });
      return;
    }

    // ── 加入配对 ──
    if (url === '/api/pair/join' && method === 'POST') {
      const body = await jsonBody(req);
      const pair = pairs.get(body.code);
      if (!pair) { send(res, 404, { ok: false, error: '配对码不存在或已过期' }); return; }
      if (pair.devices.size >= 2) { send(res, 409, { ok: false, error: '配对已满（最多2台设备）' }); return; }
      const deviceId = body.deviceId || genDeviceId();
      pair.devices.set(deviceId, { name: body.name || '设备B', joinedAt: Date.now() });
      devices.set(deviceId, { pairCode: body.code, name: body.name || '设备B', lastSeen: Date.now(), online: true });
      console.log(`[pair] 设备 ${deviceId} 加入配对 ${body.code}`);
      send(res, 200, { ok: true, deviceId, partnerName: [...pair.devices.entries()].find(([id]) => id !== deviceId)?.[1]?.name || '' });
      return;
    }

    // ── 查询配对状态 ──
    if (url === '/api/pair/status' && method === 'GET') {
      const deviceId = req.headers['x-device-id'];
      const dev = devices.get(deviceId);
      if (!dev) { send(res, 200, { paired: false }); return; }
      const pair = pairs.get(dev.pairCode);
      if (!pair) { send(res, 200, { paired: false }); return; }
      const partner = [...pair.devices.entries()].find(([id]) => id !== deviceId);
      send(res, 200, {
        paired: true,
        code: dev.pairCode,
        partner: partner ? { name: partner[1].name, online: (Date.now() - devices.get(partner[0])?.lastSeen < 60000) } : null,
        deviceCount: pair.devices.size,
      });
      return;
    }

    // ── 解绑 ──
    if (url === '/api/pair/unbind' && method === 'POST') {
      const body = await jsonBody(req);
      const dev = devices.get(body.deviceId);
      if (dev) {
        const pair = pairs.get(dev.pairCode);
        if (pair) pair.devices.delete(body.deviceId);
        devices.delete(body.deviceId);
        console.log(`[pair] 设备 ${body.deviceId} 解绑`);
      }
      send(res, 200, { ok: true });
      return;
    }

    // ── 推送状态 ──
    if (url === '/api/sync/push' && method === 'POST') {
      const body = await jsonBody(req);
      const dev = devices.get(body.deviceId);
      if (!dev) { send(res, 403, { ok: false, error: '未配对' }); return; }
      const cur = states.get(dev.pairCode) || {};
      // 只取较大值（亲密度只增不减）
      const newState = {
        pts: Math.max(cur.pts || 0, body.pts || 0),
        level: Math.max(cur.level || 1, body.level || 1),
        streakDays: Math.max(cur.streakDays || 0, body.streakDays || 0),
        lastLoginDate: body.lastLoginDate || cur.lastLoginDate || '',
        updatedAt: Date.now(),
        updatedBy: body.deviceId,
      };
      states.set(dev.pairCode, newState);
      send(res, 200, { ok: true, state: newState });
      return;
    }

    // ── 拉取状态 ──
    if (url === '/api/sync/pull' && method === 'GET') {
      const deviceId = req.headers['x-device-id'];
      const dev = devices.get(deviceId);
      if (!dev) { send(res, 403, { ok: false, error: '未配对' }); return; }
      const state = states.get(dev.pairCode) || {};
      send(res, 200, { ok: true, state });
      return;
    }

    // ── 发送心意 ──
    if (url === '/api/heart/send' && method === 'POST') {
      const body = await jsonBody(req);
      const dev = devices.get(body.deviceId);
      if (!dev) { send(res, 403, { ok: false, error: '未配对' }); return; }
      const pair = pairs.get(dev.pairCode);
      if (!pair || pair.devices.size < 2) { send(res, 200, { ok: false, error: '对方未上线' }); return; }
      const queue = hearts.get(dev.pairCode) || [];
      queue.push({ from: body.deviceId, fromName: dev.name, msg: body.msg || '收到一份心意～', ts: Date.now(), delivered: false });
      hearts.set(dev.pairCode, queue);
      console.log(`[heart] ${dev.name} 发送心意到配对 ${dev.pairCode}`);
      send(res, 200, { ok: true });
      return;
    }

    // ── 轮询心意 ──
    if (url === '/api/heart/poll' && method === 'GET') {
      const deviceId = req.headers['x-device-id'];
      const dev = devices.get(deviceId);
      if (!dev) { send(res, 403, { ok: false, error: '未配对' }); return; }
      const queue = hearts.get(dev.pairCode) || [];
      const pending = queue.filter(h => h.from !== deviceId && !h.delivered);
      // 标记已送达
      pending.forEach(h => { h.delivered = true; });
      send(res, 200, {
        ok: true,
        hearts: pending.map(h => ({ fromName: h.fromName, msg: h.msg, ts: h.ts })),
      });
      return;
    }

    // ── 健康检查 ──
    if (url === '/api/health') {
      send(res, 200, { ok: true, pairs: pairs.size, devices: devices.size, uptime: process.uptime() });
      return;
    }

    send(res, 404, { ok: false, error: 'not found' });
  } catch (e) {
    console.error('[error]', e.message);
    send(res, 500, { ok: false, error: e.message });
  }
});

server.listen(PORT, '0.0.0.0', () => {
  console.log(`EchoPet 同步服务器运行在 http://0.0.0.0:${PORT}`);
  console.log(`配对API: POST /api/pair/create | POST /api/pair/join`);
  console.log(`同步API: GET /api/sync/pull | POST /api/sync/push`);
  console.log(`心意API: POST /api/heart/send | GET /api/heart/poll`);
});
