import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
"""Open a TradingView chart in the persistent logged-in browser and save the visible chart."""
import argparse, asyncio
from pathlib import Path
from app.config import ROOT, TRADINGVIEW_URL, CHART_WIDTH, CHART_HEIGHT
from app.integrations.tradingview.browser import launch

def safe(s): return ''.join(c if c.isalnum() or c in '._-' else '_' for c in s)
async def main_async(args):
    pw=ctx=None
    try:
        pw,ctx,page=await launch()
        url=f'{TRADINGVIEW_URL}?symbol={args.symbol}&interval={args.timeframe}'
        await page.goto(url, wait_until='domcontentloaded', timeout=90000)
        print('\nTradingView opened in the persistent browser profile.')
        print('If asked, sign in normally. Navigate the chart to the trade time and adjust zoom before continuing.')
        input('When the chart is positioned as desired, press Enter here to save the visible TradingView screenshot... ')
        dest=ROOT/'journal'/'tradingview_ui_screenshots'/f'{safe(args.symbol)}_{safe(args.timeframe)}.png'
        dest.parent.mkdir(parents=True,exist_ok=True)
        await page.screenshot(path=str(dest), full_page=False)
        print(f'Saved TradingView UI screenshot: {dest}')
    finally:
        if ctx: await ctx.close()
        if pw: await pw.stop()
def main():
    p=argparse.ArgumentParser(description='Capture a screenshot of the actual TradingView chart UI')
    p.add_argument('--symbol',required=True,help='TradingView symbol, e.g. OANDA:XAUUSD')
    p.add_argument('--timeframe',default='60',help='TradingView interval: 60=1H, 5=5m')
    asyncio.run(main_async(p.parse_args()))
if __name__=='__main__': main()
