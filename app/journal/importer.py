"""Trade CSV importer.

Two layouts are supported:
1. Round-trip rows (one row = one trade): symbol, side, entry price/time, exit price/time, P&L.
2. TradingView order-history rows (one row = one filled order: Symbol, Side, Qty, Fill Price, Closing/Placing Time,
   Status...). Filled orders are paired FIFO per symbol into round trips (long and short; partial closes supported).
"""
import pandas as pd
from hashlib import sha1
from app.models import Trade
from app.config import DATA_TIMEZONE

ALIASES = {
    'symbol': ['symbol', 'ticker', 'instrument'],
    'side': ['side', 'direction', 'type'],
    'quantity': ['quantity', 'qty', 'size'],
    'entry_price': ['entry price', 'entry_price', 'open price', 'open_price'],
    'exit_price': ['exit price', 'exit_price', 'close price', 'close_price'],
    'entry_time': ['entry time', 'entry_time', 'open time', 'open_time'],
    'exit_time': ['exit time', 'exit_time', 'close time', 'close_time'],
    'pnl': ['p&l', 'pnl', 'profit', 'net profit', 'realized p&l'],
    'stop_loss': ['stop loss', 'stop_loss', 'sl'],
    'take_profit': ['take profit', 'take_profit', 'tp'],
    'exchange_symbol': ['exchange_symbol', 'market symbol'],
}
ORDER_ALIASES = {
    'symbol': ['symbol', 'ticker', 'instrument'],
    'side': ['side'],
    'qty': ['qty', 'quantity', 'size'],
    'price': ['fill price', 'avg fill price', 'average price', 'price'],
    'time': ['closing time', 'fill time', 'filled time', 'time', 'placing time', 'date'],
    'status': ['status'],
    'type': ['type'],
    'placing': ['placing time'],
    'oid': ['order id'],
    'limit': ['limit price'],
    'stop': ['stop price'],
    'margin': ['margin'],
}


def norm(s):
    return str(s).strip().lower().replace('_', ' ')


def number(v):
    try:
        if v is None or pd.isna(v) or str(v).strip() == '':
            return None
        return float(str(v).replace(',', '').replace('$', '').replace('−', '-').replace('+', ''))
    except Exception:
        return None


_TZ = None  # timezone of naive timestamps for the current import (set by load_csv)


def timeval(v):
    if v is None or pd.isna(v) or str(v).strip() == '':
        return None
    if isinstance(v, (int, float)) or str(v).strip().lstrip('-').isdigit():
        n = float(v)
        return pd.Timestamp(n, unit='ms' if abs(n) > 1e11 else 's', tz='UTC').isoformat()
    t = pd.Timestamp(v)
    t = t.tz_localize(_TZ or DATA_TIMEZONE) if t.tzinfo is None else t
    return t.tz_convert('UTC').isoformat()


def _cols(df, aliases):
    mapping = {norm(c): c for c in df.columns}
    return {k: next((mapping[norm(n)] for n in names if norm(n) in mapping), None) for k, names in aliases.items()}


def _ext_id(d):
    raw = '|'.join(str(d.get(k, '')) for k in ('symbol', 'side', 'entry_price', 'exit_price', 'entry_time', 'exit_time'))
    return sha1(raw.encode()).hexdigest()[:20]


def _is_buy(side):
    return str(side).strip().upper() in ('BUY', 'LONG', 'B')


