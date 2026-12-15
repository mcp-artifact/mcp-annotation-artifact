#!/usr/bin/env bash
# Rebuild multiversion_runs_v1.jsonl from its split parts.
# The parts exist because some hosts cap a single file at 8 MB.
# 03_diff_versions.py reads the parts directly, so this is only needed if you
# want the whole file on disk for inspection.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
cat multiversion_runs_v1.jsonl.part-* > multiversion_runs_v1.jsonl
echo "-> multiversion_runs_v1.jsonl  $(wc -c < multiversion_runs_v1.jsonl | tr -d ' ') bytes"
