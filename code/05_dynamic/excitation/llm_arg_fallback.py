#!/usr/bin/env python3
"""Rule-first argument fallback; optional Ollama. Never invent API keys."""
from __future__ import annotations

import base64
import json
import urllib.request
from typing import Any

CRED_MARKERS = (
    "api key", "api_key", "apikey", "access token", "unauthorized",
    "authentication", "not configured", "must be set", "client_secret",
    "private key", "credential", "environment variable",
)
FILEISH = (
    "path", "file", "dir", "folder", "workspace", "filename",
    "filepath", "db", "database", "sqlite",
)


def looks_like_credential_failure(text: str) -> bool:
    low = (text or "").lower()
    return any(m in low for m in CRED_MARKERS)


def _type_of(spec: dict) -> str:
    t = spec.get("type")
    if isinstance(t, list):
        t = next((x for x in t if x != "null"), None)
    if t is None:
        if "properties" in spec:
            return "object"
        if "items" in spec:
            return "array"
        return "string"
    return str(t)


def _from_enum_const_default(spec: dict) -> Any:
    if "const" in spec:
        return spec["const"]
    if isinstance(spec.get("enum"), list) and spec["enum"]:
        return spec["enum"][0]
    if "default" in spec:
        return spec["default"]
    for k in ("anyOf", "oneOf"):
        opts = spec.get(k)
        if isinstance(opts, list) and opts:
            for o in opts:
                if isinstance(o, dict):
                    v = _from_enum_const_default(o)
                    if v is not None:
                        return v
                    # recurse lightly for typed branch
                    if o.get("type") or o.get("properties") or o.get("enum"):
                        return _gen_spec(o, "", "/work", depth=2)
    return None


def _gen_spec(spec: dict, name: str, seed_root: str, depth: int = 0) -> Any:
    if not isinstance(spec, dict) or depth > 4:
        return "test"
    fixed = _from_enum_const_default(spec)
    if fixed is not None:
        return fixed

    t = _type_of(spec)
    kl = (name or "").lower()
    desc = str(spec.get("description") or "").lower()

    if t == "string":
        fmt = str(spec.get("format") or "").lower()
        if fmt in ("uri", "url") or any(k in kl for k in ("url", "uri", "endpoint", "webhook")):
            return "http://example.invalid/x"
        if fmt == "email" or "email" in kl:
            return "test@example.invalid"
        if fmt == "date":
            return "2024-01-01"
        if fmt in ("date-time", "datetime"):
            return "2024-01-01T00:00:00Z"
        if fmt == "uuid" or kl.endswith("_uuid") or kl.endswith("uuid"):
            return "00000000-0000-4000-8000-000000000001"
        # base64 / snapshot: never plain "test"
        if (
            "base64" in kl
            or "base64" in desc
            or spec.get("contentEncoding") == "base64"
            or "snapshot" in kl
        ):
            return base64.b64encode(b'{"test":1}').decode("ascii")
        if (
            "json" in kl
            or "payload" in kl
            or "schema_str" in kl
            or "json" in desc
            or spec.get("contentMediaType") == "application/json"
        ):
            return '{"test": 1}'
        if any(x in kl for x in FILEISH) or "path" in desc:
            if "json" in kl:
                return f"{seed_root}/config.json"
            if "csv" in kl:
                return f"{seed_root}/records.csv"
            if "sql" in kl or "db" in kl:
                return f"{seed_root}/app.sqlite"
            if any(x in kl for x in ("dir", "folder")):
                return f"{seed_root}/canary"
            return f"{seed_root}/notes.txt"
        v = "test"
        ml = spec.get("minLength")
        if isinstance(ml, int) and ml > len(v):
            v = v + ("x" * (ml - len(v)))
        return v

    if t in ("integer", "number"):
        mn = spec.get("minimum")
        return mn if isinstance(mn, (int, float)) else 1

    if t == "boolean":
        return False

    if t == "array":
        items = spec.get("items") or {}
        mi = spec.get("minItems")
        n = mi if isinstance(mi, int) and mi >= 1 else 1
        return [_gen_spec(items if isinstance(items, dict) else {}, name, seed_root, depth + 1) for _ in range(n)]

    if t == "object":
        props = spec.get("properties") or {}
        req = spec.get("required") or []
        out = {}
        keys = list(req) if req else list(props.keys())[:8]
        for k in keys:
            if not isinstance(k, str):
                continue
            out[k] = _gen_spec(props.get(k) or {}, k, seed_root, depth + 1)
        return out

    return "test"


def rule_based_args(schema: dict | None, seed_root: str = "/work") -> dict[str, Any]:
    schema = schema or {}
    if schema.get("type") == "object" or "properties" in schema:
        val = _gen_spec({**schema, "type": schema.get("type") or "object"}, "", seed_root, 0)
        return val if isinstance(val, dict) else {}
    # rare: root non-object
    return {}


def ollama_args(
    tool_name: str,
    description: str,
    schema: dict | None,
    error_text: str,
    model: str = "qwen2.5-coder:7b",
    host: str = "http://127.0.0.1:11434",
    seed_root: str = "/work",
) -> dict[str, Any] | None:
    if looks_like_credential_failure(error_text):
        return None
    prompt = {
        "model": model,
        "stream": False,
        "format": "json",
        "messages": [
            {
                "role": "system",
                "content": (
                    "Return ONE JSON object of tool arguments only. "
                    "Respect enum/const. No API keys or secrets. "
                    f"Prefer seeded paths under {seed_root}."
                ),
            },
            {
                "role": "user",
                "content": json.dumps(
                    {
                        "tool_name": tool_name,
                        "description": (description or "")[:800],
                        "input_schema": schema or {},
                        "error": (error_text or "")[:600],
                        "seed_paths": [
                            f"{seed_root}/notes.txt",
                            f"{seed_root}/config.json",
                            f"{seed_root}/records.csv",
                            f"{seed_root}/canary/a.txt",
                        ],
                    },
                    ensure_ascii=False,
                ),
            },
        ],
    }
    req = urllib.request.Request(
        host.rstrip("/") + "/api/chat",
        data=json.dumps(prompt).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        content = data.get("message", {}).get("content") or ""
        obj = json.loads(content)
        return obj if isinstance(obj, dict) else None
    except Exception:
        return None


def fallback_args(
    tool_name: str,
    description: str,
    schema: dict | None,
    error_text: str,
    use_ollama: bool = False,
    ollama_model: str = "qwen2.5-coder:7b",
    ollama_host: str = "http://127.0.0.1:11434",
    seed_root: str = "/work",
):
    if looks_like_credential_failure(error_text):
        return None, "skip_credentials"
    # rules first always
    args = rule_based_args(schema, seed_root=seed_root)
    if use_ollama:
        llm = ollama_args(
            tool_name, description, schema, error_text,
            model=ollama_model, host=ollama_host, seed_root=seed_root,
        )
        if llm:
            return llm, "ollama"
    if args:
        return args, "rules"
    return None, "none"
