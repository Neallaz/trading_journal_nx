import os
from pathlib import Path
from dotenv import load_dotenv
load_dotenv()
ROOT=Path(__file__).resolve().parent.parent
HEADLESS=os.getenv('HEADLESS','false').lower()=='true'
BROWSER_CHANNEL=os.getenv('BROWSER_CHANNEL','chromium').strip().lower()
DRY_RUN=os.getenv('DRY_RUN','false').lower()=='true'
TIMEFRAMES=[x.strip() for x in os.getenv('TIMEFRAMES','1440,60,5').split(',') if x.strip()]
CANDLES_BEFORE=int(os.getenv('CANDLES_BEFORE','100')); CANDLES_AFTER=int(os.getenv('CANDLES_AFTER','30'))
DATA_TIMEZONE=os.getenv('DATA_TIMEZONE','UTC')
CHART_WIDTH=int(os.getenv('CHART_WIDTH','1600')); CHART_HEIGHT=int(os.getenv('CHART_HEIGHT','900'))
# Everything the app stores (database, candles, settings, news, reviews, indicators) lives in DATA_DIR.
DATA_DIR=(ROOT/os.getenv('DATA_DIR','data')).resolve()
DATABASE_PATH=(ROOT/os.environ['DATABASE_PATH']) if os.getenv('DATABASE_PATH') else DATA_DIR/'journal.db'
CSV_EXPORT_PATH=(ROOT/os.environ['CSV_EXPORT_PATH']) if os.getenv('CSV_EXPORT_PATH') else DATA_DIR/'trades.csv'
# OFFLINE=true: never contact Binance/Yahoo (use only candles already stored or imported).
OFFLINE=os.getenv('OFFLINE','false').lower() in ('1','true','yes')
# Network access. By default the server only listens on this computer (127.0.0.1) and needs no password.
HOST=os.getenv('HOST','127.0.0.1'); PORT=int(os.getenv('PORT','8000'))
# If set, every page and API call requires this access token (see README, "Use it on your phone").
JOURNAL_TOKEN=os.getenv('JOURNAL_TOKEN','').strip()
SCREENSHOT_DIR=ROOT/os.getenv('SCREENSHOT_DIR','journal/screenshots'); LOG_PATH=ROOT/os.getenv('LOG_PATH','journal.log')
PROFILE_DIR=ROOT/'browser_profile'; TRADINGVIEW_URL=os.getenv('TRADINGVIEW_URL','https://www.tradingview.com/chart/')

ALLOW_ANY_HOST=os.getenv('ALLOW_ANY_HOST','false').lower() in ('1','true','yes')

