import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse

import pandas as pd
import pytest

from app.market_data import oanda

T0 = pd.Timestamp('2026-10-26 21:00', tz='UTC')
N = 12000                                           # more than two pages of 5000
SEEN = []


def candle(i):
    t = T0 + pd.Timedelta(minutes=5 * i)
    base = 3880 + i * 0.01
    return {'complete': True, 'volume': 10 + i % 7, 'time': f'{t.timestamp():.9f}',
            'bid': {'o': f'{base:.3f}', 'h': f'{base + 1:.3f}', 'l': f'{base - 1:.3f}', 'c': f'{base + 0.5:.3f}'},
            'mid': {'o': f'{base + .2:.3f}', 'h': f'{base + 1.2:.3f}', 'l': f'{base - .8:.3f}', 'c': f'{base + 0.7:.3f}'}}


class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def do_GET(self):
        u = urlparse(self.path); q = {k: v[0] for k, v in parse_qs(u.query).items()}
        SEEN.append((self.headers.get('Authorization'), self.headers.get('Accept-Datetime-Format'), q))
        if self.headers.get('Authorization') != 'Bearer goodtoken-goodtoken-1234':
            self.send_response(401); self.end_headers(); self.wfile.write(json.dumps({'errorMessage': 'Insufficient authorization'}).encode()); return
        if '/XAU_USD/' not in u.path:
            self.send_response(404); self.end_headers(); self.wfile.write(b'{"errorMessage":"Invalid instrument"}'); return
        start = float(q['from']); count = int(q['count'])
        idx = [i for i in range(N) if (T0 + pd.Timedelta(minutes=5 * i)).timestamp() >= start - (0 if q.get('includeFirst') == 'true' else -1)]
        out = [candle(i) for i in idx[:count]]
        if out:
            out[-1]['complete'] = True
        body = json.dumps({'instrument': 'XAU_USD', 'granularity': q['granularity'], 'candles': out}).encode()
        self.send_response(200); self.send_header('Content-Type', 'application/json'); self.end_headers(); self.wfile.write(body)


