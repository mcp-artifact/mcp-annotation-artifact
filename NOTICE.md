# Third-party material and data provenance

This artifact redistributes **no third-party source code**.

## npm package sources are not included

`data/probe/npm_source_manifest_v1.jsonl` lists 5,073 npm packages with the exact
version and the registry integrity hash that was downloaded. The tarballs themselves
are **not redistributed**, because each package carries its own license and many
forbid redistribution of derived copies. To rebuild the corpus:

```bash
python3 code/01_collect/14_fetch_npm_sources.py \
  --manifest data/probe/npm_source_manifest_v1.jsonl --out-dir npm_sources
```

The script downloads tarballs only, never executes package code, and verifies the
recorded integrity hash, so the reconstruction is byte-identical to what was analyzed.

## Registry data

`data/raw/server_index.json` is a snapshot of the public MCP registry
(`registry.modelcontextprotocol.io`). It contains server metadata and tool
descriptions published by third parties. Server names, package names and tool
descriptions remain the property of their authors and are reproduced here as factual
measurement targets.

## Human annotation

The annotation sheets contain no personal data. They reference public tools by package
name, version and tool name. No annotator identifiers are included beyond the sheet
label `a` / `b`.

## Credentials

No credential is present anywhere in this artifact. `auth_config.json` maps a server to
the *name* of an environment variable; the value was supplied at run time via the
environment and never written to disk. `auth_config.example.json` is an empty template.

## Generated content

No LLM was used to assign any label, bucket, subtype or agreement statistic reported in
the paper. The only LLM component is
`code/05_dynamic/excitation/llm_arg_fallback.py`, which synthesizes **call arguments**
(not labels) when rule-based argument generation fails, using a host-side local model
(`qwen2.5-coder:7b` served by Ollama). It is part of the supplementary excitation
pipeline described in §4.5, which is disabled by default; all RQ3 statistics come from
the baseline 7,139-tool evaluation. The fallback never writes into
`human_labels_consensus_v1.csv` or any estimate.
