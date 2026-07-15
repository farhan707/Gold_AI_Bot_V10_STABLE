from market_structure import analyze_market_structure
from liquidity_engine import analyze_liquidity
from session_engine import get_session_context
from state_manager import load_state, save_state

import pandas as pd

# Minimum confluence score required to open a trade (out of 6)
MIN_CONFLUENCE = 3

# How many ATRs of distance from origin counts as "extended" (anti-chase)
EXTENDED_ATR_MULTIPLIER = 2.5


# ─────────────────────────────────────────────────────────────────────────────
# ANTI-CHASE PROTECTION
# ─────────────────────────────────────────────────────────────────────────────

def detect_extended_move(df, structure):
    """
    Detect whether price has moved too far from its origin swing point,
    making a new entry in that direction a chase trade.

    extended_buy  = True → price has already rallied too far above the
                           last swing low; buying here is chasing.
    extended_sell = True → price has already dropped too far below the
                           last swing high; selling here is chasing.

    Threshold: EXTENDED_ATR_MULTIPLIER × ATR14

    Example prevented:
        4519 BUY ✅  (fresh off swing low, within range)
        [gold pumps +56 points]
        4575 BUY ❌  (extended_buy = True — blocked)
        4569 BUY ❌  (extended_buy = True — blocked)
    """

    current_price = float(df.iloc[-1]["close"])
    atr           = float(df["ATR"].iloc[-1]) if "ATR" in df.columns else 5.0
    threshold     = atr * EXTENDED_ATR_MULTIPLIER

    last_low  = structure.get("last_low")
    last_high = structure.get("last_high")

    # BUY extension: price has run up too far above the nearest swing low
    extended_buy = (
        last_low is not None
        and (current_price - last_low) > threshold
    )

    # SELL extension: price has dumped too far below the nearest swing high
    extended_sell = (
        last_high is not None
        and (last_high - current_price) > threshold
    )

    return {
        "extended_buy":   extended_buy,
        "extended_sell":  extended_sell,
        "buy_distance":   round(current_price - last_low,  2) if last_low  is not None else None,
        "sell_distance":  round(last_high - current_price, 2) if last_high is not None else None,
        "threshold":      round(threshold, 2),
        "atr":            round(atr, 2)
    }


# ─────────────────────────────────────────────────────────────────────────────
# CONFLUENCE SCORER
# ─────────────────────────────────────────────────────────────────────────────

def score_confluence(signal_direction, structure, liquidity, session, df, d1_bias):
    """
    Score the quality of a potential trade setup from 0 to 6.

    Each factor that aligns with the signal direction adds +1.
    Trades below MIN_CONFLUENCE are rejected.

    Factors:
      1. D1 HTF bias alignment
      2. H1 EMA200 — price on the correct side
      3. BOS in signal direction
      4. Liquidity sweep aligned with direction
      5. Active London or New York session
      6. Equal highs/lows cluster (liquidity magnet in path)
    """

    score   = 0
    reasons = []
    current_price = float(df.iloc[-1]["close"])
    # CHOCH bonus
    if structure["CHOCH"]:
        score += 1
        reasons.append("CHOCH confirmed")

    # 1 ── D1 bias ─────────────────────────────────────────────────────────────
    d1_aligned = (
        (d1_bias == "BULLISH" and signal_direction == "BUY") or
        (d1_bias == "BEARISH" and signal_direction == "SELL")
    )
    if d1_aligned:
        score += 1
        reasons.append(f"D1 {d1_bias} bias aligned")

    # 2 ── H1 EMA200 ───────────────────────────────────────────────────────────
    ema200 = df["EMA200"].iloc[-1] if "EMA200" in df.columns else None

    if pd.notna(ema200):
        if signal_direction == "BUY"  and current_price > ema200:
            score += 1
            reasons.append("Price above H1 EMA200")
        elif signal_direction == "SELL" and current_price < ema200:
            score += 1
            reasons.append("Price below H1 EMA200")

    # 3 ── BOS in direction ────────────────────────────────────────────────────
    if signal_direction == "BUY"  and structure["BOS_BULLISH"]:
        score += 1
        reasons.append("BOS bullish confirmed")
    elif signal_direction == "SELL" and structure["BOS_BEARISH"]:
        score += 1
        reasons.append("BOS bearish confirmed")

    # 4 ── Liquidity sweep aligned ─────────────────────────────────────────────
    if signal_direction == "BUY"  and (
        liquidity["SWEEP_LOW"]
        or liquidity["BULLISH_REJECTION"]
    ):
         score += 1
         reasons.append("Bullish liquidity confirmation")
    elif signal_direction == "SELL" and (
        liquidity["SWEEP_HIGH"]
        or liquidity["BEARISH_REJECTION"]
    ):
        score += 1
        reasons.append("Bearish liquidity confirmation")
      

    # 5 ── Session quality ─────────────────────────────────────────────────────
    if session["session"] in ["LONDON", "NEW_YORK"]:
        score += 1
        reasons.append(f"{session['session']} session active")

    # 6 ── Equal H/L cluster (liquidity magnet in trade path) ─────────────────
    if signal_direction == "SELL" and liquidity["equal_high_count"] >= 2:
        score += 1
        reasons.append(f"Equal highs cluster ({liquidity['equal_high_count']}x) above price")
    elif signal_direction == "BUY"  and liquidity["equal_low_count"] >= 2:
        score += 1
        reasons.append(f"Equal lows cluster ({liquidity['equal_low_count']}x) below price")
        print(
            f"[SCORE] {signal_direction} "
            f"Score={score} "
            f"Reasons={reasons}"
        )

    return score, reasons


