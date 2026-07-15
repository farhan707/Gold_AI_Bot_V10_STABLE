import MetaTrader5 as mt5
import pandas as pd
import pandas_ta as ta


def _build_df(rates):
    """Convert raw MT5 rates to a clean DataFrame with indicators."""

    df = pd.DataFrame(rates)
    df["time"] = pd.to_datetime(df["time"], unit="s")

    df["EMA50"]  = ta.ema(df["close"], length=50)
    df["EMA200"] = ta.ema(df["close"], length=200)
    df["RSI"]    = ta.rsi(df["close"], length=14)
    df["ATR"]    = ta.atr(df["high"], df["low"], df["close"], length=14)

    return df


def get_market_data(symbol="XAUUSD", timeframe=mt5.TIMEFRAME_H1, bars=500):
    """
    Primary H1 data used by strategy and trade manager.
    Returns DataFrame with OHLCV + EMA50 / EMA200 / RSI / ATR.
    """

    rates = mt5.copy_rates_from_pos(symbol, timeframe, 0, bars)

    if rates is None or len(rates) == 0:
        print(f"Market data unavailable ({symbol} H1)")
        return None

    df = _build_df(rates)

    if df.empty:
        print("Empty H1 dataframe")
        return None

    return df


def get_market_data_d1(symbol="XAUUSD", bars=100):
    """
    Daily (D1) data used only for higher-timeframe bias.
    Returns DataFrame with OHLCV + EMA50 / EMA200 / ATR.
    """

    rates = mt5.copy_rates_from_pos(symbol, mt5.TIMEFRAME_D1, 0, bars)

    if rates is None or len(rates) == 0:
        print(f"D1 data unavailable ({symbol})")
        return None

    df = _build_df(rates)

    if df.empty:
        print("Empty D1 dataframe")
        return None

    return df


def get_d1_bias(df_d1):
    """
    Derive a simple higher-timeframe directional bias from the D1 chart.

    Rules (in priority order):
      1. If last close > EMA200  → BULLISH
         If last close < EMA200  → BEARISH
      2. If EMA200 not yet ready (< 200 bars) fall back to EMA50 slope.
      3. Returns "NEUTRAL" when neither condition is clear.
    """

    if df_d1 is None or df_d1.empty:
        return "NEUTRAL"

    last = df_d1.iloc[-1]

    # Primary: price vs EMA200
    if pd.notna(last["EMA200"]):
        if last["close"] > last["EMA200"]:
            return "BULLISH"
        elif last["close"] < last["EMA200"]:
            return "BEARISH"

    # Fallback: EMA50 slope over last 5 days
    if pd.notna(last["EMA50"]) and len(df_d1) >= 6:
        prev_ema50 = df_d1["EMA50"].iloc[-6]
        if last["EMA50"] > prev_ema50:
            return "BULLISH"
        elif last["EMA50"] < prev_ema50:
            return "BEARISH"

    return "NEUTRAL"
