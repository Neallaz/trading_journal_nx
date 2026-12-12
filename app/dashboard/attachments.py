"""Images attached to a trade's journal entry (screenshots, setups, notes): stored as plain files in DATA_DIR/attachments/<trade id>/."""
import io
import json
import re
import uuid
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from PIL import Image

from app.config import DATABASE_PATH
from app.db import database as db

router = APIRouter()
MAX_BYTES = 15 * 1024 * 1024
FORMATS = {'PNG': ('png', 'image/png'), 'JPEG': ('jpg', 'image/jpeg'), 'GIF': ('gif', 'image/gif'), 'WEBP': ('webp', 'image/webp')}
MEDIA = {ext: mt for ext, mt in FORMATS.values()}
ID_RE = re.compile(r'^[0-9a-f]{12}$')


def root() -> Path:
    return DATABASE_PATH.parent / 'attachments'


def folder(tid: int) -> Path:
    return root() / str(int(tid))


def _index(tid):
    try:
        return json.loads((folder(tid) / 'index.json').read_text(encoding='utf-8'))
    except Exception:
        return {}


def _save_index(tid, idx):
    (folder(tid) / 'index.json').write_text(json.dumps(idx, indent=1), encoding='utf-8')


def _need_trade(tid):
    if not db.get_trade(tid):
        raise HTTPException(404, 'Trade not found')


def _item(tid, aid, meta):
    return {'id': aid, 'name': meta['name'], 'size': meta['size'], 'url': f'/api/trades/{tid}/attachments/{aid}'}


def remove_all(tid):
    import shutil
    shutil.rmtree(folder(tid), ignore_errors=True)


@router.get('/api/trades/{tid}/attachments')
def list_attachments(tid: int):
    _need_trade(tid)
    return {'items': [_item(tid, a, m) for a, m in _index(tid).items() if (folder(tid) / f"{a}.{m['ext']}").exists()]}


@router.post('/api/trades/{tid}/attachments')
async def add_attachment(tid: int, request: Request, name: str = 'image'):
    _need_trade(tid)
    if int(request.headers.get('content-length') or 0) > MAX_BYTES:
        raise HTTPException(413, 'Image is larger than 15 MB')
    body = await request.body()
    if not body or len(body) > MAX_BYTES:
        raise HTTPException(413 if body else 400, 'Image is larger than 15 MB' if body else 'Empty upload')
    try:
        im = Image.open(io.BytesIO(body))
        fmt = im.format
        im.verify()
    except Exception:
        raise HTTPException(400, 'This file is not a valid image (PNG, JPEG, GIF or WebP)')
    if fmt not in FORMATS:
        raise HTTPException(400, f'{fmt} images are not supported. Use PNG, JPEG, GIF or WebP.')
    ext = FORMATS[fmt][0]
    aid = uuid.uuid4().hex[:12]
    d = folder(tid); d.mkdir(parents=True, exist_ok=True)
    (d / f'{aid}.{ext}').write_bytes(body)
    idx = _index(tid)
    idx[aid] = {'name': re.sub(r'[^\w .()-]+', '_', name)[:80] or 'image', 'ext': ext, 'size': len(body)}
    _save_index(tid, idx)
    return _item(tid, aid, idx[aid])


@router.get('/api/trades/{tid}/attachments/{aid}')
def get_attachment(tid: int, aid: str):
    meta = _index(tid).get(aid) if ID_RE.match(aid) else None
    f = folder(tid) / f"{aid}.{meta['ext']}" if meta else None
    if not f or not f.exists():
        raise HTTPException(404, 'Not found')
    return FileResponse(f, media_type=MEDIA[meta['ext']], headers={'X-Content-Type-Options': 'nosniff', 'Cache-Control': 'private, max-age=3600',
                                                                  'Content-Security-Policy': "default-src 'none'; sandbox"})


@router.delete('/api/trades/{tid}/attachments/{aid}')
def delete_attachment(tid: int, aid: str):
    idx = _index(tid)
    if not ID_RE.match(aid) or aid not in idx:
        raise HTTPException(404, 'Not found')
    (folder(tid) / f"{aid}.{idx[aid]['ext']}").unlink(missing_ok=True)
    idx.pop(aid)
    _save_index(tid, idx)
    return {'ok': True}
