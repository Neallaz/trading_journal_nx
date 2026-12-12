"""Candles straight from YOUR MetaTrader 5 terminal: the exact prices and times your broker showed when you traded.

Uses MetaQuotes' official Python package (``pip install MetaTrader5``). Limits that come from that package, not from this app:
  * Windows only, and the MT5 terminal must be installed, running and logged in on the same computer as this journal.
  * MT5 only (MT4 has no official Python API: export CSV from MT4 and import it instead).
Reading candles never places orders or changes anything in the terminal.

The terminal reports candle times in broker SERVER time. The conversion to UTC is chosen automatically: each candidate setting is
tried and the one that puts your real fills inside their candles wins (the result is remembered in DATA_DIR/mt5_state.json).
Override with MT5_SERVER_TZ (NYCLOSE, UTC+3, Europe/Athens ...). Broker symbol names with suffixes (XAUUSDm, GBPUSD.a) are found
automatically; force a name in DATA_DIR/mt5_symbols.json like {"OANDA:XAUUSD": "GOLD"}. MT5_PATH can point to terminal64.exe.
"""
import json
import os
import threading
import time

import pandas as pd

from app.config import DATA_DIR
from app.market_data import metatrader as MT
from app.market_data.tradingview_csv_provider import symbol_key

STATE_FILE = DATA_DIR / 'mt5_state.json'
SYMBOLS_FILE = DATA_DIR / 'mt5_symbols.json'
TF_NAME = {1: 'M1', 5: 'M5', 15: 'M15', 30: 'M30', 60: 'H1', 120: 'H2', 240: 'H4', 1440: 'D1', 10080: 'W1'}
_lock = threading.RLock()
_names_cache = {}


def _module():
    try:
        import MetaTrader5 as mt5
        return mt5
    except Exception:
        return None


def available() -> bool:
    """The Python package is installed (it only exists for Windows)."""
    return _module() is not None


def _init(mt5):
    ok = mt5.initialize(os.environ['MT5_PATH']) if os.getenv('MT5_PATH') else mt5.initialize()
    if not ok:
        raise ConnectionError(f'MetaTrader 5 terminal not reachable ({mt5.last_error()}). Open the terminal, log in to your account, and try again.')


def status() -> dict:
    mt5 = _module()
    if mt5 is None:
        return {'available': False, 'connected': False,
                'message': 'MetaTrader 5 package not installed (Windows only): pip install MetaTrader5'}
    with _lock:
        try:
            _init(mt5)
            acc = mt5.account_info()
            return {'available': True, 'connected': True, 'broker': getattr(acc, 'company', ''), 'server': getattr(acc, 'server', ''),
                    'tz': _state().get('tz'), 'message': 'Connected to your MetaTrader 5 terminal.'}
        except Exception as e:
            return {'available': True, 'connected': False, 'message': str(e)}


def _state():
    try:
        return json.loads(STATE_FILE.read_text(encoding='utf-8'))
    except Exception:
        return {}


def _save_state(s):
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(s, indent=1), encoding='utf-8')


def resolve(symbol: str) -> str:
    """Journal symbol (OANDA:XAUUSD, GBPUSD, ...) -> the exact name in your terminal."""
    mt5 = _module()
    try:
        forced = json.loads(SYMBOLS_FILE.read_text(encoding='utf-8'))
    except Exception:
        forced = {}
    key = symbol_key(symbol)
    want = forced.get(symbol) or forced.get(key)
    names = [s.name for s in (mt5.symbols_get() or [])]
    if not names:
        raise ValueError('The terminal returned no symbols (is it logged in?).')
    low = {n.upper(): n for n in names}
    if want:
        if want.upper() in low:
            return low[want.upper()]
        raise ValueError(f'mt5_symbols.json maps {symbol} to "{want}", which is not in your terminal.')
    if key in low:
        return low[key]
    cands = [n for n in names if n.upper().startswith(key) or n.upper().replace('.', '').replace('_', '').startswith(key)]
    if not cands and key == 'XAUUSD':
        cands = [n for n in names if n.upper().startswith('GOLD')]
    if not cands:
        raise ValueError(f'{key} was not found in your MetaTrader 5 symbol list. Show it in Market Watch, or map it in {SYMBOLS_FILE.name}.')
    return sorted(cands, key=lambda n: (len(n), n))[0]


