import os, sys, tempfile
from pathlib import Path

# Isolated data folder + no network, set BEFORE any app module is imported.
_TMP = tempfile.mkdtemp(prefix='tj_test_')
os.environ['DATA_DIR'] = _TMP
os.environ['OFFLINE'] = 'true'
os.environ.pop('JOURNAL_TOKEN', None)
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
