import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import sys
from app.db.database import init_db,upsert_trade,export_csv
from app.journal.importer import load_csv
if len(sys.argv)!=2:raise SystemExit('Usage: python tools/import_csv.py trades.csv')
init_db();ts=load_csv(sys.argv[1])
for t in ts:upsert_trade(t)
export_csv();print(f'Imported/updated {len(ts)} trades.')
