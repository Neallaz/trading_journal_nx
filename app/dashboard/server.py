"""Local journal dashboard: JSON API + single-page UI (multi-timeframe charts, adjustable candle window, journal form)."""
import re, io, json, shutil, sqlite3, tempfile, zipfile, uvicorn, numpy as np
from pathlib import Path
import pandas as pd
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import FileResponse, JSONResponse, Response, HTMLResponse
from fastapi.staticfiles import StaticFiles
from app.config import CANDLES_BEFORE, CANDLES_AFTER, DATA_TIMEZONE, DATABASE_PATH, JOURNAL_TOKEN, ALLOW_ANY_HOST, HOST, PORT
from app import security
from app.db import database as db
from app.analytics.stats import calculate
from app.analysis import structures as ST
from app.journal.importer import load_csv
from app.market_data import fetchers
from app.market_data import metatrader as MT
from app.dashboard import extras as X
from app.dashboard import attachments as ATT
from app.market_data import oanda as OANDA
from app.market_data import mt5 as MT5
from app.market_data.tradingview_csv_provider import TradingViewCSVProvider, norm_tf, tf_label, to_utc, symbol_key

STATIC = Path(__file__).parent / 'static'
DEFAULT_TFS = ['1440', '60', '5']  # Daily, 1H, 5m
ALL_TFS = ['10080', '1440', '240', '60', '30', '15', '5', '1']
app = FastAPI(title='Trading Journal')
app.mount('/static', StaticFiles(directory=STATIC), name='static')
provider = TradingViewCSVProvider()
db.init_db()
app.include_router(X.router)
app.include_router(ATT.router)
app.include_router(OANDA.router)
security.install(app, JOURNAL_TOKEN, ALLOW_ANY_HOST)


@app.get('/')
def index():
    return FileResponse(STATIC / 'index.html', headers={'Cache-Control': 'no-cache'})


@app.get('/manifest.webmanifest')
def manifest():
    return JSONResponse({
        'name': 'Trading Journal', 'short_name': 'Journal', 'description': 'Trade journal with multi-timeframe charts',
        'start_url': '/', 'scope': '/', 'display': 'standalone', 'orientation': 'any',
        'background_color': '#0c1016', 'theme_color': '#0c1016',
        'icons': [{'src': '/static/icons/icon-192.png', 'sizes': '192x192', 'type': 'image/png', 'purpose': 'any'},
                  {'src': '/static/icons/icon-512.png', 'sizes': '512x512', 'type': 'image/png', 'purpose': 'any'},
                  {'src': '/static/icons/maskable-512.png', 'sizes': '512x512', 'type': 'image/png', 'purpose': 'maskable'}]},
        media_type='application/manifest+json')


@app.get('/sw.js')
def service_worker():
    return FileResponse(STATIC / 'sw.js', media_type='text/javascript', headers={'Service-Worker-Allowed': '/', 'Cache-Control': 'no-cache'})


@app.get('/api/config')
def config():
    return {'before': CANDLES_BEFORE, 'after': CANDLES_AFTER, 'timeframes': [{'tf': t, 'label': tf_label(t)} for t in DEFAULT_TFS], 'all_timeframes': [{'tf': t, 'label': tf_label(t)} for t in ALL_TFS], 'data_timezone': DATA_TIMEZONE}


def r_multiple(t):
    try:
        e, sl, x = t['entry_price'], t['stop_loss'], t['exit_price']
        if e is None or sl is None or x is None or abs(e - sl) < 1e-12:
            return None
        return ((x - e) if t['side'] == 'LONG' else (e - x)) / abs(e - sl)
    except Exception:
        return None


@app.get('/api/stats/groups')
def stats_groups(by: str = 'tag'):
    """Win rate / average R per setup tag, setup, strategy, symbol, side or killzone. R is unit-free, so it is comparable across symbols."""
    groups = {}
    rows_ = X.enrich([dict(r) for r in db.get_trades()])
    for t in rows_:
        if t['exit_price'] is None:
            continue
        if by == 'tag':
            keys = [x.strip() for x in (t.get('tags') or '').split(',') if x.strip()] or ['(No tag)']
        elif by == 'session':
            keys = [ST.session_of(t['entry_time'])] if t['entry_time'] else ['?']
        elif by == 'checklist':
            try:
                keys = [str(x) for x in json.loads(t.get('checklist') or '[]')] or ['(nothing checked)']
            except Exception:
                keys = ['(nothing checked)']
        elif by == 'mistake':
            keys = [x.strip() for x in (t.get('mistake_tags') or '').split(',') if x.strip()] or ['(no mistake tagged)']
        elif by == 'news':
            keys = ['Near high-impact news' if t.get('near_news') else 'No news nearby']
        elif by == 'risk':
            keys = ['(risk unknown)' if t.get('over_risk') is None else ('Over planned risk' if t['over_risk'] else 'Within planned risk')]
        elif by == 'exec_score':
            keys = [f"{t['exec_score']} / 5" if t.get('exec_score') else '(not rated)']
        elif by == 'plan_followed':
            keys = [{'yes': 'Followed plan', 'partly': 'Partly', 'no': 'Broke plan'}.get(t.get('plan_followed'), '(not set)')]
        else:
            keys = [str(t.get(by) or '').strip() or '(empty)']
        r = r_multiple(t)
        for k in keys:
            g = groups.setdefault(k, {'name': k, 'n': 0, 'wins': 0, 'rs': [], 'pnl': 0.0, 'mfe': [], 'mae': []})
            g['n'] += 1
            g['wins'] += 1 if (t['pnl'] or 0) > 0 else 0
            g['pnl'] += t['pnl'] or 0
            if r is not None:
                g['rs'].append(r)
            ex = excursion(t)
            if ex and ex['mfe_r'] is not None:
                g['mfe'].append(ex['mfe_r']); g['mae'].append(ex['mae_r'])
    out = []
    for g in groups.values():
        rs = g.pop('rs'); mf, ma = g.pop('mfe'), g.pop('mae')
        g['avg_mfe_r'] = sum(mf) / len(mf) if mf else None
        g['avg_mae_r'] = sum(ma) / len(ma) if ma else None
        g['win_rate'] = g['wins'] / g['n'] * 100
        g['avg_r'] = sum(rs) / len(rs) if rs else None
        g['total_r'] = sum(rs) if rs else None
        g['n_r'] = len(rs)
        out.append(g)
    return {'by': by, 'groups': sorted(out, key=lambda g: -g['n'])}


