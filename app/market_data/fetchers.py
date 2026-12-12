"""Free fallback candle sources for users whose TradingView plan has no 'Export chart data'.

Binance  - crypto (BTCUSDT, ETHUSDT ...), no key, 1000 candles/request, deep history for every timeframe.
Yahoo    - forex / gold / indices / stocks. Limits: 5m only ~60 days back, 1h ~730 days, daily unlimited.
Prices come from these feeds, not TradingView's, so they can differ slightly from your TV chart (esp. forex/gold).
"""
import json, lzma, struct, time, urllib.request, urllib.parse, urllib.error
import numpy as np
import pandas as pd
from app.market_data.tradingview_csv_provider import symbol_key

UA = {'User-Agent': 'Mozilla/5.0 trading-journal'}
BINANCE_HOSTS = ['https://api.binance.com', 'https://data-api.binance.vision']
BINANCE_TF = {1: '1m', 5: '5m', 15: '15m', 30: '30m', 60: '1h', 120: '2h', 240: '4h', 1440: '1d', 10080: '1w'}
YAHOO_TF = {1: '1m', 5: '5m', 15: '15m', 30: '30m', 60: '1h', 1440: '1d', 10080: '1wk'}
CRYPTO_EXCH = {'BINANCE', 'BYBIT', 'COINBASE', 'OKX', 'KRAKEN', 'BITSTAMP', 'BITFINEX', 'KUCOIN', 'MEXC'}


def _get(url, timeout=20):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
        return json.loads(r.read())


def pick_source(symbol):
    ex, _, sym = str(symbol).upper().rpartition(':')
    ex = ex.split(':')[-1]
    if ex in CRYPTO_EXCH or sym.endswith(('USDT', 'USDC', 'BUSD', 'FDUSD')):
        return 'binance'
    return 'yahoo'


def yahoo_symbols(symbol):
    """Candidate Yahoo tickers, tried in order. Override/extend in data/symbol_map.json, e.g. {"OANDA:XAUUSD": "GC=F"}."""
    import json
    from app.config import DATA_DIR
    try:
        m = json.loads((DATA_DIR / 'symbol_map.json').read_text(encoding='utf-8'))
        if symbol in m or symbol_key(symbol) in m:
            v = m.get(symbol) or m.get(symbol_key(symbol))
            return [v] if isinstance(v, str) else list(v)
    except Exception:
        pass
    s = symbol_key(symbol)
    ex = str(symbol).upper().split(':')[0] if ':' in str(symbol) else ''
    special = {'XAUUSD': ['GC=F', 'XAUUSD=X'], 'GOLD': ['GC=F'], 'XAGUSD': ['SI=F', 'XAGUSD=X'], 'SILVER': ['SI=F'],
               'USOIL': ['CL=F'], 'WTI': ['CL=F'], 'UKOIL': ['BZ=F'], 'BRENT': ['BZ=F'],
               'US500': ['^GSPC'], 'SPX': ['^GSPC'], 'US100': ['^NDX'], 'NAS100': ['^NDX'], 'NDX': ['^NDX'], 'US30': ['^DJI'], 'DJI': ['^DJI'],
               'DXY': ['DX-Y.NYB'], 'VIX': ['^VIX'], 'GER40': ['^GDAXI'], 'DE40': ['^GDAXI'], 'UK100': ['^FTSE'],
               'BTCUSD': ['BTC-USD'], 'ETHUSD': ['ETH-USD']}
    if s in special:
        return special[s]
    if len(s) == 6 and s.isalpha() and ex in ('', 'OANDA', 'FX', 'FX_IDC', 'FOREXCOM', 'PEPPERSTONE', 'FXCM', 'ICMARKETS', 'SAXO', 'EIGHTCAP', 'CAPITALCOM', 'TVC'):
        return [s + '=X']
    return [s]  # stocks: NASDAQ:AAPL -> AAPL


def fetch_binance(symbol, tf, start, end):
    interval = BINANCE_TF.get(int(tf))
    if not interval:
        raise ValueError(f'Binance has no {tf}m timeframe')
    sym = symbol_key(symbol).replace('.P', '')
    cur, end_ms, rows, last_err = int(start.timestamp() * 1000), int(end.timestamp() * 1000), [], None
    while cur < end_ms:
        data = None
        for host in BINANCE_HOSTS:
            try:
                data = _get(f'{host}/api/v3/klines?symbol={sym}&interval={interval}&startTime={cur}&endTime={end_ms}&limit=1000')
                break
            except Exception as e:
                last_err = e
        if data is None:
            raise ConnectionError(f'Binance unreachable ({last_err}). If it is blocked in your region, use a VPN or import a CSV.')
        if not data:
            break
        rows += data
        nxt = data[-1][0] + 1
        if nxt <= cur or len(data) < 1000:
            break
        cur = nxt
        time.sleep(0.1)
    if not rows:
        raise ValueError(f'Binance returned no candles for {sym}')
    df = pd.DataFrame(rows).iloc[:, :6]
    df.columns = ['t', 'Open', 'High', 'Low', 'Close', 'Volume']
    df.index = pd.to_datetime(df.pop('t'), unit='ms', utc=True)
    return df.astype(float)


