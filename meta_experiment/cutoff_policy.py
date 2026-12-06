"""Prospective per-issue cutoff; the archived history keeps its original cutoff."""

FIRST_EARLY_ISSUE = 2026341  # 2026-12-07, Asia/Shanghai


def prospective_minute(issue):
    return 30 if int(issue) >= FIRST_EARLY_ISSUE else 40
