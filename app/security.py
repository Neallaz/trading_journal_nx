"""Optional access-token protection, for when the journal is opened from another device (phone, tablet, other PC).

* Token set (JOURNAL_TOKEN / --lan): every page and API call needs it. A browser logs in once via ``/?token=...`` or the
  login page and keeps a signed HttpOnly cookie; scripts can send ``Authorization: Bearer <token>``.
* No token (default, local use): the server only answers requests whose Host header is localhost / 127.0.0.1 / ::1.
  This blocks "DNS rebinding", where a malicious web page tricks your browser into talking to a local server.
"""
import hashlib
import hmac
import secrets
import time
from urllib.parse import parse_qs, urlencode

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

COOKIE = 'tj_auth'
OPEN_PATHS = ('/login', '/healthz', '/manifest.webmanifest', '/sw.js', '/static/icons/')
LOCAL_HOSTS = {'localhost', '127.0.0.1', '::1', '[::1]'}
_FAILS = {}  # client ip -> [timestamps of failed logins]

LOGIN_PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover"><meta name="theme-color" content="#0c1016">
<title>Trading Journal - sign in</title>
<style>
:root{color-scheme:dark light}
body{margin:0;min-height:100vh;display:grid;place-items:center;font:16px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;background:#0c1016;color:#e6eaf2}
@media (prefers-color-scheme:light){body{background:#eef1f6;color:#18202e}}
form{width:min(92vw,380px);padding:26px;border-radius:14px;background:#171c26;border:1px solid #273044;display:grid;gap:12px}
@media (prefers-color-scheme:light){form{background:#fff;border-color:#dce2ee}}
h1{margin:0;font-size:20px}p{margin:0;color:#8590a6;font-size:14px}
input,button{font:inherit;padding:11px 12px;border-radius:8px;border:1px solid #323d54;background:transparent;color:inherit}
button{background:#6f8cff;border-color:#6f8cff;color:#fff;font-weight:600;cursor:pointer}
.err{color:#ef5f6b;font-size:14px}
</style></head><body>
<form method="post" action="/login"><h1>Trading Journal</h1>
<p>Enter the access token printed in the terminal where the app was started.</p>
<input type="password" name="token" placeholder="Access token" autocomplete="current-password" autofocus required>
<input type="hidden" name="next" value="__NEXT__">
__ERR__<button type="submit">Sign in</button></form></body></html>"""


def session_value(token: str) -> str:
    return hmac.new(token.encode(), b'trading-journal-session-v1', hashlib.sha256).hexdigest()


def _ip(request: Request) -> str:
    return request.client.host if request.client else '?'


def _too_many(ip: str) -> bool:
    now = time.time()
    _FAILS[ip] = [t for t in _FAILS.get(ip, []) if now - t < 60]
    return len(_FAILS[ip]) >= 8


def _safe_next(n: str) -> str:
    return n if n.startswith('/') and not n.startswith('//') and '\\' not in n else '/'


def _set_cookie(resp: Response, token: str, request: Request):
    secure = request.url.scheme == 'https' or request.headers.get('x-forwarded-proto', '') == 'https'
    resp.set_cookie(COOKIE, session_value(token), max_age=365 * 24 * 3600, httponly=True, samesite='lax', secure=secure, path='/')


def install(app: FastAPI, token: str, any_host: bool = False):
    expected = session_value(token) if token else ''

    @app.get('/healthz')
    def healthz():
        return {'ok': True}

    @app.get('/login')
    def login_page(next: str = '/'):
        return HTMLResponse(LOGIN_PAGE.replace('__NEXT__', _safe_next(next)).replace('__ERR__', ''))

    @app.post('/login')
    async def login(request: Request):
        form = parse_qs((await request.body()).decode('utf-8', 'ignore'))
        given, nxt = (form.get('token') or [''])[0].strip(), _safe_next((form.get('next') or ['/'])[0])
        ip = _ip(request)
        if not token:
            return RedirectResponse(nxt, status_code=303)
        if _too_many(ip):
            return HTMLResponse(LOGIN_PAGE.replace('__NEXT__', nxt).replace('__ERR__', '<div class="err">Too many attempts. Wait a minute.</div>'), status_code=429)
        if not secrets.compare_digest(given.encode(), token.encode()):
            _FAILS.setdefault(ip, []).append(time.time())
            return HTMLResponse(LOGIN_PAGE.replace('__NEXT__', nxt).replace('__ERR__', '<div class="err">Wrong token.</div>'), status_code=401)
        resp = RedirectResponse(nxt, status_code=303)
        _set_cookie(resp, token, request)
        return resp

    @app.middleware('http')
    async def guard(request: Request, call_next):
        path = request.url.path
        if not token:
            host = (request.headers.get('host') or '').rsplit(':', 1)[0] if not (request.headers.get('host') or '').startswith('[') else (request.headers.get('host') or '').split(']')[0] + ']'
            if not any_host and host.lower() not in LOCAL_HOSTS:
                return JSONResponse({'detail': 'Blocked: this server is in local-only mode. Open it as http://localhost:PORT, or start it with --lan (token protected).'}, status_code=421)
            return await call_next(request)
        if path in OPEN_PATHS or path.startswith('/static/icons/'):
            return await call_next(request)
        supplied = request.query_params.get('token')
        if supplied is not None:
            if _too_many(_ip(request)):
                return JSONResponse({'detail': 'Too many attempts'}, status_code=429)
            if secrets.compare_digest(supplied.encode(), token.encode()):
                rest = [(k, v) for k, v in request.query_params.multi_items() if k != 'token']
                resp = RedirectResponse(path + ('?' + urlencode(rest) if rest else ''), status_code=303)
                _set_cookie(resp, token, request)
                return resp
            _FAILS.setdefault(_ip(request), []).append(time.time())
        bearer = request.headers.get('authorization', '')
        if (secrets.compare_digest(request.cookies.get(COOKIE, '').encode(), expected.encode())
                or (bearer.lower().startswith('bearer ') and secrets.compare_digest(bearer[7:].strip().encode(), token.encode()))):
            return await call_next(request)
        if path.startswith('/api/'):
            return JSONResponse({'detail': 'Not signed in. Open the app in a browser and enter the access token.'}, status_code=401)
        return HTMLResponse(LOGIN_PAGE.replace('__NEXT__', _safe_next(path)).replace('__ERR__', ''), status_code=401)
