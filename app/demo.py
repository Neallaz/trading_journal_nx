"""Synthetic demo data: a fictional instrument (DEMO:GOLD) with random-walk candles and ~30 made-up trades.

Nothing here is real market data or a real account. It exists so the app can be tried (and screenshotted, and tested)
without importing anything. ``python dashboard.py --demo`` builds it into ``data_demo/`` and never touches ``data/``.
"""
import json
from pathlib import Path

import numpy as np
import pandas as pd

SYMBOL = 'DEMO:GOLD'
START, END = '2026-04-05 22:00', '2026-10-09 21:00'      # UTC, deterministic range
SETUPS = ['Liquidity sweep', 'Order block', 'FVG retest', 'Breakout', 'Trend pullback']
MISTAKES = ['Moved stop', 'Early exit', 'Oversized', 'FOMO entry', 'Ignored plan']
EMOTIONS = ['Calm', 'Confident', 'Anxious', 'Impatient', 'Hesitant']
NEWS = ('datetime,currency,impact,event\n2026-09-04 12:30,USD,High,Non-Farm Payrolls\n2026-09-17 18:00,USD,High,FOMC Rate Decision\n'
        '2026-10-02 12:30,USD,High,Non-Farm Payrolls\n2026-09-10 12:30,USD,Medium,CPI\n2026-10-07 18:00,USD,Medium,FOMC Minutes\n')


def make_candles(seed=7) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    idx = pd.date_range(START, END, freq='5min', tz='UTC')
    wd, hr = idx.dayofweek, idx.hour
    keep = ~((wd == 5) | ((wd == 6) & (hr < 22)) | ((wd == 4) & (hr >= 21)))
    idx = idx[keep]
    n = len(idx)
    # slowly changing drift (trend regimes) + volatility that is higher in the London / New York hours
    drift = np.repeat(rng.normal(0, 0.035, n // 300 + 1), 300)[:n]
    h = idx.hour.values
    vol = 0.55 + 0.45 * ((h >= 7) & (h < 20)) + 0.35 * ((h >= 13) & (h < 17))
    ret = drift + rng.normal(0, 1, n) * vol
    close = 3300 + np.cumsum(ret)
    open_ = np.concatenate([[3300.0], close[:-1]])
    span = np.abs(rng.normal(0, 0.45, n)) * vol
    high = np.maximum(open_, close) + span
    low = np.minimum(open_, close) - np.abs(rng.normal(0, 0.45, n)) * vol
    df = pd.DataFrame({'Open': open_, 'High': high, 'Low': low, 'Close': close, 'Volume': rng.integers(80, 900, n)}, index=idx)
    df.index.name = 'Date'
    return df.round(2)


def _agg(df, rule, **kw):
    return df.resample(rule, **kw).agg({'Open': 'first', 'High': 'max', 'Low': 'min', 'Close': 'last', 'Volume': 'sum'}).dropna(subset=['Open'])


def make_trades(df: pd.DataFrame, n_trades=30, seed=11):
    rng = np.random.default_rng(seed)
    days = sorted({d for d in df.index.normalize().unique() if d.dayofweek < 5})[3:-2]
    out = []
    for k in range(n_trades):
        day = days[int(rng.integers(0, len(days)))]
        t0 = day + pd.Timedelta(hours=int(rng.choice([8, 9, 13, 14, 15])), minutes=int(rng.integers(0, 12)) * 5)
        if t0 not in df.index:
            continue
        pos = df.index.get_loc(t0)
        entry = float(df['Close'].iloc[pos])
        long = bool(rng.random() < 0.55)
        risk = float(rng.choice([4, 5, 6, 8, 10]))
        rr = float(rng.choice([1.5, 2, 2.5, 3]))
        sl, tp = (entry - risk, entry + risk * rr) if long else (entry + risk, entry - risk * rr)
        exit_px, exit_t = None, None
        for j in range(pos + 1, min(pos + 600, len(df))):
            hi, lo = df['High'].iloc[j], df['Low'].iloc[j]
            hit_sl, hit_tp = (lo <= sl, hi >= tp) if long else (hi >= sl, lo <= tp)
            if hit_sl:           # if both hit in one candle, assume the worst
                exit_px, exit_t = sl, df.index[j]; break
            if hit_tp:
                exit_px, exit_t = tp, df.index[j]; break
        if exit_px is None:
            continue
        qty = 1.0
        pnl = round((exit_px - entry if long else entry - exit_px) * qty * 10, 2)
        out.append(dict(i=k, side='LONG' if long else 'SHORT', entry=round(entry, 2), exit=round(exit_px, 2), sl=round(sl, 2), tp=round(tp, 2),
                        t_in=t0, t_out=exit_t, qty=qty, pnl=pnl, win=pnl > 0))
    out.sort(key=lambda r: r['t_in'])
    return out


def build(data_dir: Path):
    """Create the candle CSVs, trades, tags and a few news events under data_dir (which must be the active DATA_DIR)."""
    from app.db import database as db
    from app.models import Trade
    from app.market_data.tradingview_csv_provider import TradingViewCSVProvider
    df = make_candles()
    prov = TradingViewCSVProvider()
    prov.save_df(df, SYMBOL, '5')
    prov.save_df(_agg(df, '1h'), SYMBOL, '60')
    prov.save_df(_agg(df.tz_convert('America/New_York'), '24h', offset='17h').tz_convert('UTC'), SYMBOL, '1440')
    db.init_db()
    rng = np.random.default_rng(3)
    for r in make_trades(df):
        tr = Trade(external_id=f'demo-{r["i"]}', symbol=SYMBOL, side=r['side'], quantity=r['qty'], entry_price=r['entry'], exit_price=r['exit'],
                   entry_time=r['t_in'].isoformat(), exit_time=r['t_out'].isoformat(), stop_loss=r['sl'], take_profit=r['tp'], pnl=r['pnl'],
                   duration_seconds=(r['t_out'] - r['t_in']).total_seconds(), exchange_symbol=SYMBOL)
        tid = db.upsert_trade(tr)
        setup = str(rng.choice(SETUPS))
        extra = {'setup': setup, 'tags': setup.lower().replace(' ', '-'), 'emotion': str(rng.choice(EMOTIONS)),
                 'exec_score': int(rng.integers(3, 6) if r['win'] else rng.integers(1, 5)), 'plan_followed': 'yes' if r['win'] or rng.random() < 0.4 else 'no',
                 'notes': 'Demo trade (synthetic data).'}
        if not r['win'] and rng.random() < 0.7:
            extra['mistake_tags'] = str(rng.choice(MISTAKES))
        db.update_trade(tid, extra)
    from app.dashboard import extras
    extras._write(extras.NEWS_FILE, extras.parse_news_csv(NEWS, 'UTC'))


def ensure_demo(data_dir: Path):
    """Called by the CLI before the server module is imported, so config already points at data_dir."""
    data_dir = Path(data_dir)
    if (data_dir / 'journal.db').exists():
        return
    data_dir.mkdir(parents=True, exist_ok=True)
    print('Creating demo data (synthetic, fictional instrument)...')
    build(data_dir)
