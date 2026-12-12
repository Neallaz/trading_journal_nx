# Third-party notices

## Bundled
- **TradingView Lightweight Charts™ 4.2.3** (`app/dashboard/static/lwc.js`) - Apache License 2.0,
  Copyright (c) TradingView, Inc. https://github.com/tradingview/lightweight-charts
  Per its license the charts display the TradingView attribution logo; do not remove it. The Apache-2.0 text:
  https://www.apache.org/licenses/LICENSE-2.0

## Python dependencies (installed with pip, not bundled)
FastAPI, Uvicorn, pandas, NumPy, Pillow, python-dotenv, segno - each under its own permissive license (MIT / BSD / HPND).

## Data sources and trademarks
- This project is **not affiliated with, endorsed by or sponsored by TradingView, Binance or Yahoo**. "TradingView" is a trademark of TradingView, Inc.
- It reads a CSV *you* export from your own TradingView paper-trading account.
- Optionally it downloads candles from public Binance market-data endpoints and Yahoo Finance's chart endpoint. Yahoo's endpoint is
  unofficial and may change or be restricted; you are responsible for complying with each provider's terms of use. Use `OFFLINE=true`
  to disable all downloads. Candles from these sources can differ slightly from TradingView's (different feeds), see the README.
- Sample/demo data (`app/demo.py`) is synthetic and does not represent any real market.
