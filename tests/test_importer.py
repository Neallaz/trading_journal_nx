import io
import pandas as pd
from app.journal.importer import pair_orders, load_csv

ORDERS = """Symbol,Side,Type,Qty,Limit Price,Stop Price,Fill Price,Status,Placing Time,Closing Time,Order ID,Margin
DEMO:GOLD,Buy,Market,1,,,3000,Filled,2026-10-01 09:10:00,2026-10-01 09:10:00,1,300
DEMO:GOLD,Sell,Limit,1,3010,,3010,Filled,2026-10-01 09:10:00,2026-10-01 10:00:00,2,
DEMO:GOLD,Sell,Stop,1,,2995,,Cancelled,2026-10-01 09:10:00,2026-10-01 10:00:00,3,
DEMO:GOLD,Sell,Market,1,,,3050,Filled,2026-10-02 09:10:00,2026-10-02 09:10:00,4,305
DEMO:GOLD,Buy,Stop,1,,3060,3060,Filled,2026-10-02 09:10:00,2026-10-02 09:40:00,5,
DEMO:GOLD,Buy,Limit,1,3030,,,Cancelled,2026-10-02 09:10:00,2026-10-02 09:40:00,6,
"""


def test_order_history_is_paired_with_sl_tp(tmp_path):
    f = tmp_path / 'orders.csv'; f.write_text(ORDERS)
    trades = sorted(load_csv(f), key=lambda t: t.entry_time)
    assert len(trades) == 2
    long, short = trades
    assert (long.side, long.entry_price, long.exit_price, long.pnl) == ('LONG', 3000, 3010, 10)
    assert (long.take_profit, long.stop_loss) == (3010, 2995)
    assert (short.side, short.entry_price, short.exit_price, short.pnl) == ('SHORT', 3050, 3060, -10)
    assert (short.take_profit, short.stop_loss) == (3030, 3060)


def test_roundtrip_csv(tmp_path):
    f = tmp_path / 't.csv'
    f.write_text('symbol,side,quantity,entry_price,entry_time,exit_price,exit_time,pnl\nX:Y,LONG,1,100,2026-10-09T10:35:00Z,105,2026-10-09T13:20:00Z,5\n')
    (t,) = load_csv(f)
    assert t.symbol == 'X:Y' and t.side == 'LONG' and t.pnl == 5


def test_same_file_gives_stable_ids(tmp_path):
    f = tmp_path / 'orders.csv'; f.write_text(ORDERS)
    assert [t.external_id for t in load_csv(f)] == [t.external_id for t in load_csv(f)]