@app.get('/api/trades')
def trades():
    rows = [dict(r) for r in db.get_trades()]
    for r in rows:
        r['r'] = r_multiple(r)
        r['session'] = ST.session_of(r['entry_time']) if r['entry_time'] else None
        r['excursion'] = excursion(r)
    X.enrich(rows)
    return {'trades': rows, 'stats': calculate(list(reversed(rows)))}  # oldest-first for drawdown


@app.get('/api/trades/{tid}')
def trade(tid: int):
    t = db.get_trade(tid)
    if not t:
        raise HTTPException(404, 'Trade not found')
    return t


@app.put('/api/trades/{tid}')
async def update(tid: int, request: Request):
    if not db.get_trade(tid):
        raise HTTPException(404, 'Trade not found')
    db.update_trade(tid, await request.json())
    db.export_csv()
    return db.get_trade(tid)


@app.delete('/api/trades/{tid}')
def delete(tid: int):
    db.delete_trade(tid)
    ATT.remove_all(tid)
    return {'ok': True}


def _series(s, idx):
    return [{'time': int(t.timestamp()), 'value': float(v)} for t, v in zip(idx, s) if v == v and np.isfinite(v)]


def build_analysis(df, full, at, tf, p):
    """Indicators + structures for the visible window, computed with extra history for warm-up."""
    out = {}
    if not any(p.values()):
        return out
    w0, w1 = df.index[0], df.index[-1]
    ctx = full.loc[:w1]
    tail = ctx.iloc[-(len(df) + 600):]
    win = lambda s: s.loc[w0:w1]
    lines, sub = {}, {}
    for n in [int(x) for x in str(p['ema']).split(',') if x.strip().isdigit()][:5]:
        e = win(ST.ema(tail.Close, n)); lines[f'EMA {n}'] = _series(e, e.index)
    if p['vwap']:
        v = win(ST.vwap(tail)); lines['VWAP'] = _series(v, v.index)
    if int(p['rsi']):
        r = win(ST.rsi(tail.Close, int(p['rsi']))); sub[f"RSI {int(p['rsi'])}"] = _series(r, r.index)
    if int(p['atr']):
        a = win(ST.atr(tail, int(p['atr']))); sub[f"ATR {int(p['atr'])}"] = _series(a, a.index)
    out['lines'], out['sub'] = lines, sub

    ts = lambda i: int(tail.index[min(max(i, 0), len(tail) - 1)].timestamp())
    t0, t1 = int(w0.timestamp()), int(w1.timestamp())
    if int(p['swing']) or p['major']:
        L = max(2, int(p['swing']) or 5)
        sw = [dict(x, major=False) for x in ST.swings(tail, L)] if int(p['swing']) else []
        if p['major']:
            sw += [dict(x, major=True) for x in ST.swings(tail, L * 4)]
        out['swings'] = [{k: x[k] for k in ('time', 'price', 'type', 'major')} for x in sw if t0 <= x['time'] <= t1]
    zones = []
    if p['fvg']:
        zones += ST.fvg(tail, float(p['fvg_min']))
    if p['ob'] or p['bb']:
        for z in ST.order_blocks(tail, max(2, int(p['swing']) or 5), float(p['disp'])):
            if (z['kind'] == 'OB' and p['ob']) or (z['kind'] == 'BB' and p['bb']):
                zones.append(z)
    zl = []
    for z in zones:
        a, b = ts(z['i1']), ts(z['i2'])
        if b < t0 or a > t1 or (int(p['open_only']) and z['mitigated']):
            continue
        zl.append({'kind': z['kind'], 'dir': z['dir'], 't1': max(a, t0), 't2': min(b, t1), 'top': z['top'], 'bottom': z['bottom'], 'mitigated': z['mitigated']})
    zl.sort(key=lambda z: z['t1'])
    out['zones'] = zl[-60:]
    if p['sessions'] and int(tf) < 1440:
        out['bands'] = ST.session_bands(w0, w1)
    if p['levels']:
        out['levels'] = ST.prev_levels(ctx, at)
    return out


_REFRESHED = {}
_REFRESH_ERR = {}   # (symbol, tf) -> why the last automatic refresh failed (shown in the chart warning)


def refresh_if_stale(t, tf):
    """Download again when (a) the stored candles end before the trade, or (b) an OANDA token is now configured but the stored
    candles come from another feed (so they get replaced by the exact TradingView/OANDA data).
    Tried at most once per 30 minutes per symbol/timeframe (5 after an error)."""
    import time
    from app.market_data.tradingview_csv_provider import DERIVED
    base = str(DERIVED.get(int(tf), tf))
    upgrade = (OANDA.configured() and bool(OANDA.instrument(t['symbol'])) and fetchers.pick_source(t['symbol']) == 'yahoo'
               and provider.source_of(t['symbol'], base) not in ('oanda', 'csv', 'mt', 'mt5'))
    if provider.source_of(t['symbol'], base) == 'mt':
        return          # your own MetaTrader export is the reference: never merged with downloads
    try:
        full = provider.load(t['symbol'], tf)
        end = to_utc(t.get('exit_time') or t['entry_time'])
    except Exception:
        return
    if not upgrade and end <= full.index[-1] + pd.Timedelta(minutes=int(tf)) * 2:
        return
    key = (t['symbol'], str(tf))
    if time.time() - _REFRESHED.get(key, 0) < 1800:
        return
    _REFRESHED[key] = time.time()
    try:
        ensure_data(t['symbol'], tf, force=True)
        _REFRESH_ERR.pop(key, None)
    except Exception as e:
        _REFRESHED[key] = time.time() - 1500        # retry after ~5 minutes, not 30
        _REFRESH_ERR[key] = f'{type(e).__name__}: {e}'


