import io
import importlib
import os
import zipfile

import pandas as pd
import pytest
from fastapi.testclient import TestClient
from PIL import Image


@pytest.fixture(scope='module')
def env():
    os.environ['JOURNAL_TOKEN'] = ''
    from app.config import DATA_DIR
    from app.demo import build
    build(DATA_DIR)
    import app.config, app.dashboard.server as s
    importlib.reload(app.config); importlib.reload(s)
    return s, TestClient(s.app, base_url='http://localhost')


def png(color=(200, 30, 30)):
    b = io.BytesIO(); Image.new('RGB', (40, 30), color).save(b, 'PNG'); return b.getvalue()


def test_attachment_lifecycle(env):
    s, c = env
    tid = c.get('/api/trades').json()['trades'][0]['id']
    assert c.get(f'/api/trades/{tid}/attachments').json()['items'] == []
    r = c.post(f'/api/trades/{tid}/attachments?name=setup.png', content=png())
    assert r.status_code == 200
    a = r.json()
    got = c.get(a['url'])
    assert got.status_code == 200 and got.headers['content-type'] == 'image/png' and got.headers['x-content-type-options'] == 'nosniff'
    assert len(c.get(f'/api/trades/{tid}/attachments').json()['items']) == 1
    # backup contains it
    z = zipfile.ZipFile(io.BytesIO(c.get('/api/backup').content))
    assert any(n.startswith(f'attachments/{tid}/') and n.endswith('.png') for n in z.namelist())
    assert c.delete(a['url']).status_code == 200
    assert c.get(a['url']).status_code == 404


def test_attachment_rejects_bad_input(env):
    s, c = env
    tid = c.get('/api/trades').json()['trades'][0]['id']
    assert c.post(f'/api/trades/{tid}/attachments', content=b'<html><script>alert(1)</script></html>').status_code == 400
    assert c.post(f'/api/trades/{tid}/attachments', content=b'').status_code in (400, 413)
    assert c.post('/api/trades/999999/attachments', content=png()).status_code == 404
    assert c.get(f'/api/trades/{tid}/attachments/..%2F..%2Fjournal.db').status_code in (404, 422)
    assert c.get(f'/api/trades/{tid}/attachments/not-an-id').status_code == 404


def test_restore_ignores_unsafe_attachment_paths(env):
    s, c = env
    b = io.BytesIO()
    with zipfile.ZipFile(b, 'w') as z:
        z.writestr('attachments/1/../../evil.png', b'x'); z.writestr('attachments/1/shell.php', b'x'); z.writestr('attachments/1/abcdef123456.png', png())
    n = c.post('/api/restore', content=b.getvalue()).json()['restored_files']
    assert n == 1


def test_stale_refresh_updates_candles(env, monkeypatch):
    """Regression: ensure_data crashed on every refresh (sqlite Row has no .get), so candles never updated."""
    s, c = env
    from app.demo import make_candles
    full = make_candles()
    monkeypatch.setattr(s.fetchers, 'pick_source', lambda sym: 'yahoo')
    monkeypatch.setattr(s.fetchers, 'dukascopy_code', lambda sym: None)
    monkeypatch.setattr(s.fetchers, 'fetch', lambda sym, tf, lo, hi, source=None, ref_price=None: (full[(full.index >= lo) & (full.index <= hi)], 'yahoo'))
    msg = s.ensure_data('DEMO:GOLD', '60', force=True)
    assert msg.startswith('yahoo:')
    assert s.provider.source_of('DEMO:GOLD', '60') == 'yahoo'


def test_candles_endpoint_refreshes_stale_data(env, monkeypatch):
    """Stored candles end before the trade -> the chart request downloads newer ones instead of warning 'after the last candle'."""
    s, c = env
    from app.demo import make_candles
    full = make_candles()
    t = c.get('/api/trades').json()['trades'][0]
    cut = pd.Timestamp(t['entry_time']) - pd.Timedelta(days=5)
    s.provider.save_df(full[full.index <= cut], 'DEMO:GOLD', '60', source='yahoo', replace=True)
    s._LOADED.clear(); s._REFRESHED.clear()
    monkeypatch.setattr(s.fetchers, 'pick_source', lambda sym: 'yahoo')
    monkeypatch.setattr(s.fetchers, 'dukascopy_code', lambda sym: None)
    monkeypatch.setattr(s.fetchers, 'fetch', lambda sym, tf, lo, hi, source=None, ref_price=None: (full[(full.index >= lo) & (full.index <= hi)], 'yahoo'))
    d = c.get(f"/api/trades/{t['id']}/candles", params={'tf': '60'}).json()
    assert not d.get('warnings') and d['entry_time']


