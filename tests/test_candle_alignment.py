import lzma, struct
import numpy as np
import pandas as pd
from app.market_data import fetchers as F
from app.market_data.tradingview_csv_provider import resample


def test_daily_is_17h_new_york_across_dst():
    idx = pd.date_range('2026-03-05 20:00', '2026-03-12 22:00', freq='1h', tz='UTC')      # US DST starts Mar 8
    idx = idx[~((idx.dayofweek == 5) | ((idx.dayofweek == 4) & (idx.hour >= 21)) | ((idx.dayofweek == 6) & (idx.hour < 22)))]
    df = pd.DataFrame({'Open': 1., 'High': 2., 'Low': 0., 'Close': 1.5, 'Volume': 1}, index=idx)
    d = resample(df, 1440).index.tz_convert('America/New_York')
    assert set(d.strftime('%H:%M')) == {'17:00'}


def _bi5(rows, order):
    return lzma.compress(b''.join(struct.pack('>5If', *order(r), 1.0) for r in rows), format=lzma.FORMAT_ALONE)


def test_dukascopy_parser_orders():
    rng = np.random.default_rng(1); p = 1920000; rows = []
    for i in range(200):
        o = p; c = o + int(rng.normal(0, 150)); h = max(o, c) + int(abs(rng.normal(0, 80))) + 1; l = min(o, c) - int(abs(rng.normal(0, 80))) - 1
        p = c; rows.append((i * 60, o, c, h, l))
    day = pd.Timestamp('2026-09-10', tz='UTC')
    for order in (lambda r: (r[0], r[1], r[2], r[4], r[3]), lambda r: (r[0], r[1], r[3], r[4], r[2])):   # open,close,low,high / open,high,low,close
        df = F._parse_duka(_bi5(rows, order), day, ref_price=1900)
        assert np.allclose(df.Open, [r[1] / 1000 for r in rows]) and np.allclose(df.Close, [r[2] / 1000 for r in rows])
        assert np.allclose(df.High, [r[3] / 1000 for r in rows]) and np.allclose(df.Low, [r[4] / 1000 for r in rows])


def test_dukascopy_codes():
    assert F.dukascopy_code('OANDA:XAUUSD') == 'XAUUSD' and F.dukascopy_code('FX:EURUSD') == 'EURUSD'
    assert F.dukascopy_code('BINANCE:BTCUSDT') is None and F.dukascopy_code('NASDAQ:AAPL') is None


def test_best_shift_detects_time_error_and_ignores_constant_offset():
    import sys, pathlib
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'tools'))
    from check_feeds import best_shift
    from app.demo import make_candles
    df = make_candles().iloc[:12000]
    df = df.resample('1h').agg({'Open': 'first', 'High': 'max', 'Low': 'min', 'Close': 'last', 'Volume': 'sum'}).dropna()
    rng = np.random.default_rng(0)
    pick = df.index[200:900][rng.choice(700, 40, replace=False)]
    fills = [(t + pd.Timedelta(minutes=17), float(df.loc[t, 'Low'] + (df.loc[t, 'High'] - df.loc[t, 'Low']) * rng.random()) + 5.0) for t in pick]   # +5 = spot/futures offset
    ok = best_shift(df, fills)
    assert ok[0] == 0 and ok[2] > 0.95
    wrong = df.copy(); wrong.index = wrong.index + pd.Timedelta(hours=3)          # candles stored 3 h late
    s, best, base, n = best_shift(wrong, fills)
    assert s == -3 or s == 3
    assert best > 0.9 and base < 0.7
