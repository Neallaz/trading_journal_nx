"""Entry point: open TradingView for manual sign-in; trade sync remains CSV-based."""
import asyncio
from app.integrations.tradingview.browser import launch
from app.config import TRADINGVIEW_URL

async def main():
    pw = ctx = None
    try:
        pw, ctx, page = await launch()
        await page.goto(TRADINGVIEW_URL, wait_until='domcontentloaded', timeout=90000)
        print('TradingView opened in the project browser profile.')
        print('Sign in through TradingView if needed. Trade import is currently via TradingView CSV; automatic panel scraping is not enabled.')
        input('Press Enter to close the project browser... ')
    finally:
        if ctx: await ctx.close()
        if pw: await pw.stop()

if __name__ == '__main__': asyncio.run(main())
