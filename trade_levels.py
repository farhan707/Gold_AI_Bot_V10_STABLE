MIN_RR         = 2.0    # Guaranteed RR on every trade
BOS_SL_ATR_MULT = 1.5  # ATR multiplier for BOS continuation SL


def calculate_trade_levels(df, signal, structure, entry_type="normal"):
    """
    Entry  : current close
    SL     : depends on entry_type:
             - "normal" / "post_choch" / "retrace" → structure-based (nearest swing + ATR×0.25)
             - "bos_continuation" → ATR×1.5 fixed SL
               (in a deep trend the nearest swing is too far — 104 pt SL on a 28 pt ATR day)
    TP     : entry ± (risk × MIN_RR) — guaranteed 2:1 RR
    """

    current_price = float(df.iloc[-1]["close"])
    last_high     = structure["last_high"]
    last_low      = structure["last_low"]
    atr           = float(df["ATR"].iloc[-1]) if "ATR" in df.columns else 2.0

    if signal == "SELL":

        if entry_type == "bos_continuation":
            # ATR-based SL — tight, proportional to current volatility
            stop_loss = round(current_price + atr * BOS_SL_ATR_MULT, 2)
        else:
            # Structure-based SL
            if last_high is None or last_high <= current_price:
                print("Invalid SELL structure stop — last_high at or below price")
                return None
            stop_loss = round(last_high + atr * 0.25, 2)

        risk = stop_loss - current_price
        if risk <= 0:
            print("Zero/negative SELL risk")
            return None
        take_profit = round(current_price - (risk * MIN_RR), 2)

    elif signal == "BUY":

        if entry_type == "bos_continuation":
            stop_loss = round(current_price - atr * BOS_SL_ATR_MULT, 2)
        else:
            if last_low is None or last_low >= current_price:
                print("Invalid BUY structure stop — last_low at or above price")
                return None
            stop_loss = round(last_low - atr * 0.25, 2)

        risk = current_price - stop_loss
        if risk <= 0:
            print("Zero/negative BUY risk")
            return None
        take_profit = round(current_price + (risk * MIN_RR), 2)

    else:
        return None

    return {
        "entry":         current_price,
        "stop_loss":     stop_loss,
        "take_profit":   take_profit,
        "risk_distance": round(risk, 2),
        "rr_ratio":      MIN_RR,
        "atr":           round(atr, 2),
        "entry_type":    entry_type
    }