def pair_orders(df):
    """Pair filled orders FIFO into round trips and recover SL/TP from the bracket orders placed with the entry.

    TradingView paper trading places an entry (usually with a Margin value) plus a Limit (take profit) and a Stop
    (stop loss) order at the same 'Placing time'. One of them fills (the exit), the other is Cancelled but still carries
    its price, so both levels can be read back from the file.
    """
    c = _cols(df, ORDER_ALIASES)
    for need in ('symbol', 'side', 'qty', 'price', 'time'):
        if not c[need]:
            raise ValueError(f'Order-history CSV is missing a {need} column. Found: {list(df.columns)}')
    g = lambda r, k: r[c[k]] if c[k] else None
    rows, groups = [], {}
    for _, r in df.iterrows():
        sym = str(r[c['symbol']]).strip()
        status = str(r[c['status']]).strip().lower() if c['status'] else 'filled'
        is_entry = bool(c['margin']) and pd.notna(g(r, 'margin')) and str(g(r, 'margin')).strip() != ''
        typ = str(g(r, 'type') or '').strip().lower()
        gk = (sym, str(g(r, 'placing') or ''))
        oid = number(g(r, 'oid')) or 0
        if not is_entry and typ in ('limit', 'stop'):  # bracket candidates (any status)
            px = number(g(r, 'limit' if typ == 'limit' else 'stop'))
            if px is not None:
                groups.setdefault(gk, {})
                if oid >= groups[gk].get(typ, (0, 0))[0]:  # latest edit wins
                    groups[gk][typ] = (oid, px)
        if status and status not in ('filled', 'executed', 'nan'):
            continue
        q, p, t = number(r[c['qty']]), number(r[c['price']]), timeval(r[c['time']])
        if not q or p is None or not t:
            continue
        rows.append({'symbol': sym, 'buy': _is_buy(r[c['side']]), 'qty': abs(q), 'price': p, 'time': t, 'oid': oid, 'gk': gk, 'entry': is_entry})
    rows.sort(key=lambda x: (x['time'], x['oid']))

    def levels(lot):
        if not lot['entry']:
            return None, None
        gr = groups.get(lot['gk'], {})
        tp = gr.get('limit', (0, None))[1]
        sl = gr.get('stop', (0, None))[1]
        e = lot['price']
        up = lot['buy']  # long: TP above, SL below
        if tp is not None and not ((tp > e) if up else (tp < e)):
            tp = None
        if sl is not None and not ((sl < e) if up else (sl > e)):
            sl = None
        return sl, tp

    books, out = {}, []
    for o in rows:
        book = books.setdefault(o['symbol'], [])
        remaining = o['qty']
        closed_any = False
        while remaining > 1e-12 and book and book[0]['buy'] != o['buy']:
            lot = book[0]
            q = min(lot['qty'], remaining)
            sign = 1 if lot['buy'] else -1
            sl, tp = levels(lot)
            d = {'symbol': o['symbol'], 'side': 'LONG' if lot['buy'] else 'SHORT', 'quantity': q,
                 'entry_price': lot['price'], 'exit_price': o['price'], 'entry_time': lot['time'], 'exit_time': o['time'],
                 'pnl': sign * (o['price'] - lot['price']) * q, 'stop_loss': sl, 'take_profit': tp, 'exchange_symbol': None}
            d['external_id'] = _ext_id(d)
            out.append(Trade(**d))
            closed_any = True
            lot['qty'] -= q
            remaining -= q
            if lot['qty'] <= 1e-12:
                book.pop(0)
        # An order without Margin never opens a position by itself (it is a TP/SL exit). If it matches nothing, its entry
        # is missing from the file (export cut off) - drop it, otherwise it would corrupt every later FIFO pairing.
        if remaining > 1e-12 and (o['entry'] or closed_any):
            book.append({'buy': o['buy'], 'qty': remaining, 'price': o['price'], 'time': o['time'], 'gk': o['gk'], 'entry': o['entry']})
    for sym, book in books.items():  # still-open lots -> open trades without exit
        for lot in book:
            sl, tp = levels(lot)
            d = {'symbol': sym, 'side': 'LONG' if lot['buy'] else 'SHORT', 'quantity': lot['qty'], 'entry_price': lot['price'],
                 'entry_time': lot['time'], 'exit_price': None, 'exit_time': None, 'pnl': None, 'stop_loss': sl, 'take_profit': tp, 'exchange_symbol': None}
            d['external_id'] = _ext_id(d)
            out.append(Trade(**d))
    return out


def load_csv(path, tz=None):
    global _TZ
    _TZ = tz or None
    df = pd.read_csv(path)
    cols = _cols(df, ALIASES)
    has_roundtrip = cols['symbol'] and cols['entry_price'] and cols['entry_time']
    if not has_roundtrip:
        return pair_orders(df)
    if not cols['side']:
        raise ValueError('Missing required columns: [\'side\']')
    out = []
    for _, r in df.iterrows():
        g = lambda k: r[cols[k]] if cols[k] else None
        side = str(g('side')).strip().upper()
        d = {'symbol': str(g('symbol')).strip(), 'side': 'LONG' if side in ('BUY', 'LONG') else 'SHORT' if side in ('SELL', 'SHORT') else side,
             'quantity': number(g('quantity')), 'entry_price': number(g('entry_price')), 'exit_price': number(g('exit_price')),
             'entry_time': timeval(g('entry_time')), 'exit_time': timeval(g('exit_time')), 'pnl': number(g('pnl')),
             'stop_loss': number(g('stop_loss')), 'take_profit': number(g('take_profit')),
             'exchange_symbol': str(g('exchange_symbol')).strip() if cols['exchange_symbol'] and pd.notna(g('exchange_symbol')) else None}
        d['external_id'] = _ext_id(d)
        out.append(Trade(**d))
    return out
