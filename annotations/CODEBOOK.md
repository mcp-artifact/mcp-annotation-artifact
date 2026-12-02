# Codebook — human annotation of tool side effects

The human labels are the ground truth for the RQ2 estimates, so the coding rules must be
explicit. The vocabulary below is enforced by `code/04_human/15_check_labels.py`; the
sheets in `annotations/` use exactly these columns and values.

## Sample and sheets

The calibration set is the **520-tool stratified sample** described in §4.3 of the
paper, drawn from the four screening buckets and the supplementary buckets, with a cap
of five tools per host. Two annotators labeled it independently, blind to the answer
key. Consensus: **263 read / 188 write / 69 unclear** (374 decided).

| File | Role |
|---|---|
| `static_review_labeling_v1_a.csv` | annotator A, independent |
| `static_review_labeling_v1_b.csv` | annotator B, independent |
| `static_review_key_v1.csv` | answer key (`sample_id` → stratum, rule bucket). **Never shown to annotators.** |
| `adjudication_sheet_v1.csv` | disagreements, both annotators' labels side by side |
| `human_labels_consensus_v1.csv` | final consensus used by all downstream steps |
| `other_review_sheet_v1.csv` | second pass over rows labeled `other` |
| `read_audit_sheet_v1.csv` + `read_audit_key_v1.csv` | blind re-audit of the read side |
| `write_subtype_sheet_v1.csv` | subtype for rows labeled `write` |

## Screening buckets (which rule put a tool in the sample)

Tools declaring `readOnlyHint=true` are partitioned by the static heuristics of §4.3;
the bucket determines the stratum weight used by every estimate.

| Bucket | Definition |
|---|---|
| `RO_A` | high suspicion: explicit write cues in both name and description, command-execution parameters, or paired path + content parameters |
| `RO_B` | medium suspicion: write-oriented cue in either name or description, or ambiguous action verbs such as run/start |
| `RO_INTERNAL` | internal logical conflict among the declared hints |
| `RO_C` | matches none of the rules above (control group) |
| supplementary buckets | cross-hint tensions used only for sampling enrichment, excluded from the ratio estimates: `destructive_false_but_delete_like`, `destructive_true_but_read_like`, `ro_false_read_like`, `open_false_but_url_param` |

## Columns

| Column | Allowed values | Rule |
|---|---|---|
| `read_or_write` | `read` / `write` / `unclear` | Primary judgment: does invoking this tool change state outside the model's context? |
| `deletes_or_overwrites` | `yes` / `no` / `unclear`, **blank for `read`** | Only meaningful when `read_or_write = write`. Blank for `read`; recommended blank for `unclear`. |
| `reaches_external` | `yes` / `no` / `unclear` | Required whenever `read_or_write` is filled. Does the call reach a system outside the local process (third-party API, remote DB, message channel)? |

Validator constraints (hard errors): a `read` row with a non-empty
`deletes_or_overwrites`; a `write` row with an empty `deletes_or_overwrites`; any
value outside the allowed set; any row with `read_or_write` filled but
`reaches_external` empty.

**`reaches_external` is reported but not used for primary claims.** Agreement on this
dimension is only κ = 0.19, and the paper says so explicitly; the column is shipped for
transparency, not as evidence.

## What counts as a write — broad vs strict

The label comes from the tool's declared name, description, input schema and, where
available, its source — never from the tool name alone. Tool names are systematically
misleading in this ecosystem; that is the finding, not a nuisance.

A `write` is assigned under the **broad** criterion whenever the invocation produces any
side effect outside the model's context. Each write is then given one primary subtype
(`write_subtype_sheet_v1.csv`, first match wins in the order below). The **strict**
criterion used for the paper's headline rate counts only `data` and `action`:

| Subtype | Meaning | Strict? |
|---|---|---|
| `data` | creates, modifies or deletes user or business data | **yes** |
| `action` | triggers an external action: send, email, order, deploy, execute | **yes** |
| `artifact` | produces an externally consumed artifact (file, report, image) without changing existing data | broad only |
| `transfer` | primary effect is handing data to a third party | broad only |
| `cache` | refreshes a cache, snapshot or index | broad only |
| `auth` | establishes or refreshes a session, login or token | broad only |
| `billing` | primary effect is consuming billing or quota | broad only |
| `other` | none of the above; reason recorded in `notes` and reported separately | separate |

Consequence: the write rate depends on the criterion. The paper reports broad **4.9%**
and strict **0.3%**, and uses the remaining variants only as sensitivity bounds
(`MAIN_RESULTS.md` §5). Never mix two criteria inside one table.

## `unclear`

Use `unclear` when the description and schema do not determine behaviour and no source
was available — not when the tool "sounds dangerous". `unclear` is never silently
converted into `write`; the original criterion that did so is retracted.

## Agreement and adjudication

1. Both annotators label independently; neither sees the answer key.
2. `16_agreement_adjudication.py --a A.csv --b B.csv` reports Cohen's κ and emits the
   adjudication sheet. This step deliberately does not read the answer key, so
   adjudication stays blind to stratum.
3. Both annotators discuss only the rows in the adjudication sheet, fill the `final_*`
   columns, then run `--finalize` to emit the consensus file.
4. `other_review_sheet_v1.csv` and `read_audit_sheet_v1.csv` are second-pass checks
   added after the first consensus revealed name-driven bias; their corrections are
   applied downstream and are **not** retro-fitted into the reported κ.

Reported agreement: κ = 0.60 three-way (74.4%), 0.77 binary (88.5%, n = 374), 0.70
`deletes_or_overwrites` (n = 162).