@pytest.fixture(scope='module')
def server():
    srv = HTTPServer(('127.0.0.1', 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f'http://127.0.0.1:{srv.server_port}'
    srv.shutdown()


def test_instrument_mapping():
    m = oanda.instrument
    assert m('OANDA:XAUUSD') == 'XAU_USD' and m('EURUSD') == 'EUR_USD' and m('FX:GBPJPY') == 'GBP_JPY'
    assert m('OANDA:US30USD') == 'US30_USD' and m('OANDA:NAS100USD') == 'NAS100_USD' and m('OANDA:SPX500USD') == 'SPX500_USD'
    assert m('OANDA:BCOUSD') == 'BCO_USD' and m('OANDA:DE30EUR') == 'DE30_EUR'
    assert m('BINANCE:BTCUSDT') is None and m('NASDAQ:AAPL') is None and m('COINBASE:BTCUSD') is None


def test_fetch_paginates_and_parses(server, monkeypatch):
    monkeypatch.setenv('OANDA_API_URL', server); monkeypatch.setenv('OANDA_TOKEN', 'goodtoken-goodtoken-1234')
    SEEN.clear()
    df = oanda.fetch_oanda('OANDA:XAUUSD', 5, T0, T0 + pd.Timedelta(minutes=5 * (N - 1)))
    assert len(df) == N and df.index.is_monotonic_increasing and not df.index.duplicated().any()
    assert df.index[0] == T0 and df.Open.iloc[0] == 3880.0 and df.High.iloc[0] == 3881.0      # bid prices by default
    assert len(SEEN) >= 3 and all(a == 'Bearer goodtoken-goodtoken-1234' and fmt == 'UNIX' for a, fmt, _ in SEEN)
    assert SEEN[0][2]['alignmentTimezone'] == 'America/New_York' and SEEN[0][2]['dailyAlignment'] == '17' and SEEN[0][2]['price'] == 'B'
    mid = oanda.fetch_oanda('OANDA:XAUUSD', 5, T0, T0 + pd.Timedelta(minutes=50), price='M')
    assert mid.Open.iloc[0] == 3880.2


def test_end_is_respected(server, monkeypatch):
    monkeypatch.setenv('OANDA_API_URL', server); monkeypatch.setenv('OANDA_TOKEN', 'goodtoken-goodtoken-1234')
    df = oanda.fetch_oanda('OANDA:XAUUSD', 5, T0, T0 + pd.Timedelta(minutes=45))
    assert df.index[-1] == T0 + pd.Timedelta(minutes=45) and len(df) == 10


def test_errors_are_clear(server, monkeypatch):
    monkeypatch.setenv('OANDA_API_URL', server)
    monkeypatch.setenv('OANDA_TOKEN', 'wrong-token-wrong-token')
    with pytest.raises(PermissionError, match='rejected the token'):
        oanda.fetch_oanda('OANDA:XAUUSD', 5, T0, T0 + pd.Timedelta(hours=1))
    monkeypatch.setenv('OANDA_TOKEN', 'goodtoken-goodtoken-1234')
    with pytest.raises(ValueError, match='instrument'):
        oanda.fetch_oanda('OANDA:EURUSD', 5, T0, T0 + pd.Timedelta(hours=1))
    monkeypatch.delenv('OANDA_TOKEN'); 
    monkeypatch.setattr(oanda, 'token_file', lambda: oanda.DATA_DIR / 'no-such-file')
    with pytest.raises(ConnectionError, match='No OANDA token'):
        oanda.fetch_oanda('OANDA:XAUUSD', 5, T0, T0 + pd.Timedelta(hours=1))


def test_server_prefers_oanda_replaces_other_feeds_and_never_downgrades(server, monkeypatch):
    import importlib, os
    from fastapi.testclient import TestClient
    from app.models import Trade
    monkeypatch.setenv('OANDA_API_URL', server); monkeypatch.setenv('OANDA_TOKEN', 'goodtoken-goodtoken-1234'); monkeypatch.setenv('JOURNAL_TOKEN', ''); monkeypatch.setenv('OFFLINE', 'false')
    import app.config, app.dashboard.server as s
    importlib.reload(app.config); importlib.reload(s)
    from app.db import database as db
    t_in = T0 + pd.Timedelta(hours=4)
    db.upsert_trade(Trade(external_id='oanda-t1', symbol='OANDA:XAUUSD', side='LONG', quantity=1, entry_price=3885.0, exit_price=3890.0,
                          entry_time=t_in.isoformat(), exit_time=(t_in + pd.Timedelta(hours=1)).isoformat(), pnl=5.0))
    old = pd.DataFrame({'Open': 3000.0, 'High': 3001.0, 'Low': 2999.0, 'Close': 3000.5, 'Volume': 1}, index=pd.date_range(T0, periods=200, freq='5min'))
    s.provider.save_df(old, 'OANDA:XAUUSD', '5', source='yahoo', replace=True)
    s._LOADED.clear(); s._FAILED.clear()
    msg = s.ensure_data('OANDA:XAUUSD', '5', force=True)
    assert msg.startswith('oanda:') and s.provider.source_of('OANDA:XAUUSD', '5') == 'oanda'
    got = s.provider.load('OANDA:XAUUSD', '5')
    assert float(got.Open.iloc[0]) > 3800 and len(got) > 250                  # the 3000-priced Yahoo candles are gone
    # token breaks later: stored OANDA data must stay, with a clear message
    monkeypatch.setenv('OANDA_TOKEN', 'wrong-token-wrong-token'); s._LOADED.clear()
    with pytest.raises(RuntimeError, match='kept'):
        s.ensure_data('OANDA:XAUUSD', '5', force=True)
    assert s.provider.source_of('OANDA:XAUUSD', '5') == 'oanda'
    # settings endpoint validates the token by really calling OANDA
    monkeypatch.delenv('OANDA_TOKEN')
    c = TestClient(s.app, base_url='http://localhost')
    assert c.put('/api/oanda', json={'token': 'short'}).status_code == 400
    assert c.put('/api/oanda', json={'token': 'wrong-token-wrong-token'}).status_code == 400
    assert not oanda.configured()
    r = c.put('/api/oanda', json={'token': 'goodtoken-goodtoken-1234'})
    assert r.status_code == 200 and oanda.configured()
    assert c.get('/api/oanda').json() == {'configured': True, 'price': 'B'}          # the token itself is never returned
    assert c.delete('/api/oanda').status_code == 200 and not oanda.configured()

    monkeypatch.setenv('OFFLINE', 'true'); importlib.reload(app.config)