def parse_yahoo(j):
    res = (j.get('chart') or {}).get('result')
    if not res:
        err = (j.get('chart') or {}).get('error') or {}
        raise ValueError(err.get('description') or 'Yahoo returned no data for this symbol/range')
    r = res[0]
    q = r['indicators']['quote'][0]
    df = pd.DataFrame({'Open': q['open'], 'High': q['high'], 'Low': q['low'], 'Close': q['close'], 'Volume': q.get('volume') or 0},
                      index=pd.to_datetime(r['timestamp'], unit='s', utc=True))
    df['Volume'] = df['Volume'].fillna(0)
    return df.dropna(subset=['Open', 'High', 'Low', 'Close'])


def fetch_yahoo(symbol, tf, start, end):
    interval = YAHOO_TF.get(int(tf))
    if not interval:
        raise ValueError(f'Yahoo has no {tf}m timeframe (use 5, 15, 30, 60, 1440)')
    limit_days = {1: 7, 5: 59, 15: 59, 30: 59, 60: 729}.get(int(tf))
    if limit_days:
        earliest = pd.Timestamp.now(tz='UTC') - pd.Timedelta(days=limit_days)
        if end < earliest:
            raise ValueError(f'Yahoo only keeps {YAHOO_TF[int(tf)]} candles for about {limit_days} days - this trade is older. '
                             'Import a chart CSV for this timeframe (or use a higher timeframe).')
        start = max(start, earliest)
    p1, p2 = int(start.timestamp()), int(end.timestamp())
    errors = []
    for ys in yahoo_symbols(symbol):
        url = f'https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(ys)}?interval={interval}&period1={p1}&period2={p2}&includePrePost=false'
        try:
            df = parse_yahoo(_get(url))
            df = df[df.index + pd.Timedelta(minutes=int(tf)) <= pd.Timestamp.now(tz='UTC')]   # drop the candle still forming
            if len(df):
                return df
            errors.append(f'{ys}: no candles in range')
        except urllib.error.HTTPError as e:
            why = 'symbol not found' if e.code == 404 else 'date range not allowed (5m ~60 days, 1h ~730 days)' if e.code in (400, 422) else 'blocked/rate-limited' if e.code in (401, 403, 429) else ''
            errors.append(f'{ys}: HTTP {e.code} {why}'.strip())
        except urllib.error.URLError as e:
            raise ConnectionError(f'Yahoo unreachable ({e.reason}). Check your connection/VPN.')
        except ValueError as e:
            errors.append(f'{ys}: {e}')
    raise ValueError('Yahoo failed - ' + '; '.join(errors) + '. You can map the symbol yourself in data/symbol_map.json')


# ----------------------------------------------------------------------------------------------------------- Dukascopy
# Free interbank (spot) feed for forex, metals, some indices/oil: much closer to what TradingView's OANDA/FX charts show
# than Yahoo's futures tickers. Minute candles are stored one file per UTC day (LZMA, 24-byte records), which we rebuild
# into 5m / 1H. NOTE: the undocumented file format is parsed defensively (see _parse_duka) and the result is sanity-checked
# against your real fills before it is trusted (see server.ensure_data).
DUKA_HOST = 'https://datafeed.dukascopy.com/datafeed'
DUKA_SPECIAL = {'XAUUSD': 'XAUUSD', 'GOLD': 'XAUUSD', 'XAGUSD': 'XAGUSD', 'SILVER': 'XAGUSD', 'USOIL': 'LIGHTCMDUSD', 'WTI': 'LIGHTCMDUSD',
                'UKOIL': 'BRENTCMDUSD', 'BRENT': 'BRENTCMDUSD', 'US500': 'USA500IDXUSD', 'SPX': 'USA500IDXUSD', 'US100': 'USATECHIDXUSD',
                'NAS100': 'USATECHIDXUSD', 'US30': 'USA30IDXUSD', 'DJI': 'USA30IDXUSD', 'GER40': 'DEUIDXEUR', 'DE40': 'DEUIDXEUR', 'UK100': 'GBRIDXGBP'}
FX_VENUES = ('', 'OANDA', 'FX', 'FX_IDC', 'FOREXCOM', 'PEPPERSTONE', 'FXCM', 'ICMARKETS', 'SAXO', 'EIGHTCAP', 'CAPITALCOM', 'TVC', 'FOREX', 'CMCMARKETS', 'VANTAGE', 'SKILLING')
CCY = {'USD', 'EUR', 'GBP', 'JPY', 'CHF', 'AUD', 'NZD', 'CAD', 'NOK', 'SEK', 'DKK', 'PLN', 'TRY', 'ZAR', 'MXN', 'SGD', 'HKD', 'CNH', 'HUF', 'CZK'}


def dukascopy_code(symbol):
    ex = str(symbol).upper().rpartition(':')[0].split(':')[-1]
    s = symbol_key(symbol)
    if ex not in FX_VENUES and ex not in ('CAPITALCOM', 'TVC'):
        return None
    if s in DUKA_SPECIAL:
        return DUKA_SPECIAL[s]
    if len(s) == 6 and s[:3] in CCY and s[3:] in CCY:
        return s
    return None


