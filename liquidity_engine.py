from datetime import datetime


def detect_equal_highs_lows(df, tolerance=0.5):
    """
    Find clusters of equal swing highs and equal swing lows.

    FIX: The old version seeded equal_highs/lows with every bar's price,
    not just confirmed swings. The lists are now only populated from
    confirmed swing points.
    """

    highs = df["high"].values
    lows  = df["low"].values

    equal_highs = []
    equal_lows  = []

    for i in range(3, len(df) - 3):

        current_high = highs[i]
        current_low  = lows[i]

        # ── Confirmed swing high ──────────────────────────────────────
        if (
            current_high > max(highs[i - 3:i])
            and current_high > max(highs[i + 1:i + 4])
        ):
            matched = False
            for existing in equal_highs:
                if abs(current_high - existing) <= tolerance:
                    equal_highs.append(float(current_high))
                    matched = True
                    break

            # Seed with the first confirmed swing high we see
            if not matched and not equal_highs:
                equal_highs.append(float(current_high))

        # ── Confirmed swing low ───────────────────────────────────────
        if (
            current_low < min(lows[i - 3:i])
            and current_low < min(lows[i + 1:i + 4])
        ):
            matched = False
            for existing in equal_lows:
                if abs(current_low - existing) <= tolerance:
                    equal_lows.append(float(current_low))
                    matched = True
                    break

            # Seed with the first confirmed swing low we see
            if not matched and not equal_lows:
                equal_lows.append(float(current_low))

    return equal_highs, equal_lows


def get_asian_range(df):

    if "time" not in df.columns:
        return None

    df = df.copy()
    df["time"] = df["time"].dt.tz_localize(None)

    asian_data = df[
        (df["time"].dt.hour >= 0) &
        (df["time"].dt.hour < 8)
    ]

    if asian_data.empty:
        return None

    return {
        "high": float(asian_data["high"].max()),
        "low":  float(asian_data["low"].min())
    }


def detect_liquidity_sweep(df):

    latest = df.iloc[-1]
    asian  = get_asian_range(df)

    if asian is None:
        return {"SWEEP_HIGH": False, "SWEEP_LOW": False}

    return {
        "SWEEP_HIGH": bool(latest["high"] > asian["high"]),
        "SWEEP_LOW":  bool(latest["low"]  < asian["low"])
    }


def detect_stop_hunt_rejection(df):

    if len(df) < 2:
        return {"BEARISH_REJECTION": False, "BULLISH_REJECTION": False}

    latest   = df.iloc[-1]
    previous = df.iloc[-2]

    bearish_rejection = (
        latest["high"]  > previous["high"]
        and latest["close"] < previous["high"]
    )

    bullish_rejection = (
        latest["low"]   < previous["low"]
        and latest["close"] > previous["low"]
    )

    return {
        "BEARISH_REJECTION": bool(bearish_rejection),
        "BULLISH_REJECTION": bool(bullish_rejection)
    }


def analyze_liquidity(df):

    equal_highs, equal_lows = detect_equal_highs_lows(df)
    sweep      = detect_liquidity_sweep(df)
    rejection  = detect_stop_hunt_rejection(df)

    return {
        "equal_high_count":   len(equal_highs),
        "equal_low_count":    len(equal_lows),
        "SWEEP_HIGH":         sweep["SWEEP_HIGH"],
        "SWEEP_LOW":          sweep["SWEEP_LOW"],
        "BEARISH_REJECTION":  rejection["BEARISH_REJECTION"],
        "BULLISH_REJECTION":  rejection["BULLISH_REJECTION"]
    }