def _server_wall_from_utc(ts: pd.Timestamp, tz: str) -> pd.Timestamp:
    """Inverse of MT.to_utc: UTC instant -> broker server wall clock (naive)."""
    import re
    ts = ts.tz_convert('UTC')
    if tz.upper() == 'NYCLOSE':
        return ts.tz_convert('America/New_York').tz_localize(None) + pd.Timedelta(hours=7)
    m = re.fullmatch(r'(?:UTC|GMT)\s*([+-]\d{1,2})?', tz, re.I)
    if m:
        return ts.tz_localize(None) + pd.Timedelta(hours=int(m.group(1) or 0))
    return ts.tz_convert(tz).tz_localize(None)


def _rates(mt5, name, tf, wall0, wall1) -> pd.DataFrame:
    const = getattr(mt5, f'TIMEFRAME_{TF_NAME[int(tf)]}')
    a, b = wall0.tz_localize('UTC').to_pydatetime(), wall1.tz_localize('UTC').to_pydatetime()      # the package treats these as server time
    r = mt5.copy_rates_range(name, const, a, b)
    if r is None or len(r) == 0:
        raise ValueError(f'MetaTrader returned no {TF_NAME[int(tf)]} candles for {name} ({mt5.last_error()}). Scroll that chart back in the terminal '
                         '(Home key) so the history is downloaded, and check Tools > Options > Charts > Max bars in chart.')
    df = pd.DataFrame(r)
    out = pd.DataFrame({'Open': df['open'], 'High': df['high'], 'Low': df['low'], 'Close': df['close'],
                        'Volume': df['tick_volume'] if 'tick_volume' in df else 0.0})
    out.index = pd.DatetimeIndex(pd.to_datetime(df['time'], unit='s'), name='Date')
    return out[~out.index.duplicated(keep='last')].sort_index()


def _pick_tz(mt5, name, fills):
    env = os.getenv('MT5_SERVER_TZ', '').strip()
    if env:
        return env
    st = _state()
    acc = mt5.account_info()
    key = f"{getattr(acc, 'server', '')}"
    if st.get('server') == key and st.get('tz') and (st.get('fit') or 0) >= 0.8:
        return st['tz']
    pts = sorted(f for f in (fills or []) if f[1])[-60:]
    best_tz, best_fit = 'NYCLOSE', None
    if pts:
        probe = _rates(mt5, name, 5, _server_wall_from_utc(pts[0][0] - pd.Timedelta(days=1), 'NYCLOSE'), _server_wall_from_utc(pts[-1][0] + pd.Timedelta(days=1), 'NYCLOSE'))
        scores = []
        for cand in MT.CANDIDATES:
            d = probe.copy(); d.index = MT.to_utc(probe.index, cand); d = d[d.index.notna()]
            f, n = MT.fit(d, pts)
            scores.append((-1 if n == 0 or f != f else f, cand))
        scores.sort(key=lambda x: (-x[0], MT.CANDIDATES.index(x[1])))
        if scores and scores[0][0] >= 0:
            best_fit, best_tz = scores[0]
    _save_state({'server': key, 'tz': best_tz, 'fit': best_fit})
    return best_tz


def fetch_mt5(symbol, tf, start, end, fills=None) -> pd.DataFrame:
    mt5 = _module()
    if mt5 is None:
        raise ValueError('MetaTrader 5 package not installed (Windows only: pip install MetaTrader5)')
    if int(tf) not in TF_NAME:
        raise ValueError(f'MetaTrader 5 has no {tf}m timeframe')
    with _lock:
        _init(mt5)
        name = resolve(symbol)
        mt5.symbol_select(name, True)
        tz = _pick_tz(mt5, name, fills)
        start, end = pd.Timestamp(start).tz_convert('UTC'), pd.Timestamp(end).tz_convert('UTC')
        raw = _rates(mt5, name, tf, _server_wall_from_utc(start, tz) - pd.Timedelta(days=1), _server_wall_from_utc(end, tz) + pd.Timedelta(days=1))
    raw.index = MT.to_utc(raw.index, tz)
    df = raw[raw.index.notna()]
    df = df[(df.index >= start) & (df.index <= end)]
    df = df[df.index + pd.Timedelta(minutes=int(tf)) <= pd.Timestamp.now(tz='UTC') + pd.Timedelta(seconds=5)]     # drop the candle still forming
    if df.empty:
        raise ValueError(f'MetaTrader 5 has no {name} candles between {start:%Y-%m-%d %H:%M} and {end:%Y-%m-%d %H:%M} UTC.')
    return df
