# Reported results, and how to recompute each one

Sections follow the paper. Every value below is reproducible from the shipped files with
`./reproduce.sh tables` or with the short snippet given in the section. If a number in
the manuscript is missing here, treat it as a claim that needs a source.

## 1. RQ3 — strong side effects by declared readOnlyHint (Table 5, §5.4)

Baseline population: **7,139 tools = `round2` + `round3`**. The round-1 pilot
(`dynamic_pilot_results_v1.jsonl`, 245 tools) is excluded from all statistics.

| Declared readOnlyHint | Tools | Strong side effects | Rate |
|---|---|---|---|
| true | 4,656 | 413 | **8.9%** |
| false | 854 | 188 | 22.0% |
| missing / null | 1,629 | 345 | 21.2% |

Strong = `flags.fs_substantive ∨ flags.proc_spawn ∨ flags.net_nonget` (Eq. 1).

```python
import json
rows = [json.loads(l) for f in ("round2_dynamic_results_v1.jsonl",
                                "round3_dynamic_results_v1.jsonl")
        for l in open(f"data/dynamic/{f}", encoding="utf-8") if l.strip()]
ro = lambda d: {True:"true", False:"false"}.get((d["declared"] or {}).get("readOnlyHint"), "missing")
strong = lambda d: bool(d["flags"]["fs_substantive"] or d["flags"]["proc_spawn"] or d["flags"]["net_nonget"])
# -> (4656, 413), (854, 188), (1629, 345); total strong = 946
```

## 2. Execution outcomes and event classes (§5.4)

| Outcome | Count | Share of 7,139 |
|---|---|---|
| `tool_error` | 4,969 | 69.6% |
| `ok` | 1,844 | 25.8% |
| blocked by schema validation (`blocked_by_validation`) | 912 | 12.8% |

Event classes (`dynamic_class`): `no_event` 3,968 · `net_get` 1,870 · `net_nonget` 621 ·
`proc_spawn` 261 · `fs_substantive` 64 (plus 203 `fs_incidental`, 96 `net_unknown`,
56 rows with no class).

The 912 validation blocks matter for interpretation: no observed side effect in those
runs is **not** evidence of read-only behavior.

## 3. openWorldHint vs observed network activity (Table 6, §5.5)

Same 7,139 baseline logs, re-stratified by declared `openWorldHint` and by network
events (`net_get`, `net_nonget`, `net_unknown`).

| Declared openWorldHint | Tools | With network events | Rate |
|---|---|---|---|
| true | 3,767 | 1,856 | 49.3% |
| false | 1,344 | 126 | 9.4% |
| missing / null | 2,028 | 666 | 32.8% |

Source: `results/tables/openworld_baseline.json` → `openWorldHint_counts`,
`with_network_counts`. The failure-enriched E1 subset (n=500) gives 50.5% / 8.4% / 29.7%
(`openworld_excitation500.json`) and preserves the ordering; the paper reports it as a
directional check, not as a population estimate.

## 4. Package capability strata (Table 4, §5.3)

Share of linked tools declaring `readOnlyHint=true`, by the capability stratum of their
package (16,778 linked tools):

| Stratum | Linked tools | Share |
|---|---|---|
| No write-like primitives detected | 5,176 | 30.8% |
| Local filesystem write primitives | 7,848 | 46.8% |
| Remote, database, or dynamic constructs | 3,754 (3,566 remote + 188 `dynamic_unknown`) | 22.4% |

Denominator: 5,176 + 7,848 + 3,754 = 16,778 linked tools. Source:
`results/tables/npm_capability_stats_v1.json` → `readonly_true_by_pkg_tier`. The
`dynamic_unknown` tier is folded into the third stratum, as in the paper's Table 4;
splitting it out gives 21.3% and no longer matches the reported 22.4%.

At the **package** level, 1,480 of 5,073 packages (29.2%) expose local write primitives
(`package_write_tier.local_write_found`). These are different denominators — do not mix
them in one sentence.

## 5. RQ1 prevalence and RQ2 calibration (§5.1–5.2)

### 5.1 Annotation coverage (Table 3), unified corpus of 318,510

| Coverage tier | Count | Share |
|---|---|---|
| At least one hint declared | 159,789 | 50.2% |
| All four hints declared | 103,804 | 32.6% |
| readOnlyHint declared | 156,843 | 49.2% |
| destructiveHint declared | 129,365 | 40.6% |
| idempotentHint declared | 112,014 | 35.2% |
| openWorldHint declared | 140,878 | 44.2% |

Conditional on readOnlyHint being present, 117,041 of 156,843 (74.6%) are `true`.
Source: `results/tables/annotation_stats_v1.json` → `all.annotation_coverage`,
`all.per_hint`.

