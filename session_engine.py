from datetime import datetime
import pytz

PKT = pytz.timezone("Asia/Karachi")

# ── CONFIG ────────────────────────────────────────────────────────────────────
# Set True on a demo account to allow Asian session trades for testing.
# MUST be False on a live account.
DEMO_STRESS_MODE = False
# ─────────────────────────────────────────────────────────────────────────────


def get_session_context():
    """
    Return current trading session and associated rules.

    Sessions are in PKT (UTC+5):
      Asian    00:00 – 12:00
      London   12:00 – 18:30
      New York 18:30 – 01:00 (next day)
    """

    now     = datetime.now(PKT)
    hour    = now.hour
    minute  = now.minute
    weekday = now.weekday()   # Monday = 0

    current_minutes = hour * 60 + minute

    LONDON_START = 12 * 60          # 720
    NY_START     = 18 * 60 + 30     # 1110
    NY_END       = 1  * 60          # 60  (next day)

    if LONDON_START <= current_minutes < NY_START:
        session = "LONDON"
    elif current_minutes >= NY_START or current_minutes < NY_END:
        session = "NEW_YORK"
    else:
        session = "ASIAN"

    allow_trade = session in ["LONDON", "NEW_YORK","ASIAN"]

    # Monday Asian open exception — high volatility gap fill opportunity
    if weekday == 0 and session == "ASIAN":
        allow_trade = True

    # Demo / testing override
    if DEMO_STRESS_MODE and session == "ASIAN":
        allow_trade = True

    return {
        "session":          session,
        "allow_trade":      allow_trade,
        "aggressive_mode":  session == "NEW_YORK",
        "liquidity_focus":  (
            session in ["LONDON", "NEW_YORK"]
            or (weekday == 0 and session == "ASIAN")
            or (DEMO_STRESS_MODE and session == "ASIAN")
        )
    }
