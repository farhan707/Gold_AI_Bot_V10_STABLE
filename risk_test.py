import MetaTrader5 as mt5

from risk_engine import calculate_position_size


if not mt5.initialize():
    print("MT5 connection failed")
    quit()

print("MT5 connected")

lot = calculate_position_size(
    symbol="XAUUSD",
    stop_loss_distance=25,
    risk_percent=1
)

print(f"Calculated lot: {lot}")

mt5.shutdown()
