import MetaTrader5 as mt5

BOT_MAGIC = 20260530


def get_bot_positions(symbol):

    positions = mt5.positions_get(symbol=symbol)

    if positions is None:
        return []

    return [p for p in positions if p.magic == BOT_MAGIC]


def get_current_spread(symbol):

    tick = mt5.symbol_info_tick(symbol)

    if tick is None:
        return None

    return tick.ask - tick.bid


def place_trade_v3(
    symbol,
    signal,
    lot_size,
    stop_loss,
    take_profit,
    max_spread=0.80   # raised from 0.20 — live XAU/USD spread is typically 0.30-0.80
):

    existing = get_bot_positions(symbol)

    if existing:
        print("V3 trade already open")
        return None

    spread = get_current_spread(symbol)

    if spread is None:
        print("No spread data")
        return None

    if spread > max_spread:
        print(f"Spread too high: {spread}")
        return None

    tick = mt5.symbol_info_tick(symbol)

    if tick is None:
        print("No market tick")
        return None

    if signal == "BUY":
        order_type = mt5.ORDER_TYPE_BUY
        price = tick.ask

    elif signal == "SELL":
        order_type = mt5.ORDER_TYPE_SELL
        price = tick.bid

    else:
        print("Invalid signal")
        return None

    request = {
        "action":       mt5.TRADE_ACTION_DEAL,
        "symbol":       symbol,
        "volume":       lot_size,
        "type":         order_type,
        "price":        price,
        "sl":           stop_loss,
        "tp":           take_profit,
        "deviation":    20,
        "magic":        BOT_MAGIC,
        "comment":      "Gold AI Bot V3",
        "type_time":    mt5.ORDER_TIME_GTC,
        "type_filling": mt5.ORDER_FILLING_IOC
    }

    result = mt5.order_send(request)

    # Some live brokers don't support IOC — retry with FOK then RETURN
    if result is not None and result.retcode == 10030:   # INVALID_FILL
        print("IOC fill rejected — retrying with FOK")
        request["type_filling"] = mt5.ORDER_FILLING_FOK
        result = mt5.order_send(request)

    if result is not None and result.retcode == 10030:
        print("FOK fill rejected — retrying with RETURN")
        request["type_filling"] = mt5.ORDER_FILLING_RETURN
        result = mt5.order_send(request)

    print(result)

    
    if result is None:
        return None
    
    
    if result.retcode != mt5.TRADE_RETCODE_DONE:
         print(f"Execution failed: {result.retcode}")
         return None
        
    return result
