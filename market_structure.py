
# ─────────────────────────────────────────────────────────────────────────────
# How many recent swing comparisons to use when voting on trend direction.
# Higher = smoother / slower.  Lower = faster / noisier.
TREND_LOOKBACK = 3   # last N swing-pairs are voted on
# ─────────────────────────────────────────────────────────────────────────────


def detect_swings(df, lookback=3):
    """
    Find confirmed swing highs and lows using a left/right lookback window.

    A bar at index i is a swing high if it is strictly greater than all bars
    within `lookback` bars on each side.  Same logic inverted for swing lows.

    Returns two lists of (bar_index, price) tuples, sorted oldest → newest.
    """

    highs = df["high"].values
    lows  = df["low"].values

    swing_highs = []
    swing_lows  = []

    for i in range(lookback, len(df) - lookback):

        left_highs  = highs[i - lookback : i]
        right_highs = highs[i + 1 : i + lookback + 1]
        left_lows   = lows[i  - lookback : i]
        right_lows  = lows[i  + 1 : i + lookback + 1]

        if highs[i] > max(left_highs) and highs[i] > max(right_highs):
            swing_highs.append((i, float(highs[i])))

        if lows[i] < min(left_lows) and lows[i] < min(right_lows):
            swing_lows.append((i, float(lows[i])))

    return swing_highs, swing_lows


def _trend_vote(swing_highs, swing_lows, n=TREND_LOOKBACK):
    """
    Vote on trend direction using the last `n` swing comparisons for both
    highs and lows independently.

    Each consecutive pair of swing highs / lows casts one vote:
      Higher High or Higher Low → +1 bullish
      Lower  High or Lower  Low → +1 bearish

    Total possible votes: up to 2×n.

    Returns "BULLISH", "BEARISH", or "RANGING".

    FIX: Old code required BOTH last_high > prev_high AND last_low > prev_low
    simultaneously — a very strict two-swing snapshot that made the trend
    classification sticky.  Voting over N swings detects direction shifts
    much sooner while still being noise-resistant.
    """

    bull = 0
    bear = 0

    # Vote from swing highs
    for i in range(1, min(n + 1, len(swing_highs))):
        if swing_highs[-i][1] > swing_highs[-(i + 1)][1]:
            bull += 1
        elif swing_highs[-i][1] < swing_highs[-(i + 1)][1]:
            bear += 1

    # Vote from swing lows
    for i in range(1, min(n + 1, len(swing_lows))):
        if swing_lows[-i][1] > swing_lows[-(i + 1)][1]:
            bull += 1
        elif swing_lows[-i][1] < swing_lows[-(i + 1)][1]:
            bear += 1

    if bull > bear:
        return "BULLISH"
    elif bear > bull:
        return "BEARISH"
    else:
        return "RANGING"


