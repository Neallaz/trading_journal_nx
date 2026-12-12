from pathlib import Path
import matplotlib; matplotlib.use('Agg')
import matplotlib.pyplot as plt
import mplfinance as mpf
import pandas as pd
from app.config import SCREENSHOT_DIR, CHART_WIDTH, CHART_HEIGHT
from app.market_data.tradingview_csv_provider import TradingViewCSVProvider

def ts(x):
    t = pd.Timestamp(x)
    return t.tz_localize('UTC') if t.tzinfo is None else t.tz_convert('UTC')

def build_trade_chart(trade, timeframe, before, after, provider=None):
    provider = provider or TradingViewCSVProvider()
    df = provider.fetch_window(trade['symbol'], timeframe, trade['entry_time'], trade.get('exit_time'), before, after)
    entry = ts(trade['entry_time']); ei = df.index.get_indexer([entry], method='pad')[0]
    if ei < 0: raise ValueError('Entry timestamp is outside imported TradingView chart data.')
    ey = trade.get('entry_price') or float(df.iloc[ei]['Close'])
    adds=[]; marks=[float('nan')]*len(df); marks[ei]=float(ey)
    adds.append(mpf.make_addplot(marks, type='scatter', markersize=100, marker='^' if trade['side'].upper() in ('BUY','LONG') else 'v', color='green'))
    if trade.get('exit_time') and trade.get('exit_price') is not None:
        xi = df.index.get_indexer([ts(trade['exit_time'])], method='pad')[0]
        if xi >= 0:
            exmarks=[float('nan')]*len(df); exmarks[xi]=float(trade['exit_price'])
            adds.append(mpf.make_addplot(exmarks, type='scatter', markersize=100, marker='X', color='red'))
    folder=SCREENSHOT_DIR/trade['symbol'].replace(':','_').replace('/','_')/trade['external_id']; folder.mkdir(parents=True,exist_ok=True)
    dest=folder/f'{timeframe}.png'
    title=f"TradingView CSV | {trade['symbol']} | {trade['side']} | TF {timeframe} | Entry {trade.get('entry_price')} | Exit {trade.get('exit_price')} | P&L {trade.get('pnl')}"
    fig,_=mpf.plot(df, type='candle', style='charles', volume=True, addplot=adds, returnfig=True, figsize=(CHART_WIDTH/100,CHART_HEIGHT/100), title=title, datetime_format='%Y-%m-%d %H:%M', xrotation=15)
    fig.savefig(dest,dpi=100,bbox_inches='tight'); plt.close(fig)
    return str(dest),len(df),entry.isoformat()
