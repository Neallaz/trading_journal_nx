import sqlite3,csv
from app.config import DATABASE_PATH,CSV_EXPORT_PATH
SCHEMA="""CREATE TABLE IF NOT EXISTS trades(id INTEGER PRIMARY KEY AUTOINCREMENT,external_id TEXT UNIQUE NOT NULL,symbol TEXT NOT NULL,side TEXT NOT NULL,quantity REAL,entry_price REAL,exit_price REAL,entry_time TEXT,exit_time TEXT,stop_loss REAL,take_profit REAL,pnl REAL,pnl_pct REAL,duration_seconds REAL,exchange_symbol TEXT,strategy TEXT DEFAULT '',setup TEXT DEFAULT '',emotion TEXT DEFAULT '',mistake TEXT DEFAULT '',lesson TEXT DEFAULT '',notes TEXT DEFAULT '',created_at TEXT DEFAULT CURRENT_TIMESTAMP,updated_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS screenshots(id INTEGER PRIMARY KEY AUTOINCREMENT,trade_id INTEGER NOT NULL,timeframe TEXT NOT NULL,path TEXT NOT NULL,candles_before INTEGER,candles_after INTEGER,entry_candle_time TEXT,created_at TEXT DEFAULT CURRENT_TIMESTAMP,UNIQUE(trade_id,timeframe),FOREIGN KEY(trade_id) REFERENCES trades(id) ON DELETE CASCADE);"""
def connect():
 DATABASE_PATH.parent.mkdir(parents=True,exist_ok=True); c=sqlite3.connect(DATABASE_PATH); c.row_factory=sqlite3.Row; c.executescript(SCHEMA)
 have=[r[1] for r in c.execute('PRAGMA table_info(trades)')]
 for col,typ in (('tags',"TEXT DEFAULT ''"),('checklist',"TEXT DEFAULT ''"),('drawings',"TEXT DEFAULT ''"),('exec_score','INTEGER'),('plan_followed',"TEXT DEFAULT ''"),('mistake_tags',"TEXT DEFAULT ''")):
  if col not in have: c.execute(f"ALTER TABLE trades ADD COLUMN {col} {typ}")
 c.execute('PRAGMA foreign_keys=ON'); return c
def init_db():
 with connect() as c: c.executescript(SCHEMA)
def upsert_trade(t):
 d=t.to_dict() if hasattr(t,'to_dict') else dict(t); fields=['external_id','symbol','side','quantity','entry_price','exit_price','entry_time','exit_time','stop_loss','take_profit','pnl','pnl_pct','duration_seconds','exchange_symbol','strategy','setup','emotion','mistake','lesson','notes']
 with connect() as c:
  c.execute(f"INSERT INTO trades({','.join(fields)}) VALUES({','.join('?' for _ in fields)}) ON CONFLICT(external_id) DO UPDATE SET symbol=excluded.symbol,side=excluded.side,quantity=excluded.quantity,entry_price=excluded.entry_price,exit_price=excluded.exit_price,entry_time=excluded.entry_time,exit_time=excluded.exit_time,stop_loss=COALESCE(excluded.stop_loss,trades.stop_loss),take_profit=COALESCE(excluded.take_profit,trades.take_profit),pnl=excluded.pnl,pnl_pct=excluded.pnl_pct,exchange_symbol=excluded.exchange_symbol,updated_at=CURRENT_TIMESTAMP",[d.get(k) for k in fields])
  return c.execute('SELECT id FROM trades WHERE external_id=?',(d['external_id'],)).fetchone()['id']
def add_screenshot(tid,tf,path,before,after,entry_time=None):
 with connect() as c: c.execute('INSERT INTO screenshots(trade_id,timeframe,path,candles_before,candles_after,entry_candle_time) VALUES(?,?,?,?,?,?) ON CONFLICT(trade_id,timeframe) DO UPDATE SET path=excluded.path,candles_before=excluded.candles_before,candles_after=excluded.candles_after,entry_candle_time=excluded.entry_candle_time,created_at=CURRENT_TIMESTAMP',(tid,tf,str(path),before,after,entry_time))
def get_trades():
 with connect() as c:return c.execute('SELECT * FROM trades ORDER BY COALESCE(entry_time,created_at) DESC').fetchall()
def export_csv():
 rows=get_trades()
 if rows:
  CSV_EXPORT_PATH.parent.mkdir(parents=True,exist_ok=True)
  with CSV_EXPORT_PATH.open('w',newline='',encoding='utf-8-sig') as f:
   w=csv.writer(f);w.writerow(rows[0].keys());w.writerows(tuple(r) for r in rows)

JOURNAL_FIELDS=['mistake_tags','checklist','drawings','exec_score','plan_followed','tags','strategy','setup','emotion','mistake','lesson','notes','stop_loss','take_profit','entry_price','exit_price','entry_time','exit_time','pnl','side','symbol','quantity']
def get_trade(tid):
 with connect() as c:
  r=c.execute('SELECT * FROM trades WHERE id=?',(tid,)).fetchone()
  return dict(r) if r else None
def update_trade(tid,data):
 """Update journal/editable fields only (whitelist)."""
 d={k:v for k,v in data.items() if k in JOURNAL_FIELDS}
 if not d: return
 with connect() as c:
  c.execute(f"UPDATE trades SET {','.join(k+'=?' for k in d)},updated_at=CURRENT_TIMESTAMP WHERE id=?",[*d.values(),tid])
def delete_trade(tid):
 with connect() as c: c.execute('DELETE FROM trades WHERE id=?',(tid,))
