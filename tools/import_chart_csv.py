import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import argparse
from app.market_data.tradingview_csv_provider import TradingViewCSVProvider

def main():
    p=argparse.ArgumentParser(description='Import chart data exported from TradingView Supercharts')
    p.add_argument('csv_path'); p.add_argument('--symbol',required=True,help='Exact TradingView symbol, e.g. OANDA:XAUUSD or BINANCE:BTCUSDT')
    p.add_argument('--timeframe',required=True,help='Chart timeframe, e.g. 60 for 1H or 5 for 5m')
    a=p.parse_args(); path,n=TradingViewCSVProvider().import_chart_csv(a.csv_path,a.symbol,a.timeframe)
    print(f'Imported {n} candles from TradingView CSV to {path}')
if __name__=='__main__': main()