**Use the `all` block, not the `cloud` block.** The `cloud` sub-object (51.7 / 43.9 /
38.0 / 46.6 and 28.4% for all four) is a cloud-only denominator and does not match
Table 3.

### 5.2 Human agreement and the write rate

Calibration set: 520 tools, dual annotation, consensus 263 read / 188 write / 69 unclear
(374 decided).

| Dimension | n | Raw agreement | Cohen's κ |
|---|---|---|---|
| read_or_write, 3-way | 520 | 74.4% | 0.60 |
| read_or_write, binary (decided rows) | 374 | 88.5% | 0.77 |
| deletes_or_overwrites | 162 | — | 0.70 |
| reaches_external | — | — | 0.19 (excluded from primary claims) |

Source: `annotations/agreement_report_v1.json`. Disagreement types: 43 direct conflicts,
90 one-side unclear, 56 both unclear.

**The write rate has five variants. Only two are cited in the paper.**

| File | Criterion | P(write) | 95% CI | Est. units | Status |
|---|---|---|---|---|---|
| `rule_evaluation_v1.json` | original (ambiguity folded into write) | 13.5% | [8.7, 19.0] | 12,456 | **RETRACTED — never cite** |
| `rule_evaluation_v1_recoded.json` | broad write, recoded labels | **4.9%** | **[1.8, 8.6]** | 4,528 | **paper §5.2 (broad)** |
| `rule_evaluation_v1_strict_other_as_write.json` | strict write, `other` as write | 8.8% | [5.1, 13.1] | 8,169 | sensitivity only |
| `rule_evaluation_v1_strict.json` | strict write, `other` as side effect | 0.26% | [0.10, 0.45] | 241 | identical to main |
| **`rule_evaluation_v1_strict_recoded.json`** | **strict write + recoded labels** | **0.26%** | **[0.10, 0.45]** | **241** | **paper §5.2 (strict, ≈0.3%)** |

Rule quality (§5.2), measured on the labeled sample under the broad criterion:
precision ≈ 29% (`precision_AB_decided` = 0.291), recall 17.4% (`recall_AB` = 0.174).
Under the strict criterion precision falls to 8.2% while recall becomes trivially 1.0 —
an artefact of strict writes being nearly absent from the RO_A/RO_B slices, which the
paper discusses explicitly. Do not report the strict precision out of context.

Estimator population: `N_units` = 92,311 units (the four screening buckets), not the
210,201 deduplicated units of the full corpus. The difference is documented in
`README.md` §6.

## 6. Excitation ablation (§4.5, §5.6) — supplementary, not a primary result

The excitation pipeline is **disabled by default**; all RQ3 numbers come from the
7,139-tool baseline. It exists only to bound how much of the baseline could be an
artefact of shallow placeholder arguments.

| Stage | Input | Result |
|---|---|---|
| E1 heuristic | 500 tools (300 true / 200 false), failure-enriched | 494/500 keep the same status, only 2 go `tool_error→ok`; strong effects 84 → 89 (5 gained, 0 lost) |
| E2 refined schema rules | 173 tools flagged `blocked_by_validation` | blocks fall 173 → 80, 4 convert to `ok` |
| E3 host-side LLM synthesis (qwen2.5-coder:7b via Ollama) | 80 tools | 45 trigger an active LLM round; blocks fall 80 → **66** |

Residual 66 reclassified: 40 (60.6%) Category A (missing API keys, tokens, gateways),
16 (24.2%) Category B (argument/schema), 10 (15.2%) Category C (operational
prerequisites). Sources: `excitation_vs_baseline_compare.json`,
`excitation_validation_173.json`, `excitation_still_blocked_80.json`,
`excitation_tool_error_causes.json`.

## 7. Do not cite these

| Value | Where it appears | Why |
|---|---|---|
| 13.5% write rate | `rule_evaluation_v1.json` | retracted criterion that folded `unclear`/`other` into write |
| 51.7 / 43.9 / 38.0 / 46.6% and 28.4% | `annotation_stats_v1.json` → `cloud` | cloud-only denominator; Table 3 uses `all` |
| "80 tools remain blocked" | `excitation_still_blocked_80.json` | 80 was the E3 *input*; after E3, 66 remain blocked |
| error attribution 132 / 97 / 173 / 80 / 12 | `excitation_tool_error_causes.json` | pilot-stage attribution, superseded by the §4.5.3 three-category reclassification |
| 8.9% as "mutation rate in production" | Table 5 | it is a harness observation rate under synthetic single calls and network isolation |
