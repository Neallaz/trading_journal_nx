import importlib
import os

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app.market_data import metatrader as MT


@pytest.fixture(scope='module')
def env():
    os.environ['JOURNAL_TOKEN'] = ''
    from app.config import DATA_DIR
    from app.demo import build
    build(DATA_DIR)
    import app.config, app.dashboard.server as s
    importlib.reload(app.config); importlib.reload(s)
    return s, TestClient(s.app, base_url='http://localhost')


def mt5_text(df_utc, server_offset_fn):
    lines = ['<DATE>\t<TIME>\t<OPEN>\t<HIGH>\t<LOW>\t<CLOSE>\t<TICKVOL>\t<VOL>\t<SPREAD>']
    for t, r in df_utc.iterrows():
        st = server_offset_fn(t)
        lines.append(f"{st:%Y.%m.%d}\t{st:%H:%M:%S}\t{r.Open}\t{r.High}\t{r.Low}\t{r.Close}\t{int(r.Volume)}\t0\t12")
    return '\n'.join(lines) + '\n'


def ny_close(t):      # server time = New York time + 7 h
    return (t.tz_convert('America/New_York') + pd.Timedelta(hours=7)).tz_localize(None)


def test_parse_mt5_and_mt4_formats():
    mt5 = '<DATE>\t<TIME>\t<OPEN>\t<HIGH>\t<LOW>\t<CLOSE>\t<TICKVOL>\t<VOL>\t<SPREAD>\n2026.10.30\t18:30:00\t3880.1\t3882.2\t3879.9\t3881.5\t120\t0\t11\n2026.10.30\t18:35:00\t3881.5\t3883\t3881\t3882\t99\t0\t11\n'
    d = MT.read_naive(mt5)
    assert len(d) == 2 and d.index[0] == pd.Timestamp('2026-10-30 18:30') and d.High.iloc[0] == 3882.2 and d.Volume.iloc[1] == 99
    mt4 = '2026.10.30,18:30,3880.1,3882.2,3879.9,3881.5,120\n2026.10.30,18:35,3881.5,3883,3881,3882,99\n'
    assert MT.read_naive(mt4).Close.iloc[1] == 3882
    daily = '2026.10.29,3900,3910,3890,3895,1000\n2026.10.30,3895,3899,3870,3875,2000\n'
    assert MT.read_naive(daily).index[1] == pd.Timestamp('2026-10-30 00:00')
    assert MT.looks_like_mt(mt5) and MT.looks_like_mt(mt4) and not MT.looks_like_mt('time,open,high,low,close\n1760000000,1,2,0,1\n')
    with pytest.raises(ValueError):
        MT.read_naive('hello\nworld\n')


def test_timezone_conversion():
    idx = pd.DatetimeIndex(['2026-07-01 07:00', '2026-01-05 07:00'])
    assert list(MT.to_utc(idx, 'NYCLOSE')) == [pd.Timestamp('2026-07-01 00:00', tz='UTC') + pd.Timedelta(hours=4), pd.Timestamp('2026-01-05 05:00', tz='UTC')]
    assert MT.to_utc(idx, 'UTC+3')[0] == pd.Timestamp('2026-07-01 04:00', tz='UTC')
    assert MT.to_utc(idx, 'GMT-5')[0] == pd.Timestamp('2026-07-01 12:00', tz='UTC')
    assert MT.to_utc(idx, 'Europe/Athens')[0] == pd.Timestamp('2026-07-01 04:00', tz='UTC')


def test_import_autodetects_server_time_and_never_mixes_feeds(env):
    s, c = env
    from app.demo import make_candles
    five = make_candles()
    t = c.get('/api/trades').json()['trades'][0]
    # 1) broker with New-York-close server time
    r = c.post('/api/import/chart?symbol=DEMO:GOLD&timeframe=5', content=mt5_text(five, ny_close).encode()).json()
    assert r['metatrader'] and r['server_tz'] == 'NYCLOSE' and r['fit'] > 0.95 and r['fills_checked'] >= 20
    assert s.provider.source_of('DEMO:GOLD', '5') == 'mt'
    # 2) a server on fixed UTC+2 is recognised as such (data around US-DST/winter would otherwise misalign by an hour)
    r = c.post('/api/import/chart?symbol=DEMO:GOLD&timeframe=5', content=mt5_text(five, lambda x: (x + pd.Timedelta(hours=2)).tz_localize(None)).encode()).json()
    assert r['server_tz'] == 'UTC+2' and r['fit'] > 0.95
    # 3) the stored candles are exactly the exported ones, in UTC
    got = s.provider.load('DEMO:GOLD', '5')
    assert got.index[0] == five.index[0] and abs(got.Close.iloc[100] - five.Close.iloc[100]) < 1e-9
    # 4) 1H and Daily are built from the imported 5m; nothing is downloaded over MetaTrader data
    s._LOADED.clear()
    assert len(s.provider.load('DEMO:GOLD', '60')) > 1000 and len(s.provider.load('DEMO:GOLD', '1440')) > 40
    with pytest.raises(RuntimeError, match='MetaTrader'):
        s.ensure_data('DEMO:GOLD', '60', force=True)
    d = c.get(f"/api/trades/{t['id']}/candles", params={'tf': '60'}).json()
    assert d['source'] == 'mt' and not d['warnings'] and d['entry_time']


def test_wrong_server_time_is_flagged(env):
    s, c = env
    from app.demo import make_candles
    five = make_candles()
    shifted = lambda x: (x + pd.Timedelta(hours=9)).tz_localize(None)       # nothing in the candidate list
    r = c.post('/api/import/chart?symbol=DEMO:GOLD&timeframe=5', content=mt5_text(five, shifted).encode()).json()
    assert r['fit'] < 0.8


def test_guess_mt_filenames(env):
    s, c = env
    for name, tf in (('XAUUSD_M5.csv', '5'), ('XAUUSD60.csv', '60'), ('XAUUSD,H1.csv', '60'), ('GBPUSD_D1.csv', '1440')):
        g = c.get('/api/guess', params={'filename': name}).json()
        assert g.get('timeframe') == tf and g['symbol'].endswith('USD'), (name, g)
