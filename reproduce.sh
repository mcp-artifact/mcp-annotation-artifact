#!/usr/bin/env bash
# Re-derive the paper's tables from the shipped data.
#   ./reproduce.sh tables   regenerate results/tables/*.json (no network, no Docker)
#   ./reproduce.sh screen    re-draw the labeling samples from the unified table
#   ./reproduce.sh full      re-collect everything (needs network + Docker, days)
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PY="${PYTHON:-python3}"
MODE="${1:-tables}"

evaluate() {
  cd "$ROOT/results/tables"
  "$PY" "$ROOT/code/03_static/18_evaluate_static_rules.py" \
    --consensus "$ROOT/annotations/human_labels_consensus_v1.csv" \
    --key "$ROOT/annotations/static_review_key_v1.csv" \
    --stats static_screen_stats_v1.json \
    --labels "$ROOT/annotations/static_review_labeling_v1_a.csv" \
    --subtypes "$ROOT/annotations/write_subtype_sheet_v1.csv" \
    --recode "$ROOT/annotations/other_review_sheet_v1.csv" \
    --view strict --other-as side --boot 2000 --seed 20260101
  echo "-> results/tables/rule_evaluation_v1_strict_recoded.json"
}

has() { [ -f "$1" ]; }

explore() {
  for f in annotation_unified_v1.jsonl annotation_dataset_v3.jsonl local_annotation_dataset_v1.jsonl; do
    if ! has "$ROOT/data/processed/$f"; then
      echo "skip explore: $f is not in this tree (see MIRROR.md); explore_summary is a"
      echo "             diagnostic, none of the reported tables depend on it."
      return 0
    fi
  done
  cd "$ROOT/data/processed"
  "$PY" "$ROOT/code/02_annotate/12_explore_stage0.py" \
    --unified annotation_unified_v1.jsonl \
    --cloud annotation_dataset_v3.jsonl \
    --local local_annotation_dataset_v1.jsonl --seed 20260101
  echo "-> data/processed/explore_summary_v1.json"
}

case "$MODE" in
  tables)
    explore
    evaluate
    ;;
  screen)
    if ! has "$ROOT/data/processed/annotation_unified_v1.jsonl"; then
      echo "skip screen: annotation_unified_v1.jsonl is not in this tree (see MIRROR.md)."
      exit 0
    fi
    cd "$ROOT/data/processed"
    "$PY" "$ROOT/code/03_static/13_static_screen.py" \
      --unified annotation_unified_v1.jsonl --seed 20260101
    echo "-> data/processed/static_screen_{rows,stats}_v1.* + new labeling sheets"
    echo "   NOTE: re-drawing samples produces new sample_ids; the shipped labels"
    echo "   will no longer join. Only useful for inspecting the rule behaviour."
    ;;
  full)
    echo "Stage 0-3: registry crawl + remote probing + npm sandbox probing."
    echo "Requirements: outbound network, Docker, and env vars listed in"
    echo "auth_config.json for endpoints that need credentials."
    echo "Expect ~3 days wall-clock. Running this reproduces a DIFFERENT population"
    echo "because the registry has moved on; the shipped data/raw snapshot is frozen."
    cd "$ROOT/data/raw"
    "$PY" "$ROOT/code/01_collect/1_fetch_registry.py"
    "$PY" "$ROOT/code/01_collect/3_classify_registry.py"
    "$PY" "$ROOT/code/01_collect/4_select_latest.py"
    cd "$ROOT/data/probe"
    "$PY" "$ROOT/code/01_collect/5_probe_servers_v3.py"
    "$PY" "$ROOT/code/01_collect/6_split_probe_results.py"
    cd "$ROOT/data/processed"
    "$PY" "$ROOT/code/02_annotate/7_export_annotation_dataset.py"
    "$PY" "$ROOT/code/02_annotate/11_merge_clean_annotations.py"
    echo "Stop here for a quick end-to-end check; stages 5-10 assume labels already exist."
    ;;
  *)
    echo "usage: $0 [tables|screen|full]" >&2
    exit 2
    ;;
esac