def _parse_duka(raw, day, ref_price=None):
    """One UTC day of 1-minute candles -> DataFrame. The record layout is: time offset (s), then four integer prices, then a float volume.
    Which of the four prices is open/close/high/low is derived from the data itself (high/low are the extremes of each record; open vs close
    is chosen so that each candle opens where the previous one closed), so a wrong assumption about the field order cannot corrupt the candles."""
    if not raw:
        return None
    buf = lzma.decompress(raw, format=lzma.FORMAT_ALONE) if raw[:1] == b'\x5d' else lzma.decompress(raw)
    n = len(buf) // 24
    if n == 0:
        return None
    rec = np.array(list(struct.iter_unpack('>5If', buf[:n * 24])), dtype=object)
    t = rec[:, 0].astype(np.int64)
    f = [rec[:, i].astype(np.float64) for i in (1, 2, 3, 4)]
    # Candidate field orders (after the time offset). Dukascopy's documented order is open, close, low, high.
    candidates = {'ocLH': (f[0], f[1], f[3], f[2]), 'oHLc': (f[0], f[3], f[1], f[2]), 'ohlc': (f[0], f[1], f[2], f[3])}   # (open, close, high, low)

    def score(o, c, h, l):
        bad = float((h < np.maximum(o, c) - 1e-9).sum() + (l > np.minimum(o, c) + 1e-9).sum())     # impossible candles
        return bad * 1e9 + float(np.abs(o[1:] - c[:-1]).sum())                                      # then: opens where previous closed
    o, c, hi, lo = min(candidates.values(), key=lambda v: score(*v))
    factor = 1000.0
    if ref_price:
        factor = min((1e5, 1e3, 1e2, 1.0), key=lambda f: abs(np.log(max(float(np.median(c)) / f, 1e-12) / ref_price)))
    df = pd.DataFrame({'Open': o / factor, 'High': hi / factor, 'Low': lo / factor, 'Close': c / factor, 'Volume': rec[:, 5].astype(float)},
                      index=pd.to_datetime(day.value // 10**9 + t, unit='s', utc=True))
    return df


def fetch_dukascopy(symbol, tf, start, end, ref_price=None):
    code = dukascopy_code(symbol)
    if not code:
        raise ValueError(f'Dukascopy has no instrument for {symbol}')
    tf = int(tf)
    if tf not in (1, 5, 15, 30, 60, 240, 1440, 10080):
        raise ValueError(f'unsupported timeframe {tf}')
    days = pd.date_range(start.normalize(), end.normalize(), freq='D', tz='UTC')
    if len(days) > 450:
        raise ValueError('Date range too long for Dukascopy minute files (over 450 days); import a chart CSV for older history.')
    frames = []
    for d in days:
        if d.dayofweek == 5:          # no Saturday files
            continue
        url = f'{DUKA_HOST}/{code}/{d.year}/{d.month - 1:02d}/{d.day:02d}/BID_candles_min_1.bi5'     # month is 0-based in the URL
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=25) as r:
                raw = r.read()
        except urllib.error.HTTPError as e:
            if e.code == 404:
                continue
            raise ConnectionError(f'Dukascopy HTTP {e.code}')
        except urllib.error.URLError as e:
            raise ConnectionError(f'Dukascopy unreachable ({e.reason})')
        part = _parse_duka(raw, d, ref_price)
        if part is not None:
            frames.append(part)
        time.sleep(0.04)
    if not frames:
        raise ValueError(f'Dukascopy returned no candles for {code}')
    m = pd.concat(frames).sort_index()
    m = m[(m.index >= start) & (m.index <= end)]
    if tf == 1:
        return m
    from app.market_data.tradingview_csv_provider import resample
    if tf in (5, 15, 30, 60):
        agg = {'Open': 'first', 'High': 'max', 'Low': 'min', 'Close': 'last', 'Volume': 'sum'}
        out = m.resample(f'{tf}min').agg(agg).dropna(subset=['Open', 'Close'])
    else:
        out = resample(m, tf)
    return out


def fetch(symbol, tf, start, end, source=None, ref_price=None, fills=None):
    from app.config import OFFLINE
    if OFFLINE:
        raise ConnectionError('Offline mode is on (OFFLINE=true): candles are not downloaded. Import chart CSVs instead.')
    source = source or pick_source(symbol)
    start, end = pd.Timestamp(start), min(pd.Timestamp(end), pd.Timestamp.now(tz='UTC'))
    if source == 'mt5':
        from app.market_data.mt5 import fetch_mt5
        df = fetch_mt5(symbol, int(tf), start, end, fills)
    elif source == 'oanda':
        from app.market_data.oanda import fetch_oanda
        df = fetch_oanda(symbol, int(tf), start, end)
    elif source == 'dukascopy':
        df = fetch_dukascopy(symbol, int(tf), start, end, ref_price)
    else:
        df = (fetch_binance if source == 'binance' else fetch_yahoo)(symbol, int(tf), start, end)
    return df[~df.index.duplicated(keep='last')].sort_index(), source
