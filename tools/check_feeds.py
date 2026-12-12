import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
"""Self-test of the candle feeds against YOUR real fills. Run it on your own computer (it needs internet):

    python tools/check_feeds.py                  # every symbol in your journal
    python tools/check_feeds.py --symbol OANDA:XAUUSD --tf 60

For each feed (Dukascopy / Yahoo / Binance) it downloads candles around your trades and answers two questions:
  1. Do your entry/exit prices fall inside the candle at that time?  (hit rate)
  2. If the candles were shifted by N hours, would the hit rate be better?  (detects timezone / day-boundary errors)
Prices are compared after removing the median price difference, so a constant spot-vs-futures offset does not count as an error.
"""
import argparse
import numpy as np
import pandas as pd


def hit_rate(df, fills, shift_h=0, tol_frac=0.0004):
    """fills: [(utc Timestamp, price)]. Share of fills inside [Low, High] of the candle that contains the (shifted) time."""
    hits = n = 0
    for t, p in fills:
        i = df.index.get_indexer([t + pd.Timedelta(hours=shift_h)], method='pad')[0]
        if i < 0 or t + pd.Timedelta(hours=shift_h) > df.index[-1] + (df.index[1] - df.index[0]):
            continue
        n += 1
        tol = p * tol_frac
        hits += df.Low.iloc[i] - tol <= p <= df.High.iloc[i] + tol
    return (hits / n if n else float('nan')), n


def best_shift(df, fills, rng=range(-12, 13)):
    """Returns (best_shift_hours, its_hit_rate, hit_rate_at_zero, n). Offset-corrected first, so only time errors remain."""
    diffs = []
    for t, p in fills:
        i = df.index.get_indexer([t], method='pad')[0]
        if i >= 0:
            diffs.append(p - float(df.Close.iloc[i]))
    if not diffs:
        return None
    adj = df.copy(); adj[['Open', 'High', 'Low', 'Close']] += float(np.median(diffs))
    base, n = hit_rate(adj, fills, 0)
    scored = [(hit_rate(adj, fills, s)[0], -abs(s), s) for s in rng]
    top = max(scored)
    return top[2], top[0], base, n


def main():
    from app.config import DATABASE_PATH
    from app.db import database as db
    from app.market_data import fetchers as F
    from app.market_data.tradingview_csv_provider import to_utc
    ap = argparse.ArgumentParser(); ap.add_argument('--symbol'); ap.add_argument('--tf', default='60'); ap.add_argument('--max-trades', type=int, default=40)
    a = ap.parse_args()
    trades = [t for t in db.get_trades() if t['entry_time'] and (not a.symbol or t['symbol'] == a.symbol)]
    if not trades:
        sys.exit(f'No trades found in {DATABASE_PATH}. Import your trades first (or pass --symbol).')
    for sym in sorted({t['symbol'] for t in trades}):
        ts = [t for t in trades if t['symbol'] == sym][-a.max_trades:]
        fills = []
        for t in ts:
            fills.append((to_utc(t['entry_time']), t['entry_price']))
            if t['exit_time'] and t['exit_price']:
                fills.append((to_utc(t['exit_time']), t['exit_price']))
        lo, hi = min(f[0] for f in fills) - pd.Timedelta(days=2), max(f[0] for f in fills) + pd.Timedelta(days=1)
        print(f'\n=== {sym}  ({len(ts)} trades, {len(fills)} fills, {lo:%Y-%m-%d} .. {hi:%Y-%m-%d}) timeframe {a.tf}m')
        sources = ['binance'] if F.pick_source(sym) == 'binance' else (['dukascopy'] if F.dukascopy_code(sym) else []) + ['yahoo']
        for src in sources:
            try:
                df, _ = F.fetch(sym, a.tf, lo, hi, source=src, ref_price=float(np.median([f[1] for f in fills])))
            except Exception as e:
                print(f'  {src:10s} FAILED: {e}'); continue
            r = best_shift(df, fills)
            if not r:
                print(f'  {src:10s} downloaded {len(df)} candles but none cover your trades'); continue
            s, best, base, n = r
            verdict = 'OK - aligned' if base >= 0.85 else (f'time is off by about {s:+d} h (hit rate {base:.0%} -> {best:.0%})' if best - base > 0.2 else 'prices disagree with your fills (different instrument / feed)')
            print(f'  {src:10s} {len(df):6d} candles  price offset applied  hit rate {base:.0%} of {n} fills  best shift {s:+d} h -> {best:.0%}   => {verdict}')
    print('\nSend this output if something still looks wrong.')


if __name__ == '__main__':
    main()
