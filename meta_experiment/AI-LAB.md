# META AI Lab — independent research only

This branch adds a local Codex analysis experiment. It does not change the live META policy, collection, settlement, D1, ledger UI or any production journal. No cron, no API key login, and no automatic paid calls.

## Local usage

Use a separate clean checkout of this branch, with Python 3.12 and an already authenticated Codex CLI. Use a dedicated isolated account/environment: the CLI read-only sandbox protects against writes but is not a comprehensive confidentiality boundary. Do not mount production credentials or the original historical archive into the advisor execution environment when conducting a strict blind test. The script uses a temporary working directory and anonymized inputs; it cannot guarantee against all retrospective leakage or model memorization.

```sh
python meta_experiment/ai_lab.py selftest
python meta_experiment/ai_lab.py prepare --out ../meta-ai-research-001 --count 100
python meta_experiment/ai_lab.py score --out ../meta-ai-research-001
# Only after checking Codex authentication/billing and available quota:
python meta_experiment/ai_lab.py infer --out ../meta-ai-research-001 --limit 1
python meta_experiment/ai_lab.py score --out ../meta-ai-research-001
```

The historical experiment uses the repository's existing timestamp-screened bootstrap archive, not newly generated historical predictions. Every case contains only earlier observations and the model outputs for that case. It hides actual date and outcome, and permutes zodiac symbols per case. The evaluation control file is outside the advisor working directory. Do not provide control.json to the advisor. No author's raw archive or private ledger is provided.

A is an independent single-model direction selection. B is a freely selected six-symbol group, not restricted to the original candidate formula. The original deterministic dual-track baseline runs on the matched archived cases. Reports distinguish actual CLI answers from missing answers, include the matched baseline, Wilson interval, paired wins/losses and nominal one-sided binomial p-value versus a uniformly sampled six-of-twelve set (50% expected coverage). These retrospective statistics are exploratory, not evidence of a guaranteed predictive edge. Pre-register the method and assess on independent future cases before considering promotion.

The default inference batch is one explicit CLI call; no calls happen during preparation, scoring or CI. Local CLI auth may use subscription or API billing depending on the installed configuration; verify it before invoking. No API key or plan is changed by this lab.

The historical and prospective experiments are separate. The prospective adapter below requires a trusted coordinator and persistent independent storage before activation.

## Phone / Codex Cloud (manual, isolated handoff)

Codex Cloud itself is the research analyst, not a nested CLI call. Publish a dedicated
cloud environment in the Codex web interface. Do not attach this repository, any
repository containing historical outcomes, GitHub/ledger credentials, connectors,
or external search tools. Disable network access. If the account cannot create an
environment with these restrictions, stop rather than run a contaminated blind test.

The PR-only offline CI generates two distinct short-lived artifacts:
- `meta-ai-cloud-request`: only request.json; download/extract on the phone and
  attach this file to a new isolated Codex Cloud task. Follow its instruction and
  return the JSON response. No CLI login or API key is embedded.
- `meta-ai-cloud-evaluator`: trusted evaluator state, including the hidden outcome.
  Never give this artifact, CI logs, the repository, or its URL to the analyst.
  The artifacts share repository access controls; artifact separation is NOT an
  access-control boundary. Use a new isolated analyst environment with no repo access.

For independent scoring, use a separate trusted environment (not the analyst)
with this branch checked out and the extracted evaluator directory:
```sh
python meta_experiment/ai_lab.py cloud-export --out /tmp/evaluator --packet /tmp/request.json
python meta_experiment/ai_lab.py cloud-import --out /tmp/evaluator --packet /tmp/response.json --task-ref "<cloud task ID or URL>"
python meta_experiment/ai_lab.py score --out /tmp/evaluator --source codex-cloud-imported
```
The first command is unnecessary when using the exported CI request.
The import validates the input hash and answer schema, refuses overwrite, and
keeps manually imported responses separate from CLI results. A task reference is
operator-supplied; it does not establish genuine Codex provenance. Verify the task
receipt and isolation manually. Synthetic CI tests are not real model inference.
This is a manual phone-compatible pilot, not unattended dispatch or live integration.

## Prospective daily research (coordinator only; not scheduled)

`ai_daily.py` accepts the existing schema-2 official snapshot from a trusted read-only
source checkout. It does not run the production collector, predictor, advisor or
settler. The input cutoff is Beijing 20:30 from issue 2026341; earlier stored issues retain Beijing 20:40, and the experiment accepts answers only
before 21:20. Settlement requires a confirmed unified receipt and time >=21:30.
These are research acceptance gates, not changes to production or collection.
The coordinator must verify the authoritative draw schedule and stop if earlier
than the research gates, confirm no draw before accepting, and pin the source
checkout to an observed main revision. Do not use retrospective data as prospective.

