import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
"""Build the synthetic demo journal into ./data_demo (same as `python dashboard.py --demo` does on first run)."""
import os
os.environ.setdefault('DATA_DIR', 'data_demo')
os.environ['OFFLINE'] = 'true'
from app.config import DATA_DIR
from app.demo import build

if __name__ == '__main__':
    build(DATA_DIR)
    print('Demo data written to', DATA_DIR)