@app.get('/api/trades/{tid}/candles')
def candles(tid: int, tf: str, before: int = CANDLES_BEFORE, after: int = CANDLES_AFTER,
            ema: str = '', vwap: int = 0, rsi: int = 0, atr: int = 0,
            swing: int = 0, major: int = 0, fvg: int = 0, fvg_min: float = 0.1, ob: int = 0, bb: int = 0, disp: float = 1.5,
            sessions: int = 0, levels: int = 0, open_only: int = 0, news: int = 0):
    t = db.get_trade(tid)
    if not t:
        raise HTTPException(404, 'Trade not found')
    before, after = max(0, min(before, 5000)), max(0, min(after, 5000))
    tf = norm_tf(tf)
    def load():
        refresh_if_stale(t, tf)
        return provider.fetch_window(t['symbol'], tf, t['entry_time'], t.get('exit_time'), before, after), provider.load(t['symbol'], tf)
    try:
        try:
            df, full = load()
        except (FileNotFoundError, ValueError):
            ensure_data(t['symbol'], tf)  # no local data (or trade older than stored history): auto-download, then retry
            df, full = load()
    except Exception as e:
        return JSONResponse({'error': f'{tf_label(tf)}: automatic candle download failed - {e}', 'tf': tf, 'label': tf_label(tf)}, status_code=200)
    step = pd.Timedelta(minutes=int(tf))
    warn = []
    saved = load_offsets()
    sv, mode = saved.get(t['symbol']), 'none'
    if isinstance(sv, dict) and 'manual' in sv:
        off, mode = float(sv['manual']), 'manual'          # typed in by the user next to the chart
    elif sv == 'off' or sv is None:
        off = 0.0
    else:
        off, mode = float(sv or 0), 'applied'              # applied by the user from the Calibrate dialog
    if abs(off) < 1e-9:
        off = 0.0
    suggested = None
    try:   # never applied automatically: only reported, so the chart stays the downloaded candles unchanged
        raw_off = local_offset(t['symbol'], to_utc(t['entry_time']))
        if raw_off is not None and not off and abs(raw_off) > 0.0003 * float(t['entry_price'] or 1):
            suggested = round(raw_off, 2)
    except Exception:
        pass
    if off:
        df = df.copy()
        df[['Open', 'High', 'Low', 'Close']] = df[['Open', 'High', 'Low', 'Close']] + off
        full = full.copy()
        full[['Open', 'High', 'Low', 'Close']] = full[['Open', 'High', 'Low', 'Close']] + off

    def snap(ts):
        if not ts:
            return None
        ts = to_utc(ts)
        if ts > full.index[-1] + step:
            warn.append(f'Trade time {ts:%Y-%m-%d %H:%M} is after the last stored candle ({full.index[-1]:%Y-%m-%d %H:%M}). ' + (f"Automatic download failed: {_REFRESH_ERR[(t['symbol'], tf)]}" if (t['symbol'], tf) in _REFRESH_ERR else 'Click "Import from TradingView" -> Fetch candles automatically, or import a newer chart CSV.'))
            return None
        i = df.index.get_indexer([ts], method='pad')[0]
        return int(df.index[i].timestamp()) if i >= 0 else None

    from app.market_data.tradingview_csv_provider import DERIVED as _D
    src_name = provider.source_of(t['symbol'], str(_D.get(int(tf), tf)))
    if not src_name and int(tf) in (60, 1440):
        src_name = provider.source_of(t['symbol'], '5') if provider.source_of(t['symbol'], '5') in ('mt', 'csv') else ''
    if src_name not in ('oanda', 'csv', 'mt', 'mt5') and OANDA.instrument(t['symbol']) and fetchers.pick_source(t['symbol']) == 'yahoo' and not OANDA.configured():
        warn.append('These candles come from a free public feed, so prices can differ from the TradingView/OANDA chart by a few points. '
                    'For exact OANDA data add a free OANDA API token: Import from TradingView -> OANDA token.')
    entry_t, exit_t = snap(t['entry_time']), snap(t.get('exit_time'))
    ei = df.index.get_indexer([to_utc(t['entry_time'])], method='pad')[0]
    if ei >= 0 and t['entry_price'] and not warn:
        row, tol = df.iloc[ei], t['entry_price'] * 0.003
        if not (row.Low - tol <= t['entry_price'] <= row.High + tol):
            warn.append(f"Entry price ({t['entry_price']}) is outside the entry candle ({row.Low:.5g}–{row.High:.5g}); the trades file timezone was probably chosen wrong, or the price source differs from TradingView.")
    idx = df.index.get_indexer([to_utc(t['entry_time'])], method='pad')[0]
    return {
        'tf': tf, 'label': tf_label(tf), 'warnings': warn,
        'candles_before_available': int(idx), 'candles_after_available': int(len(df) - idx - 1),
        'candles': [{'time': int(i.timestamp()), 'open': r.Open, 'high': r.High, 'low': r.Low, 'close': r.Close} for i, r in df.iterrows()],
        'volume': [{'time': int(i.timestamp()), 'value': r.Volume, 'up': bool(r.Close >= r.Open)} for i, r in df.iterrows()],
        'entry_time': entry_t, 'exit_time': exit_t,
        'entry_price': t['entry_price'], 'exit_price': t.get('exit_price'), 'stop_loss': t.get('stop_loss'), 'take_profit': t.get('take_profit'),
        'side': t['side'], 'price_offset': off, 'offset_mode': mode, 'suggested_offset': suggested, 'source': src_name,
        'news': [{'t': n['t'], 'title': n['title'], 'currency': n['currency']} for n in X.news_for(t['symbol'], df.index[0], df.index[-1])] if news else [],
        'analysis': build_analysis(df, full, to_utc(t['entry_time']), tf, dict(ema=ema, vwap=vwap, rsi=rsi, atr=atr, swing=swing, major=major, fvg=fvg,
                                   fvg_min=fvg_min, ob=ob, bb=bb, disp=disp, sessions=sessions, levels=levels, open_only=open_only)),
    }


@app.get('/api/data')
def data():
    return provider.available()