# ─────────────────────────────────────────────────────────────────────────────
# MAIN SIGNAL GENERATOR
# ─────────────────────────────────────────────────────────────────────────────

def generate_v3_signal(df, df_d1=None):
    """
    Generate a BUY / SELL / HOLD signal for XAU/USD.

    Parameters
    ----------
    df     : H1 OHLCV DataFrame (from get_market_data)
    df_d1  : D1 OHLCV DataFrame (from get_market_data_d1) — optional but
             strongly recommended; improves win rate via HTF bias filter.

    Returns a dict with keys:
      signal, reason, score, confluence_reasons,
      structure, liquidity, session, d1_bias
    """

    # ── Import D1 bias helper here to avoid circular imports ─────────────────
    from market_data import get_d1_bias

    structure = analyze_market_structure(df)
    liquidity = analyze_liquidity(df)
    session   = get_session_context()
    d1_bias   = get_d1_bias(df_d1)
    extension = detect_extended_move(df, structure)

    current_price = float(df.iloc[-1]["close"])

    result = {
        "signal":              "HOLD",
        "reason":              "No valid setup",
        "score":               0,
        "confluence_reasons":  [],
        "structure":           structure,
        "liquidity":           liquidity,
        "session":             session,
        "d1_bias":             d1_bias,
        "extension":           extension
    }

    # ── SESSION GATE ──────────────────────────────────────────────────────────
    if not session["allow_trade"]:
        result["reason"] = "Trading session blocked"
        return result

    # ── ANTI-CHASE GATE (hard block — no override) ───────────────────────────
    # This runs before any signal logic so extended moves are never traded,
    # even if all other confluence factors are present.
    #if extension["extended_buy"]:
        #result["reason"] = (
           # f"ANTI-CHASE: extended_buy blocked "
           # f"(+{extension['buy_distance']} pts vs ATR threshold {extension['threshold']})"
        #)
       # return result

    #if extension["extended_sell"]:
        #result["reason"] = (
            #f"ANTI-CHASE: extended_sell blocked "
            #f"(-{extension['sell_distance']} pts vs ATR threshold {extension['threshold']})"
        #)
        #return result

    # ── ATR / MOMENTUM EXHAUSTION ─────────────────────────────────────────────
    latest_range = float(df.iloc[-1]["high"] - df.iloc[-1]["low"])
    atr = float(
        (df["high"] - df["low"]).rolling(14).mean().iloc[-1]
    )

    if latest_range > atr * 1.8:

        candle_open  = float(df.iloc[-1]["open"])
        candle_close = float(df.iloc[-1]["close"])

        direction = "SELL" if candle_close < candle_open else "BUY"

        # Persist pending retrace so it survives bot restarts
        state = load_state()
        state["pending_retrace"] = {
            "direction": direction,
            "high":      float(df.iloc[-1]["high"]),
            "low":       float(df.iloc[-1]["low"])
        }
        save_state(state)

        result["reason"] = "Momentum exhaustion — retrace setup stored"
        return result

    # ── RETRACE CONTINUATION ──────────────────────────────────────────────────
    state           = load_state()
    pending_retrace = state.get("pending_retrace")

    if pending_retrace is not None:

        candle_range = pending_retrace["high"] - pending_retrace["low"]

        # ── Retrace trigger: 25% of exhaustion candle range ───────────────
        # OLD: required price to bounce back to the MIDPOINT (50%).
        #      In a waterfall, price never rallies 30+ pts → engine never fires.
        # NEW: just 25% bounce is enough, provided the candle body+wick confirm.
        retrace_trigger_sell = pending_retrace["low"]  + candle_range * 0.25
        retrace_trigger_buy  = pending_retrace["high"] - candle_range * 0.25
        c_open      = float(df.iloc[-1]["open"])
        c_close     = float(df.iloc[-1]["close"])
        c_high      = float(df.iloc[-1]["high"])
        c_low       = float(df.iloc[-1]["low"])
        candle_body = abs(c_close - c_open)
        upper_wick  = c_high - max(c_open, c_close)
        lower_wick  = min(c_open, c_close) - c_low

        if pending_retrace["direction"] == "SELL":
            if (
                current_price >= retrace_trigger_sell
                and structure["trend"] == "BEARISH"
                and c_close < c_open
                and upper_wick > candle_body
            ):
                score, reasons = score_confluence(
                    "SELL", structure, liquidity, session, df, d1_bias
                )
                if score >= MIN_CONFLUENCE:
                    state["pending_retrace"] = None
                    save_state(state)
                    result.update({
                        "signal":             "SELL",
                        "reason":             "V5.1 retrace continuation SELL",
                        "score":              score,
                        "confluence_reasons": reasons
                    })
                    return result
                else:
                    result["reason"] = f"Retrace SELL setup — confluence too low ({score}/{MIN_CONFLUENCE})"
                    return result

        elif pending_retrace["direction"] == "BUY":
            if (
                current_price <= retrace_trigger_buy
                and structure["trend"] == "BULLISH"
                and c_close > c_open
                and lower_wick > candle_body
            ):
                score, reasons = score_confluence(
                    "BUY", structure, liquidity, session, df, d1_bias
                )
                if score >= MIN_CONFLUENCE:
                    state["pending_retrace"] = None
                    save_state(state)
                    result.update({
                        "signal":             "BUY",
                        "reason":             "V5.1 retrace continuation BUY",
                        "score":              score,
                        "confluence_reasons": reasons
                    })
                    return result
                else:
                    result["reason"] = f"Retrace BUY setup — confluence too low ({score}/{MIN_CONFLUENCE})"
                    return result

    # ── POST-CHOCH CONTINUATION ───────────────────────────────────────────────
    # Handles the case where CHOCH fired (big move happened) but no
    # pending_retrace was stored — bot was in Asian session, just restarted,
    # or missed the exhaustion candle.
    #
    # Entry requires: CHOCH confirmed + BOS in new direction + rejection candle.
    # Anti-chase does NOT apply here — the rejection candle is the quality gate.
    #
    # This is what should have fired during today's -80pt gold drop:
    #   CHOCH=True + BEARISH + BOS_BEARISH=True + BEARISH_REJECTION → SELL
    #
    if structure["CHOCH"]:

        if (
            structure["trend"] == "BEARISH"
            and liquidity["BEARISH_REJECTION"]
        ):
            score, reasons = score_confluence(
                "SELL", structure, liquidity, session, df, d1_bias
            )
            if score >= MIN_CONFLUENCE:
                result.update({
                    "signal":             "SELL",
                    "reason":             "Post-CHOCH continuation SELL",
                    "score":              score,
                    "confluence_reasons": reasons
                })
            else:
                result["reason"] = f"Post-CHOCH SELL — confluence too low ({score}/{MIN_CONFLUENCE})"
            return result

        if (
            structure["trend"] == "BULLISH"
            and liquidity["BULLISH_REJECTION"]
        ):
            score, reasons = score_confluence(
                "BUY", structure, liquidity, session, df, d1_bias
            )
            if score >= MIN_CONFLUENCE:
                result.update({
                    "signal":             "BUY",
                    "reason":             "Post-CHOCH continuation BUY",
                    "score":              score,
                    "confluence_reasons": reasons
                })
            else:
                result["reason"] = f"Post-CHOCH BUY — confluence too low ({score}/{MIN_CONFLUENCE})"
            return result

    # ── BOS CONTINUATION ─────────────────────────────────────────────────────
    # Handles the trending waterfall scenario — e.g. 4475→4318 in a straight
    # drop where every candle is bearish and no retrace ever reaches the
    # exhaustion midpoint.
    #
    # Triggers when:
    #   • BOS_BEARISH = True  (new confirmed lower low — structure break)
    #   • Trend = BEARISH     (voting confirms direction)
    #   • D1 = BEARISH        (HTF alignment — avoids counter-trend entries)
    #   • Bearish close candle (not just structure, price confirming)
    #   • NOT extended beyond 5×ATR (softer threshold than normal 2.5×ATR)
    #
    # Anti-chase threshold is raised to 5×ATR here because in a confirmed
    # trending market price SHOULD extend further than a normal setup.
    #
    if not structure["CHOCH"]:

        atr_val            = float(df["ATR"].iloc[-1]) if "ATR" in df.columns else 5.0
        bos_extended_sell  = (
            extension["sell_distance"] is not None
            and extension["sell_distance"] > atr_val * 5.0
        )
        bos_extended_buy   = (
            extension["buy_distance"] is not None
            and extension["buy_distance"] > atr_val * 5.0
        )

        c_open_bos  = float(df.iloc[-1]["open"])
        c_close_bos = float(df.iloc[-1]["close"])

        if (
            structure["trend"] == "BEARISH"
            and structure["BOS_BEARISH"]
            and d1_bias == "BEARISH"
            and c_close_bos < c_open_bos
            and (not bos_extended_sell or structure.get("velocity_bearish"))
        ):
            score, reasons = score_confluence(
                "SELL", structure, liquidity, session, df, d1_bias
            )
            if score >= MIN_CONFLUENCE:
                result.update({
                    "signal":             "SELL",
                    "reason":             "BOS continuation SELL (trending market)",
                    "score":              score,
                    "confluence_reasons": reasons
                })
            else:
                result["reason"] = f"BOS SELL — confluence too low ({score}/{MIN_CONFLUENCE})"
            return result

        if (
            structure["trend"] == "BULLISH"
            and structure["BOS_BULLISH"]
            and d1_bias == "BULLISH"
            and c_close_bos > c_open_bos
            and (not bos_extended_buy or structure.get("velocity_bullish"))
        ):
            score, reasons = score_confluence(
                "BUY", structure, liquidity, session, df, d1_bias
            )
            if score >= MIN_CONFLUENCE:
                result.update({
                    "signal":             "BUY",
                    "reason":             "BOS continuation BUY (trending market)",
                    "score":              score,
                    "confluence_reasons": reasons
                })
            else:
                result["reason"] = f"BOS BUY — confluence too low ({score}/{MIN_CONFLUENCE})"
            return result

    # ── NORMAL SELL ───────────────────────────────────────────────────────────
    if (
        structure["trend"] == "BEARISH"
        
        and (liquidity["BEARISH_REJECTION"] or liquidity["SWEEP_HIGH"])
    ):
        if extension["extended_sell"]:
            result["reason"] = (
                f"ANTI-CHASE SELL blocked "
                f"(-{extension['sell_distance']} pts vs threshold {extension['threshold']})"
            )
            return result
        
        score, reasons = score_confluence(
            "SELL", structure, liquidity, session, df, d1_bias
        )
        if score >= MIN_CONFLUENCE:
            result.update({
                "signal":             "SELL",
                "reason":             "Bearish structure + liquidity confirmation",
                "score":              score,
                "confluence_reasons": reasons
            })
        else:
            result["reason"] = f"SELL setup valid but confluence too low ({score}/{MIN_CONFLUENCE})"

    # ── NORMAL BUY ────────────────────────────────────────────────────────────
    elif (
        structure["trend"] == "BULLISH"
        
        and (liquidity["BULLISH_REJECTION"] or liquidity["SWEEP_LOW"])
    ):
        if extension["extended_buy"]:
            result["reason"] = (
                f"ANTI-CHASE BUY blocked "
                f"(+{extension['buy_distance']} pts vs threshold {extension['threshold']})"
            )
            return result
        score, reasons = score_confluence(
            "BUY", structure, liquidity, session, df, d1_bias
        )
        if score >= MIN_CONFLUENCE:
            result.update({
                "signal":             "BUY",
                "reason":             "Bullish structure + liquidity confirmation",
                "score":              score,
                "confluence_reasons": reasons
            })
        else:
            result["reason"] = f"BUY setup valid but confluence too low ({score}/{MIN_CONFLUENCE})"

    return result
