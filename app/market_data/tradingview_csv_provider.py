"""OHLCV provider backed only by chart CSV exports from the user's TradingView account."""
from pathlib import Path
import re
import pandas as pd
from app.config import DATA_DIR as _DATA, DATA_TIMEZONE

DATA_DIR = _DATA / 'tradingview_charts'
ALIASES = {
    'time': ['time', 'timestamp', 'date', 'datetime'],
    'open': ['open', 'o'], 'high': ['high', 'h'],
    'low': ['low', 'l'], 'close': ['close', 'c'],
    'volume': ['volume', 'vol', 'v'],
}
TF_NAMES = {'5': '5m', '15': '15m', '30': '30m', '60': '1H', '240': '4H', '1440': 'D', '10080': 'W'}


def slug(value):
    return re.sub(r'[^A-Za-z0-9._-]+', '_', str(value).strip()).strip('_')


def norm_tf(value):
    """Normalize any TradingView-style timeframe to minutes as a string.
    '5'->'5', '1H'/'H1'/'60'->'60', '4H'->'240', 'D'/'1D'/'1440'->'1440', 'W'->'10080'."""
    s = str(value).strip().upper().replace(' ', '')
    if re.fullmatch(r'\d+', s):
        return str(int(s))
    m = re.fullmatch(r'(\d*)(M|MIN|H|D|W)', s) or re.fullmatch(r'(M|MIN|H|D|W)(\d+)', s)
    if not m:
        raise ValueError(f'Unknown timeframe: {value!r} (use e.g. 5, 60, 240, D)')
    a, b = m.groups()
    n, unit = (a, b) if a.isdigit() or a == '' else (b, a)
    n = int(n or 1)
    mult = {'M': 1, 'MIN': 1, 'H': 60, 'D': 1440, 'W': 10080}[unit]
    return str(n * mult)


# timeframe -> stored timeframe it is built from (no extra download needed)
DERIVED = {1: None, 10: 5, 15: 5, 30: 5, 240: 60, 10080: 1440}
DERIVED = {k: v for k, v in DERIVED.items() if v}


