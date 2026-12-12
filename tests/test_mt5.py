import sys
import types

import numpy as np
import pandas as pd
import pytest


def make_fake(server_offset_h=3):
    m = types.ModuleType('MetaTrader5')
    m.TIMEFRAME_M1, m.TIMEFRAME_M5, m.TIMEFRAME_H1, m.TIMEFRAME_D1 = 1, 5, 60, 1440
    m.initialize = lambda *a, **k: True
    m.last_error = lambda: (1, 'ok')
    m.account_info = lambda: types.SimpleNamespace(company='Acme', server='Acme-Live')
    m.symbols_get = lambda: [types.SimpleNamespace(name=n) for n in ('EURUSD', 'XAUUSDm', 'GBPUSD.a', 'BTCUSD')]
    m.symbol_select = lambda n, f: True
    calls = []

    def copy_rates_range(name, tf, a, b):
        calls.append(name)
        idx = pd.date_range(pd.Timestamp(a).tz_localize(None).floor('5min'), pd.Timestamp(b).tz_localize(None), freq='5min')
        n = len(idx)
        base = 3000 + np.arange(n) * 0.1
        return np.array(list(zip([int(t.timestamp()) for t in idx.tz_localize('UTC')], base, base + 1, base - 1, base + .5, [10] * n)),
                        dtype=[('time', '<i8'), ('open', '<f8'), ('high', '<f8'), ('low', '<f8'), ('close', '<f8'), ('tick_volume', '<i8')])
    m.copy_rates_range = copy_rates_range
    m.calls = calls
    return m


@pytest.fixture
def mt5mod(monkeypatch):
    fake = make_fake()
    monkeypatch.setitem(sys.modules, 'MetaTrader5', fake)
    from app.market_data import mt5
    monkeypatch.setattr(mt5, 'STATE_FILE', mt5.STATE_FILE.parent / 'mt5_state_test.json')
    monkeypatch.setenv('MT5_SERVER_TZ', 'UTC+3')
    return mt5


def test_symbol_resolution(mt5mod):
    assert mt5mod.resolve('OANDA:XAUUSD') == 'XAUUSDm'
    assert mt5mod.resolve('GBPUSD') == 'GBPUSD.a'
    assert mt5mod.resolve('EURUSD') == 'EURUSD'
    with pytest.raises(ValueError):
        mt5mod.resolve('USDJPY')


def test_fetch_converts_server_time_to_utc(mt5mod):
    s, e = pd.Timestamp('2026-10-20 10:00', tz='UTC'), pd.Timestamp('2026-10-20 12:00', tz='UTC')
    df = mt5mod.fetch_mt5('OANDA:XAUUSD', 5, s, e)
    assert str(df.index.tz) == 'UTC' and df.index.min() >= s and df.index.max() <= e
    assert list(df.columns)[:4] == ['Open', 'High', 'Low', 'Close']
    # the fake emits wall-clock times for the requested server-time window; the request must have been shifted by +3 h
    assert df.index.is_monotonic_increasing and len(df) > 20


def test_status_without_package(monkeypatch):
    monkeypatch.setitem(sys.modules, 'MetaTrader5', None)
    from app.market_data import mt5
    assert mt5.available() is False
    assert mt5.status()['connected'] is False


def test_status_connected(mt5mod):
    st = mt5mod.status()
    assert st['connected'] and st['broker'] == 'Acme'
