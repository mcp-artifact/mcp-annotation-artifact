# Paper → artifact map

One row per reported item. `field` is the JSON key path (or column) that holds the value;
`check` is a command you can run from the artifact root.

| Paper item | Value reported | File | Field | Check |
|---|---|---|---|---|
| Fig. 1, Stage 1 | 318,510 records | `results/tables/annotation_stats_v1.json` | `after_dedup_rows` | `./reproduce.sh tables` |
| Fig. 1, Stage 2 | 520 dual-labeled tools | `annotations/human_labels_consensus_v1.csv` | row count | — |
| Fig. 1, Stage 3 | 5,073 packages | `results/tables/npm_capability_stats_v1.json` | `packages_scanned` | — |
| Fig. 1, Stage 4 | 7,139 tools | `data/dynamic/round2+round3_dynamic_results_v1.jsonl` | row count | `wc -l data/dynamic/round[23]_dynamic_results_v1.jsonl` |
| Table 2 | 7 event classes | dynamic logs | `dynamic_class`, `flags` | — |
| Table 3 | 50.2 / 32.6 / 49.2 / 40.6 / 35.2 / 44.2 | `results/tables/annotation_stats_v1.json` | `all.annotation_coverage`, `all.per_hint` | `python3 -c "import json;d=json.load(open('results/tables/annotation_stats_v1.json'));print(d['all']['annotation_coverage'])"` |
| Table 3, conditional | 117,041 / 156,843 = 74.6% | same | `all.per_hint.readOnlyHint` | — |
| Table 4 | 30.8 / 46.8 / 22.4 | `results/tables/npm_capability_stats_v1.json` | `readonly_true_by_pkg_tier` | — |
| Table 5 | 8.9 / 22.0 / 21.2 | `data/dynamic/round[23]_dynamic_results_v1.jsonl` | `flags` × `declared.readOnlyHint` | snippet in `MAIN_RESULTS.md` §1 |
| Table 6 | 49.3 / 9.4 / 32.8 | `results/tables/openworld_baseline.json` | `openWorldHint_counts`, `with_network_counts` | — |
| §5.4 outcomes | 4,969 / 1,844 / 912 | dynamic logs | `status`, `blocked_by_validation` | — |
| §5.4 event totals | 3,968 / 1,870 / 621 / 261 / 64 | dynamic logs | `dynamic_class` | — |
| §5.2 agreement | κ 0.60 / 0.77 / 0.70 / 0.19 | `annotations/agreement_report_v1.json` | four blocks | — |
| §5.2 composition | 263 / 188 / 69 | `annotations/human_labels_consensus_v1.csv` | `read_or_write` | — |
| §5.2 broad write rate | 4.9% [1.8, 8.6] | `results/tables/rule_evaluation_v1_recoded.json` | `estimates.all.P_write` | `./reproduce.sh tables` |
| §5.2 strict write rate | 0.3% [0.1, 0.5] | `results/tables/rule_evaluation_v1_strict_recoded.json` | `estimates.all.P_write` | `./reproduce.sh tables` |
| §5.2 rule quality | precision 29%, recall 17.4% | `results/tables/rule_evaluation_v1_recoded.json` | `estimates.all.precision_AB_decided`, `recall_AB` | — |
| §5.6 E1 | 494 unchanged, 2 recovered, 84→89 | `results/tables/excitation_vs_baseline_compare.json` | `status_transitions`, `strong_gain`, `strong_lost` | — |
| §5.6 E2 | 173 → 80 blocks | `data/dynamic/excitation_validation_173.json` | `stats.n` | — |
| §5.6 E3 | 80 → 66 blocks, 45 LLM rounds | `data/dynamic/excitation_still_blocked_80.json` | `stats.n` | — |
| §5.6 residual | 40 / 16 / 10 (A / B / C) | `results/tables/excitation_tool_error_causes.json` | `counts` | — |
| §5.4 cases | 4 named tools | `results/cases/annotation_behavior_inconsistencies.jsonl` | `category`, `tool_name` | — |

## Invariants worth checking before submission

1. `after_dedup_rows` (318,510) = `cloud.tools` (254,345) + `local.tools` (64,165).
2. `all.annotation_coverage` tiers are nested subsets of 318,510 (all-four 103,804 < at
   least-one 159,789 < 318,510), and `all.tools` equals `cloud.tools + local.tools`.
3. The two dynamic files sum to exactly 7,139 rows and the three readOnlyHint buckets
   sum to 4,656 + 854 + 1,629 = 7,139.
4. `readonly_true_by_pkg_tier` sums to 16,778 and, with `dynamic_unknown` folded into
   the remote stratum, reproduces Table 4 as 30.8 / 46.8 / 22.4.
5. `estimates.all.P_write` in the strict file equals `est_write_units` (240.98) divided
   by `N_units` (92,311) — i.e. 0.26%, printed as 0.3%.
