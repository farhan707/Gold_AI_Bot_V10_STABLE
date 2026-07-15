from datetime import datetime, date
import pytz

PKT = pytz.timezone("Asia/Karachi")

# ── HIGH IMPACT EVENTS ────────────────────────────────────────────────────────
# Keep this list updated. Past events are automatically ignored.
# Times are in PKT (UTC+5).
# ─────────────────────────────────────────────────────────────────────────────

HIGH_IMPACT_EVENTS = [
    # ── June 2026 ─────────────────────────────────────────────────────────────
    {"name": "NFP",          "date": "2026-06-05", "hour": 17, "minute": 30},
    {"name": "FOMC",         "date": "2026-06-17", "hour": 23, "minute":  0},
    {"name": "US CPI",       "date": "2026-06-10", "hour": 17, "minute": 30},
    {"name": "US PPI",       "date": "2026-06-11", "hour": 17, "minute": 30},
    {"name": "FOMC Minutes", "date": "2026-06-03", "hour": 23, "minute":  0},

    # ── July 2026 (add as they are scheduled) ─────────────────────────────────
    {"name": "NFP",          "date": "2026-07-02", "hour": 17, "minute": 30},
    {"name": "US CPI",       "date": "2026-07-15", "hour": 17, "minute": 30},
]


def _parse_event_time(event):
    """Parse an event dict into a timezone-aware PKT datetime."""
    y, m, d = [int(x) for x in event["date"].split("-")]
    naive = datetime(y, m, d, event["hour"], event["minute"])
    return PKT.localize(naive)


def is_news_blocked(block_minutes=60):
    """
    Return blocked=True if the current time is within block_minutes
    of any upcoming high-impact event.

    FIX: Past events are automatically skipped — expired dates no longer
    trigger a permanent block or false negatives.
    """

    now   = datetime.now(PKT)
    today = now.date()

    for event in HIGH_IMPACT_EVENTS:

        event_date = date(
            *[int(x) for x in event["date"].split("-")]
        )

        # Skip events that are more than 1 day in the past
        if event_date < today:
            continue

        event_time = _parse_event_time(event)
        diff_minutes = (event_time - now).total_seconds() / 60

        # Block window: block_minutes before AND 15 minutes after
        if -15 <= diff_minutes <= block_minutes:
            return {
                "blocked":           True,
                "event":             event["name"],
                "minutes_to_event":  round(diff_minutes)
            }

    return {
        "blocked":           False,
        "event":             None,
        "minutes_to_event":  None
    }