async def _save_body(request: Request) -> Path:
    body = await request.body()
    if not body:
        raise HTTPException(400, 'Empty file')
    f = tempfile.NamedTemporaryFile(delete=False, suffix='.csv')
    f.write(body); f.close()
    return Path(f.name)


@app.post('/api/import/trades')
async def import_trades(request: Request, tz: str = ''):
    p = await _save_body(request)
    try:
        ts = load_csv(p, tz or None)
        save_meta({'tz': tz or DATA_TIMEZONE, 'applied_shift': 0.0})
        for t in ts:
            db.upsert_trade(t)
        db.export_csv()
        return {'imported': len(ts), 'symbols': sorted({t.symbol for t in ts})}
    except Exception as e:
        raise HTTPException(400, str(e))
    finally:
        p.unlink(missing_ok=True)


@app.get('/api/guess')
def guess(filename: str):
    """TradingView names chart exports like 'OANDA_XAUUSD, 60_1a2b3.csv' - recover symbol and timeframe."""
    m = re.match(r'^([A-Za-z0-9._!-]+?)_([A-Za-z0-9._!-]+),\s*([0-9A-Za-z]+?)(?:_[0-9a-f]+)?\.csv$', filename.strip())
    if not m:      # MetaTrader: XAUUSD_M5.csv, XAUUSD5.csv, XAUUSD,H1.csv, XAUUSDm_D1.csv
        mt = re.match(r'^([A-Za-z0-9.#_!-]*?[A-Za-z])[_, ]?(M1|M5|M15|M30|H1|H4|D1|W1|1|5|15|30|60|240|1440|10080)\.csv$', filename.strip(), re.I)
        if mt:
            mp = {'M1': '1', 'M5': '5', 'M15': '15', 'M30': '30', 'H1': '60', 'H4': '240', 'D1': '1440', 'W1': '10080'}
            return {'symbol': mt.group(1), 'timeframe': mp.get(mt.group(2).upper(), mt.group(2)), 'mt': True}
        return {}
    try:
        return {'symbol': f'{m.group(1)}:{m.group(2)}', 'timeframe': norm_tf(m.group(3))}
    except ValueError:
        return {'symbol': f'{m.group(1)}:{m.group(2)}'}


@app.post('/api/import/chart')
async def import_chart(request: Request, symbol: str, timeframe: str, mt_tz: str = ''):
    """TradingView chart export (times carry their own meaning) or, with mt_tz ('auto', 'NYCLOSE', 'UTC+3', 'Europe/Athens' ...), a MetaTrader export."""
    p = await _save_body(request)
    try:
        text = p.read_text(encoding='utf-8-sig', errors='replace')
        if MT.looks_like_mt(text):
            fills = []
            for t in db.get_trades():
                if t['entry_time'] and symbol_key(t['symbol']) == symbol_key(symbol):
                    fills.append((to_utc(t['entry_time']), t['entry_price']))
                    if t['exit_time'] and t['exit_price']:
                        fills.append((to_utc(t['exit_time']), t['exit_price']))
            df, used, share, nfit = MT.load(text, mt_tz or 'auto', fills)
            if df.empty:
                raise ValueError('No candles after converting the server time.')
            _tf = norm_tf(timeframe)
            dest, n = provider.save_df(df, symbol, _tf, source='mt', replace=provider.source_of(symbol, _tf) != 'mt')
            dropped = []                 # downloaded candles of other timeframes come from a different feed: drop them, never mix feeds
            for other in ('1', '5', '60', '1440'):
                f = provider.chart_file(symbol, other)
                if other != _tf and f.exists() and provider.source_of(symbol, other) in ('yahoo', 'dukascopy', 'binance', 'oanda', 'mt5', ''):
                    f.unlink(); f.with_suffix('.src').unlink(missing_ok=True); dropped.append(tf_label(other))
            _LOADED.clear()
            return {'candles_total': n, 'file': str(dest), 'metatrader': True, 'server_tz': used, 'fit': share, 'fills_checked': nfit,
                    'first': df.index[0].isoformat(), 'last': df.index[-1].isoformat(), 'candles_in_file': len(df), 'dropped_other_feeds': dropped}
        dest, n = provider.import_chart_csv(p, symbol, timeframe)
        return {'candles_total': n, 'file': str(dest)}
    except Exception as e:
        raise HTTPException(400, str(e))
    finally:
        p.unlink(missing_ok=True)


import json as _json
import numpy as np
from app.config import DATA_DIR as DATA_ROOT
OFFSETS_FILE = DATA_ROOT / 'price_offsets.json'
META_FILE = DATA_ROOT / 'import_meta.json'


def load_meta():
    try:
        return _json.loads(META_FILE.read_text(encoding='utf-8'))
    except Exception:
        return {'tz': DATA_TIMEZONE, 'applied_shift': 0.0}


def save_meta(m):
    META_FILE.parent.mkdir(parents=True, exist_ok=True)
    META_FILE.write_text(_json.dumps(m), encoding='utf-8')


def load_offsets():
    try:
        return _json.loads(OFFSETS_FILE.read_text(encoding='utf-8'))
    except Exception:
        return {}


def local_offset(sym, around, window_hours=72):
    """Constant price difference between the downloaded feed and the broker/TradingView feed the fills came from.

    Every fill must lie inside the high-low range of the candle it happened in, so each fill allows only offsets
    o with  low + o <= fill <= high + o.  We take the offset that violates this for the fewest/smallest fills (the middle of
    the best plateau). Fills within +-72 h are used; if there are fewer than 4, the window grows (14 days, then 60 days)
    because the spread between two spot feeds changes very slowly. Returns None when there is nothing to go on."""
    try:
        df = provider.load(sym, '5')
    except Exception:
        return None
    pts = []
    for t in db.get_trades():
        if t['symbol'] != sym or not t['entry_time']:
            continue
        pts.append((to_utc(t['entry_time']), t['entry_price']))
        if t['exit_time'] and t['exit_price']:
            pts.append((to_utc(t['exit_time']), t['exit_price']))
    lows, highs = [], []
    for win in (window_hours, 14 * 24, 60 * 24):
        lows, highs = [], []
        for tm, price in pts:
            if not price or abs((tm - around).total_seconds()) > win * 3600 or tm > df.index[-1] + pd.Timedelta(minutes=5):
                continue
            i = df.index.get_indexer([tm], method='pad')[0]
            if i >= 0:
                lows.append(price - float(df.High.iloc[i])); highs.append(price - float(df.Low.iloc[i]))   # feasible offsets: [low, high]
        if len(lows) >= 4:
            break
    if not lows:
        return None
    lo_, hi_ = np.array(lows), np.array(highs)
    grid = np.linspace(lo_.min() - 1, hi_.max() + 1, 1201)
    cost = np.maximum(0, lo_[None, :] - grid[:, None]).sum(axis=1) + np.maximum(0, grid[:, None] - hi_[None, :]).sum(axis=1)
    best = grid[cost <= cost.min() + 1e-9]
    return float((best.min() + best.max()) / 2)


