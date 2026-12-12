import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import argparse, logging
from app.config import TIMEFRAMES, CANDLES_BEFORE, CANDLES_AFTER
from app.db.database import init_db, get_trades, add_screenshot
from app.journal.chart_builder import build_trade_chart
from app.market_data.tradingview_csv_provider import TradingViewCSVProvider

def main():
    p=argparse.ArgumentParser(description='Build trade charts only from TradingView chart CSV exports')
    p.add_argument('--before',type=int,default=CANDLES_BEFORE); p.add_argument('--after',type=int,default=CANDLES_AFTER)
    p.add_argument('--timeframes',default=','.join(TIMEFRAMES)); a=p.parse_args()
    if a.before<0 or a.after<0: raise SystemExit('before/after must be non-negative')
    init_db(); rows=get_trades()
    if not rows: raise SystemExit('No trades found. Import TradingView trade-history CSV first.')
    logging.basicConfig(level=logging.INFO); provider=TradingViewCSVProvider(); count=0
    for row in rows:
        t=dict(row)
        for tf in [x.strip() for x in a.timeframes.split(',') if x.strip()]:
            try:
                path,n,etime=build_trade_chart(t,tf,a.before,a.after,provider)
                add_screenshot(t['id'],tf,path,a.before,a.after,etime); count+=1
                logging.info('Saved %s TF=%s candles=%d path=%s',t['symbol'],tf,n,path)
            except Exception as exc: logging.error('Failed trade=%s timeframe=%s: %s',t.get('external_id'),tf,exc)
    print(f'Done. Generated {count} chart image(s) from TradingView-exported candle data. No external market data provider is used.')
if __name__=='__main__': main()