def resample(df, tf):
    """Aggregate OHLCV candles to `tf` minutes. Intraday bins are anchored at 17:00 New York (FX day open), weeks start on Monday."""
    agg = {'Open': 'first', 'High': 'max', 'Low': 'min', 'Close': 'last'}
    if 'Volume' in df:
        agg['Volume'] = 'sum'
    tf = int(tf)
    if tf >= 10080:
        out = df.resample('W-MON', closed='left', label='left').agg(agg)
    elif tf >= 1440:
        out = _daily_ny(df, agg, tf // 1440)
    else:
        ny = df.tz_convert('America/New_York')
        out = ny.resample(f'{tf}min', origin='start_day', offset='1h' if tf % 60 == 0 and tf > 60 else '0min').agg(agg).tz_convert('UTC')
    return out.dropna(subset=['Open', 'Close'])


def _daily_ny(df, agg, days=1):
    """Forex/metals trading day: 17:00 New York to 17:00 New York (what TradingView shows for OANDA/FX symbols).
    Done on New York wall-clock time so it stays correct across daylight-saving changes. Candle time = the 17:00 start."""
    ny = df.tz_convert('America/New_York')
    shifted = ny.copy()
    shifted.index = ny.index.tz_localize(None) - pd.Timedelta(hours=17)
    out = shifted.resample(f'{days}D').agg(agg).dropna(subset=['Open', 'Close'])
    out.index = (out.index + pd.Timedelta(hours=17)).tz_localize('America/New_York', ambiguous='NaT', nonexistent='shift_forward')
    out = out[out.index.notna()]
    return out.tz_convert('UTC')


def tf_label(tf):
    tf = str(tf)
    if tf in TF_NAMES:
        return TF_NAMES[tf]
    n = int(tf)
    return f'{n // 60}H' if n % 60 == 0 and n < 1440 else f'{n}m'


def symbol_key(symbol):
    """Loose comparison key: 'OANDA:XAUUSD' and 'XAUUSD' match."""
    return str(symbol).strip().upper().split(':')[-1]


def parse_times(series):
    """TradingView exports either unix seconds or ISO strings. Plain numbers must not be read as nanoseconds."""
    num = pd.to_numeric(series, errors='coerce')
    if num.notna().mean() > 0.9:
        med = num.dropna().abs().median()
        unit = 'ms' if med > 1e11 else 's'
        return pd.to_datetime(num, unit=unit, utc=True)
    dt = pd.to_datetime(series, errors='coerce', utc=False)
    if getattr(dt.dt, 'tz', None) is None:
        dt = dt.dt.tz_localize(DATA_TIMEZONE, ambiguous='NaT', nonexistent='shift_forward')
    return dt.dt.tz_convert('UTC')


def normalize_columns(df):
    cols = {str(c).strip().lower().replace('<', '').replace('>', ''): c for c in df.columns}
    chosen = {}
    for key, aliases in ALIASES.items():
        for alias in aliases:
            if alias in cols:
                chosen[key] = cols[alias]
                break
    missing = [x for x in ('time', 'open', 'high', 'low', 'close') if x not in chosen]
    if missing:
        raise ValueError(f"TradingView chart CSV needs columns for {', '.join(missing)}. Found: {list(df.columns)}")
    out = pd.DataFrame()
    out['Date'] = parse_times(df[chosen['time']])
    for key in ('open', 'high', 'low', 'close'):
        out[key.title()] = pd.to_numeric(df[chosen[key]].astype(str).str.replace(',', '', regex=False), errors='coerce')
    if 'volume' in chosen:
        out['Volume'] = pd.to_numeric(df[chosen['volume']].astype(str).str.replace(',', '', regex=False), errors='coerce').fillna(0)
    else:
        out['Volume'] = 0
    out = out.dropna(subset=['Date', 'Open', 'High', 'Low', 'Close']).sort_values('Date').drop_duplicates('Date', keep='last').set_index('Date')
    if out.empty:
        raise ValueError('No valid candle rows were found in the TradingView CSV.')
    return out[['Open', 'High', 'Low', 'Close', 'Volume']]


def to_utc(x):
    t = pd.Timestamp(x)
    return t.tz_localize('UTC') if t.tzinfo is None else t.tz_convert('UTC')


class TradingViewCSVProvider:
    def chart_file(self, symbol, timeframe):
        return DATA_DIR / slug(symbol) / f'{slug(norm_tf(timeframe))}.csv'

    def load(self, symbol, timeframe):
        """Load stored candles; timeframes that are not stored are built from a lower stored one (see DERIVED)."""
        tf = int(norm_tf(timeframe))
        if tf == 1440 and self._rebuild_daily(symbol):
            return resample(self._load_hour(symbol), 1440)
        try:
            return self._load_raw(symbol, timeframe)
        except FileNotFoundError:
            if tf in DERIVED:
                return resample(self._load_raw(symbol, str(DERIVED[tf])), tf)
            if tf == 60 and self.source_of(symbol, '5') in ('mt', 'csv'):          # imported 5m only: 1H is built from it
                return resample(self._load_raw(symbol, '5'), 60)
            if tf == 1440 and self.source_of(symbol, '5') in ('mt', 'csv'):
                return resample(self._load_hour(symbol), 1440)
            raise

    def _load_hour(self, symbol):
        try:
            return self._load_raw(symbol, '60')
        except FileNotFoundError:
            return resample(self._load_raw(symbol, '5'), 60)

    def source_of(self, symbol, timeframe):
        """'csv' (imported by the user), 'binance' / 'dukascopy' / 'yahoo' (downloaded) or '' (unknown / older version)."""
        f = self.chart_file(symbol, timeframe).with_suffix('.src')
        try:
            return f.read_text().strip()
        except OSError:
            return ''

    def _rebuild_daily(self, symbol):
        """Downloaded Daily candles come from the provider's own day boundary (UTC or exchange session), which is not
        TradingView's forex day (17:00 New York). Rebuild them from the 1H candles instead - unless it is crypto, or the user
        imported their own Daily CSV."""
        if self.source_of(symbol, '1440') in ('csv', 'mt', 'binance'):
            return False
        if self.source_of(symbol, '60') == 'binance' or not (self.chart_file(symbol, '60').exists() or self.chart_file(symbol, '5').exists()):
            return False
        from app.market_data.fetchers import pick_source
        return pick_source(symbol) != 'binance'

    def _load_raw(self, symbol, timeframe):
        path = self.chart_file(symbol, timeframe)
        if not path.exists():
            # fall back to a loosely matching symbol folder (XAUUSD vs OANDA:XAUUSD)
            key = symbol_key(symbol)
            tf = slug(norm_tf(timeframe))
            for d in (DATA_DIR.iterdir() if DATA_DIR.exists() else []):
                if symbol_key(d.name.replace('_', ':', 1)) == key or symbol_key(d.name) == key or d.name.upper().endswith('_' + key):
                    if (d / f'{tf}.csv').exists():
                        path = d / f'{tf}.csv'
                        break
        if not path.exists():
            raise FileNotFoundError(f'No {tf_label(norm_tf(timeframe))} chart data for {symbol}. Export chart data from TradingView and import it first.')
        return normalize_columns(pd.read_csv(path))

    def import_chart_csv(self, csv_path, symbol, timeframe):
        """Import (and MERGE with any data already stored) so several exports can extend the same history."""
        return self.save_df(normalize_columns(pd.read_csv(csv_path)), symbol, timeframe, source='csv')

    def save_df(self, new, symbol, timeframe, source='', replace=False):
        dest = self.chart_file(symbol, timeframe)
        if replace and dest.exists():
            dest.unlink()      # different price feed than what is stored: never mix two feeds in one file
        if dest.exists():
            old = normalize_columns(pd.read_csv(dest))
            new = pd.concat([old, new])
            new = new[~new.index.duplicated(keep='last')].sort_index()
        dest.parent.mkdir(parents=True, exist_ok=True)
        saved = new.copy()
        saved.insert(0, 'time', saved.index.astype(str))
        saved.columns = [str(c).lower() for c in saved.columns]
        saved.to_csv(dest, index=False)
        if source:
            dest.with_suffix('.src').write_text(source)
        return dest, len(new)

    def available(self):
        """[{symbol_dir, timeframes:[{tf,label,candles,first,last}]}] for everything imported."""
        out = []
        if not DATA_DIR.exists():
            return out
        for d in sorted(p for p in DATA_DIR.iterdir() if p.is_dir()):
            tfs = []
            for f in sorted(d.glob('*.csv'), key=lambda p: int(p.stem) if p.stem.isdigit() else 0):
                try:
                    df = normalize_columns(pd.read_csv(f))
                    tfs.append({'tf': f.stem, 'label': tf_label(f.stem), 'candles': len(df), 'first': df.index[0].isoformat(), 'last': df.index[-1].isoformat()})
                except Exception:
                    continue
            out.append({'symbol_dir': d.name, 'timeframes': tfs})
        return out

    def fetch_window(self, symbol, timeframe, entry_time, exit_time, before, after):
        df = self.load(symbol, timeframe)
        entry = to_utc(entry_time)
        idx = df.index.get_indexer([entry], method='pad')[0]
        if idx < 0:
            raise ValueError(f'Entry time {entry} is earlier than the first exported candle ({df.index[0]}). Export more chart history from TradingView.')
        tol = pd.Timedelta(minutes=max(3 * int(norm_tf(timeframe)), 120)) if int(norm_tf(timeframe)) < 1440 else pd.Timedelta(days=5)
        if entry - df.index[idx] > tol and entry <= df.index[-1]:
            raise ValueError(f'No stored {tf_label(norm_tf(timeframe))} candles around {entry} (the nearest earlier candle is {df.index[idx]}).')
        left = max(0, idx - int(before))
        right = min(len(df), idx + int(after) + 1)
        if exit_time:
            xi = df.index.get_indexer([to_utc(exit_time)], method='pad')[0]
            if xi >= 0:
                right = max(right, min(len(df), xi + 1))
                if xi < left:
                    left = max(0, xi - int(before))
        out = df.iloc[left:right].copy()
        if len(out) < 2:
            raise ValueError('Not enough exported candles around this trade. Export more chart data in TradingView.')
        return out
