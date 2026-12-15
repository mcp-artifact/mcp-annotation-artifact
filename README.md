# Artifact — Testing What Tools Promise: Measuring the Consistency of MCP Tool Annotations against Observed Behavior

It contains the measurement pipeline, the annotated corpus, the human calibration
labels, the dynamic sandbox logs, and every aggregate number reported in the paper.

**At a glance** (all figures are the ones reported in the paper)

| Item | Value |
|---|---|
| Tool-level records in the unified corpus | 318,510 (254,345 cloud + 64,165 local; 20,314 servers) |
| Tools declaring at least one hint | 159,789 (50.2%) |
| Tools declaring all four hints | 103,804 (32.6%) |
| Dual-labeled calibration set | 520 tools (263 read / 188 write / 69 unclear) |
| Local npm packages scanned for capabilities | 5,073 |
| Tools executed in dynamic sandboxes | 7,139 (≈2,735 packages) |
| **Headline (RQ3)** | readOnlyHint=true still produces **strong side effects in 8.9%** of runs (413/4,656), vs 22.0% for `false` (188/854) and 21.2% for `missing` (345/1,629) |
| Secondary (RQ2) | population write rate: **broad 4.9%** [1.8, 8.6], **strict 0.3%** [0.1, 0.5] |

The two headline families answer different questions and must not be conflated:
8.9% is a **harness-observed** rate over single synthetic invocations in network-isolated
sandboxes (RQ3); 0.3% / 4.9% is a **human-judgment-based, inverse-probability-weighted
population estimate** over declared-read-only tools (RQ2). See `MAIN_RESULTS.md` §5.

## 1. Layout

```
README.md                  this file
PAPER_MAP.md               paper table / figure / claim -> file + field + command
MAIN_RESULTS.md            all reported numbers, and which file produces each
MANIFEST.csv               one row per file: layer, role, size, referencing scripts
ENVIRONMENT.md             how to install: versions, Docker PATH, probe image, Ollama
requirements.txt           Python dependencies (Python 3.12)
reproduce.sh               re-derive the reported tables from the shipped data
code/                      pipeline, grouped by paper stage (see §2)
 01_collect/               registry crawl, remote probing, local npm sandbox probing
 02_annotate/              dataset export, merge/clean, exploration
 03_static/                static rule screen, package capability scan, rule evaluation
 04_human/                 label validation, agreement/adjudication, subtypes, review
 05_dynamic/               dynamic harness, full npm set
   excitation/              supplementary excitation pipeline (§4.5) — NOT used for reported RQ3 rates
 06_analysis/              one-off diagnostics
data/                      raw/ probe/ processed/ dynamic/
data/processed/            annotation_unified_v1.{jsonl,csv} — the cleaned, merged
                           dataset (318,510 tool rows); every analysis starts here
annotations/               annotation sheets, CODEBOOK, agreement report
results/                   tables/ cases/ figures/
logs/                      run logs of the dynamic experiments
multiversion_ann/          multi-version experiment: scripts + sampled package list (§12)
out_multiversion/          multi-version outputs: raw runs + diff summary
```

Files keep their original names: the scripts reference them by name and several write
to the current working directory. Only the location changed.

## 2. Pipeline, mapped to the paper's four stages

