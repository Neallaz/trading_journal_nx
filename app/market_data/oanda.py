"""OANDA candles - the same feed TradingView shows for OANDA:XAUUSD, OANDA:EURUSD, ... (so prices and times match, no offset).

Needs a free OANDA *demo* (fxTrade Practice) account and its API token (account portal -> "Manage API Access").
Reading prices never places orders. The token is stored in DATA_DIR/.oanda_token (or the OANDA_TOKEN environment variable)
and is never sent anywhere except to OANDA.

Candles use the 17:00 America/New_York day, like TradingView's forex charts (OANDA's default alignment).
"""
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request

import pandas as pd
from fastapi import APIRouter, HTTPException, Request

from app.config import DATA_DIR

HOSTS = ['https://api-fxpractice.oanda.com', 'https://api-fxtrade.oanda.com']
GRAN = {1: 'M1', 5: 'M5', 15: 'M15', 30: 'M30', 60: 'H1', 120: 'H2', 240: 'H4', 1440: 'D', 10080: 'W'}
PRICE_KEY = {'B': 'bid', 'M': 'mid', 'A': 'ask'}
CCY = {'USD', 'EUR', 'GBP', 'JPY', 'CHF', 'AUD', 'NZD', 'CAD', 'NOK', 'SEK', 'DKK', 'PLN', 'TRY', 'ZAR', 'MXN', 'SGD', 'HKD', 'CNH', 'HUF', 'CZK', 'THB'}
ALIASES = {'XAUUSD': 'XAU_USD', 'GOLD': 'XAU_USD', 'XAGUSD': 'XAG_USD', 'SILVER': 'XAG_USD', 'XPTUSD': 'XPT_USD', 'XPDUSD': 'XPD_USD',
           'USOIL': 'WTICO_USD', 'WTI': 'WTICO_USD', 'WTICOUSD': 'WTICO_USD', 'UKOIL': 'BCO_USD', 'BRENT': 'BCO_USD', 'BCOUSD': 'BCO_USD',
           'US30': 'US30_USD', 'DJI': 'US30_USD', 'NAS100': 'NAS100_USD', 'NDX': 'NAS100_USD', 'US100': 'NAS100_USD',
           'SPX500': 'SPX500_USD', 'SPX': 'SPX500_USD', 'US500': 'SPX500_USD', 'US2000': 'US2000_USD',
           'GER40': 'DE30_EUR', 'DE30': 'DE30_EUR', 'DE40': 'DE30_EUR', 'UK100': 'UK100_GBP', 'JP225': 'JP225_USD', 'FR40': 'FR40_EUR',
           'EU50': 'EU50_EUR', 'AU200': 'AU200_AUD', 'HK33': 'HK33_HKD'}
_HOST_OK = {}
_PRICE_FILE_DEFAULT = 'B'      # TradingView draws OANDA charts from the bid price


def token_file():
    return DATA_DIR / '.oanda_token'


def token() -> str:
    t = os.getenv('OANDA_TOKEN', '').strip()
    if t:
        return t
    try:
        return token_file().read_text().strip()
    except OSError:
        return ''


def price_component() -> str:
    p = os.getenv('OANDA_PRICE', _PRICE_FILE_DEFAULT).strip().upper()
    return p if p in PRICE_KEY else _PRICE_FILE_DEFAULT


def instrument(symbol):
    """TradingView symbol -> OANDA instrument name, or None if it is not something OANDA quotes."""
    ex, _, s = str(symbol).upper().rpartition(':')
    s = s.strip()
    if ex.split(':')[-1] not in ('', 'OANDA', 'FX', 'FX_IDC', 'FOREXCOM', 'PEPPERSTONE', 'FXCM', 'ICMARKETS', 'SAXO', 'EIGHTCAP', 'CAPITALCOM', 'TVC', 'FOREX', 'CMCMARKETS', 'VANTAGE', 'SKILLING'):
        return None
    if s in ALIASES:
        return ALIASES[s]
    if len(s) == 6 and s[:3] in CCY and s[3:] in CCY:
        return f'{s[:3]}_{s[3:]}'
    m = re.fullmatch(r'([A-Z0-9]{2,8}?)(USD|EUR|GBP|JPY|AUD|CAD|CHF|HKD|SGD)', s)
    if m and any(ch.isdigit() for ch in m.group(1)):          # US30USD, NAS100USD, SPX500USD, DE30EUR ...
        return f'{m.group(1)}_{m.group(2)}'
    return None


def configured() -> bool:
    return bool(token())