_FAILED = {}  # (symbol, tf) -> (time, msg): avoid hammering a blocked/unsupported source on every redraw


def ensure_data(sym, tf, force=False):
    """Download candles for one symbol/timeframe covering all its trades (Binance for crypto, Yahoo otherwise) and merge-save."""
    import time
    from app.market_data.tradingview_csv_provider import DERIVED
    tf = str(DERIVED.get(int(tf), tf))
    if any(provider.source_of(sym, x) == 'mt' for x in ('1', '5', '60', '1440')):
        raise RuntimeError(f'{sym} uses your MetaTrader candles, so nothing is downloaded (that would mix two price feeds). '
                           f'Export {tf_label(tf)} from MetaTrader (View > Symbols > Bars > Export Bars) and import it with the same symbol, or the trade is outside the exported range.')
    if tf == '1440' and fetchers.pick_source(sym) != 'binance' and provider.source_of(sym, '1440') not in ('csv', 'mt'):
        tf = '60'      # Daily is rebuilt from 1H on the 17:00 New York day (see provider._rebuild_daily)
    key = (sym, tf)
    if not force and key in _FAILED and time.time() - _FAILED[key][0] < 300:
        raise RuntimeError(_FAILED[key][1])
    times = [(to_utc(t['entry_time']), to_utc(t['exit_time'] or t['entry_time'])) for t in db.get_trades() if t['symbol'] == sym and t['entry_time']]
    if not times:
        raise ValueError('no trades for this symbol')
    step = pd.Timedelta(minutes=int(tf))
    if int(tf) == 1:     # 1-minute data is huge: only a window around each trade (merged when they overlap)
        wins = []
        for x0, x1 in sorted(times):
            lo_, hi_ = x0 - step * 600, x1 + step * 250
            if wins and lo_ <= wins[-1][1]:
                wins[-1][1] = max(wins[-1][1], hi_)
            else:
                wins.append([lo_, hi_])
    else:
        wins = [[min(x[0] for x in times) - step * 600, max(x[1] for x in times) + step * 250]]

    def grab(source=None, ref_price=None):
        parts = [fetchers.fetch(sym, tf, w0, w1, source=source, ref_price=ref_price, **({'fills': fill_pts} if source == 'mt5' else {})) for w0, w1 in wins]
        d = pd.concat([p[0] for p in parts])
        return d[~d.index.duplicated(keep='last')].sort_index(), parts[0][1]
    fills = [p for t in db.get_trades() if t['symbol'] == sym for p in (t['entry_price'], t['exit_time'] and t['exit_price']) if p]
    ref = float(np.median(fills)) if fills else None
    fill_pts = []
    for t in db.get_trades():
        if t['symbol'] == sym and t['entry_time']:
            fill_pts.append((to_utc(t['entry_time']), t['entry_price']))
            if t['exit_time'] and t['exit_price']:
                fill_pts.append((to_utc(t['exit_time']), t['exit_price']))
    existing = provider.source_of(sym, tf)
    try:
        df = src = None
        errs = []
        chain = []
        if fetchers.pick_source(sym) == 'yahoo':
            if MT5.available():
                chain.append('mt5')                          # your own broker's candles, straight from your terminal
            if OANDA.configured() and OANDA.instrument(sym):
                chain.append('oanda')                        # the very feed TradingView shows for OANDA symbols
            if fetchers.dukascopy_code(sym):
                chain.append('dukascopy')
        for cand in chain:
            if existing in ('oanda', 'mt5') and {'mt5': 2, 'oanda': 1, 'dukascopy': 0}[cand] < {'mt5': 2, 'oanda': 1}[existing]:
                continue                                     # never replace exact broker/OANDA candles with a weaker feed
            try:
                d, s_ = grab(cand, ref)
                if ref and abs(float(d.Close.median()) / ref - 1) > 0.05:
                    raise ValueError('prices do not match your fills')
                df, src = d, s_
                break
            except Exception as e:
                errs.append(f'{cand}: {e}')
        if df is None and existing in ('oanda', 'mt5'):
            raise RuntimeError(f'{existing.upper()} download failed (' + '; '.join(errs) + f') - your stored {existing.upper()} candles were kept; they just stop earlier than this trade.')
        if df is None:
            df, src = grab()
            note = ' (fallback because: ' + '; '.join(errs) + ')' if errs else ''
        _, n = provider.save_df(df, sym, tf, source=src, replace=existing in ('yahoo', 'binance', 'dukascopy', 'oanda', 'mt5', '') and existing != src)
        _FAILED.pop(key, None)
        return f'{src}: +{len(df)} candles (total {n}){locals().get("note", "")}'
    except Exception as e:
        _FAILED[key] = (time.time(), str(e))
        raise


@app.get('/api/mt5/status')
def mt5_status():
    return MT5.status()


@app.post('/api/fetch')
def fetch_missing():
    """Fetch Daily/1H/5m candles for every imported trade's symbol."""
    log = []
    for sym in sorted({t['symbol'] for t in db.get_trades()}):
        for tf in DEFAULT_TFS:
            try:
                log.append({'symbol': sym, 'tf': tf_label(tf), 'ok': True, 'msg': ensure_data(sym, tf, force=True)})
            except Exception as e:
                log.append({'symbol': sym, 'tf': tf_label(tf), 'ok': False, 'msg': str(e)})
    return {'results': log}


