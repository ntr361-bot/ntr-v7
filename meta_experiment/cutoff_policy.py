"""Prospective per-issue cutoff; the archived history keeps its original cutoff."""

FIRST_EARLY_ISSUE = 2026341  # 2026-12-07, Asia/Shanghai


def prospective_minute(issue):
    return 30 if int(issue) >= FIRST_EARLY_ISSUE else 40


# 340/341 and earlier archives retain the exact historical cutoff contract.
FIRST_ACTUAL_START_ISSUE = 2026342
ACTUAL_START_MODE = "at-start-v1"
