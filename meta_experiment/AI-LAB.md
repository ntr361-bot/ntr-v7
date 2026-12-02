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

The current stage is historical research only. A future prospective, cutoff-pinned data adapter and independent experiment archive must be reviewed before daily scheduling or production integration.