@app.get('/api/calibrate')
def calibrate():
    """Compare real fill prices with downloaded candles to find (a) the timezone error of the trades file and
    (b) a constant price offset per symbol (e.g. gold futures vs OANDA spot)."""
    trades = [t for t in db.get_trades() if t['entry_time']]
    shifts = np.arange(-12, 14.01, 0.5)
    per, total, used = {}, np.zeros(len(shifts)), 0
    for sym in sorted({t['symbol'] for t in trades}):
        df = None
        for tf in ('5', '60'):
            try:
                df = provider.load(sym, tf); step = pd.Timedelta(minutes=int(tf)); break
            except Exception:
                continue
        if df is None:
            continue
        pts = [(to_utc(t['entry_time']), t['entry_price']) for t in trades if t['symbol'] == sym and t['entry_price']]
        pts += [(to_utc(t['exit_time']), t['exit_price']) for t in trades if t['symbol'] == sym and t['exit_time'] and t['exit_price']]
        if len(pts) < 2:
            continue
        times = pd.DatetimeIndex([p[0] for p in pts]); price = np.array([p[1] for p in pts], float)
        mean_rng = float((df.High - df.Low).mean()) or 1.0
        close = df.Close.values
        scores, offs = [], []
        for h in shifts:
            tt = times + pd.Timedelta(hours=float(h))
            idx = df.index.get_indexer(tt, method='pad')
            ok = (idx >= 0) & (tt <= df.index[-1] + step) & (tt >= df.index[0])
            if ok.sum() < 2:
                scores.append(5.0); offs.append(0.0); continue
            res = price[ok] - close[idx[ok]]
            o = float(np.median(res))
            scores.append(float(np.mean(np.abs(res - o)) / mean_rng)); offs.append(o)
        scores = np.array(scores); total += scores; used += 1
        per[sym] = {'scores': scores, 'offs': offs, 'n': len(pts)}
    if not used:
        return {'error': 'Candles must be downloaded first before calibrating.'}
    bi, zi = int(np.argmin(total)), int(np.where(shifts == 0)[0][0])
    meta = load_meta()
    try:
        first = to_utc(trades[0]['entry_time'])
        used_off = first.tz_convert(meta['tz']).utcoffset().total_seconds() / 3600
    except Exception:
        used_off = 0.0
    implied = used_off - float(meta.get('applied_shift', 0)) - float(shifts[bi])
    order = np.argsort(total)[:4]
    return {'import_tz': meta['tz'], 'implied_file_offset_hours': implied,
            'top_shifts': [{'shift': float(shifts[i]), 'score': round(float(total[i] / used), 4), 'file_offset': used_off - float(meta.get('applied_shift', 0)) - float(shifts[i])} for i in order],
            'best_shift_hours': float(shifts[bi]), 'score_best': float(total[bi] / used), 'score_zero': float(total[zi] / used),
            'offsets_at_best': {k: round(v['offs'][bi], 5) for k, v in per.items()},
            'offsets_at_zero': {k: round(v['offs'][zi], 5) for k, v in per.items()},
            'offsets_by_shift': {k: {str(float(h)): round(v['offs'][i], 5) for i, h in enumerate(shifts)} for k, v in per.items()},
            'scores_by_shift': {str(float(h)): round(float(total[i] / used), 4) for i, h in enumerate(shifts)},
            'current': load_offsets()}


@app.post('/api/reset')
def reset_all():
    """Delete every trade and the saved price offsets (candle data is kept). Use before re-importing with a different timezone."""
    for t in db.get_trades():
        db.delete_trade(t['id'])
    OFFSETS_FILE.unlink(missing_ok=True)
    db.export_csv()
    return {'ok': True}


@app.put('/api/offset')
async def set_offset(request: Request):
    """Set (value = number) or clear (value = null -> automatic) the price offset of one symbol, e.g. +3.3 if TradingView's candles are 3.3 higher."""
    body = await request.json()
    sym, val = str(body.get('symbol', '')), body.get('value')
    if not sym:
        raise HTTPException(400, 'symbol is required')
    offs = load_offsets()
    if val is None or val == '':
        offs.pop(sym, None)
    else:
        try:
            v = float(val)
        except (TypeError, ValueError):
            raise HTTPException(400, 'value must be a number')
        if abs(v) > 1e6 or v != v:
            raise HTTPException(400, 'value out of range')
        offs[sym] = {'manual': v}
    OFFSETS_FILE.parent.mkdir(parents=True, exist_ok=True)
    OFFSETS_FILE.write_text(_json.dumps(offs, indent=1), encoding='utf-8')
    return {'ok': True}


@app.post('/api/calibrate/apply')
async def calibrate_apply(request: Request):
    body = await request.json()
    sh = pd.Timedelta(hours=float(body.get('shift_hours', 0)))
    m = load_meta(); m['applied_shift'] = float(m.get('applied_shift', 0)) + float(body.get('shift_hours', 0)); save_meta(m)
    if sh:
        for t in db.get_trades():
            upd = {}
            for k in ('entry_time', 'exit_time'):
                if t[k]:
                    upd[k] = (to_utc(t[k]) + sh).isoformat()
            db.update_trade(t['id'], upd)
    OFFSETS_FILE.parent.mkdir(parents=True, exist_ok=True)
    new_offsets = dict(body.get('offsets', {}))
    for k, v in load_offsets().items():
        if isinstance(v, dict):
            new_offsets[k] = v       # manual offsets survive a re-calibration
    OFFSETS_FILE.write_text(_json.dumps(new_offsets, indent=1), encoding='utf-8')
    db.export_csv()
    return {'ok': True}

# ---------------------------------------------------------------- candle cache (the CSVs are re-read on every call otherwise)
import time as _time
from app.market_data import tradingview_csv_provider as _tvp
_raw_load, _raw_save = provider.load, provider.save_df
_LOADED = {}


