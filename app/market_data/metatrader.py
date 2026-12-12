"""Candles exported from a MetaTrader terminal (MT4 History Center / MT5 "Export Bars").

Why: the prices of your trades come from YOUR BROKER's feed. Those exports are exactly that feed, so the candles match your fills
(no other source can promise that: forex/CFD prices are not centralised).

Times in these files are the broker SERVER time, not UTC. Most brokers use "New-York close" time: the server day starts at
17:00 New York, i.e. server time = New York time + 7 hours (GMT+2 in winter, GMT+3 in summer). That is the default ("NYCLOSE");
with ``tz='auto'`` the right setting is chosen by checking which one puts your real fills inside their candles.
"""
import csv
import io
import re

import numpy as np
import pandas as pd

CANDIDATES = ['NYCLOSE', 'Europe/Athens', 'UTC+2', 'UTC+3', 'UTC']


def looks_like_mt(text: str) -> bool:
    head = text.lstrip('﻿\r\n \t')[:600]
    return bool(re.match(r'<DATE>', head, re.I) or re.match(r'\d{4}[.\-/]\d{2}[.\-/]\d{2}[,;\t ]', head))


def _split(line, delim):
    return next(csv.reader([line], delimiter=delim))


def read_naive(text: str) -> pd.DataFrame:
    """Parse the export into candles whose index is still SERVER time (naive)."""
    text = text.lstrip('﻿')
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if not lines:
        raise ValueError('The file is empty.')
    first = lines[0]
    delim = '\t' if '\t' in first else ';' if first.count(';') >= 3 else ','
    header = bool(re.search(r'[A-Za-z]', first))
    names = [c.strip().strip('<>').lower() for c in _split(first, delim)] if header else None
    rows = [_split(ln, delim) for ln in (lines[1:] if header else lines)]
    if not rows:
        raise ValueError('No candle rows found.')
    if names is None:      # MT4 History Center: date,time,open,high,low,close,volume (daily files may have no time column)
        n = len(rows[0])
        has_time = n >= 3 and bool(re.fullmatch(r'\d{1,2}:\d{2}(:\d{2})?', rows[0][1].strip()))
        names = (['date', 'time'] if has_time else ['date']) + ['open', 'high', 'low', 'close', 'volume']
    ix = {n: i for i, n in enumerate(names)}
    for need in ('date', 'open', 'high', 'low', 'close'):
        if need not in ix:
            raise ValueError(f'MetaTrader file needs a "{need}" column. Found: {names}')

    def num(s):
        return float(str(s).strip().replace(' ', '').replace(',', '.')) if str(s).strip() else np.nan
    out_t, out = [], []
    for r in rows:
        if len(r) <= max(ix['close'], ix['date']):
            continue
        d = r[ix['date']].strip()
        t = r[ix['time']].strip() if 'time' in ix and len(r) > ix['time'] else ''
        if not t and ' ' in d:
            d, t = d.split(' ', 1)
        d = d.replace('.', '-').replace('/', '-')
        try:
            ts = pd.Timestamp(f'{d} {t or "00:00"}')
            out.append((num(r[ix['open']]), num(r[ix['high']]), num(r[ix['low']]), num(r[ix['close']]),
                        num(r[ix.get('tickvol', ix.get('volume', ix.get('vol', 0)))]) if any(k in ix for k in ('tickvol', 'volume', 'vol')) else 0.0))
            out_t.append(ts)
        except Exception:
            continue
    if not out:
        raise ValueError('No readable candle rows. Expected lines like 2026.10.30,18:33,3880.1,3882.2,3879.9,3881.5,123')
    df = pd.DataFrame(out, columns=['Open', 'High', 'Low', 'Close', 'Volume'], index=pd.DatetimeIndex(out_t, name='Date'))
    df = df.dropna(subset=['Open', 'High', 'Low', 'Close'])
    return df[~df.index.duplicated(keep='last')].sort_index()


def to_utc(index: pd.DatetimeIndex, tz: str) -> pd.DatetimeIndex:
    tz = (tz or 'NYCLOSE').strip()
    m = re.fullmatch(r'(?:UTC|GMT)\s*([+-]\d{1,2}(?::?\d{2})?)?', tz, re.I)
    if tz.upper() == 'NYCLOSE':
        out = (index - pd.Timedelta(hours=7)).tz_localize('America/New_York', ambiguous='NaT', nonexistent='shift_forward')
    elif m:
        s = m.group(1) or '+0'
        sign = -1 if s[0] == '-' else 1
        digits = s[1:].replace(':', '')
        h, mi = (int(digits[:-2]), int(digits[-2:])) if len(digits) > 2 else (int(digits), 0)
        out = (index - sign * pd.Timedelta(hours=h, minutes=mi)).tz_localize('UTC')
    else:
        out = index.tz_localize(tz, ambiguous='NaT', nonexistent='shift_forward')
    return out.tz_convert('UTC')


def fit(df_utc: pd.DataFrame, fills) -> tuple[float, int]:
    """Share of fills (time_utc, price) that lie inside the candle they happened in."""
    hits = n = 0
    for t, p in fills:
        if not p or t < df_utc.index[0] or t > df_utc.index[-1]:
            continue
        i = df_utc.index.get_indexer([t], method='pad')[0]
        if i < 0:
            continue
        n += 1
        r = df_utc.iloc[i]
        tol = p * 0.0002
        hits += bool(r.Low - tol <= p <= r.High + tol)
    return (hits / n if n else float('nan')), n


def load(text: str, tz: str = 'auto', fills=None, timeframe_minutes: int | None = None):
    """-> (candles in UTC, tz used, fit share or None, fills checked)."""
    naive = read_naive(text)
    tz = (tz or 'auto').strip()
    if tz.lower() != 'auto':
        df = naive.copy(); df.index = to_utc(naive.index, tz)
        df = df[df.index.notna()]
        f, n = fit(df, fills or []) if fills else (float('nan'), 0)
        return df, tz, (None if n == 0 else f), n
    best = None
    for cand in CANDIDATES:
        df = naive.copy(); df.index = to_utc(naive.index, cand)
        df = df[df.index.notna()]
        f, n = fit(df, fills or []) if fills else (float('nan'), 0)
        score = -1 if n == 0 or f != f else f
        if best is None or score > best[0] + 1e-9:
            best = (score, cand, df, f, n)
    score, cand, df, f, n = best
    return df, cand, (None if n == 0 else f), n