def _hosts():
    override = os.getenv('OANDA_API_URL', '').strip().rstrip('/')
    if override:
        return [override]
    first = _HOST_OK.get('host')
    return [first] + [h for h in HOSTS if h != first] if first else list(HOSTS)


def _get(path_qs):
    tok = token()
    if not tok:
        raise ConnectionError('No OANDA token configured')
    last = None
    for host in _hosts():
        req = urllib.request.Request(host + path_qs, headers={'Authorization': f'Bearer {tok}', 'Accept-Datetime-Format': 'UNIX', 'User-Agent': 'trading-journal'})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                _HOST_OK['host'] = host
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            body = ''
            try:
                body = json.loads(e.read()).get('errorMessage', '')
            except Exception:
                pass
            if e.code in (401, 403):
                last = PermissionError(f'OANDA rejected the token (HTTP {e.code}) {body}'.strip())
                continue                                      # a demo token only works on the practice host and vice versa
            if e.code == 404:
                raise ValueError(f'OANDA does not know this instrument ({body or "HTTP 404"})')
            raise ValueError(f'OANDA HTTP {e.code}: {body}')
        except urllib.error.URLError as e:
            last = ConnectionError(f'OANDA unreachable ({e.reason})')
    raise last or ConnectionError('OANDA unreachable')


def _ts(v):
    try:
        return pd.Timestamp(float(v), unit='s', tz='UTC')
    except (TypeError, ValueError):
        return pd.Timestamp(v).tz_convert('UTC') if pd.Timestamp(v).tzinfo else pd.Timestamp(v, tz='UTC')


def fetch_oanda(symbol, tf, start, end, price=None):
    inst = instrument(symbol)
    if not inst:
        raise ValueError(f'{symbol} is not an OANDA instrument')
    gran = GRAN.get(int(tf))
    if not gran:
        raise ValueError(f'OANDA has no {tf}m timeframe')
    p = (price or price_component()).upper()
    key = PRICE_KEY[p]
    start, end = pd.Timestamp(start), pd.Timestamp(end)
    rows, cur, first = [], start, True
    while cur < end:
        q = urllib.parse.urlencode({'price': p, 'granularity': gran, 'from': f'{cur.timestamp():.0f}', 'count': 5000,
                                    'includeFirst': 'true' if first else 'false', 'alignmentTimezone': 'America/New_York', 'dailyAlignment': 17})
        data = _get(f'/v3/instruments/{inst}/candles?{q}')
        cs = data.get('candles') or []
        if not cs:
            break
        for c in cs:
            if c.get('complete') and key in c:
                t = _ts(c['time'])
                if t > end:
                    cs = []
                    break
                k = c[key]
                rows.append((t, float(k['o']), float(k['h']), float(k['l']), float(k['c']), float(c.get('volume', 0))))
        last = _ts(cs[-1]['time']) if cs else end
        if len(data.get('candles') or []) < 5000 or last <= cur:
            break
        cur, first = last, False
    if not rows:
        raise ValueError(f'OANDA returned no candles for {inst} in this range')
    df = pd.DataFrame(rows, columns=['t', 'Open', 'High', 'Low', 'Close', 'Volume']).set_index('t')
    return df[~df.index.duplicated(keep='last')].sort_index()


router = APIRouter()


@router.get('/api/oanda')
def oanda_status():
    return {'configured': configured(), 'price': price_component()}


@router.put('/api/oanda')
async def oanda_save(request: Request):
    tok = str((await request.json()).get('token', '')).strip()
    if not re.fullmatch(r'[A-Za-z0-9._-]{16,200}', tok):
        raise HTTPException(400, 'That does not look like an OANDA API token (letters, digits and dashes, usually 65 characters).')
    old = os.environ.get('OANDA_TOKEN')
    os.environ['OANDA_TOKEN'] = tok
    try:
        end = pd.Timestamp.now(tz='UTC')
        df = fetch_oanda('OANDA:XAUUSD', 60, end - pd.Timedelta(days=4), end)
    except Exception as e:
        raise HTTPException(400, f'Token test failed: {e}')
    finally:
        if old is None:
            os.environ.pop('OANDA_TOKEN', None)
        else:
            os.environ['OANDA_TOKEN'] = old
    token_file().parent.mkdir(parents=True, exist_ok=True)
    token_file().write_text(tok)
    try:
        token_file().chmod(0o600)
    except OSError:
        pass
    return {'ok': True, 'message': f'OANDA token works ({len(df)} test candles). Candles will now be downloaded from OANDA.'}


@router.delete('/api/oanda')
def oanda_remove():
    token_file().unlink(missing_ok=True)
    return {'ok': True}