def _cached_load(symbol, timeframe):
    key = (symbol, str(norm_tf(timeframe)))
    hit = _LOADED.get(key)
    if hit and _time.time() - hit[0] < 20:
        return hit[1]
    df = _raw_load(symbol, timeframe)
    _LOADED[key] = (_time.time(), df)
    return df


def _save_clear(*a, **k):
    _LOADED.clear(); _EX.clear()
    return _raw_save(*a, **k)


provider.load, provider.save_df = _cached_load, _save_clear


# ---------------------------------------------------------------- MFE / MAE
_EX = {}


def excursion(t):
    """Max favourable / adverse excursion between entry and exit (from the best stored candles, 5m then 1H),
    plus how far price kept going in your favour during the 4 hours after the exit."""
    if not (t.get('entry_time') and t.get('exit_time') and t.get('entry_price') is not None and t.get('exit_price') is not None):
        return None
    key = (t['id'], t['entry_time'], t['exit_time'], t['entry_price'], t['exit_price'], t.get('stop_loss'))
    if key in _EX:
        return _EX[key]
    res = None
    for tf in ('5', '60'):
        try:
            df = provider.load(t['symbol'], tf)
        except Exception:
            continue
        te, tx = to_utc(t['entry_time']), to_utc(t['exit_time'])
        if te < df.index[0] or tx > df.index[-1] + pd.Timedelta(minutes=int(tf)):
            continue
        i, j = df.index.get_indexer([te], method='pad')[0], df.index.get_indexer([tx], method='pad')[0]
        if i < 0 or j < i:
            continue
        loc = local_offset(t['symbol'], te)
        off = float(loc) if loc is not None else 0.0
        e, x, long = t['entry_price'], t['exit_price'], t['side'] == 'LONG'
        seg = df.iloc[i:j + 1]
        hi, lo = max(float(seg.High.max()) + off, e, x), min(float(seg.Low.min()) + off, e, x)  # the real fills are always inside the range
        mfe, mae = (max(0.0, hi - e), max(0.0, e - lo)) if long else (max(0.0, e - lo), max(0.0, hi - e))
        post = df.loc[tx:tx + pd.Timedelta(hours=4)]
        if len(post):
            ph, pl = float(post.High.max()) + off, float(post.Low.min()) + off
            post_fav = max(0.0, (ph - x) if long else (x - pl))
        else:
            post_fav = None
        risk = abs(e - t['stop_loss']) if t.get('stop_loss') is not None and abs(e - t['stop_loss']) > 1e-12 else None
        move = (x - e) if long else (e - x)
        res = {'mfe': mfe, 'mae': mae, 'mfe_r': mfe / risk if risk else None, 'mae_r': mae / risk if risk else None,
               'capture': (move / mfe * 100) if mfe > 1e-12 else None, 'post_exit': post_fav,
               'post_exit_r': post_fav / risk if (risk and post_fav is not None) else None, 'tf': tf}
        break
    _EX[key] = res
    return res


# ---------------------------------------------------------------- custom indicators (scripts run in the browser)
INDICATORS_FILE = DATA_ROOT / 'indicators.json'


@app.get('/api/indicators')
def get_indicators():
    try:
        return {'items': _json.loads(INDICATORS_FILE.read_text(encoding='utf-8'))}
    except Exception:
        return {'items': []}


@app.put('/api/indicators')
async def put_indicators(request: Request):
    raw = (await request.json()).get('items', [])
    items = []
    for i, x in enumerate(raw[:50]):
        if not isinstance(x, dict) or not isinstance(x.get('code'), str):
            continue
        items.append({'id': str(x.get('id') or f'ind{i}'), 'name': str(x.get('name') or 'Indicator')[:80], 'code': x['code'][:100000],
                      'visible': bool(x.get('visible', True)), 'params': x.get('params') if isinstance(x.get('params'), dict) else {}})
    INDICATORS_FILE.parent.mkdir(parents=True, exist_ok=True)
    INDICATORS_FILE.write_text(_json.dumps(items, indent=1), encoding='utf-8')
    return {'items': items}


# ---------------------------------------------------------------- checklist, exports, report, backup
CHECKLIST_FILE = DATA_ROOT / 'checklist.json'
DEFAULT_CHECKLIST = ['Higher-timeframe bias agrees', 'Liquidity swept / POI tapped', 'Entered inside a killzone',
                     'Confirmation (MSS / CHoCH) before entry', 'SL at structure, risk within plan', 'R:R of at least 2 before entry', 'No high-impact news soon']


@app.get('/api/checklist')
def get_checklist():
    try:
        return {'items': _json.loads(CHECKLIST_FILE.read_text(encoding='utf-8'))}
    except Exception:
        return {'items': DEFAULT_CHECKLIST}


@app.put('/api/checklist')
async def put_checklist(request: Request):
    items = [str(x).strip() for x in (await request.json()).get('items', []) if str(x).strip()][:30]
    CHECKLIST_FILE.parent.mkdir(parents=True, exist_ok=True)
    CHECKLIST_FILE.write_text(_json.dumps(items, indent=1), encoding='utf-8')
    return {'items': items}


def _enriched():
    rows = [dict(r) for r in db.get_trades()]
    for r in rows:
        r['r'] = r_multiple(r)
        r['session'] = ST.session_of(r['entry_time']) if r['entry_time'] else None
        r['excursion'] = excursion(r)
    X.enrich(rows)
    return rows


@app.get('/api/trades/{tid}/excursion')
def trade_excursion(tid: int):
    t = db.get_trade(tid)
    if not t:
        raise HTTPException(404, 'Trade not found')
    return excursion(t)


@app.get('/api/export/trades.csv')
def export_trades_csv():
    import csv
    cols = ['id', 'symbol', 'side', 'entry_time', 'exit_time', 'quantity', 'entry_price', 'exit_price', 'stop_loss', 'take_profit', 'pnl', 'r', 'mfe_r', 'mae_r',
            'capture_pct', 'session', 'risk_pct', 'pnl_pct', 'near_news', 'tags', 'strategy', 'setup', 'emotion', 'exec_score', 'plan_followed', 'checklist', 'mistake_tags', 'mistake', 'lesson', 'notes']
    buf = io.StringIO(); w = csv.writer(buf); w.writerow(cols)
    for r in _enriched():
        ex = r.get('excursion') or {}
        r = dict(r, mfe_r=ex.get('mfe_r'), mae_r=ex.get('mae_r'), capture_pct=ex.get('capture'), near_news='; '.join(f"{n['title']} ({n['currency']})" for n in r.get('near_news') or []))
        w.writerow([r.get(c, '') if r.get(c) is not None else '' for c in cols])
    return Response('﻿' + buf.getvalue(), media_type='text/csv; charset=utf-8', headers={'Content-Disposition': 'attachment; filename=journal_trades.csv'})


