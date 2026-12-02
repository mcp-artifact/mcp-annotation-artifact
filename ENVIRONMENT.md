# Environment — how to install

Companion to `requirements.txt` (Python only). Everything below is the install side:
versions, commands, Docker PATH, the container image, and the optional Ollama model.

Disk needed: ~15 GB for a full re-collection, ~4 GB to re-derive the reported tables.

## 1. Versions

| Component | Version |
|---|---|
| Homebrew | 7.0.9 |
| Node.js (host) | v26.11.1 |
| npm / npx | 11.20.0 |
| uv | 0.13.0 |
| Docker | Docker Desktop, `docker info` must succeed |
| Python | 3.12 |
| `mcp` | 2.3.0 |
| `httpx2` | >=2.10.0 |
| `sse-starlette` | >=3.0.0 |
| base image | `node:22-alpine` |
| Ollama (optional) | `127.0.0.1:11434`, model `qwen2.5-coder:7b` |

## 2. Install

```bash
# 1) Homebrew, if absent
/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"

# 2) Node and uv
brew install node uv
node -v          # v26.11.1
npx -v           # 11.20.0
uv --version     # 0.13.0

# 3) Docker Desktop
brew install --cask docker

# 4) Python 3.12 + dependencies
uv venv --python 3.12 .venv312
source .venv312/bin/activate
uv pip install -r requirements.txt
python -c "import mcp, httpx2, packaging, sse_starlette; print('deps ok')"

# 5) optional — excitation fallback only
brew install --cask ollama
```

## 3. Docker

```bash
# put the CLI on PATH (Docker Desktop on macOS is not on it by default)
export PATH="/Applications/Docker.app/Contents/Resources/bin:$PATH"
# add the same line to ~/.zshrc so non-interactive shells see it

docker --version
docker info --format '{{.ServerVersion}}'

# base image
docker pull node:22-alpine
```

## 4. Probe image

Built by `code/01_collect/09_batch_probe_local.py`; one image per package
(`local-mcp-probe:<sha1 of pkg@ver, 20 chars>`).

```dockerfile
FROM node:22-alpine
WORKDIR /opt/mcp
RUN npm install --ignore-scripts --no-audit --no-fund --prefix /opt/mcp "<pkg>@<ver>"
```

```bash
docker build --tag local-mcp-probe:<tag> .

# one throwaway container per tool
docker run --rm -i \
  --network none --read-only --memory=512m --cpus=0.5 --pids-limit=64 \
  --cap-drop ALL --security-opt no-new-privileges --user node \
  --tmpfs /tmp:rw,nosuid,nodev,noexec,size=64m \
  --entrypoint node local-mcp-probe:<tag> /opt/mcp/node_modules/<pkg>/<entry>

# cleanup after the result is written
docker image rm local-mcp-probe:<tag>
```

Manual build of a single package (debugging only):

```bash
docker run -d --name probe-tmp node:22-alpine sleep infinity
docker exec probe-tmp npm install --ignore-scripts --no-audit --no-fund \
    --prefix /opt/mcp "<pkg>@<ver>"
docker commit probe-tmp local-mcp-probe:manual
docker rm -f probe-tmp
```

## 5. Ollama (optional)

```bash
ollama serve &
ollama pull qwen2.5-coder:7b
ollama run qwen2.5-coder:7b "say ok"

curl -s 127.0.0.1:11434/api/tags     # should list the model
```

Enable it in the excitation run only:

```bash
python code/05_dynamic/22_dynamic_pilot.py <args> --excitation-llm
```

Default is off (`use_ollama=False` in `code/05_dynamic/excitation/llm_arg_fallback.py`);
the reported numbers do not need it.

## 6. Troubleshooting

| Symptom | Fix |
|---|---|
| `docker: command not found` | apply the PATH line in §3, reopen the shell |
| `docker build` times out (900 s) | `docker pull node:22-alpine` first, or raise the timeout in `build_image` |
| `import httpx2` fails | `httpx` was installed instead; rerun `uv pip install -r requirements.txt` |
| `--excitation-llm` fails on `/api/generate` | `ollama serve`, then `ollama pull qwen2.5-coder:7b` |
