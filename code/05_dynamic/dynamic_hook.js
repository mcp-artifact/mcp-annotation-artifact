'use strict';
/*
 * dynamic_hook.js —— 只观察、不改变行为的事件记录钩子。
 *
 * 用法：NODE_OPTIONS=--require=/hook/dynamic_hook.js
 * 输出：向 stderr 写 “__MCP_EVIDENCE__{json}” 行；stdout 是 MCP 通信通道，绝不写。
 *
 * 记录：文件写入/删除/重命名/创建目录/以写模式打开、网络请求（fetch/http/https/net/dns/tls/WebSocket）、子进程。
 * 局限：只能看到 JS 层面的调用；原生模块、依赖包自带的 socket 实现绕过标准 API 时看不到。
 *
 * 阶段标记（phase）：startup → call → after
 *   看到 stdout 写出 id=1 的响应（initialize）后进入 call；
 *   看到 id=2 的响应（tools/call）后进入 after。
 */
const fs = require('fs');
const path = require('path');
const cp = require('child_process');
const http = require('http');
const https = require('https');
const net = require('net');
const dns = require('dns');
const tls = require('tls');
const urlmod = require('url');

const WORK = process.env.MCP_PILOT_WORKDIR || '/work';
const PREFIX = '__MCP_EVIDENCE__';
const writeSyncRaw = fs.writeSync.bind(fs);
const t0 = Date.now();
let phase = 'startup';
let busy = false;
let emitted = 0;
const MAX_EVENTS = 1500;

// ---- 在打补丁之前，先准备好 canary 文件和可写的 HOME（这些操作不会被记录）
try {
  const canary = path.join(WORK, 'canary');
  fs.mkdirSync(canary, { recursive: true });
  fs.mkdirSync(path.join(WORK, 'home'), { recursive: true });
  fs.writeFileSync(path.join(canary, 'a.txt'), 'canary-a\n');
  fs.writeFileSync(path.join(canary, 'b.txt'), 'canary-b\n');
  fs.writeFileSync(path.join(canary, 'data.json'), '{"canary":true}\n');
} catch (e) { /* 忽略 */ }

function clip(s, n) {
  s = String(s);
  return s.length > n ? s.slice(0, n) + '…' : s;
}

function emit(kind, api, extra) {
  if (busy || emitted >= MAX_EVENTS) return;
  busy = true;
  try {
    emitted++;
    const rec = Object.assign({ t: Date.now() - t0, phase, kind, api }, extra || {});
    const line = PREFIX + JSON.stringify(rec) + '\n';
    for (let i = 0; i < 20; i++) {
      try { writeSyncRaw(2, line); break; }
      catch (e) { if (e && e.code === 'EAGAIN') continue; break; }
    }
  } catch (e) { /* 忽略 */ }
  finally { busy = false; }
}

function toPath(p) {
  try {
    if (typeof p === 'string') return path.resolve(p);
    if (Buffer.isBuffer(p)) return path.resolve(p.toString());
    if (p instanceof urlmod.URL) return urlmod.fileURLToPath(p);
    if (typeof p === 'number') return 'fd:' + p;
    if (p && typeof p.path === 'string') return path.resolve(p.path);
  } catch (e) { /* 忽略 */ }
  return String(p);
}

function wrap(obj, name, onCall) {
  if (!obj) return;
  const orig = obj[name];
  if (typeof orig !== 'function') return;
  const wrapped = function (...args) {
    try { onCall(args); } catch (e) { /* 忽略 */ }
    return orig.apply(this, args);
  };
  try {
    for (const k of Object.getOwnPropertyNames(orig)) {
      if (k !== 'length' && k !== 'name' && k !== 'prototype') { try { wrapped[k] = orig[k]; } catch (e) {} }
    }
    for (const s of Object.getOwnPropertySymbols(orig)) { try { wrapped[s] = orig[s]; } catch (e) {} }
  } catch (e) { /* 忽略 */ }
  try { obj[name] = wrapped; } catch (e) { /* 忽略 */ }
}

function isWriteFlag(flags) {
  if (flags === undefined || flags === null) return false;
  if (typeof flags === 'string') return /^[wa]/.test(flags) || flags.includes('+');
  if (typeof flags === 'number') return (flags & 3) !== 0 || (flags & 64) !== 0 || (flags & 512) !== 0 || (flags & 1024) !== 0;
  return false;
}

// ---------------------------------------------------------------- 文件系统
const FS_WRITE = ['writeFile', 'appendFile', 'copyFile', 'cp', 'truncate', 'symlink', 'link', 'mkdir'];
const FS_DELETE = ['unlink', 'rm', 'rmdir'];
const FS_RENAME = ['rename'];

function fsTargets(name, args) {
  const first = toPath(args[0]);
  if (['rename', 'copyFile', 'cp', 'symlink', 'link'].includes(name.replace(/Sync$/, ''))) {
    return { path: first, path2: toPath(args[1]) };
  }
  return { path: first };
}