def test_offset_estimate_recovers_feed_shift(env):
    """Fills were made on the original prices; the stored feed is 3.3 lower -> auto offset should come out near +3.3 (never 0)."""
    s, c = env
    from app.demo import make_candles
    full = make_candles()
    shifted = full.copy(); shifted[['Open', 'High', 'Low', 'Close']] -= 3.3
    s.provider.save_df(shifted, 'DEMO:GOLD', '5', source='yahoo', replace=True)
    s._LOADED.clear()
    t = c.get('/api/trades').json()['trades'][0]
    off = s.local_offset('DEMO:GOLD', pd.Timestamp(t['entry_time']))
    assert off is not None and abs(off - 3.3) < 1.0, off


def test_manual_offset_wins_and_can_be_cleared(env):
    s, c = env
    t = c.get('/api/trades').json()['trades'][0]
    assert c.put('/api/offset', json={'symbol': 'DEMO:GOLD', 'value': 2.5}).status_code == 200
    d = c.get(f"/api/trades/{t['id']}/candles", params={'tf': '60'}).json()
    assert d['offset_mode'] == 'manual' and abs(d['price_offset'] - 2.5) < 1e-9
    assert c.put('/api/offset', json={'symbol': 'DEMO:GOLD', 'value': None}).status_code == 200
    assert c.get(f"/api/trades/{t['id']}/candles", params={'tf': '60'}).json()['offset_mode'] == 'none'
    assert c.put('/api/offset', json={'symbol': 'DEMO:GOLD', 'value': 'abc'}).status_code == 400


def test_sessions_match_ny_hours():
    from app.analysis.structures import session_of
    ny = lambda h, m=0: pd.Timestamp(f'2026-10-28 {h:02d}:{m:02d}', tz='America/New_York')
    got = {h: session_of(ny(h)) for h in (19, 20, 23, 0, 1, 2, 4, 5, 6, 7, 10, 11, 12, 15)}
    assert got == {19: 'Other', 20: 'Asia', 23: 'Asia', 0: 'Other', 1: 'Other', 2: 'London', 4: 'London', 5: 'Other', 6: 'Other', 7: 'New York', 10: 'New York', 11: 'Other', 12: 'Other', 15: 'Other'}
    assert session_of(ny(23, 59)) == 'Asia'


def test_one_minute_timeframe_downloads_only_trade_windows(env, monkeypatch):
    s, c = env
    from app.demo import make_candles
    five = make_candles()
    one = five.resample('1min').ffill()                       # synthetic 1-minute candles with the same prices
    calls = []

    def fake(sym, tf, lo, hi, source=None, ref_price=None):
        calls.append((int(tf), lo, hi))
        return one[(one.index >= lo) & (one.index <= hi)], 'yahoo'
    monkeypatch.setattr(s.fetchers, 'pick_source', lambda sym: 'yahoo')
    monkeypatch.setattr(s.fetchers, 'dukascopy_code', lambda sym: None)
    monkeypatch.setattr(s.fetchers, 'fetch', fake)
    s._FAILED.clear()
    s.provider.chart_file('DEMO:GOLD', '1').unlink(missing_ok=True)
    msg = s.ensure_data('DEMO:GOLD', '1', force=True)
    assert msg.startswith('yahoo:') and calls and all(tf == 1 for tf, _, _ in calls)
    n_trades = len(c.get('/api/trades').json()['trades'])
    assert 1 < len(calls) <= n_trades                         # windows around trades, not one range over the whole history
    span_all = max(h for _, _, h in calls) - min(l for _, l, _ in calls)
    assert sum((h - l for _, l, h in calls), pd.Timedelta(0)) < span_all
    t = c.get('/api/trades').json()['trades'][3]
    s._LOADED.clear()
    d = c.get(f"/api/trades/{t['id']}/candles", params={'tf': '1'}).json()
    assert d['label'] == '1m' and len(d['candles']) > 50 and not d['warnings']


def test_candles_are_never_shifted_automatically(env):
    s, c = env
    from app.demo import make_candles
    full = make_candles()
    shifted = full.copy(); shifted[['Open', 'High', 'Low', 'Close']] -= 4.0
    s.provider.save_df(shifted, 'DEMO:GOLD', '5', source='yahoo', replace=True); s._LOADED.clear()
    c.put('/api/offset', json={'symbol': 'DEMO:GOLD', 'value': None})
    t = c.get('/api/trades').json()['trades'][0]
    d = c.get(f"/api/trades/{t['id']}/candles", params={'tf': '5'}).json()
    assert d['price_offset'] == 0 and d['offset_mode'] == 'none'              # the data is exactly what was downloaded
    assert d['suggested_offset'] is not None and abs(d['suggested_offset'] - 4.0) < 1.5   # ...but the mismatch is reported
