import MetaTrader5 as mt5
from datetime import datetime


def get_account_balance():

    info = mt5.account_info()

    if info is None:
        return None

    return float(info.balance)


def calculate_position_size(
    symbol,
    stop_loss_distance,
    risk_percent=1.0,
    max_lot=1.0
):
    """
    Calculate lot size so that stop_loss_distance move = risk_percent of balance.

    XAU/USD broker assumption: 0.01 lot = $1 per $1 gold move.
    Adjust the multiplier if your broker uses different contract sizes.
    """

    balance = get_account_balance()

    if balance is None:
        return 0.01

    if stop_loss_distance <= 0:
        return 0.01

    risk_amount = balance * (risk_percent / 100)

    if symbol == "XAUUSD":
        # 0.01 lot → $1 per point → risk = distance × lot / 0.01
        lot = (risk_amount / stop_loss_distance) * 0.01

    else:
        symbol_info = mt5.symbol_info(symbol)

        if symbol_info is None:
            return 0.01

        tick_value = symbol_info.trade_tick_value
        tick_size  = symbol_info.trade_tick_size

        if tick_value <= 0 or tick_size <= 0:
            return 0.01

        cost_per_point = tick_value / tick_size
        lot = risk_amount / (stop_loss_distance * cost_per_point)

    lot = round(lot, 2)
    lot = max(0.01, min(lot, max_lot))

    return lot


def risk_guardrails(state):
    """
    Check whether a new trade is allowed.

    Daily loss limit : 3% of account balance (scales with account size).
    Consecutive limit: 3 losses in a row.

    FIX: Replaced hardcoded $300 (was 30% on a $1000 account — far too loose
    for live) with 3% of current balance, recalculated each new day.
    """

    today   = datetime.now().strftime("%Y-%m-%d")
    balance = get_account_balance() or 1000.0
    daily_limit = round(balance * 0.03, 2)   # 3% of balance

    if state.get("daily_loss_date") != today:
        state["daily_loss"]       = 0
        state["daily_loss_date"]  = today
        state["daily_loss_limit"] = daily_limit
        print(f"Daily loss counter reset for {today} | limit = ${daily_limit}")

    daily_loss         = state.get("daily_loss", 0)
    consecutive_losses = state.get("consecutive_losses", 0)
    effective_limit    = state.get("daily_loss_limit", daily_limit)

    result = {"allow_trade": True, "reason": "Risk OK"}

    if daily_loss >= effective_limit:
        result["allow_trade"] = False
        result["reason"] = f"Daily loss limit reached (${daily_loss:.0f} / ${effective_limit:.0f})"

    elif consecutive_losses >= 3:
        result["allow_trade"] = False
        result["reason"] = f"Too many consecutive losses ({consecutive_losses})"

    return result
