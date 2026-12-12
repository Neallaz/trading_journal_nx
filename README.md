# Trading Journal Pro

A **local, open-source trade journal** that turns your TradingView **paper-trading** history into a visual review tool.
Import the order-history CSV once, and every trade is shown on **Daily / 1H / 5m (and more) charts** with the entry, exit, stop-loss and
take-profit drawn like TradingView's Long/Short position tool - with as many candles before and after the trade as you want.

Runs on your **laptop and your phone** (same browser UI, touch-friendly), stores everything in **one local folder**, needs **no account**, and is MIT licensed.

![Laptop view](docs/screenshot-laptop.png)

<p>
<img src="docs/screenshot-phone-list.png" width="260" alt="Phone: trade list drawer">
<img src="docs/screenshot-phone-chart.png" width="260" alt="Phone: charts">
</p>

*(Screenshots use the built-in synthetic demo data, not a real market or account.)*

---

## Contents
1. [Features](#features)
2. [Quick start](#quick-start)
3. [Try it with demo data](#try-it-with-demo-data)
4. [Importing your trades](#importing-your-trades)
5. [Candle data (no TradingView subscription needed)](#candle-data)
6. [Using it on your phone](#using-it-on-your-phone)
7. [Docker](#docker)
8. [Command-line options](#command-line-options)
9. [Configuration](#configuration)
10. [Your data, backups and privacy](#your-data-backups-and-privacy)
11. [Security notes](#security-notes)
12. [Custom indicators](#custom-indicators)
13. [Troubleshooting & FAQ](#troubleshooting--faq)
14. [Project layout, tests, contributing](#project-layout)
15. [License and disclaimers](#license-and-disclaimers)

## Features

**Review**
- Per-trade charts on several timeframes at once; **1m, 5m, 1H and Daily** are stored (1m only around your trades), and 4H/15m/30m/Weekly are built on the fly.
- Position box with entry / exit / SL / TP and the realized R multiple; adjustable candles *before* and *after* (per chart or for all).
- Pick the timezone the chart is shown in; calibrate time against your real fills; optional exact OANDA candles (no price difference at all).
- **Images in the journal**: attach screenshots to each trade (button, Ctrl+V paste, drag-and-drop, or the phone camera/gallery); click to enlarge. Stored in `data/attachments/` and included in backups.
- Drawing tools (trend line, horizontal line, box, text) saved per trade, one-click PNG of a chart or a combined snapshot of all charts.

**Analysis overlays** (toggle on/off)
- Swing highs/lows, major high/low, **FVG**, order blocks / breaker blocks (automatic *suggestions*), sessions (New York time: Asia 20:00-00:00, London 02:00-05:00, New York 07:00-11:00), PDH/PDL/PWH/PWL.
- EMA (any periods), VWAP, RSI, ATR, and **your own indicator scripts** (JavaScript, show/hide per indicator).
- High-impact **news** events from a CSV you import, drawn on the chart and flagged on trades.

**Journal & statistics**
- Strategy, setup, emotion, mistakes, lessons, notes, setup tags, pre-trade checklist, execution score, "followed the plan?".
- MFE / MAE, capture %, risk % and position-size calculator, equity curve, P&L calendar.
- Win rate, expectancy, profit factor, total R; stats grouped by setup tag, checklist item, mistake (with the R it cost you); weekly / monthly review page.
- Sidebar grouped by month and day with filters (side, result, symbol, tag, session, flags, date range, sort).
- CSV export, printable report, full backup / restore (zip).

**Platform**
- Laptop and phone layouts (app-style bottom tab bar, slide-in trade list, one chart at a time, touch charts: swipe to pan, pinch to zoom, vertical swipe scrolls the page).
- Optional access from other devices with an **access token + QR code**; installable as an app (PWA) over HTTPS.
- Offline mode, Docker image, demo data, tests, CI.

## Quick start

You need **Python 3.10 or newer** ([python.org](https://www.python.org/downloads/)). Check with `python --version` (or `python3 --version`).

```bash
git clone https://github.com/<your-account>/trading-journal-pro.git
cd trading-journal-pro
```

Then either use the launcher, which creates a virtual environment and installs the dependencies on first run:

| OS | Command |
|---|---|
| Windows | double-click `run.bat` (or run it in a terminal) |
| macOS / Linux | `./run.sh` |

...or do it by hand:

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python dashboard.py --open
```

The journal opens at <http://localhost:8000>. Stop it with `Ctrl+C`.
By default it listens **only on your computer**.

## Try it with demo data

```bash
python dashboard.py --demo --open       # or: ./run.sh --demo
```

This builds a **synthetic** instrument (`DEMO:GOLD`, random-walk candles, ~30 made-up trades with tags and news) in `data_demo/`, runs offline, and
never touches your real `data/` folder. Delete `data_demo/` to reset it.

## Importing your trades

1. In TradingView open the **Paper Trading** panel (bottom of the chart) -> **Order history**, and export it to CSV
   (the export option is in the panel's menu; the wording can change between TradingView versions).
   The expected columns are those of TradingView's order-history export: `Symbol, Side, Type, Qty, Limit Price, Stop Price, Fill Price, Status, Placing Time, Closing Time, Order ID, Margin...`.
2. In the journal click **+ Import from TradingView**, choose the file. Filled orders are paired into round trips (long and short, partial closes supported) and
   the **stop-loss and take-profit are recovered from the bracket orders** placed with each entry.
3. Re-importing the same file (or a newer export that overlaps) is safe: trades are matched by a stable id, and your journal notes are kept.

A simple one-row-per-trade CSV also works: `symbol,side,quantity,entry_price,entry_time,exit_price,exit_time,pnl[,stop_loss,take_profit]` (see `sample_trades.csv`).

**Timezone:** TradingView exports times in your chart timezone, usually without an offset. Tell the import dialog which one it is (e.g. `America/New_York`), or set
`DATA_TIMEZONE` in `.env`. If the entry marker is a few hours off the candle it should be on, the timezone is the cause: use **Calibrate time & price**, which compares candles with your real fills and suggests a correction.

**News calendar (optional):** *Data -> Economic news calendar* imports a CSV with `datetime,currency,impact,event` (see `sample_news.csv`); the timezone of the file can be chosen.

## Candle data

TradingView's free plan cannot export chart data, so the journal does not depend on it:

| Instrument | Source | Notes |
|---|---|---|
| Crypto (e.g. `BINANCE:BTCUSDT`) | Binance public market data | |
| Forex pairs, gold/silver, indices & oil quoted by OANDA | **OANDA** (free demo-account API token) | **Exact TradingView data** for `OANDA:` symbols: same feed, same 17:00 New York day, no offset. Add the token under *Import from TradingView -> Exact TradingView data*. Downloaded OANDA candles are never replaced by another feed. Set `OANDA_PRICE=M` in `.env` for mid prices (default `B` = bid). |
| **MetaTrader 5 on Windows** | **Your own terminal** (tried first) | Candles are read straight from your logged-in MT5 via the official `MetaTrader5` package (`pip install -r requirements-mt5.txt`, Windows only, MT5 only; MT4: use CSV import). These are exactly your broker's prices. Server time is detected automatically from your fills (override: `MT5_SERVER_TZ`); broker suffixes (`XAUUSDm`, `GBPUSD.a`) are matched automatically or set in `data/mt5_symbols.json`. Needs the terminal open; scroll the chart back once if the broker history is not downloaded yet. Not tested against a real terminal by the author: please report problems. |
| Same, without an OANDA token | **Dukascopy** spot feed (tried first) | Closest to TradingView's OANDA/FX charts. Checked against your real fills; if it fails or disagrees, Yahoo is used. Max ~450 days per download. |
| Other indices, stocks, fallback | Yahoo Finance chart endpoint | Unofficial; gold falls back to `GC=F` (futures, so prices/time differ from spot). 5m history ~60 days, 1H ~2 years. |
| Anything else / best accuracy | **Chart CSVs you export yourself** | *Import from TradingView -> 2b) Candles from Export chart data*, one file per timeframe (5m, 1H, D) and symbol. |

- Candles are downloaded **automatically** when you open a trade and stored in `data/tradingview_charts/<symbol>/`. If the stored candles end before the trade, they are refreshed.
- **Candles are never altered.** What is downloaded is what you see. If your fills do not sit inside the candles (a different price feed), the chart says by how much (`⚠ your fills sit +3.3 from this feed`). The exact fix is the **OANDA token** below; an optional manual *Offset* field next to each chart exists only if you choose to use it.
- Prices from other feeds (Dukascopy, Yahoo) can differ by a few points from TradingView's OANDA chart (different liquidity providers, bid vs mid). OANDA's own API removes that difference.
- Intraday timeframes and the **Daily candle are built on the 17:00 New York forex day** (DST-aware), like TradingView's FX charts - Daily is rebuilt from the 1H candles instead of using the provider's own day boundary. Crypto uses Binance's own UTC days.
- Each stored file remembers its source; if a different feed is downloaded later it **replaces** the old file instead of mixing two feeds.
- Symbol mapping (for unusual tickers) lives in `data/symbol_map.json`.
- **OANDA token:** create a free OANDA *demo* (fxTrade Practice) account, open its *Manage API Access* page and generate a token (the OANDA website may change; look for "API" in the account portal). The token only reads prices. It is stored in `data/.oanda_token` (or set `OANDA_TOKEN`) and never shown again.
- Set `OFFLINE=true` (or `--offline`) to disable every download.
- **Check alignment with real data:** `python tools/check_candle_feeds.py --symbol OANDA:XAUUSD` downloads candles from each source and tells you, using your own fills, whether prices fit and whether the time is shifted (and by how many hours).
- **Check alignment yourself:** `python tools/check_feeds.py` downloads candles from each feed around your trades and reports, per feed, how many of your real fills fall inside the candle at that time, and whether a time shift (timezone / day boundary) would fix it.

### MetaTrader candles (most accurate for MetaTrader trades)
Forex/CFD prices are not centralised: every broker quotes slightly different prices, and TradingView's own feeds (OANDA, TVC...) differ from each other by up to a point or more. If you trade in MetaTrader, the exact candles are the ones **your own terminal shows**.

1. **MT5:** *View -> Symbols -> Bars* (Ctrl+U), pick the symbol, timeframe (M5, H1, D1, M1 ...) and a date range, *Request*, then **Export Bars** (CSV). **MT4:** *Tools -> History Center* (F2), pick symbol and timeframe, **Export**. If history is short, scroll the chart back (Home key) so the terminal downloads it, and raise *Tools -> Options -> Charts -> Max bars in chart*.
2. In the journal: *Import from TradingView -> 2b)*, choose the files and type the **same symbol name your trades use** (file names such as `XAUUSD_M5.csv` fill it in).
3. Export at least **5m** (1H and Daily are built from it; 1H/Daily files can be imported too). The time zone of the file is **server time**; leave it on *Auto-detect* and the app checks which setting puts your real fills inside their candles (it tells you the percentage). Most brokers use "New-York-close" time (GMT+2 in winter, GMT+3 in summer).
4. Once a symbol has MetaTrader candles, **nothing is downloaded for it** (that would mix two price feeds); import newer exports when you need later trades. Downloaded candles of the same symbol are removed on import.

## Using it on your phone

The app is a normal web page, so the phone only needs a browser. There are three ways, from simplest to most flexible:

### 1. Same Wi-Fi (easiest)
On the computer that holds the journal:
```bash
python dashboard.py --lan          # or: ./run.sh --lan
```
The terminal prints something like:
```
Other devices : http://192.168.1.23:8000/?token=3f9c...
Access token  : 3f9c...
```
plus a **QR code**. Scan it with your phone camera (or type the address). The token is saved in `data/.access_token`, so the same QR/link keeps working next time;
the phone stays signed in (cookie) for a year. The computer must stay on and awake, and its firewall must allow incoming connections on the port
(Windows asks the first time - allow *private* networks). Guest Wi-Fi networks often block device-to-device traffic.

### 2. From anywhere (VPN / tunnel)
Plain `http://` over the internet is **not safe** (the token travels unencrypted) - do not forward the port on your router.
Put the app behind something that gives you HTTPS and keeps it private, for example a mesh VPN such as Tailscale, a reverse proxy (Caddy, nginx) with a
certificate, or a tunnel service. Follow that tool's own documentation; point it at `http://localhost:8000` and keep the access token enabled (`--lan` or `--token`).
If the proxy forwards requests with your public host name, set `ALLOW_ANY_HOST=true` in `.env` and always keep a token (`--token YOUR_TOKEN`); without a token that setting would leave the journal open.

### 3. Install it like an app (PWA)
Browsers only offer "Install app / Add to Home Screen" with a service worker when the page is served over **HTTPS** (or `localhost`).
Over plain `http://192.168...` the page works fully but is just a website - you can still use "Add to Home Screen" as a bookmark.
Behind an HTTPS address (option 2) you get the standalone, full-screen app with its own icon.

**Touch controls:** swipe sideways to pan a chart, pinch to zoom, swipe up/down to scroll the page, use the **bottom tab bar** (Trades / Charts / Journal / Stats / More). On a phone only one timeframe chart is shown at a time - switch with the D / 1H / 5m buttons above it.
Drawing tools work by tapping the chart.

## Docker

```bash
cp .env.example .env            # optional
docker compose up -d --build
docker compose logs journal     # shows the access token and address
```
Data is stored in `./data`. The container listens on all interfaces and therefore **requires a token** (set `JOURNAL_TOKEN` in `.env`, or use the generated one in
`./data/.access_token`). To keep it on this computer only, change the port mapping in `docker-compose.yml` to `"127.0.0.1:8000:8000"`.

> The Dockerfile was written carefully but has not been built by the author of this release; please report problems.

## Command-line options

`python dashboard.py [options]` (also works through `run.sh` / `run.bat`)

| Option | Meaning |
|---|---|
| `--lan` | Listen on the network (0.0.0.0), require an access token, print address + QR code |
| `--token TOKEN` | Use this access token (implies authentication, also for `--host 127.0.0.1`) |
| `--no-token` | With `--lan`: no token. Only on a network you fully trust |
| `--host H`, `--port P` | Address / port (defaults `127.0.0.1`, `8000`) |
| `--open` | Open the browser |
| `--demo` | Synthetic demo data in `data_demo/`, offline |
| `--data-dir DIR` | Use another data folder (e.g. a separate journal per account) |
| `--offline` | Never download candles |

## Configuration

Copy `.env.example` to `.env`. All values are optional.

| Variable | Default | Meaning |
|---|---|---|
| `DATA_DIR` | `data` | Folder for database, candles, settings, news, reviews, indicators |
| `DATA_TIMEZONE` | `UTC` | Timezone of CSV times without an offset (e.g. `America/New_York`) |
| `CANDLES_BEFORE` / `CANDLES_AFTER` | `100` / `30` | Default window around each trade |
| `OFFLINE` | `false` | Disable candle downloads |
| `HOST` / `PORT` | `127.0.0.1` / `8000` | Network binding |
| `JOURNAL_TOKEN` | empty | Access token |
| `ALLOW_ANY_HOST` | `false` | Accept any `Host` header when no token is set (not recommended) |

## Your data, backups and privacy

Everything lives in `DATA_DIR` (default `./data`): `journal.db` (SQLite), `tradingview_charts/`, and small JSON files (settings, news, reviews, indicators, checklist, offsets).
Nothing is sent anywhere except the optional candle downloads (the symbol and time range are sent to Binance/Yahoo).

- **Backup:** *Data -> Download backup* saves a zip; the restore button in the same dialog loads it back. Or just copy the folder while the app is stopped.
- **Move to another computer:** copy `data/` (or restore the zip).
- `data/`, `.env` and the access token are in `.gitignore`; never commit them, and don't attach your CSVs to public issues - use `--demo` to reproduce problems.

## Security notes

- Default mode: only `localhost`; requests with a different `Host` header are refused (protects against DNS-rebinding from websites you visit).
- `--lan` mode: access token required (HttpOnly cookie, or `Authorization: Bearer`), login attempts are rate-limited, 401 for unauthenticated API calls.
- The token is **not encrypted on plain HTTP**. Use it on trusted networks or behind HTTPS. See [SECURITY.md](SECURITY.md).
- Indicator scripts run in your browser's Web Worker with a time limit; only import scripts you trust.

## Custom indicators

*ƒ Indicators* opens an editor with presets. A script receives the candles and returns lines/markers; each indicator can be shown or hidden with the eye icon or the chips in the Analysis panel.
Scripts are stored in `data/indicators.json`. (They are JavaScript, not Pine Script - Pine cannot be run outside TradingView.)

## Troubleshooting & FAQ

**"No D chart data for ..." / "Yahoo refused ... HTTP 404"** - automatic download failed for that symbol (blocked, wrong mapping, offline mode). Import a chart CSV for that
timeframe, or fix the mapping in `data/symbol_map.json`.

**"Trade time ... is after the last exported candle"** - the stored candles are older than the trade. With downloads enabled the app refreshes them; otherwise import a newer chart export.

**Entry/exit marker is hours away from where I opened the trade** - timezone. Set `DATA_TIMEZONE` and re-import, or use *Calibrate time & price*.

**Marker price differs by a few points from the candle** - the candles come from a different feed than TradingView's OANDA chart. Add an OANDA token (see *Candle data*) to get the identical candles.

**"no such table: trades"** - an old/empty database file; delete `data/journal.db` and re-import (current versions repair the schema automatically).

**The phone can't connect** - same Wi-Fi? Started with `--lan`? Firewall allows the port? Guest/"client isolation" Wi-Fi blocks it. Try the printed address in the phone browser before the QR.

**Blocked: this server is in local-only mode (HTTP 421)** - you opened it with an address other than `localhost`. Use `--lan`, or `--token`.

**Can it connect to my TradingView account / read live positions?** No. It reads CSV files you export. It never logs in to TradingView.

**Real (live) trading accounts?** The CSV importer works with TradingView's order-history layout, which brokers may format differently; the simple one-row-per-trade CSV is the fallback.

**Windows says the port is in use** - another program uses 8000: `python dashboard.py --port 8001`.

## Project layout

```
dashboard.py            entry point (CLI)          app/cli.py        argument parsing, LAN/token/QR
app/dashboard/          FastAPI server + static UI  app/security.py   token login and host check
app/journal/            CSV import / pairing        app/market_data/  candle sources, resampling
app/analysis/           swings, FVG, OB/BB          app/demo.py       synthetic demo data
tests/                  pytest suite                tools/            optional helper scripts
```
Run the tests: `pip install -r requirements-dev.txt && pytest -q`. The front end is plain JavaScript (no build step).
See [CONTRIBUTING.md](CONTRIBUTING.md). The `tools/` scripts that drive a browser (`capture*.py`) are legacy and need `requirements-tools.txt`.

## License and disclaimers

MIT - see [LICENSE](LICENSE). Charts use TradingView Lightweight Charts™ (Apache-2.0, attribution logo shown) - see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

**Not affiliated with TradingView, Binance or Yahoo.** Candle data from public endpoints may be delayed, incomplete or inaccurate; respect each provider's terms.
This is a journaling tool, **not financial advice**; automatically detected zones (OB/BB/FVG) are simple rule-based suggestions.
