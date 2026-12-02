#!/usr/bin/env bash
# Rebuild annotation_unified_v1.csv from the split parts.
# Some hosting services cap single files at 8 MB; the CSV ships in parts.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
cat annotation_unified_v1.csv.part-* > annotation_unified_v1.csv
echo "-> annotation_unified_v1.csv  $(wc -c < annotation_unified_v1.csv | tr -d ' ') bytes"
