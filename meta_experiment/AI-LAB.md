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
settler. The input cutoff is Beijing 20:40, and the experiment accepts answers only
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