def classify_structure(df, swing_highs, swing_lows):
    """
    Classify market structure and detect BOS / CHOCH.

    Key improvements over the original:

    1. TREND — uses a multi-swing voting system (TREND_LOOKBACK pairs) instead
       of a single last-vs-previous comparison.  Trend shifts are detected
       faster and the classification is less "sticky".

    2. CHOCH — is now PRICE-BASED, not swing-comparison-based.
       • In a BULLISH trend  → CHOCH fires the moment current close drops
         BELOW the most recent confirmed swing low.
       • In a BEARISH trend  → CHOCH fires the moment current close rises
         ABOVE the most recent confirmed swing high.
       This triggers 3–5 bars sooner than waiting for a new confirmed swing
       to form on the opposite side.
       When CHOCH fires the trend is immediately flipped.

    3. PULLBACK % — how far price has retraced from the last swing extreme.
       Surfaced in diagnostics and can be used for entry timing.
    """

    structure = {
        "trend":         "UNKNOWN",
        "last_high":     None,
        "last_low":      None,
        "BOS_BULLISH":   False,
        "BOS_BEARISH":   False,
        "CHOCH":         False,
        "pullback_pct":  0.0
    }

    if len(swing_highs) < 2 or len(swing_lows) < 2:
        return structure

    current_price = float(df.iloc[-1]["close"])

    raw_last_high = swing_highs[-1][1]
    prev_high     = swing_highs[-2][1]
    raw_last_low  = swing_lows[-1][1]
    prev_low      = swing_lows[-2][1]

    # ── 1. TREND: multi-swing vote ────────────────────────────────────────────
    structure["trend"] = _trend_vote(swing_highs, swing_lows)

    # ── 2. BOS ────────────────────────────────────────────────────────────────
    hh_break = raw_last_high > prev_high
        

    ll_break = raw_last_low < prev_low
        

    # ── 3. CHOCH: price-based — fires immediately ─────────────────────────────
    #
    # OLD logic: compared swing-to-swing (needed both HH+LL or LH+HL in the
    # same bar — nearly impossible, so CHOCH almost never fired).
    #
    # NEW logic: as soon as current PRICE violates the key swing level in the
    # opposite direction, that IS the change of character.
    #
    if structure["trend"] == "BULLISH":
        if current_price < raw_last_low:
            structure["CHOCH"] = True
            structure["trend"] = "BEARISH"   # immediate flip — don't wait

    elif structure["trend"] == "BEARISH":
        if current_price > raw_last_high:
            structure["CHOCH"] = True
            structure["trend"] = "BULLISH"   # immediate flip
    # ── 3B. TREND-ALIGNED BOS ────────────────────────────────────────────────
    structure["BOS_BULLISH"] = False
    structure["BOS_BEARISH"] = False
    if structure["trend"] == "BULLISH":
        structure["BOS_BULLISH"] = hh_break
    elif structure["trend"] == "BEARISH":
        structure["BOS_BEARISH"] = ll_break
    

    # ── 4. Smart swing selection (nearest valid level for SL/TP) ─────────────
    nearest_high = None
    nearest_low  = None

    for _, h in reversed(swing_highs):
        if h > current_price:
            nearest_high = h
            break

    for _, l in reversed(swing_lows):
        if l < current_price:
            nearest_low = l
            break

    structure["last_high"] = float(nearest_high if nearest_high is not None else raw_last_high)
    structure["last_low"]  = float(nearest_low  if nearest_low  is not None else raw_last_low)

    # ── 5. Move percentage — direction-aware ─────────────────────────────────
    #
    # Measures how far price has moved IN the current trend direction,
    # expressed as a % of the last swing range.
    #
    #   BULLISH  →  0% = price at last swing low (just started)
    #               100% = price at last swing high (full range covered)
    #               >100% = extension above the range
    #
    #   BEARISH  →  0% = price at last swing high (just started)
    #               100% = price at last swing low (full range covered)
    #               >100% = extension below the range (new low territory)
    #
    # FIX: the old formula used (current_price - raw_last_low) for BEARISH,
    # which goes negative — and clamps to 0% — when price makes new lows
    # after a bearish CHOCH.  This made "extending hard downward" look the
    # same as "not moved at all".  Now >100% correctly signals extension.
    #
    swing_range = raw_last_high - raw_last_low
    if swing_range > 0:
        if structure["trend"] == "BULLISH":
            pb = (current_price - raw_last_low)  / swing_range * 100
        else:
            # BEARISH (including post-CHOCH): measure drop from swing high
            pb = (raw_last_high - current_price) / swing_range * 100
        structure["pullback_pct"] = round(pb, 1)   # no clamping — >100 is valid

    # ── 6. Velocity override ──────────────────────────────────────────────────
    # Swing detection lags by `lookback` bars — during a fast waterfall the
    # new swing lows haven't confirmed yet so trend stays wrongly BULLISH.
    # If the last 3 closes drop/rise more than 2.5×ATR, override immediately.
    structure["velocity_bearish"] = False
    structure["velocity_bullish"] = False

    if len(df) >= 4:
        atr_val = float(df["ATR"].iloc[-1]) if "ATR" in df.columns else 5.0
        recent  = df["close"].tail(4).values
        drop_3  = float(recent[0] - recent[-1])
        rise_3  = float(recent[-1] - recent[0])

        if drop_3 > atr_val * 2.5:
            structure["velocity_bearish"] = True
            if structure["trend"] != "BEARISH":
                structure["trend"]       = "BEARISH"
                structure["BOS_BEARISH"] = True

        elif rise_3 > atr_val * 2.5:
            structure["velocity_bullish"] = True
            if structure["trend"] != "BULLISH":
                structure["trend"]       = "BULLISH"
                structure["BOS_BULLISH"] = True

    return structure


def analyze_market_structure(df):

    swing_highs, swing_lows = detect_swings(df)

    structure = classify_structure(df, swing_highs, swing_lows)

    structure["swing_high_count"] = len(swing_highs)
    structure["swing_low_count"]  = len(swing_lows)

    return structure
