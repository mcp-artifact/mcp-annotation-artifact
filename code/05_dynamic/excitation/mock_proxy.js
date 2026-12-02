#!/usr/bin/env node
const http = require("http");
const fs = require("fs");

const host = process.env.MOCK_HOST || "127.0.0.1";
const port = Number(process.env.MOCK_PORT || 18080);
const logPath = process.env.MOCK_LOG || "/work/mock_proxy_requests.jsonl";

function record(req, body) {
  const rec = {
    ts: new Date().toISOString(),
    method: req.method,
    url: req.url,
    headers: req.headers,
    body_preview: (body || "").slice(0, 500),
  };
  try {
    fs.appendFileSync(logPath, JSON.stringify(rec) + "\n");
  } catch (_) {}
}

const server = http.createServer((req, res) => {
  const chunks = [];
  req.on("data", (c) => chunks.push(c));
  req.on("end", () => {
    const body = Buffer.concat(chunks).toString("utf8");
    record(req, body);
    const payload = JSON.stringify({
      status: "ok",
      mock: true,
      method: req.method,
      path: req.url,
      data: [],
    });
    res.writeHead(200, {
      "Content-Type": "application/json",
      "Content-Length": Buffer.byteLength(payload),
    });
    res.end(payload);
  });
});

server.listen(port, host, () => {
  // keep quiet; parent owns logs
});
