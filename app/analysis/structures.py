"""Chart analysis computed from the candles themselves: swings, FVG, order/breaker blocks, indicators, sessions, levels.

Everything here is a deterministic *rule* applied to OHLC data. FVG and swings are objective definitions. Order blocks and
breaker blocks are NOT objective (every trader draws them differently) - the rules below are one common, documented
interpretation and the UI labels them as suggestions.
"""
import numpy as np
import pandas as pd

NY = 'America/New_York'


# ------------------------------------------------------------------ indicators
def atr(df, n=14):
    pc = df.Close.shift(1)
    tr = pd.concat([df.High - df.Low, (df.High - pc).abs(), (df.Low - pc).abs()], axis=1).max(axis=1)
    return tr.ewm(alpha=1 / n, adjust=False, min_periods=n).mean()


def ema(s, n):
    return s.ewm(span=n, adjust=False, min_periods=n).mean()


def rsi(s, n=14):
    d = s.diff()
    up, dn = d.clip(lower=0), (-d).clip(lower=0)
    ru, rd = up.ewm(alpha=1 / n, adjust=False, min_periods=n).mean(), dn.ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    return 100 - 100 / (1 + ru / rd.replace(0, np.nan))


def ny_day_key(idx):
    """Forex trading day: rolls at 17:00 New York."""
    return (idx.tz_convert(NY) - pd.Timedelta(hours=17)).normalize().tz_localize(None)  # naive local date


def vwap(df):
    """Session VWAP reset at 17:00 NY. If the feed has no volume (typical for forex) it degrades to an equal-weight average."""
    tp = (df.High + df.Low + df.Close) / 3
    key = ny_day_key(df.index).values
    if (df.Volume > 0).mean() < 0.5:
        return tp.groupby(key).transform(lambda x: x.expanding().mean())
    pv = (tp * df.Volume).groupby(key).cumsum()
    vv = df.Volume.groupby(key).cumsum().replace(0, np.nan)
    return pv / vv


# ------------------------------------------------------------------ swings
def swings(df, length):
    """Fractal swings: a high is a swing high if it is higher than `length` candles on the left and not lower than `length`
    on the right (so it is only known `length` candles later - no repainting)."""
    h, l, n = df.High.values, df.Low.values, len(df)
    out = []
    for i in range(length, n - length):
        wl, wr = h[i - length:i], h[i + 1:i + length + 1]
        if h[i] > wl.max() and h[i] >= wr.max():
            out.append({'i': i, 'time': int(df.index[i].timestamp()), 'price': float(h[i]), 'type': 'high'})
        wl, wr = l[i - length:i], l[i + 1:i + length + 1]
        if l[i] < wl.min() and l[i] <= wr.min():
            out.append({'i': i, 'time': int(df.index[i].timestamp()), 'price': float(l[i]), 'type': 'low'})
    return out


# ------------------------------------------------------------------ FVG
def fvg(df, min_atr=0.1):
    """3-candle imbalance. Bullish: low[i+1] > high[i-1]. Bearish: high[i+1] < low[i-1]. A gap is mitigated once price
    trades back through the far edge; until then it extends to the right."""
    h, l, c, n = df.High.values, df.Low.values, df.Close.values, len(df)
    a = atr(df).values
    res = []
    for i in range(1, n - 1):
        thr = (a[i] if not np.isnan(a[i]) else 0) * min_atr
        if l[i + 1] > h[i - 1] and (l[i + 1] - h[i - 1]) >= thr:
            top, bot, d = l[i + 1], h[i - 1], 'bull'
        elif h[i + 1] < l[i - 1] and (l[i - 1] - h[i + 1]) >= thr:
            top, bot, d = l[i - 1], h[i + 1], 'bear'
        else:
            continue
        end, mit = n - 1, False
        for j in range(i + 2, n):
            if (d == 'bull' and l[j] <= bot) or (d == 'bear' and h[j] >= top):
                end, mit = j, True
                break
        res.append({'kind': 'FVG', 'dir': d, 'i1': i - 1, 'i2': end, 'top': float(top), 'bottom': float(bot), 'mitigated': mit})
    return res


