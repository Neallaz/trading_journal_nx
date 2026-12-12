"""Command line entry point:  python dashboard.py [--lan] [--demo] [--open] ...

Environment variables are set *before* the server module is imported, because app.config reads them at import time.
"""
import argparse
import os
import secrets
import socket
import sys
import threading
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def lan_ip() -> str:
    """Best-effort LAN address of this machine (no packets are actually sent)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(('10.255.255.255', 1))
        return s.getsockname()[0]
    except OSError:
        return '127.0.0.1'
    finally:
        s.close()


def load_or_create_token(data_dir: Path) -> str:
    f = data_dir / '.access_token'
    if f.exists() and f.read_text().strip():
        return f.read_text().strip()
    data_dir.mkdir(parents=True, exist_ok=True)
    tok = secrets.token_hex(16)
    f.write_text(tok)
    try:
        f.chmod(0o600)
    except OSError:
        pass
    return tok


def print_qr(url: str):
    try:
        import segno
        segno.make(url, error='m').terminal(compact=True)
    except Exception:
        print('  (install "segno" to print a QR code here: pip install segno)')


def build_parser():
    p = argparse.ArgumentParser(prog='dashboard.py', description='Trading Journal - local web app for reviewing trades on charts.')
    p.add_argument('--host', help='Address to bind (default 127.0.0.1, this computer only).')
    p.add_argument('--port', type=int, help='Port (default 8000).')
    p.add_argument('--lan', action='store_true', help='Allow other devices on your network (phone, tablet). Binds 0.0.0.0 and requires an access token.')
    p.add_argument('--token', help='Access token to require (implies a token even without --lan).')
    p.add_argument('--no-token', action='store_true', help='With --lan: do not require a token. Only do this on a network you fully trust.')
    p.add_argument('--demo', action='store_true', help='Use synthetic demo data (separate folder, never touches your real journal, offline).')
    p.add_argument('--data-dir', help='Folder for the database and candle files (default ./data).')
    p.add_argument('--offline', action='store_true', help='Never download candles; use only imported chart CSVs.')
    p.add_argument('--open', action='store_true', help='Open the browser automatically.')
    return p


def main(argv=None):
    a = build_parser().parse_args(argv)
    if a.demo:
        os.environ['DATA_DIR'] = a.data_dir or 'data_demo'
        os.environ['OFFLINE'] = 'true'
    elif a.data_dir:
        os.environ['DATA_DIR'] = a.data_dir
    if a.offline:
        os.environ['OFFLINE'] = 'true'
    host = a.host or os.getenv('HOST') or ('0.0.0.0' if a.lan else '127.0.0.1')
    port = a.port or int(os.getenv('PORT', '8000'))
    exposed = host not in ('127.0.0.1', 'localhost', '::1')

    data_dir = (ROOT / os.environ.get('DATA_DIR', 'data')).resolve()
    token = (a.token or os.getenv('JOURNAL_TOKEN', '')).strip()
    if exposed and not token and not a.no_token:
        token = load_or_create_token(data_dir)
    if exposed and not token:
        os.environ['ALLOW_ANY_HOST'] = 'true'
    if token:
        os.environ['JOURNAL_TOKEN'] = token
    os.environ['HOST'], os.environ['PORT'] = host, str(port)

    if a.demo:
        from app.demo import ensure_demo
        ensure_demo(data_dir)

    local = f'http://localhost:{port}'
    print('\nTrading Journal' + ('  [DEMO DATA]' if a.demo else ''))
    print(f'  This computer : {local}')
    if exposed:
        ip = lan_ip()
        url = f'http://{ip}:{port}' + (f'/?token={token}' if token else '')
        print(f'  Other devices : {url}')
        if token:
            print(f'  Access token  : {token}   (saved in {data_dir / ".access_token"})')
            print('  Scan with your phone camera (same Wi-Fi):')
            print_qr(url)
        else:
            print('  WARNING: no access token - anyone on this network can read and change your journal.')
    print('  Press Ctrl+C to stop.\n')

    if a.open:
        threading.Timer(1.2, lambda: webbrowser.open(local + (f'/?token={token}' if token else ''))).start()
    from app.dashboard.server import run
    try:
        run(host, port)
    except KeyboardInterrupt:
        pass
    except OSError as e:
        sys.exit(f'Could not start on {host}:{port}: {e}\nTry another port: python dashboard.py --port 8001')


if __name__ == '__main__':
    main()