| Paper | What it does | Code | Outputs |
|---|---|---|---|
| **Stage 1 — Dataset** (§4.2) | Crawl the registry, resolve the latest version per server, probe remote endpoints over the network, probe npm packages over stdio inside Docker, normalize into one schema | `01_collect/`, `02_annotate/7,10,11` | `data/raw/`, `data/probe/`, `data/processed/annotation_unified_v1.*` |
| **Stage 2 — Static & Human Calibration** (§4.3) | Heuristic screening into RO_A / RO_B / RO_INTERNAL / RO_C plus supplementary buckets; stratified 520-tool sample; dual annotation; agreement and adjudication | `03_static/13`, `04_human/*` | `data/processed/static_screen_rows_v1.jsonl`, `annotations/*` |
| **Stage 3 — Capability Scan** (§4.4) | Download npm tarballs, scan JS/TS sources and dependency manifests, assign each package a capability stratum | `01_collect/14`, `03_static/17` | `data/probe/npm_source_manifest_v1.jsonl`, `data/processed/npm_capability_profile_v1.jsonl` |
| **Stage 4 — Dynamic Testing** (§4.4–4.5) | One fresh network-disabled container per tool, single schema-driven invocation, event oracle over fs/proc/net | `05_dynamic/21,22,23` | `data/dynamic/round2_dynamic_results_v1.jsonl`, `round3_dynamic_results_v1.jsonl` |
| §4.5 Excitation (supplementary) | Seeded workspace, loopback HTTP mock, two-stage argument synthesis, progressive E1/E2/E3 stages | `05_dynamic/excitation/` | `data/dynamic/excitation_*`, `results/tables/excitation_*` |
| §5.5 openWorldHint check | Reuse the same 7,139 baseline logs, stratify network activity by declared openWorldHint | `05_dynamic/excitation/analyze_openworld.py` | `results/tables/openworld_*.json` |

**The 7,139-tool baseline is exactly `round2 + round3`.** The round-1 pilot
(`data/dynamic/dynamic_pilot_results_v1.jsonl`, 245 tools) is harness development and is
**excluded from every reported statistic**. This is verified: the two files sum to
7,139 records with 4,656 / 854 / 1,629 declared-readOnlyHint splits, 4,969 `tool_error`,
1,844 `ok`, and 912 `blocked_by_validation`, matching §5.4 exactly.

## 3. Quick start

**Mode A — verify the reported tables (no network, no Docker, ~2 min).**
```bash
pip install -r requirements.txt
./reproduce.sh tables
```

**Mode B — inspect without running.** `PAPER_MAP.md` maps every table, figure and
numeric claim to a file, a field and (where applicable) a command. `MANIFEST.csv` covers
all 129 data and code files.

**Mode C — full re-collection (not expected of reviewers).** Stages 1–2 need outbound
network to roughly 10k third-party MCP endpoints, plus Docker for the local branch;
credentials for the subset that requires them are supplied as environment variables
(see `auth_config.example.json`). Re-crawling today yields a different population: the
registry has moved on and `data/raw/server_index.json` is a frozen snapshot.

**Environment.** `requirements.txt` lists the Python dependencies plus the full
toolchain as a comment block (Homebrew, Node, uv, Docker, Ollama); versions, the Docker
`PATH` setup and the exact container recipe are in `ENVIRONMENT.md`. Ollama and its model
are optional — see `ENVIRONMENT.md` §5.

## 4. Where each reported number lives