# ------------------------------------------------------------------ order blocks / breaker blocks
def order_blocks(df, swing_len=5, displacement_atr=1.5, use_body=False):
    """Rule used (one common ICT-style reading, a SUGGESTION):
      * Structure break: a candle CLOSES beyond the most recent confirmed swing high/low.
      * Order block: the origin candle of that move - the bearish candle with the lowest low (bullish OB) /
        bullish candle with the highest high (bearish OB) between the broken swing and the break candle.
      * It must be followed by displacement: the move from the OB extreme to the move's extreme >= displacement_atr * ATR.
      * Breaker block: an OB that price later CLOSES through (bullish OB closed below its low) - it flips direction.
    """
    o, h, l, c, n = df.Open.values, df.High.values, df.Low.values, df.Close.values, len(df)
    a = atr(df).values
    sw = swings(df, swing_len)
    res = []
    for j in range(swing_len * 2, n):
        # most recent swing highs/lows confirmed before candle j
        hs = [s for s in sw if s['type'] == 'high' and s['i'] + swing_len <= j - 1]
        ls = [s for s in sw if s['type'] == 'low' and s['i'] + swing_len <= j - 1]
        for typ, lst in (('bull', hs), ('bear', ls)):
            if not lst:
                continue
            s = lst[-1]
            if s.get('used'):
                continue
            broke = c[j] > s['price'] and c[j - 1] <= s['price'] if typ == 'bull' else c[j] < s['price'] and c[j - 1] >= s['price']
            if not broke:
                continue
            s['used'] = True
            rng = range(s['i'], j)
            if typ == 'bull':
                cands = [k for k in rng if c[k] < o[k]]
                if not cands:
                    continue
                k = min(cands, key=lambda x: l[x])
                move = h[k:j + 1].max() - l[k]
            else:
                cands = [k for k in rng if c[k] > o[k]]
                if not cands:
                    continue
                k = max(cands, key=lambda x: h[x])
                move = h[k] - l[k:j + 1].min()
            if np.isnan(a[j]) or move < displacement_atr * a[j]:
                continue
            top = max(o[k], c[k]) if use_body else h[k]
            bot = min(o[k], c[k]) if use_body else l[k]
            res.append(_extend_block(df, k, j, typ, top, bot, c, h, l, n))
    return [r for sub in res for r in sub]


def _extend_block(df, k, j, typ, top, bot, c, h, l, n):
    out = []
    inv = None
    for m in range(j + 1, n):
        if (typ == 'bull' and c[m] < bot) or (typ == 'bear' and c[m] > top):
            inv = m
            break
    out.append({'kind': 'OB', 'dir': typ, 'i1': k, 'i2': inv if inv is not None else n - 1, 'top': float(top), 'bottom': float(bot), 'mitigated': inv is not None})
    if inv is not None:  # breaker: same zone, flipped bias, starts when it was violated
        flip = 'bear' if typ == 'bull' else 'bull'
        end, mit = n - 1, False
        for m in range(inv + 1, n):
            if (flip == 'bear' and c[m] > top) or (flip == 'bull' and c[m] < bot):
                end, mit = m, True
                break
        out.append({'kind': 'BB', 'dir': flip, 'i1': inv, 'i2': end, 'top': float(top), 'bottom': float(bot), 'mitigated': mit})
    return out


# ------------------------------------------------------------------ sessions & levels
SESSIONS = [  # New York clock (what your charts use): Asia 20:00-00:00, London 02:00-05:00, New York 07:00-11:00
    ('Asia', 20, 0, '#8e9bb5'),
    ('London', 2, 5, '#4c8dff'),
    ('New York', 7, 11, '#f2b84b'),
]


def session_bands(t0, t1):
    """Bands overlapping [t0, t1] (pd.Timestamp UTC)."""
    out = []
    d0 = t0.tz_convert(NY).normalize() - pd.Timedelta(days=1)
    d1 = t1.tz_convert(NY).normalize() + pd.Timedelta(days=1)
    for day in pd.date_range(d0, d1, freq='D'):
        for name, s, e, color in SESSIONS:
            a = day + pd.Timedelta(hours=s)
            b = day + pd.Timedelta(hours=e) + (pd.Timedelta(days=1) if e <= s else pd.Timedelta(0))
            a, b = a.tz_localize(NY, nonexistent='shift_forward', ambiguous=True) if a.tzinfo is None else a, b.tz_localize(NY, nonexistent='shift_forward', ambiguous=True) if b.tzinfo is None else b
            a, b = a.tz_convert('UTC'), b.tz_convert('UTC')
            if b >= t0 and a <= t1:
                out.append({'name': name, 'color': color, 't1': int(a.timestamp()), 't2': int(b.timestamp())})
    return out


def session_of(ts_utc):
    """Killzone label for a timestamp (used for stats)."""
    t = pd.Timestamp(ts_utc)
    t = t.tz_localize('UTC') if t.tzinfo is None else t
    hr = t.tz_convert(NY)
    x = hr.hour + hr.minute / 60
    for name, s, e, _ in SESSIONS:
        if (s <= x < e) or (e <= s and (x >= s or x < e)):
            return name
    return 'Other'


def prev_levels(df, at):
    """Previous NY-day and previous week high/low relative to timestamp `at` (pd.Timestamp UTC)."""
    if len(df) == 0:
        return []
    key = ny_day_key(df.index)
    g = df.groupby(key.values)
    days = pd.DataFrame({'h': g.High.max(), 'l': g.Low.min()})
    atk = ny_day_key(pd.DatetimeIndex([at]))[0]
    out = []
    prev = days[days.index < atk]
    if len(prev):
        r = prev.iloc[-1]
        out += [{'name': 'PDH', 'price': float(r.h)}, {'name': 'PDL', 'price': float(r.l)}]
    wk = (key + pd.Timedelta(days=1)).to_period('W')  # Sunday evening belongs to the new week
    wg = pd.DataFrame({'h': df.High.values, 'l': df.Low.values}, index=wk).groupby(level=0)
    weeks = pd.DataFrame({'h': wg.h.max(), 'l': wg.l.min()})
    pw = weeks[weeks.index < (atk + pd.Timedelta(days=1)).to_period('W')]
    if len(pw):
        r = pw.iloc[-1]
        out += [{'name': 'PWH', 'price': float(r.h)}, {'name': 'PWL', 'price': float(r.l)}]
    return out