Use a trusted separate checkout or staged source directory, and a durable private
store outside both the source and lab code checkouts. Example commands:
```sh
python meta_experiment/ai_daily.py prepare --source /data/main --store /data/lab --issue YYYYNNN > /tmp/request.json
python meta_experiment/ai_daily.py reserve --store /data/lab --issue YYYYNNN
# Only after successful reserve, submit request.json to Codex once.
python meta_experiment/ai_daily.py bind-task --store /data/lab --issue YYYYNNN --receipt /tmp/dispatch-receipt.json
python meta_experiment/ai_daily.py accept --store /data/lab --issue YYYYNNN --response /tmp/response.json --receipt /tmp/task-receipt.json
python meta_experiment/ai_daily.py settle --store /data/lab --issue YYYYNNN --receipt /data/main/site/data/settlement/issues/YYYYNNN.json
python meta_experiment/ai_daily.py report --store /data/lab
```
Only the prepare stdout (anonymous request JSON) goes to a fresh META-AI-LAB
environment. Never transfer the store, source repo, logs, or settlement receipt.
The task receipt is a coordinator-observed object with task_id (UUID), environment,
status (completed), started_at and completed_at (timezone-aware ISO-8601).
Do not invent missing receipt fields. No fallback inference. A completed task
must return the same input SHA-256 and valid answer schema.

Coordinator retry policy: poll the existing task ID; do not launch duplicate tasks
after an uncertain dispatch. The reserve command grants a single submission slot; bind-task persists the observed task ID, environment and started_at before polling. An unresolved reservation must be reconciled manually or missed; never guess a task ID. If the window closes, mark missed and never backfill the answer. A local
record and caller-supplied timestamps are not independent proof of pre-draw
publication. Before counting as verified prospective research, persist the
accepted record with independently verifiable server timestamp prior to the gate.
This code currently marks all answers coordinator-attested, not independently
authenticated; the local dispatch ledger requires durable external storage, and external timestamp validation and actual scheduled execution are still to be commissioned.
Reports show pending cases, counts, rolling rates, paired baseline and uncertainty.
CI tests only synthetic data, with no calls or credentials. Never merge for
production merely because the offline test passes.

### Durable service evidence and commissioning

Use a private owner-only coordinator archive, with one issue page and a separate
monotonic reservation block. Never share its state, symbol mapping, task evidence
or archive links with the analyst. On every deployment, verify the archive owner
and absence of inherited or direct sharing. No archive data is committed to Git.

1. Pin the lab source, observe the upstream revision, and stage the target
   frozen snapshot and only earlier history. Check the official draw schedule
   and the target's draw-closed status before preparing and before accepting.
   Run `ai_daily.py prepare` and archive the prepared bundle before dispatch.
   Do not move the issue-specific source cutoff when collection finishes late. Omit unavailable current-issue models and note the missing inputs in the Chinese report.
2. Reserve the issue with a service-side compare-and-set on the coordinator
   block using a fresh revision or block hash. Verify the winner and reserve
   locally before sending. One accepted reservation per issue. Preserve it if
   dispatch is uncertain; reconcile the exact task instead of starting another.
3. Launch a new repository-free META-AI-LAB task with no parent history. Send
   only the anonymous request and local analysis instructions. Record the
   platform task and turn IDs and service timestamps. Archive the bound bundle.
4. Read the actual completed turn and run `ai_daily.py accept`. Commit a block
   containing the accepted bundle before 21:20 Beijing time. Read it back and
   match the exact block, hash and revision to the Pages API change event.
   Require the event's server `committed_at` before 21:20, not the client clock,
   Git author date, or analyst's claimed time. Preserve the normalized proof;
   `ai_daily_evidence.py attest` validates the binding and time window.
5. In a later wake, restore the exact accepted bundle, re-read its server proof,
   and use only a draw-confirmed matching official receipt. Run
   `ai_daily_evidence.py settle` and archive its verified score. The `report`
   action of that adapter includes only these scored prospective records.
   Pending official receipts must be retried without rerunning inference.
   Late or missing acceptance remains a missed issue; never backfill it.

The archive adapter takes `pack --phase prepared|bound|accepted`, `restore
--bundle`, `attest --proof` and `settle --proof --receipt`, with `--store`
outside the checkout and an explicit `--issue`. The normalized proof includes
`page_id`, `block_id`, `block_hash`, `sequence`, `update_id`, `committed_at`,
`bundle_sha256` and `accept_sha256`. It is not a portable signature: authenticate
it against the owner-only Pages API on every reconstruction, and require exact
read-back of the bundle. A local JSON supplied by an operator is not independent
proof. Run `python3 meta_experiment/ai_daily.py selftest` before commissioning.
Do not enable a recurring task until a real new issue has passed every stage.
