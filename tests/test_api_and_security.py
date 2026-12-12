import importlib
import os
import pytest
from fastapi.testclient import TestClient


@pytest.fixture(scope='module')
def demo_data():
    from app.config import DATA_DIR
    from app.demo import build
    build(DATA_DIR)


def client(token=''):
    os.environ['JOURNAL_TOKEN'] = token
    import app.config, app.dashboard.server as s
    importlib.reload(app.config); importlib.reload(s)
    return TestClient(s.app, base_url='http://localhost')


def test_demo_api(demo_data):
    c = client()
    trades = c.get('/api/trades').json()['trades']
    assert len(trades) >= 20 and all(t['symbol'] == 'DEMO:GOLD' for t in trades)
    t = trades[0]
    d = c.get(f'/api/trades/{t["id"]}/candles', params={'tf': '60'})
    assert d.status_code == 200 and len(d.json()['candles']) > 10


def test_pwa_files(demo_data):
    c = client()
    m = c.get('/manifest.webmanifest').json()
    assert m['display'] == 'standalone' and len(m['icons']) >= 2
    sw = c.get('/sw.js')
    assert sw.status_code == 200 and sw.headers['service-worker-allowed'] == '/'
    for i in m['icons']:
        assert c.get(i['src']).status_code == 200


def test_local_mode_rejects_foreign_host():
    c = client()
    assert c.get('/api/trades').status_code == 200
    assert c.get('/api/trades', headers={'host': 'evil.example'}).status_code == 421


def test_token_mode():
    c = client('s3cret')
    assert c.get('/api/trades').status_code == 401
    assert c.get('/').status_code == 401                               # login page
    assert c.get('/healthz').status_code == 200
    assert c.get('/api/trades', headers={'Authorization': 'Bearer s3cret'}).status_code == 200
    assert c.get('/api/trades', headers={'Authorization': 'Bearer nope'}).status_code == 401
    r = c.get('/?token=s3cret', follow_redirects=False)
    assert r.status_code == 303 and r.headers['location'] == '/' and 'tj_auth' in r.cookies
    assert c.get('/api/trades').status_code == 200                      # cookie now set


def test_login_form_and_open_redirect():
    c = client('s3cret')
    assert c.post('/login', data={'token': 'bad'}).status_code == 401
    r = c.post('/login', data={'token': 's3cret', 'next': '//evil.example'}, follow_redirects=False)
    assert r.status_code == 303 and r.headers['location'] == '/'


def test_login_rate_limit():
    from app import security
    security._FAILS.clear()
    c = client('s3cret')
    codes = [c.post('/login', data={'token': 'x'}).status_code for _ in range(10)]
    assert codes[:8] == [401] * 8 and codes[8] == 429
    security._FAILS.clear()
    client('')