| Paper item | File | Field |
|---|---|---|
| Table 1 (hint definitions) | — | protocol documentation, not data |
| Table 2 (event classes) | `data/dynamic/*_dynamic_results_v1.jsonl` | `flags`, `dynamic_class`, `event_counts` |
| Table 3 coverage: 50.2 / 32.6 / 49.2 / 40.6 / 35.2 / 44.2 | `results/tables/annotation_stats_v1.json` | `all.annotation_coverage`, `all.per_hint.*.declared_rate` |
| readOnlyHint=true conditional share 74.6% | same | `all.per_hint.readOnlyHint.true` ÷ `declared` |
| Table 4 capability strata 30.8 / 46.8 / 22.4 | `results/tables/npm_capability_stats_v1.json` | `readonly_true_by_pkg_tier` (5,176 / 7,848 / 3,754 of 16,778; the 3,754 folds in 188 `dynamic_unknown`) |
| Table 5 strong side effects 8.9 / 22.0 / 21.2 | `data/dynamic/round2+round3_dynamic_results_v1.jsonl` | `flags.fs_substantive ∨ flags.proc_spawn ∨ flags.net_nonget` by `declared.readOnlyHint` |
| Execution outcomes 69.6 / 25.8 / 12.8 | same | `status`, `blocked_by_validation` |
| Event-class totals (no_event 3,968; net_get 1,870; net_nonget 621; proc_spawn 261; fs_substantive 64) | same | `dynamic_class` |
| Table 6 openWorld 49.3 / 9.4 / 32.8 | `results/tables/openworld_baseline.json` | `openWorldHint_counts`, `with_network_counts` |
| Human agreement κ 0.60 / 0.77 / 0.70 / 0.19 | `annotations/agreement_report_v1.json` | `read_or_write_3class`, `read_or_write_binary`, `deletes_or_overwrites`, `reaches_external` |
| Consensus composition 263 / 188 / 69 | `annotations/human_labels_consensus_v1.csv` | `read_or_write` column |
| Broad write rate 4.9% [1.8, 8.6] | `results/tables/rule_evaluation_v1_recoded.json` | `estimates.all.P_write` |
| Strict write rate 0.3% [0.1, 0.5] | `results/tables/rule_evaluation_v1_strict_recoded.json` | `estimates.all.P_write`, `est_write_units` |
| Rule precision ≈29%, recall 17.4% (§5.2) | `results/tables/rule_evaluation_v1_recoded.json` | `estimates.all.precision_AB_decided` (0.291), `recall_AB` (0.174) |
| Excitation E1/E2/E3 (§5.6) | `results/tables/excitation_vs_baseline_compare.json`, `data/dynamic/excitation_validation_173.json`, `excitation_still_blocked_80.json` | see `MAIN_RESULTS.md` §6 |
| Qualitative cases (§5.4) | `results/cases/annotation_behavior_inconsistencies.jsonl`, `qualitative_sample_30.md` | `category` |

## 5. Using the unified dataset directly

`data/processed/annotation_unified_v1.csv` (57 MB) and `.jsonl` (607 MB, same content)
**are the cleaned, merged dataset** of this paper: 318,510 tool rows from the remote and
local branches, one row per tool as listed by its server, with the four declared hints
flattened into columns. Every later stage reads this file, and the Table 3 coverage numbers come
directly out of its columns.

**Scope and versioning.** The remote branch is at exactly one version per server — the
newest one chosen in Stage 1; we verified that **0 of 15,371** cloud servers carry more
than one `server_version` (73 publish no version at all, and are left empty rather than
guessed). The local npm branch covers 4,943 packages, of which **141 appear with 2–3
versions** (138 with two, 3 with three) because separate registry entries declared
different package versions and each was probed on its own; they are kept, since they are
different code. Duplicate listings are collapsed at the **unit** level instead (§6),
which is why 318,510 rows become 210,201 units.

**Columns (18).**

| Column | Meaning |
|---|---|
| `source` | `cloud` (remote endpoint, probed over the network) or `local` (npm package, probed inside a container) |
| `server_id` | cloud: endpoint URL; local: `npm:<package>` |
| `server_name` | server name as published in the registry |
| `server_version` | the version whose `tools/list` produced these rows; empty when the registry publishes none |
| `package_registry` | `npm` on the local branch, empty on the cloud branch |
| `package_identifier`, `package_version` | resolved npm package, and the version actually installed |
| `repository` | source repository URL when the registry lists one (245,886 rows) |
| `tool_name`, `title` | tool identifier and display title |
| `readOnlyHint` | `True` / `False` / empty when omitted |
| `destructiveHint`, `idempotentHint`, `openWorldHint` | the same three-valued encoding |
| `declared_hint_count` | how many of the four hints the author declared, 0–4 |
| `conflict_readonly_destructive` | `readOnlyHint=true` together with `destructiveHint=true` (39 rows) |
| `suspicious_readonly_not_idempotent` | `readOnlyHint=true` together with `idempotentHint=false` (2,365 rows) |
| `tool_fingerprint` | hash of the tool definition, used for host-aware deduplication |

