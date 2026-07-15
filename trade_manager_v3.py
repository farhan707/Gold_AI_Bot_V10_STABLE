import MetaTrader5 as mt5
import time
from state_manager import load_state, save_state
from market_data import get_market_data
from market_structure import analyze_market_structure
from liquidity_engine import analyze_liquidity

BOT_MAGIC = 20260530


def get_bot_positions(symbol):

    positions = mt5.positions_get(symbol=symbol)

    if positions is None:
        return []

    return [pos for pos in positions if pos.magic == BOT_MAGIC]


def move_stop_loss(position, new_sl):

    request = {
        "action":   mt5.TRADE_ACTION_SLTP,
        "position": position.ticket,
        "symbol":   position.symbol,
        "sl":       round(new_sl, 2),
        "tp":       position.tp
    }

    result = mt5.order_send(request)

    if result and result.retcode == mt5.TRADE_RETCODE_DONE:
        print(f"SL updated → {round(new_sl, 2)}")
        return True

    print(f"SL update failed: {result}")
    return False


def close_position(position):

    tick = mt5.symbol_info_tick(position.symbol)

    if tick is None:
        return False

    if position.type == mt5.ORDER_TYPE_BUY:
        price      = tick.bid
        order_type = mt5.ORDER_TYPE_SELL
    else:
        price      = tick.ask
        order_type = mt5.ORDER_TYPE_BUY

    request = {
        "action":   mt5.TRADE_ACTION_DEAL,
        "symbol":   position.symbol,
        "volume":   position.volume,
        "type":     order_type,
        "position": position.ticket,
        "price":    price,
        "deviation": 20,
        "magic":    BOT_MAGIC,
        "comment":  "Manager Exit"
    }

    result = mt5.order_send(request)

    if result and result.retcode == mt5.TRADE_RETCODE_DONE:
        print("Position closed")
        return True

    print(f"Close failed: {result}")
    return False


def close_partial(position, volume):

    tick = mt5.symbol_info_tick(position.symbol)

    if tick is None:
        return False

    volume = round(volume, 2)

    if volume < 0.01:
        return False

    if position.type == mt5.ORDER_TYPE_BUY:
        price      = tick.bid
        order_type = mt5.ORDER_TYPE_SELL
    else:
        price      = tick.ask
        order_type = mt5.ORDER_TYPE_BUY

    request = {
        "action":   mt5.TRADE_ACTION_DEAL,
        "symbol":   position.symbol,
        "volume":   volume,
        "type":     order_type,
        "position": position.ticket,
        "price":    price,
        "deviation": 20,
        "magic":    BOT_MAGIC,
        "comment":  "Partial Close"
    }

    result = mt5.order_send(request)

    if result and result.retcode == mt5.TRADE_RETCODE_DONE:
        print(f"Partial close {volume} lots successful")
        return True

    print(f"Partial close failed: {result}")
    return False


def manage_positions_v3(symbol="XAUUSD"):

    state = load_state()

    if "position_actions" not in state:
        state["position_actions"] = {}

    positions = get_bot_positions(symbol)

    if not positions:
        state["position_actions"] = {}
        save_state(state)
        return

    df = get_market_data(symbol)

    if df is None:
        return

    structure = analyze_market_structure(df)
    liquidity = analyze_liquidity(df)

    for pos in positions:

        ticket  = str(pos.ticket)
        entry   = pos.price_open
        current = pos.price_current
        volume  = pos.volume

        if ticket not in state["position_actions"]:
            state["position_actions"][ticket] = {
                "breakeven_done":    False,
                "partial_done":      False,
                "last_trailing_rr":  1.0,
                "original_sl":       pos.sl,
                "entry_time":        pos.time,
                "max_rr":            -999
            }

        actions     = state["position_actions"][ticket]
        original_sl = actions["original_sl"]
        risk        = abs(entry - original_sl)

        if risk == 0:
            continue

        if pos.type == mt5.ORDER_TYPE_BUY:
            rr = (current - entry) / risk
        else:
            rr = (entry - current) / risk

        actions["max_rr"] = max(actions["max_rr"], rr)

        trade_age_minutes = (time.time() - actions["entry_time"]) / 60

        print(f"Ticket: {ticket} | RR: {rr:.2f} | Max RR: {actions['max_rr']:.2f} | Age: {trade_age_minutes:.0f}m")

        # ── Winner turned loser protection ────────────────────────────
        if actions["max_rr"] >= 0.35 and rr < -0.10:
            print("Winner turned loser — closing")
            close_position(pos)
            continue

        # ── Momentum timeout ──────────────────────────────────────────
        if trade_age_minutes >= 120 and rr < -0.30:
            print("Momentum timeout — closing")
            close_position(pos)
            continue

        # ── Emergency reversal exits ──────────────────────────────────
        if pos.type == mt5.ORDER_TYPE_SELL:
            if structure["CHOCH"] and rr < 0:
                print("CHOCH detected on SELL — emergency exit")
                close_position(pos)
                continue

        if pos.type == mt5.ORDER_TYPE_BUY:
            if (structure["CHOCH"] or liquidity["BEARISH_REJECTION"]) and rr < 0:
                print("CHOCH/bearish rejection on BUY — emergency exit")
                close_position(pos)
                continue

        # ── Break-even ────────────────────────────────────────────────
        if rr >= 0.25 and not actions["breakeven_done"]:
            print("Moving SL to break-even")
            if move_stop_loss(pos, entry):
                actions["breakeven_done"] = True

        # ── Partial profit ────────────────────────────────────────────
        if rr >= 0.50 and not actions["partial_done"]:
            print("Locking partial profit")
            if close_partial(pos, round(volume / 2, 2)):
                actions["partial_done"] = True

        # ── Trailing stop ─────────────────────────────────────────────
        # FIX: Calculate the correct trail level directly from max_rr
        # instead of stepping one level at a time. This prevents under-
        # trailing when price jumps multiple levels in a single candle.
        if rr >= 1.0:

            # Highest 0.5R step already reached
            correct_level = (
                1.0 + (int((actions["max_rr"] - 1.0) / 0.5)) * 0.5
            )

            if correct_level > actions["last_trailing_rr"]:

                locked_profit_r = correct_level - 1.0   # profit locked in R terms

                if pos.type == mt5.ORDER_TYPE_BUY:
                    new_sl = entry + (locked_profit_r * risk)
                else:
                    new_sl = entry - (locked_profit_r * risk)

                print(f"Trailing stop → RR level {correct_level:.1f} (locks {locked_profit_r:.1f}R)")

                if move_stop_loss(pos, new_sl):
                    actions["last_trailing_rr"] = correct_level

    save_state(state)
