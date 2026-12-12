"""Account/risk settings, economic-news calendar, period reviews, and per-trade enrichment (risk %, near-news flag)."""
import io, json, re
from pathlib import Path
import pandas as pd
from fastapi import APIRouter, Request, HTTPException
from app.config import DATABASE_PATH, DATA_TIMEZONE

router = APIRouter()
DATA = DATABASE_PATH.parent
SETTINGS_FILE, NEWS_FILE, REVIEWS_FILE = DATA / 'settings.json', DATA / 'news.json', DATA / 'reviews.json'
DEFAULT_SETTINGS = {'account_size': 10000.0, 'risk_pct': 1.0, 'news_window': 30}


def _read(path, default):
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except Exception:
        return default


def _write(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=1), encoding='utf-8')


def settings():
    s = dict(DEFAULT_SETTINGS); s.update(_read(SETTINGS_FILE, {}))
    return s


@router.get('/api/settings')
def get_settings():
    return settings()


@router.put('/api/settings')
async def put_settings(request: Request):
    raw = await request.json(); s = settings()
    for k, lo, hi in (('account_size', 1, 1e12), ('risk_pct', 0.01, 100), ('news_window', 0, 720)):
        if k in raw:
            try:
                s[k] = min(hi, max(lo, float(raw[k])))
            except (TypeError, ValueError):
                raise HTTPException(400, f'Invalid value for {k}')
    _write(SETTINGS_FILE, s)
    return s


# ------------------------------------------------------------------ news calendar
CCY = ['USD', 'EUR', 'GBP', 'JPY', 'AUD', 'NZD', 'CAD', 'CHF', 'CNY', 'XAU', 'XAG', 'BTC', 'ETH']
INDEX_CCY = {'US30': 'USD', 'DJI': 'USD', 'NAS': 'USD', 'NDX': 'USD', 'USTEC': 'USD', 'SPX': 'USD', 'US500': 'USD', 'NQ': 'USD', 'DXY': 'USD',
             'GER': 'EUR', 'DAX': 'EUR', 'DE40': 'EUR', 'UK100': 'GBP', 'FTSE': 'GBP', 'JP225': 'JPY', 'NIKKEI': 'JPY'}


def symbol_ccys(symbol):
    s = re.sub(r'^.*:', '', (symbol or '').upper())
    out = {c for c in CCY if c in s}
    out |= {v for k, v in INDEX_CCY.items() if k in s}
    if 'USDT' in s:
        out.add('USD')
    if out & {'XAU', 'XAG', 'BTC', 'ETH'}:
        out.add('USD')          # metals and crypto trade against the dollar
    return out


def load_events():
    return _read(NEWS_FILE, [])


def _impact(v):
    s = str(v).strip().lower()
    if any(x in s for x in ('high', 'red', '★★★', '***')) or s in ('3', '3.0'):
        return 'high'
    if any(x in s for x in ('med', 'orange', '★★')) or s in ('2', '2.0', '**'):
        return 'medium'
    return 'low'


def parse_news_csv(text, tz):
    df = pd.read_csv(io.StringIO(text), sep=None, engine='python')
    df.columns = [str(c).strip().lower().replace('_', ' ') for c in df.columns]

    def col(*names):
        for n in names:
            if n in df.columns:
                return n
        return None
    tcol, dcol = col('datetime', 'date time', 'timestamp', 'time utc', 'time'), col('date')
    if tcol is None and dcol is None:
        raise ValueError('No time column found (expected datetime, date + time, or timestamp)')
    if tcol and dcol and tcol != dcol and not any(x in tcol for x in ('date', 'stamp')):
        when = df[dcol].astype(str) + ' ' + df[tcol].astype(str)
    else:
        when = df[tcol or dcol]
    if pd.api.types.is_numeric_dtype(when):
        t = pd.to_datetime(when, unit='s' if when.max() < 4e10 else 'ms', utc=True)
    else:
        t = pd.to_datetime(when, errors='coerce')
        if t.dt.tz is None:
            t = t.dt.tz_localize(tz or 'UTC', ambiguous='NaT', nonexistent='NaT')
        t = t.dt.tz_convert('UTC')
    ccol, icol, ncol = col('currency', 'ccy', 'country', 'symbol'), col('impact', 'importance', 'volatility', 'priority'), col('event', 'title', 'name', 'description', 'headline')
    out = []
    for i, ts in enumerate(t):
        if pd.isna(ts):
            continue
        out.append({'t': ts.isoformat(), 'currency': str(df[ccol].iloc[i]).strip().upper() if ccol else 'ALL',
                    'impact': _impact(df[icol].iloc[i]) if icol else 'high', 'title': str(df[ncol].iloc[i]).strip() if ncol else 'Event'})
    return out


