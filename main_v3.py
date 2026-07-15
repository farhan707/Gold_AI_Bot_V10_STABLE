import time
import MetaTrader5 as mt5

from market_data import get_market_data, get_market_data_d1
from strategy_v3 import generate_v3_signal
from trade_levels import calculate_trade_levels
from risk_engine import calculate_position_size, risk_guardrails
from trade_executor_v3 import place_trade_v3, BOT_MAGIC
from trade_manager_v3 import manage_positions_v3
from news_filter import is_news_blocked
from state_manager import load_state, save_state


SYMBOL        = "XAUUSD"
SLEEP_SECONDS = 300     # 5 minutes


def connect_mt5():

    if not mt5.initialize():
        print("MT5 connection failed")
        return False

    print("MT5 connected")
    return True


def bot_cycle():

    print("\n" + "=" * 55)
    print("  GOLD AI BOT V3 CYCLE")
    print("=" * 55)

    # ── Manage existing positions first ───────────────────────────────
    print("[1] Managing open positions...")
    manage_positions_v3(SYMBOL)

    positions = mt5.positions_get(symbol=SYMBOL)
    if positions:
        for pos in positions:
            if pos.magic == BOT_MAGIC:
                print("V3 trade already open — skipping new entry")
                return

    # ── News filter ───────────────────────────────────────────────────
    print("[2] Checking news filter...")
    news = is_news_blocked()
    if news["blocked"]:
        print(f"NEWS BLOCK: {news['event']} in {news['minutes_to_event']} min")
        return

    # ── Risk guardrails ───────────────────────────────────────────────
    print("[3] Checking risk limits...")
    state       = load_state()
    risk_status = risk_guardrails(state)
    save_state(state)   # persist any daily-reset changes

    if not risk_status["allow_trade"]:
        print(f"RISK BLOCK: {risk_status['reason']}")
        return

    # ── Market data ───────────────────────────────────────────────────
    print("[4] Loading market data...")

    df = get_market_data(SYMBOL)
    if df is None:
        print("H1 data unavailable")
        return

    df_d1 = get_market_data_d1(SYMBOL)
    if df_d1 is None:
        print("D1 data unavailable — proceeding without HTF bias")

    print(f"    H1 bars: {len(df)}  |  D1 bars: {len(df_d1) if df_d1 is not None else 'N/A'}")

    # ── Strategy signal ───────────────────────────────────────────────
    print("[5] Running strategy...")
    signal_data = generate_v3_signal(df, df_d1)

    print(f"\n{'─'*55}")
    print(f"  Signal  : {signal_data['signal']}")
    print(f"  Reason  : {signal_data['reason']}")
    print(f"  Score   : {signal_data['score']}/6")
    print(f"  D1 Bias : {signal_data['d1_bias']}")
    print(f"  Session : {signal_data['session']['session']}")
    print(f"  Trend   : {signal_data['structure']['trend']}")
    print(f"  Pullback: {signal_data['structure']['pullback_pct']}%")
    print(f"  CHOCH   : {signal_data['structure']['CHOCH']}")
    print(f"  BOS ↑   : {signal_data['structure']['BOS_BULLISH']}")
    print(f"  BOS ↓   : {signal_data['structure']['BOS_BEARISH']}")
    print(f"  Sweep ↑ : {signal_data['liquidity']['SWEEP_HIGH']}")
    print(f"  Sweep ↓ : {signal_data['liquidity']['SWEEP_LOW']}")
    print(f"  EqHighs : {signal_data['liquidity']['equal_high_count']}")
    print(f"  EqLows  : {signal_data['liquidity']['equal_low_count']}")

    ext = signal_data["extension"]
    buy_dist  = f"+{ext['buy_distance']}"  if ext['buy_distance'] is not None and ext['buy_distance'] >= 0 else "N/A"
    sell_dist = f"-{ext['sell_distance']}" if ext['sell_distance'] is not None and ext['sell_distance'] >= 0 else "N/A"
    print(f"  Ext BUY : {ext['extended_buy']}  ({buy_dist} pts | threshold {ext['threshold']})")
    print(f"  Ext SELL: {ext['extended_sell']}  ({sell_dist} pts | threshold {ext['threshold']})")

    if signal_data["confluence_reasons"]:
        print(f"\n  Confluence factors:")
        for r in signal_data["confluence_reasons"]:
            print(f"    ✓ {r}")

    print(f"{'─'*55}\n")

    if signal_data["signal"] == "HOLD":
        return

    # ── Trade levels ──────────────────────────────────────────────────
    print("[6] Calculating trade levels...")

    # Determine SL mode based on how the signal was generated
    reason = signal_data["reason"]
    if "BOS continuation" in reason:
        entry_type = "bos_continuation"
    elif "Post-CHOCH" in reason:
        entry_type = "post_choch"
    elif "retrace" in reason.lower():
        entry_type = "retrace"
    else:
        entry_type = "normal"

    levels = calculate_trade_levels(
        df,
        signal_data["signal"],
        signal_data["structure"],
        entry_type=entry_type
    )

    if levels is None:
        print("Trade level calculation failed — no trade")
        return

    print(f"    Entry  : {levels['entry']}")
    print(f"    SL     : {levels['stop_loss']}  [{levels['entry_type']} SL]")
    print(f"    TP     : {levels['take_profit']}")
    print(f"    RR     : 1:{levels['rr_ratio']}")
    print(f"    ATR    : {levels['atr']}")

    # ── Position size ─────────────────────────────────────────────────
    lot = calculate_position_size(SYMBOL, levels["risk_distance"], risk_percent=1.0)
    print(f"    Lot    : {lot}")

    # ── Execute ───────────────────────────────────────────────────────
    print("[7] Executing trade...")
    result = place_trade_v3(
        SYMBOL,
        signal_data["signal"],
        lot,
        levels["stop_loss"],
        levels["take_profit"]
    )

    if result and result.retcode == mt5.TRADE_RETCODE_DONE:
        print("✓ Trade executed successfully")
        return result

    print("✗ Trade execution failed")
    return None


def main():

    if not connect_mt5():
        return

    print(f"Bot running — cycle every {SLEEP_SECONDS // 60} minutes")

    while True:
        try:
            bot_cycle()
        except Exception as e:
            print(f"Bot cycle error: {e}")

        print(f"\nSleeping {SLEEP_SECONDS // 60} min...\n")
        time.sleep(SLEEP_SECONDS)


if __name__ == "__main__":
    main()