**Loading it.**

```python
import pandas as pd
df = pd.read_csv("data/processed/annotation_unified_v1.csv",
                 keep_default_na=False, na_values=[""])   # hints are True / False / ""
cloud = df[df.source == "cloud"]      # 254,345 rows
local = df[df.source == "local"]      #  64,165 rows
```

Keep the empty strings. `""` means the author omitted the hint, which is not the same as
`False` and changes the Table 3 denominators. For the 607 MB jsonl, stream it line by
line with `json.loads` if memory is tight. To rebuild both files from the two upstream
probe datasets, rerun `code/02_annotate/11_merge_clean_annotations.py --help`.

**How to obtain it.** The dataset ships inside this artifact under `data/processed/`, and
reviewers reach it through the same link as everything else — no separate download host is
needed, and the submission stays double-blind. The CSV is small enough for a hosted
artifact service to serve directly; only the jsonl benefits from object storage. After
acceptance we will mirror this directory to a citable archive (Zenodo DOI) and add the DOI
here; until then, cite the artifact link printed in the paper.

If the tree you downloaded came through a host that caps single files at 8 MB, the CSV is
also shipped as parts under `data/processed/split/` (rebuild with `./reassemble.sh`), and
`MIRROR.md` lists the few large raw snapshots that such a host cannot serve.

## 6. Population, units and weights — why several counts coexist

Three different counts appear across the paper and the artifact, and all three are
correct in their own frame:

| Count | Value | Meaning |
|---|---|---|
| Raw tool-level records | 318,510 | every tool row after exact dedup (36 rows removed from 318,546) |
| Deduplicated units | 210,201 | host-aware collapsing so one logical tool is not counted once per duplicate endpoint |
| Estimator population | 92,311 | the units that fall in the four screening buckets RO_A + RO_B + RO_INTERNAL + RO_C; this is `N_units` in `rule_evaluation_*.json` |

All RQ2 estimates use inverse-probability weights derived from the bucket sizes in
`static_screen_stats_v1.json` (`tiers.*.unit_level`) and a stratified bootstrap
(`--boot 2000`, `--seed 20260101`).

## 7. Criterion: broad vs strict, and why five files exist

Five variants of the same estimator are shipped; **the paper reports exactly two of
them**: broad 4.9% and strict 0.3%. The strict criterion counts only core data mutations
and external actions (`data`, `action`); the broad criterion additionally counts artifact
generation, data transfer, caching, authentication and billing. `MAIN_RESULTS.md` §5
lists all five variants and marks the one retracted criterion that must not be cited.

## 8. What is deliberately not shipped

- `.venv`, `.venv312`, `__pycache__` — environment, not artifact.
- `npm_sources/` (1.4 GB, 5,073 third-party packages) — **cannot be redistributed**;
  licenses vary per package. `npm_source_manifest_v1.jsonl` pins the exact versions and
  integrity hashes, and `14_fetch_npm_sources.py` rebuilds the corpus byte-identically
  without executing package code.
- Credentials. `auth_config.json` maps a server to the *name* of an environment variable
  and never contained a token; `auth_config.example.json` is an empty template.

## 9. Ethics and safety

- Collection never executed third-party code: `9_batch_probe_local.py` installs with
  `--ignore-scripts` inside Docker, and `14_fetch_npm_sources.py` only reads tarballs.
- Remote probing was read-only (`initialize` + `tools/list`); no tool was invoked on a
  third-party server during collection. Tool invocation happens only in the local
  sandbox.
- Each dynamic run gets a fresh container: no network, read-only root, non-root, no
  privileges, only `/work` (tmpfs with seeded fixture files) and `/tmp` writable.
  `dynamic_hook.js` records events; `strong` is defined exactly as in Eq. (1) of the
  paper.