@router.get('/api/news')
def get_news():
    ev = load_events()
    return {'count': len(ev), 'high': sum(1 for e in ev if e['impact'] == 'high'), 'first': ev[0]['t'] if ev else None, 'last': ev[-1]['t'] if ev else None}


@router.post('/api/news/import')
async def import_news(request: Request, tz: str = 'UTC'):
    body = (await request.body()).decode('utf-8-sig', errors='replace')
    if not body.strip():
        raise HTTPException(400, 'Empty file')
    try:
        new = parse_news_csv(body, tz or DATA_TIMEZONE)
    except Exception as e:
        raise HTTPException(400, f'Could not read the news file: {e}')
    seen = {(e['t'], e['currency'], e['title']): e for e in load_events()}
    for e in new:
        seen[(e['t'], e['currency'], e['title'])] = e
    allv = sorted(seen.values(), key=lambda e: e['t'])
    _write(NEWS_FILE, allv)
    return {'imported': len(new), 'total': len(allv), 'high': sum(1 for e in allv if e['impact'] == 'high')}


@router.delete('/api/news')
def clear_news():
    _write(NEWS_FILE, [])
    return {'ok': True}


def _ts(iso):
    t = pd.Timestamp(iso)
    return t.tz_localize('UTC') if t.tzinfo is None else t.tz_convert('UTC')


def news_for(symbol, t0, t1, events=None, impacts=('high',)):
    """High-impact events relevant to the symbol's currencies between t0 and t1 (pandas UTC timestamps)."""
    ccys = symbol_ccys(symbol)
    res = []
    for e in (load_events() if events is None else events):
        if e['impact'] not in impacts:
            continue
        et = _ts(e['t'])
        if t0 <= et <= t1 and (e['currency'] in ccys or e['currency'] in ('ALL', '', 'NAN', 'GLOBAL')):
            res.append({'t': int(et.timestamp()), 'title': e['title'], 'currency': e['currency'], 'dt': et})
    return res


# ------------------------------------------------------------------ per-trade enrichment
def enrich(rows):
    """Adds risk_amt / risk_pct / pnl_pct / over_risk and near_news to each trade dict (in place)."""
    s = settings(); acct = s['account_size']; planned = s['risk_pct']; w = pd.Timedelta(minutes=s['news_window'])
    events = [e for e in load_events() if e['impact'] == 'high']
    for r in rows:
        e, x, sl, pnl = r.get('entry_price'), r.get('exit_price'), r.get('stop_loss'), r.get('pnl')
        r['risk_amt'] = r['risk_pct'] = r['over_risk'] = None
        r['pnl_pct'] = (pnl / acct * 100) if pnl is not None and acct else None
        if e is not None and x is not None and pnl:
            move = (x - e) if r['side'] == 'LONG' else (e - x)
            vpp = pnl / move if abs(move) > 1e-12 and pnl / move > 0 else None      # money per 1.0 of price move, taken from the trade itself
            if vpp and sl is not None and abs(e - sl) > 1e-12:
                r['risk_amt'] = abs(e - sl) * vpp
                r['risk_pct'] = r['risk_amt'] / acct * 100
                r['over_risk'] = r['risk_pct'] > planned * 1.25
        r['near_news'] = []
        if events and r.get('entry_time'):
            t0 = _ts(r['entry_time']); t1 = _ts(r['exit_time']) if r.get('exit_time') else t0
            for n in news_for(r['symbol'], t0 - w, max(t1, t0) + w, events):
                r['near_news'].append({'title': n['title'], 'currency': n['currency'], 'mins': round((n['dt'] - t0).total_seconds() / 60)})
    return rows


# ------------------------------------------------------------------ period reviews (free-text notes per week / month)
@router.get('/api/reviews')
def get_reviews():
    return _read(REVIEWS_FILE, {})


@router.put('/api/reviews')
async def put_review(request: Request):
    raw = await request.json(); key = str(raw.get('key', ''))[:20]
    if not re.fullmatch(r'[WM]:\d{4}-(\d{2}|W\d{2})', key):
        raise HTTPException(400, 'Bad review key')
    rv = _read(REVIEWS_FILE, {}); text = str(raw.get('text', ''))[:20000]
    if text.strip():
        rv[key] = text
    else:
        rv.pop(key, None)
    _write(REVIEWS_FILE, rv)
    return {'ok': True}
