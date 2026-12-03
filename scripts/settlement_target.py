"""Pure Beijing calendar policy for default settlement issue selection."""
from datetime import datetime, timedelta, timezone

BEIJING = timezone(timedelta(hours=8))

def latest_eligible_issue(now):
    if now.tzinfo is None:
        raise ValueError("timezone-aware clock required")
    local = now.astimezone(BEIJING)
    if (local.hour, local.minute) < (21, 40):
        local -= timedelta(days=1)
    return f"{local.year}{local.timetuple().tm_yday:03d}"

if __name__ == "__main__":
    print(latest_eligible_issue(datetime.now(timezone.utc)))