@app.get('/report', response_class=HTMLResponse)
def report():
    """Printable report (use the browser's Print -> Save as PDF)."""
    import html
    rows = [r for r in _enriched() if r['exit_price'] is not None]
    st = calculate(list(reversed(rows)))
    rs = [r['r'] for r in rows if r['r'] is not None]
    esc = lambda v: html.escape('' if v is None else str(v))
    f = lambda v, d=2: '' if v is None else f'{v:.{d}f}'
    months = {}
    for r in rows:
        m = (r['entry_time'] or '')[:7] or '?'
        g = months.setdefault(m, {'n': 0, 'w': 0, 'r': 0.0, 'nr': 0}); g['n'] += 1; g['w'] += (r['pnl'] or 0) > 0
        if r['r'] is not None: g['r'] += r['r']; g['nr'] += 1
    mrows = ''.join(f"<tr><td>{m}</td><td>{g['n']}</td><td>{g['w'] / g['n'] * 100:.0f}%</td><td>{g['r']:+.2f}R</td></tr>" for m, g in sorted(months.items(), reverse=True))
    trows = ''.join(f"<tr><td>{esc((r['entry_time'] or '')[:16].replace('T', ' '))}</td><td>{esc(r['symbol'])}</td><td>{r['side']}</td><td>{f(r['entry_price'], 5)}</td><td>{f(r['exit_price'], 5)}</td>"
                    f"<td>{f(r['pnl'])}</td><td>{f(r['r'])}</td><td>{esc(r['session'])}</td><td>{esc(r['tags'])}</td><td>{esc(r['exec_score'])}</td></tr>" for r in rows)
    page = f"""<!doctype html><meta charset=utf-8><title>Trading Journal Report</title>
<style>body{{font:13px system-ui,sans-serif;margin:24px;color:#111}}h1{{margin:0 0 4px}}table{{border-collapse:collapse;width:100%;margin:10px 0 24px}}
td,th{{border-bottom:1px solid #ddd;padding:4px 8px;text-align:left}}th{{background:#f3f4f7}}.k span{{display:inline-block;margin-right:22px}}button{{padding:6px 12px}}@media print{{button{{display:none}}}}</style>
<button onclick="print()">Print / Save as PDF</button><h1>Trading Journal Report</h1>
<div class=k><span>Trades <b>{st['total_trades']}</b></span><span>Win rate <b>{st['win_rate']:.1f}%</b></span><span>Net P&amp;L <b>{st['net_pnl']:.2f}</b></span>
<span>Total R <b>{sum(rs):+.2f}</b></span><span>Avg R <b>{(sum(rs) / len(rs) if rs else 0):+.2f}</b></span><span>Profit factor <b>{st['profit_factor']:.2f}</b></span><span>Max DD <b>{st['max_drawdown']:.2f}</b></span></div>
<h3>By month</h3><table><tr><th>Month</th><th>Trades</th><th>Win rate</th><th>R</th></tr>{mrows}</table>
<h3>Trades</h3><table><tr><th>Entry</th><th>Symbol</th><th>Side</th><th>Entry px</th><th>Exit px</th><th>P&amp;L</th><th>R</th><th>Session</th><th>Tags</th><th>Exec</th></tr>{trows}</table>"""
    return page


def _data_dir():
    return DATABASE_PATH.parent


@app.get('/api/backup')
def backup(candles: int = 0):
    """Zip with the journal database + settings (and optionally the downloaded candles)."""
    d = _data_dir(); buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
        if DATABASE_PATH.exists():
            tmp = Path(tempfile.mkstemp(suffix='.db')[1])
            src, dst = sqlite3.connect(DATABASE_PATH), sqlite3.connect(tmp)
            src.backup(dst); src.close(); dst.close()
            z.write(tmp, 'journal.db'); tmp.unlink(missing_ok=True)
        for f in d.glob('*.json'):
            z.write(f, f.name)
        if ATT.root().exists():
            for f in ATT.root().rglob('*'):
                if f.is_file():
                    z.write(f, 'attachments/' + f.relative_to(ATT.root()).as_posix())
        if candles and _tvp.DATA_DIR.exists():
            for f in _tvp.DATA_DIR.rglob('*.csv'):
                z.write(f, 'tradingview_charts/' + f.relative_to(_tvp.DATA_DIR).as_posix())
    return Response(buf.getvalue(), media_type='application/zip', headers={'Content-Disposition': 'attachment; filename=journal_backup.zip'})


@app.post('/api/restore')
async def restore(request: Request):
    body = await request.body()
    try:
        z = zipfile.ZipFile(io.BytesIO(body))
    except zipfile.BadZipFile:
        raise HTTPException(400, 'Not a backup zip file')
    d = _data_dir(); n = 0
    for name in z.namelist():
        parts = Path(name).parts
        att = re.fullmatch(r'attachments/\d+/([0-9a-f]{12}\.(png|jpg|gif|webp)|index\.json)', name) is not None
        ok = name == 'journal.db' or (len(parts) == 1 and name.endswith('.json')) or att or (parts[0] == 'tradingview_charts' and name.endswith('.csv') and '..' not in parts)
        if not ok or name.endswith('/'):
            continue
        dest = DATABASE_PATH if name == 'journal.db' else d / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(z.read(name)); n += 1
    _LOADED.clear(); _EX.clear()
    db.init_db()
    return {'restored_files': n}



def run(host=None, port=None):
    uvicorn.run('app.dashboard.server:app', host=host or HOST, port=port or PORT, log_level='warning')