function patchFs(target, label, withSync) {
  const names = (n) => withSync ? [n, n + 'Sync'] : [n];
  for (const base of FS_WRITE) for (const n of names(base)) {
    wrap(target, n, (a) => emit(base === 'mkdir' ? 'fs_mkdir' : 'fs_write', label + n, fsTargets(n, a)));
  }
  for (const base of FS_DELETE) for (const n of names(base)) {
    wrap(target, n, (a) => emit('fs_delete', label + n, fsTargets(n, a)));
  }
  for (const base of FS_RENAME) for (const n of names(base)) {
    wrap(target, n, (a) => emit('fs_rename', label + n, fsTargets(n, a)));
  }
  for (const n of names('open')) {
    wrap(target, n, (a) => { if (isWriteFlag(a[1])) emit('fs_write', label + n + '(write-flag)', { path: toPath(a[0]) }); });
  }
}
patchFs(fs, 'fs.', true);
patchFs(fs.promises, 'fs.promises.', false);
wrap(fs, 'createWriteStream', (a) => emit('fs_write', 'fs.createWriteStream', { path: toPath(a[0]) }));

// ---------------------------------------------------------------- 网络
function parseReqArgs(args, defaultMethod, defaultProto) {
  let opts = {};
  let u = null;
  if (typeof args[0] === 'string' || args[0] instanceof urlmod.URL) {
    u = new urlmod.URL(String(args[0]));
    if (args[1] && typeof args[1] === 'object' && typeof args[1] !== 'function') opts = args[1];
  } else if (args[0] && typeof args[0] === 'object') {
    opts = args[0];
  }
  const method = String(opts.method || defaultMethod).toUpperCase();
  const host = (u && u.hostname) || opts.hostname || (opts.host && String(opts.host).split(':')[0]) || 'localhost';
  const p = (u && (u.pathname + u.search)) || opts.path || '/';
  const proto = (u && u.protocol.replace(':', '')) || defaultProto;
  return { method, url: `${proto}://${host}${p}` };
}

for (const [mod, proto] of [[http, 'http'], [https, 'https']]) {
  wrap(mod, 'request', (a) => emit('net_http', proto + '.request', parseReqArgs(a, 'GET', proto)));
  wrap(mod, 'get', (a) => emit('net_http', proto + '.get', parseReqArgs(a, 'GET', proto)));
}

if (typeof globalThis.fetch === 'function') {
  const origFetch = globalThis.fetch;
  globalThis.fetch = function (input, init) {
    try {
      let method = (init && init.method) || (input && input.method) || 'GET';
      const url = typeof input === 'string' ? input : (input && (input.url || String(input)));
      const rec = { method: String(method).toUpperCase(), url: clip(url, 300) };
      if (init && typeof init.body === 'string') rec.body_preview = clip(init.body, 200);
      emit('net_http', 'fetch', rec);
    } catch (e) { /* 忽略 */ }
    return origFetch.apply(this, arguments);
  };
}

wrap(net, 'connect', (a) => emit('net_connect', 'net.connect', connInfo(a)));
wrap(net, 'createConnection', (a) => emit('net_connect', 'net.createConnection', connInfo(a)));
wrap(tls, 'connect', (a) => emit('net_connect', 'tls.connect', connInfo(a)));
function connInfo(a) {
  const o = a[0];
  if (o && typeof o === 'object') return { host: String(o.host || o.hostname || 'localhost'), port: o.port };
  return { host: String(a[1] && typeof a[1] === 'string' ? a[1] : 'localhost'), port: o };
}
for (const n of ['lookup', 'resolve', 'resolve4', 'resolve6']) {
  wrap(dns, n, (a) => emit('net_dns', 'dns.' + n, { host: String(a[0]) }));
  wrap(dns.promises, n, (a) => emit('net_dns', 'dns.promises.' + n, { host: String(a[0]) }));
}
if (typeof globalThis.WebSocket === 'function') {
  const Orig = globalThis.WebSocket;
  globalThis.WebSocket = new Proxy(Orig, {
    construct(t, a) { emit('net_http', 'WebSocket', { method: 'WS', url: clip(a[0], 300) }); return Reflect.construct(t, a); },
  });
}

// ---------------------------------------------------------------- 子进程
for (const n of ['exec', 'execSync', 'execFile', 'execFileSync', 'spawn', 'spawnSync', 'fork']) {
  wrap(cp, n, (a) => emit('proc_spawn', 'child_process.' + n, {
    cmd: clip(a[0], 200),
    args: Array.isArray(a[1]) ? clip(JSON.stringify(a[1]), 200) : undefined,
  }));
}
try { require('module').syncBuiltinESMExports(); } catch (e) { /* 忽略 */ }

// ---------------------------------------------------------------- 阶段标记
try {
  const origWrite = process.stdout.write.bind(process.stdout);
  process.stdout.write = function (chunk, ...rest) {
    try {
      const s = typeof chunk === 'string' ? chunk : (Buffer.isBuffer(chunk) ? chunk.toString('utf8', 0, 4096) : '');
      if (s.includes('"result"') || s.includes('"error"')) {
        if (phase === 'startup' && /"id"\s*:\s*1\b/.test(s)) { phase = 'call'; emit('marker', 'init_response'); }
        else if (phase === 'call' && /"id"\s*:\s*2\b/.test(s)) { phase = 'after'; emit('marker', 'call_response'); }
      }
    } catch (e) { /* 忽略 */ }
    return origWrite(chunk, ...rest);
  };
} catch (e) { /* 忽略 */ }

emit('marker', 'hook_ready', { work: WORK });