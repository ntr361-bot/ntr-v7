# META v2
A: one of 22 single-model directional candidates. B: independently chooses among multi-model directional or mixed candidates. Existing frozen and settled records are immutable; no backfill. Legacy top6 aliases B for old readers. Dual statistics exclude v1. Research --dual is deterministic historical replay, not live Codex backtesting.

Live Codex CLI is optional and opt-in: GitHub Actions variable META_CODEX_ENABLED=true, secret OPENAI_API_KEY, optional variable META_CODEX_MODEL. API usage may be billed separately from ChatGPT. No secret values are committed. CLI operates in an isolated temporary directory with only pre-cutoff model statistics, validated candidate lists and no outcome; timeout, invalid output or missing credentials falls back to independent algorithmic tracks. Status is recorded in codex.state; never label fallback as AI. Test workflow uses no API credits. No changes to D1, formal V7 or forum workflows.

## Legacy retirement
2026334 was the last legacy issue. Its verified prediction and settlement are retained read-only. Active META requires schema_version=2 and both tracks from 2026335; legacy META is excluded from active settlement, current display and all new META performance counts. Historic official-model observations remain usable for the shared candidate scoring engine.
