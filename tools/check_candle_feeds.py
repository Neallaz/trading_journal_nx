import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
"""Check, with REAL downloads on your machine, which candle source matches your real fills and whether times are aligned.

    python tools/check_candle_feeds.py --symbol OANDA:XAUUSD          (uses the trades already imported in your journal)

For every source (Dukascopy, Yahoo; Binance for crypto) it downloads 5m candles around your trades and reports:
  * sanity: candles with High < max(Open,Close) or Low > min(Open,Close) (must be 0), gaps
  * price: median distance between your fill prices and the candle close at that minute
  * time:  how often each fill price lies inside the candle at that moment, for time shifts of -12h..+12h.
           If the best shift is not 0, the trades file timezone (DATA_TIMEZONE / import timezone) is wrong, not the candles.
"""
import argparse
import numpy as np
import pandas as pd
from app.db import database as db
from app.market_data import fetchers as F
from app.market_data import oanda as O
from app.market_data.tradingview_csv_provider import to_utc


def sanity(df):
    bad = int(((df.High < df[['Open', 'Close']].max(axis=1) - 1e-9) | (df.Low > df[['Open', 'Close']].min(axis=1) + 1e-9)).sum())
    return bad, len(df)


def hit_rate(df, fills, shift_min):
    hits = []
    for t, p in fills:
        i = df.index.get_indexer([t + pd.Timedelta(minutes=shift_min)], method='pad')[0]
        if i < 0:
            continue
        r = df.iloc[i]
        tol = p * 0.0003
        hits.append(r.Low - tol <= p <= r.High + tol)
    return (float(np.mean(hits)) if hits else float('nan')), len(hits)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--symbol', required=True)
    ap.add_argument('--max-trades', type=int, default=12, help='use the most recent N trades (keeps downloads small)')
    a = ap.parse_args()
    trades = [t for t in db.get_trades() if t['symbol'] == a.symbol and t['entry_time']][-a.max_trades:]
    if not trades:
        sys.exit(f'No trades for {a.symbol} in the journal. Symbols present: {sorted({t["symbol"] for t in db.get_trades()})}')
    fills = []
    for t in trades:
        fills.append((to_utc(t['entry_time']), t['entry_price']))
        if t['exit_time'] and t['exit_price']:
            fills.append((to_utc(t['exit_time']), t['exit_price']))
    lo, hi = min(f[0] for f in fills) - pd.Timedelta(hours=6), max(f[0] for f in fills) + pd.Timedelta(hours=6)
    ref = float(np.median([f[1] for f in fills]))
    sources = ['binance', 'yahoo'] if F.pick_source(a.symbol) == 'binance' else (['dukascopy'] if F.dukascopy_code(a.symbol) else []) + ['yahoo']
    if O.instrument(a.symbol):
        if O.configured():
            sources = ['oanda:B', 'oanda:M', 'oanda:A'] + sources        # bid / mid / ask: shows which price TradingView draws
        else:
            print('(No OANDA token set: add one in the app under Import from TradingView for exact OANDA candles.)\n')
    print(f'{a.symbol}: {len(fills)} fills between {lo:%Y-%m-%d} and {hi:%Y-%m-%d}\n')
    for src in sources:
        print(f'=== {src} ===')
        try:
            df = O.fetch_oanda(a.symbol, 5, lo, hi, price=src.split(':')[1]) if src.startswith('oanda:') else F.fetch(a.symbol, 5, lo, hi, source=src, ref_price=ref)[0]
        except Exception as e:
            print(f'  download failed: {e}\n'); continue
        bad, n = sanity(df)
        print(f'  candles: {n}   impossible candles: {bad}   first {df.index[0]}  last {df.index[-1]}')
        diffs = []
        for t, p in fills:
            i = df.index.get_indexer([t], method='pad')[0]
            if i >= 0:
                diffs.append(p - float(df.Close.iloc[i]))
        print(f'  fill - candle close: median {np.median(diffs):+.4f}   spread (IQR) {np.subtract(*np.percentile(diffs, [75, 25])):.4f}   (a constant median = feed offset; large spread = wrong time or different feed)')
        res = {s: hit_rate(df, fills, s * 30) for s in range(-24, 25)}
        best = max(res, key=lambda s: (res[s][0] if res[s][0] == res[s][0] else -1, -abs(s)))
        print(f'  fills inside their candle at shift 0: {res[0][0]:.0%} ({res[0][1]} fills)')
        print(f'  best time shift: {best * 0.5:+.1f} h -> {res[best][0]:.0%}')
        verdict = 'OK - aligned' if best == 0 and res[0][0] >= 0.8 else f'time is off by {best * 0.5:+.1f} h: fix the timezone used when importing the trades' if best != 0 and res[best][0] >= 0.8 else 'prices do not fit well at any shift: this feed differs from your chart'
        print(f'  verdict: {verdict}\n')


if __name__ == '__main__':
    main()