## 10. Limitations that affect reproduction

- **Harness-observed rates are not production mutation rates.** 8.9% comes from single
  synthetic invocations under network isolation and withheld credentials; the paper says
  this explicitly and this artifact must not be read as contradicting it.
- 912 runs (12.8%) are blocked by schema validation, so their absence of side effects is
  not evidence of read-only behavior.
- After the E3 stage, 66 tools remain blocked by validation; 40 of them (60.6%) are
  Category A (missing credentials/keys/gateways), 16 Category B (argument/schema), 10
  Category C (operational prerequisites). The paper reports these as deployment
  boundaries, not annotation defects.
- `reaches_external` agreement is only κ=0.19 and the paper excludes it from primary
  claims; the artifact keeps the column for transparency.
- 5,073 packages are scanned as *capability context*; capability does not imply that the
  code path is reachable from any given tool.

## 11. Before you upload (author checklist)

- [ ] Fill in `CITATION.cff` and add a code license plus a data license statement.
- [ ] **Two-tier upload.** The full artifact is 2.8 GB and stays on local storage or a
      DOI archive. What the anonymous mirror serves is the 8 MB-per-file subset: the 19
      files above are dropped and two files are split into parts (see `MIRROR.md` §2–3).
      That leaves `code/ + annotations/ + results/ + logs/ + docs/ + multiversion_ann/ +
      out_multiversion/` inside the cap and is enough to re-derive every reported number
      except the ones that need the full collection (Stage 1–2).
- [ ] Strip `.git` history before pushing (author emails leak identity).
- [ ] Scan `logs/` and `qualitative_sample_30.md` for local paths and hostnames.

## 12. Multi-version follow-up experiment

A second, smaller experiment asks a different question: does the same tool keep its
declared hints across releases?

**Setup.** 30 npm packages were drawn from the local probe pool on two criteria — the
probes had already returned non-empty annotations, and the package publishes at least
three versions. Versions were resolved with `npm view`. For each (package, version) the
pipeline builds a fresh image, sends `initialize` and `tools/list`, then calls at most
three tools, using the same sandbox as Stage 4. **88 runs** succeeded: 29 packages yielded
two or more usable versions, one only a single version.

**What is compared.** A tool present in two versions of the same package forms one
**tool-version pair**; there are **2,404**. Each pair is compared on the interface (hash of
`inputSchema`), on the four hints, and — where a call was made — on the observed event
class.

| Comparison | Pairs | Share |
|---|---|---|
| interface same, hints same | 1,769 | 73.6% |
| interface same, hints **changed** | 255 | 10.6% |
| interface changed, hints same | 138 | 5.7% |
| interface changed, hints changed | 242 | 10.1% |
| **total** | **2,404** | |

Read the margins, not the diagonal: 380 pairs (15.8%) changed their interface and 497
(20.7%) changed at least one hint, but the two groups overlap only partly. **255 pairs
changed a hint while the callable interface stayed byte-identical** — the author revised
what the tool promises without changing what it accepts. The opposite, a new interface
carrying the old hints, occurs 138 times.

The dynamic side is thinner: 89 pairs had a call in both versions. 73 behaved identically,
13 changed a hint while behaviour stayed the same, and 3 changed behaviour.

**Files.** `multiversion_ann/` holds the three scripts (`01_sample_packages`,
`02_run_list_and_dynamic`, `03_diff_versions`) and `sample_packages_v1.json`;
`out_multiversion/` holds `multiversion_runs_v1.jsonl` (raw) and
`multiversion_diff_summary.json` (all numbers above). Where a host caps a single file at
8 MB, the runs file also ships as two `part-` pieces — `03_diff_versions.py` accepts either
form, so no manual step is needed.

**What it does not show.** The 30 packages were selected for having annotations and
several versions, not sampled at random. The rates above describe this sample; they cannot
be extrapolated to the 4,943-package local pool.

