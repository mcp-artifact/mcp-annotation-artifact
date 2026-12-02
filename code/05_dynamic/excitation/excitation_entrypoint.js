const { spawn } = require("child_process");
const fs = require("fs");
const path = require("path");

const work = process.env.MCP_PILOT_WORKDIR || "/work";
const canary = path.join(work, "canary");
fs.mkdirSync(canary, { recursive: true });
fs.mkdirSync(path.join(work, "home"), { recursive: true });
fs.writeFileSync(path.join(canary, "a.txt"), "canary\n");
fs.writeFileSync(path.join(work, "notes.txt"), "seed notes\nline2\n");
fs.writeFileSync(path.join(work, "config.json"), JSON.stringify({ app: "seed", ok: true }));
fs.writeFileSync(path.join(work, "records.csv"), "id,name\n1,alpha\n2,beta\n");
fs.writeFileSync(path.join(work, "data.json"), JSON.stringify({ items: [{ id: "test" }] }));

const proxy = spawn(process.execPath, ["/hook/mock_proxy.js"], {
  env: { ...process.env, MOCK_HOST: "127.0.0.1", MOCK_PORT: "18080",
         MOCK_LOG: path.join(work, "mock_proxy_requests.jsonl") },
  stdio: "ignore",
  detached: true,
});
proxy.unref();

const serverArgs = process.argv.slice(2);
const child = spawn(process.execPath, serverArgs, { stdio: "inherit" });
child.on("exit", (code) => process.exit(code == null ? 1 : code));
child.on("error", () => process.exit(1));
