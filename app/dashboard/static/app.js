const $ = s => document.querySelector(s);
// Touch screens: a vertical swipe on a chart must scroll the page, a horizontal one pans the chart, two fingers pinch-zoom.
const COARSE = matchMedia('(pointer:coarse)').matches;
const TOUCH_SCROLL = { mouseWheel: true, pressedMouseMove: true, horzTouchDrag: true, vertTouchDrag: !COARSE };
const TOUCH_SCALE = { mouseWheel: true, pinch: true, axisPressedMouseMove: !COARSE, axisDoubleClickReset: true };
const api = async (url, opts) => {
  const r = await fetch(url, opts);
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.detail || r.statusText);
  return j;
};
const store = {
  get(k, d) { try { const v = localStorage.getItem(k); return v === null ? d : JSON.parse(v); } catch { return d; } },
  set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch {} },
};
const fmt = (v, d = 2) => v == null || v === '' ? '—' : Number(v).toLocaleString('en', { maximumFractionDigits: d });

let CONFIG, TRADES = [], CUR = null, PANELS = [], DRAWS = [], CHK = new Set(), CHECKLIST = [];
let ACTIVE = store.get('tfs', ['1440', '60', '5']);
const DRAW = { tool: '', first: null, panel: null };
let TZ = store.get('tz', 'local');

/* ---------- timezone handling (charts are drawn on a shifted "fake UTC" axis) ---------- */
const TZS = ['local', 'UTC', 'Asia/Tehran', 'Asia/Dubai', 'Europe/London', 'America/New_York'];
function realTz() { return TZ === 'local' ? Intl.DateTimeFormat().resolvedOptions().timeZone : TZ; }
const dtfCache = {};
function offsetSec(ts) {
  const tz = realTz();
  const f = dtfCache[tz] ||= new Intl.DateTimeFormat('en-US', { timeZone: tz, hourCycle: 'h23', year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit' });
  const p = Object.fromEntries(f.formatToParts(new Date(ts * 1000)).map(x => [x.type, x.value]));
  return Date.UTC(p.year, p.month - 1, p.day, p.hour, p.minute, p.second) / 1000 - ts;
}
const shift = (ts, tf) => ts == null ? null : (Number(tf) >= 1440 ? ts : ts + offsetSec(ts));
const fmtTime = iso => {
  if (!iso) return '—';
  const t = Math.floor(new Date(iso).getTime() / 1000);
  return new Date((t + offsetSec(t)) * 1000).toISOString().replace('T', ' ').slice(0, 16);
};

/* ---------- chart overlay: session bands, FVG/OB/BB zones, TradingView-style Long/Short position box ---------- */
const ZONE_STYLE = {
  'FVG:bull': ['rgba(38,166,154,0.20)', '#26a69a'], 'FVG:bear': ['rgba(239,83,80,0.20)', '#ef5350'],
  'OB:bull': ['rgba(76,141,255,0.22)', '#4c8dff'], 'OB:bear': ['rgba(242,184,75,0.22)', '#f2b84b'],
  'BB:bull': ['rgba(179,136,255,0.24)', '#b388ff'], 'BB:bear': ['rgba(179,136,255,0.24)', '#b388ff'],
};
class PositionPrimitive {
  constructor(tf) { this.d = null; this.tf = tf; this.draws = []; this.preview = null; this.cBoxes = []; this.cBg = []; this._chart = null; this._series = null; this._req = null; }
  attached({ chart, series, requestUpdate }) { this._chart = chart; this._series = series; this._req = requestUpdate; }
  detached() { this._chart = this._series = null; }
  set(d) { this.d = d; this._req && this._req(); }
  setDraws(a) { this.draws = a || []; this._req && this._req(); }
  setCustom(boxes, bg) { this.cBoxes = boxes || []; this.cBg = bg || []; this._req && this._req(); }
  setPreview(p) { this.preview = p; this._req && this._req(); }
  autoscaleInfo() {                       // keep the whole position (entry, exit, SL, TP) inside the visible price range
    const p = this.d && this.d.pos; if (!p) return null;
    const v = [p.entry, p.exit, p.sl, p.tp].filter(x => x != null && isFinite(x)); if (!v.length) return null;
    return { priceRange: { minValue: Math.min(...v), maxValue: Math.max(...v) } };
  }
  updateAllViews() {}
  paneViews() { return [{ zOrder: () => 'bottom', renderer: () => ({ draw: target => this.draw(target) }) }]; }
  drawUser(c, ts, sr, hr, vr, size) {
    for (const d of [...this.draws, ...(this.preview ? [this.preview] : [])]) {
      const X = t => { const x = ts.timeToCoordinate(shift(t, this.tf)); return x == null ? null : x * hr; };
      const Y = p => { const y = sr.priceToCoordinate(p); return y == null ? null : y * vr; };
      const col = d.color || '#ffd166';
      c.strokeStyle = col; c.fillStyle = col; c.lineWidth = 1.5 * hr; c.setLineDash([]); c.textBaseline = 'middle';
      if (d.type === 'hline') {
        const y = Y(d.price); if (y == null) continue;
        c.setLineDash([6 * hr, 4 * hr]); c.beginPath(); c.moveTo(0, y); c.lineTo(size.width, y); c.stroke(); c.setLineDash([]);
        c.font = `${Math.round(10 * vr)}px sans-serif`; c.fillText(fmt(d.price, 5), 6 * hr, y - 7 * vr);
      } else if (d.type === 'trend' || d.type === 'rect') {
        const x1 = X(d.t1), x2 = X(d.t2), y1 = Y(d.p1), y2 = Y(d.p2);
        if ([x1, x2, y1, y2].includes(null)) continue;
        if (d.type === 'trend') { c.beginPath(); c.moveTo(x1, y1); c.lineTo(x2, y2); c.stroke(); c.beginPath(); c.arc(x1, y1, 3 * hr, 0, 7); c.arc(x2, y2, 3 * hr, 0, 7); c.fill(); }
        else { c.globalAlpha = 0.16; c.fillRect(Math.min(x1, x2), Math.min(y1, y2), Math.abs(x2 - x1), Math.abs(y2 - y1)); c.globalAlpha = 1; c.strokeRect(Math.min(x1, x2), Math.min(y1, y2), Math.abs(x2 - x1), Math.abs(y2 - y1)); }
      } else if (d.type === 'text') {
        const x = X(d.t1), y = Y(d.p1); if (x == null || y == null) continue;
        c.font = `bold ${Math.round(12 * vr)}px sans-serif`; c.fillText(d.text, x, y);
      }
    }
  }
  draw(target) {
    const D = this.d, ts = this._chart && this._chart.timeScale(), sr = this._series;
    if (!ts || !sr) return;
    target.useBitmapCoordinateSpace(({ context: c, horizontalPixelRatio: hr, verticalPixelRatio: vr, bitmapSize }) => {
      const bs = ts.options().barSpacing || 6;
      const Y = p => { const y = sr.priceToCoordinate(p); return y == null ? null : y * vr; };
      const span = (t1, t2) => {
        let x1 = ts.timeToCoordinate(t1), x2 = ts.timeToCoordinate(t2);
        if (x1 == null) return null;
        if (x2 == null) x2 = x1;
        return [(x1 - bs / 2) * hr, (x2 + bs / 2) * hr];
      };
      c.textBaseline = 'middle';
      this.drawUser(c, ts, sr, hr, vr, bitmapSize);
      for (const g of this.cBg) { const sp = span(g.t, g.t); if (!sp) continue; c.fillStyle = g.color; c.fillRect(sp[0], 0, sp[1] - sp[0], bitmapSize.height); }
      for (const b of this.cBoxes) {                       // boxes from custom indicators
        const sp = span(b.t1, b.t2), y1 = Y(b.top), y2 = Y(b.bottom); if (!sp || y1 == null || y2 == null) continue;
        c.globalAlpha = 0.18; c.fillStyle = b.color; c.fillRect(sp[0], Math.min(y1, y2), sp[1] - sp[0], Math.abs(y2 - y1)); c.globalAlpha = 1;
        c.strokeStyle = b.color; c.lineWidth = Math.max(1, hr); c.strokeRect(sp[0], Math.min(y1, y2), sp[1] - sp[0], Math.abs(y2 - y1));
        if (b.text) { c.fillStyle = b.color; c.font = `${Math.round(10 * vr)}px sans-serif`; c.fillText(b.text, sp[0] + 4 * hr, Math.min(y1, y2) + 8 * vr); }
      }
      if (!D) return;
      // session / killzone bands (full height)
      for (const b of D.bands || []) {
        const sp = span(b.t1, b.t2); if (!sp) continue;
        c.fillStyle = b.color + '14'; c.fillRect(sp[0], 0, sp[1] - sp[0], bitmapSize.height);
        c.fillStyle = b.color + 'cc'; c.font = `${Math.round(10 * vr)}px sans-serif`; c.fillText(b.name, sp[0] + 4 * hr, 10 * vr);
      }
      // FVG / OB / BB zones
      for (const z of D.zones || []) {
        const sp = span(z.t1, z.t2); if (!sp) continue;
        const y1 = Y(z.top), y2 = Y(z.bottom); if (y1 == null || y2 == null) continue;
        let [x1, x2] = sp;
        if (!z.mitigated && z.t2 === D.lastT) x2 = bitmapSize.width;       // still open: extend to the right edge
        const [fill, edge] = ZONE_STYLE[z.kind + ':' + z.dir] || ZONE_STYLE['FVG:bull'];
        c.globalAlpha = z.mitigated ? 0.55 : 1;
        c.fillStyle = fill; c.fillRect(x1, y1, x2 - x1, y2 - y1);
        c.strokeStyle = edge; c.lineWidth = Math.max(1, hr); c.setLineDash(z.mitigated ? [3 * hr, 3 * hr] : []);
        c.strokeRect(x1, y1, x2 - x1, y2 - y1); c.setLineDash([]);
        c.fillStyle = edge; c.font = `${Math.round(10 * vr)}px sans-serif`;
        c.fillText(z.kind + (z.dir === 'bull' ? '↑' : '↓') + (z.mitigated ? ' ✓' : ''), x1 + 4 * hr, Math.min(y1, y2) + 8 * vr);
        c.globalAlpha = 1;
      }
      const d = D.pos; if (!d) return;
      const sp = span(d.t1, d.t2); if (!sp) return;
      const [X1, X2] = sp, W = X2 - X1;
      const ye = Y(d.entry); if (ye == null) return;
      const font = `${Math.round(11 * vr)}px sans-serif`;
      const zone = (price, fill, edge, label) => {
        const y = Y(price); if (y == null) return;
        const top = Math.min(ye, y), h = Math.abs(y - ye);
        c.fillStyle = fill; c.fillRect(X1, top, W, h);
        c.strokeStyle = edge; c.lineWidth = Math.max(1, hr); c.strokeRect(X1, top, W, h);
        c.font = font; c.fillStyle = edge; c.textBaseline = 'middle';
        c.fillText(label, X1 + 6 * hr, y < ye ? top + 9 * vr : top + h - 9 * vr);
      };
      const risk = d.sl != null ? Math.abs(d.entry - d.sl) : null;
      const r = p => risk ? ` (${(Math.abs(p - d.entry) / risk).toFixed(2)}R)` : '';
      if (d.tp != null) zone(d.tp, 'rgba(38,166,154,0.22)', '#26a69a', `TP ${fmt(d.tp, 5)}${r(d.tp)}`);
      if (d.sl != null) zone(d.sl, 'rgba(239,83,80,0.22)', '#ef5350', `SL ${fmt(d.sl, 5)}`);
      c.strokeStyle = '#4c8dff'; c.lineWidth = Math.max(1, hr); c.beginPath(); c.moveTo(X1, ye); c.lineTo(X2, ye); c.stroke();
      if (d.exit != null) {
        const yx = Y(d.exit);
        if (yx != null) {
          const win = d.long ? d.exit > d.entry : d.exit < d.entry;
          c.strokeStyle = win ? '#26a69a' : '#ef5350'; c.setLineDash([4 * hr, 3 * hr]); c.lineWidth = 1.5 * hr;
          c.beginPath(); c.moveTo(X1 + bs * hr / 2, ye); c.lineTo(X2 - bs * hr / 2, yx); c.stroke(); c.setLineDash([]);
          c.fillStyle = win ? '#26a69a' : '#ef5350'; c.beginPath(); c.arc(X2 - bs * hr / 2, yx, 4 * hr, 0, 7); c.fill();
          if (d.pnl != null) { c.font = `bold ${Math.round(12 * vr)}px sans-serif`; c.textBaseline = 'bottom'; c.textAlign = 'right'; c.fillText((d.pnl > 0 ? '+' : '') + fmt(d.pnl, 2) + (risk ? `  ${(((d.long ? d.exit - d.entry : d.entry - d.exit)) / risk).toFixed(2)}R` : ''), X2, (yx < ye ? yx - 6 * vr : yx + 20 * vr)); c.textAlign = 'left'; }
        }
      }
      c.fillStyle = '#4c8dff'; c.beginPath(); c.arc(X1 + bs * hr / 2, ye, 4 * hr, 0, 7); c.fill();
    });
  }
}

/* ---------- analysis toolbar state ---------- */
const TOOL_DEFAULT = { swing: 0, swingLen: 5, major: 0, fvg: 0, ob: 0, bb: 0, disp: 1.5, sessions: 0, levels: 0, news: 0, openOnly: 0, ema: '', vwap: 0, rsi: 0, atr: 0 };
let TOOLS = { ...TOOL_DEFAULT, ...store.get('tools', {}) };
function toolsQuery() {
  const t = TOOLS;
  const q = new URLSearchParams({ ema: t.ema || '', vwap: +t.vwap, rsi: t.rsi ? 14 : 0, atr: t.atr ? 14 : 0, swing: t.swing ? t.swingLen : 0, major: +t.major,
    fvg: +t.fvg, ob: +t.ob, bb: +t.bb, disp: t.disp, sessions: +t.sessions, levels: +t.levels, news: +t.news, open_only: +t.openOnly });
  return q.toString();
}
const EMA_COLORS = ['#f2b84b', '#4c8dff', '#b388ff', '#ff7aa2', '#7ddc9a'];

/* ---------- list & stats ---------- */
/* ---------- trade list: filters + month/day grouping ---------- */
const FDEF = { side: '', result: '', symbol: '', tag: '', session: '', flag: '', sort: 'new', from: '', to: '', group: true };
let FILTERS = { ...FDEF, ...store.get('filters', {}) };
let COLLAPSED = new Set(store.get('collapsed', []));
const dateKey = iso => fmtTime(iso).slice(0, 10);                  // yyyy-mm-dd in the chosen display timezone
const pFmt = (iso, opt) => { try { return new Intl.DateTimeFormat('fa-IR-u-ca-persian', opt).format(new Date(iso)); } catch { return ''; } };
const MONTHS_EN = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
const resultOf = t => t.exit_price == null ? 'open' : t.pnl > 0 ? 'win' : t.pnl < 0 ? 'loss' : 'be';
const tagsOf = t => (t.tags || '').split(',').map(x => x.trim()).filter(Boolean);

function passes(t) {
  const f = FILTERS, d = t.entry_time ? dateKey(t.entry_time) : '';
  return (!f.side || t.side === f.side) && (!f.result || resultOf(t) === f.result) && (!f.symbol || t.symbol === f.symbol)
    && (!f.tag || tagsOf(t).includes(f.tag)) && (!f.session || t.session === f.session)
    && (!f.from || d >= f.from) && (!f.to || d <= f.to) && flagOk(t, f.flag);
}
function flagOk(t, f) {
  switch (f) {
    case 'news': return (t.near_news || []).length > 0;
    case 'risk': return !!t.over_risk;
    case 'mistake': return !!(t.mistake_tags || '').trim();
    case 'plan': return t.plan_followed === 'no' || t.plan_followed === 'partly';
    case 'norating': return !t.exec_score;
    default: return true;
  }
}
function calcStats(rows) {
  const asc = [...rows].sort((a, b) => (a.entry_time || '').localeCompare(b.entry_time || ''));
  const p = asc.filter(t => t.pnl != null).map(t => t.pnl), w = p.filter(x => x > 0), l = p.filter(x => x < 0);
  let eq = 0, peak = 0, dd = 0; p.forEach(x => { eq += x; peak = Math.max(peak, eq); dd = Math.max(dd, peak - eq); });
  const gl = Math.abs(l.reduce((a, b) => a + b, 0));
  return { total_trades: rows.length, win_rate: p.length ? w.length / p.length * 100 : 0, net_pnl: p.reduce((a, b) => a + b, 0),
    profit_factor: gl ? w.reduce((a, b) => a + b, 0) / gl : 0, expectancy: p.length ? p.reduce((a, b) => a + b, 0) / p.length : 0, max_drawdown: dd };
}
const sumR = rows => rows.reduce((a, t) => a + (t.r ?? 0), 0);
const rTxt = v => (v > 0 ? '+' : '') + v.toFixed(2) + 'R';

function itemHtml(t) {
  return `<div class="trade-item${CUR && CUR.id === t.id ? ' active' : ''}" data-id="${t.id}"><div><b dir="ltr">${t.symbol}</b><span class="side ${t.side}">${t.side}</span><small>${fmtTime(t.entry_time)}${t.session && t.session !== 'Other' ? ' · ' + t.session : ''}${t.near_news && t.near_news.length ? ' · 📰' : ''}${t.over_risk ? ' · ⚠ risk' : ''}</small>${t.tags ? `<span class="tg">${t.tags}</span>` : ''}</div><div class="pnl ${t.pnl > 0 ? 'pos' : t.pnl < 0 ? 'neg' : ''}">${t.pnl == null ? 'open' : fmt(t.pnl)}${t.r != null ? `<span class="r">${t.r.toFixed(2)}R</span>` : ''}</div></div>`;
}

function renderList() {
  const f = FILTERS;
  let rows = TRADES.filter(passes);
  const byTime = (a, b) => (b.entry_time || '').localeCompare(a.entry_time || '');
  const sorters = { new: byTime, old: (a, b) => -byTime(a, b), pnl: (a, b) => (b.pnl ?? -1e18) - (a.pnl ?? -1e18), loss: (a, b) => (a.pnl ?? 1e18) - (b.pnl ?? 1e18), r: (a, b) => (b.r ?? -1e18) - (a.r ?? -1e18) };
  rows.sort(sorters[f.sort] || byTime);
  const filtered = rows.length !== TRADES.length;
  const s = filtered ? calcStats(rows) : calcStats(TRADES);
  const r = sumR(rows);
  $('#stats').innerHTML = `<span>${filtered ? 'Filtered: ' : ''}Trades <b>${s.total_trades}</b></span><span>Win rate <b>${s.win_rate.toFixed(1)}%</b></span><span>Net P&L <b class="${s.net_pnl >= 0 ? 'pos' : 'neg'}">${fmt(s.net_pnl)}</b></span><span>Total R <b class="${r >= 0 ? 'pos' : 'neg'}">${rTxt(r)}</b></span><span>PF <b>${s.profit_factor.toFixed(2)}</b></span><span>Expectancy <b>${fmt(s.expectancy)}</b></span><span>Max DD <b>${fmt(s.max_drawdown)}</b></span>`;
  $('#fCount').textContent = `${rows.length} of ${TRADES.length} trades` + (filtered ? ` · Total R ${rTxt(r)}` : '');
  let html = '';
  if (!rows.length) html = '<div class="empty" style="margin:30px 10px">No trades match these filters.</div>';
  else if (!f.group || !['new', 'old'].includes(f.sort)) html = rows.map(itemHtml).join('');
  else {
    const months = new Map();
    for (const t of rows) {
      const d = t.entry_time ? dateKey(t.entry_time) : '----------', m = d.slice(0, 7);
      if (!months.has(m)) months.set(m, new Map());
      const days = months.get(m); if (!days.has(d)) days.set(d, []); days.get(d).push(t);
    }
    for (const [m, days] of months) {
      const mrows = [...days.values()].flat(), ms = calcStats(mrows), mr = sumR(mrows), col = COLLAPSED.has(m);
      const iso = m.length === 7 ? m + '-15T12:00:00Z' : null;
      const mName = iso ? `${MONTHS_EN[+m.slice(5, 7) - 1]} ${m.slice(0, 4)}` : 'No date', fa = '';
      html += `<div class="grp${col ? ' collapsed' : ''}" data-m="${m}"><div class="mhead" data-toggle="${m}"><span><span class="car">▾</span> ${mName}${fa ? ` <small>${fa}</small>` : ''}</span><small>${mrows.length} · ${ms.win_rate.toFixed(0)}% · <span class="${mr >= 0 ? 'pos' : 'neg'}">${rTxt(mr)}</span></small></div>`;
      if (!col) for (const [d, ts] of days) {
        const dr = sumR(ts), wd = d.length === 10 ? new Date(d + 'T12:00:00Z').toLocaleDateString('en-US', { weekday: 'long', timeZone: 'UTC' }) : '';
        html += `<div class="dhead"><span dir="ltr"><b>${d}</b></span><span>${wd}</span><span class="${dr >= 0 ? 'pos' : 'neg'}" dir="ltr">${ts.length} · ${rTxt(dr)}</span></div>` + ts.map(itemHtml).join('');
      }
      html += '</div>';
    }
  }
  $('#tradeList').innerHTML = html;
  document.querySelectorAll('.trade-item').forEach(e => e.onclick = () => openTrade(+e.dataset.id));
  document.querySelectorAll('[data-toggle]').forEach(e => e.onclick = () => { const m = e.dataset.toggle; COLLAPSED.has(m) ? COLLAPSED.delete(m) : COLLAPSED.add(m); store.set('collapsed', [...COLLAPSED]); renderList(); });
}

function syncFilterOptions() {
  const fill = (sel, vals, label) => { const cur = FILTERS[sel.id === 'fSymbol' ? 'symbol' : 'tag']; sel.innerHTML = `<option value="">${label}</option>` + vals.map(v => `<option>${v}</option>`).join(''); sel.value = vals.includes(cur) ? cur : ''; };
  fill($('#fSymbol'), [...new Set(TRADES.map(t => t.symbol))].sort(), 'All symbols');
  fill($('#fTag'), [...new Set(TRADES.flatMap(tagsOf))].sort(), 'All tags');
}
const FMAP = { fSide: 'side', fResult: 'result', fSymbol: 'symbol', fTag: 'tag', fSession: 'session', fFlag: 'flag', fSort: 'sort', fFrom: 'from', fTo: 'to' };
for (const [id, k] of Object.entries(FMAP)) {
  const el = $('#' + id); el.value = FILTERS[k] ?? '';
  el.onchange = () => { FILTERS[k] = el.value; store.set('filters', FILTERS); renderList(); };
}
$('#fGroup').checked = !!FILTERS.group;
$('#fGroup').onchange = e => { FILTERS.group = e.target.checked; store.set('filters', FILTERS); renderList(); };
$('#fReset').onclick = () => {
  FILTERS = { ...FDEF, sort: FILTERS.sort, group: FILTERS.group }; store.set('filters', FILTERS);
  for (const [id, k] of Object.entries(FMAP)) $('#' + id).value = FILTERS[k] ?? '';
  renderList();
};

async function loadTrades(selectId) {
  const d = await api('/api/trades');
  TRADES = d.trades;
  syncFilterOptions();
  renderList();
  if (!TRADES.length) { $('#empty').hidden = false; $('#detail').hidden = true; return; }
  openTrade(selectId && TRADES.find(t => t.id === selectId) ? selectId : (CUR && TRADES.find(t => t.id === CUR.id) ? CUR.id : TRADES[0].id));
}

/* ---------- trade detail ---------- */
async function openTrade(id) {
  CUR = TRADES.find(t => t.id === id);
  document.querySelectorAll('.trade-item').forEach(e => e.classList.toggle('active', +e.dataset.id === id));
  const act = document.querySelector('.trade-item.active'); if (act) act.scrollIntoView({ block: 'nearest' });
  $('#empty').hidden = true; $('#detail').hidden = false;
  const t = CUR;
  $('#tTitle').innerHTML = `${t.symbol} <span class="side ${t.side}">${t.side}</span>`; document.querySelector('.trade-head').dataset.res = t.pnl > 0 ? 'win' : t.pnl < 0 ? 'loss' : '';
  $('#tMeta').innerHTML = `<span>Entry <b>${fmt(t.entry_price, 5)}</b> @ ${fmtTime(t.entry_time)}</span><span>Exit <b>${fmt(t.exit_price, 5)}</b> @ ${fmtTime(t.exit_time)}</span><span>Qty ${fmt(t.quantity, 4)}</span><span>P&L <b class="${t.pnl > 0 ? 'pos' : t.pnl < 0 ? 'neg' : ''}">${fmt(t.pnl)}</b>${t.pnl_pct != null ? ` (${t.pnl_pct > 0 ? '+' : ''}${t.pnl_pct.toFixed(2)}%)` : ''}</span><span>${realTz()}</span>${riskMeta(t)}${newsMeta(t)}`;
  const f = $('#journalForm');
  for (const el of f.elements) if (el.name) el.value = t[el.name] ?? '';
  TAGS = (t.tags || '').split(',').map(x => x.trim()).filter(Boolean); renderTags();
  MTAGS = (t.mistake_tags || '').split(',').map(x => x.trim()).filter(Boolean); renderMTags();
  const pj = (v, d) => { try { const x = JSON.parse(v); return Array.isArray(x) ? x : d; } catch { return d; } };
  DRAW.first = null; DRAWS = pj(t.drawings, []); CHK = new Set(pj(t.checklist, [])); renderChk(); renderExc();
  updateR(); $('#saved').textContent = '';
  buildPanels();
}

function buildPanels() {
  PANELS.forEach(p => { clearExtras(p); p.chart.remove(); });
  PANELS = [];
  const box = $('#charts'); box.innerHTML = '';
  const tfList = [...ACTIVE].sort((a, b) => b - a).filter(tf => CONFIG.all_timeframes.some(x => x.tf === tf));
  const pend = [];
  for (const tf of tfList) {
    const label = CONFIG.all_timeframes.find(x => x.tf === tf).label;
    const w = store.get('win_' + tf, null) || { before: +$('#gBefore').value, after: +$('#gAfter').value };
    const card = document.createElement('div');
    card.className = 'card chart-card';
    card.innerHTML = `<div class="chart-bar"><span class="tfname">${label}</span>
      <label>Before <input type="number" class="b" min="0" max="5000" value="${w.before}"></label>
      <label>After <input type="number" class="a" min="0" max="5000" value="${w.after}"></label>
      <button class="fit">Fit</button><button class="png">PNG</button>
      <label class="offl" title="Optional manual price shift. The app never changes downloaded candles by itself.">Offset <input type="number" class="off" step="0.01" placeholder="auto"></label><button class="offauto" hidden title="Back to automatic offset">Auto</button><span class="info"></span></div>
      <div class="warn" hidden></div><div class="chart"></div>`;
    box.appendChild(card);
    const el = card.querySelector('.chart');
    const dark = !matchMedia('(prefers-color-scheme: light)').matches;
    const chart = LightweightCharts.createChart(el, {
      autoSize: true, handleScroll: TOUCH_SCROLL, handleScale: TOUCH_SCALE,
      layout: { background: { color: dark ? '#171c26' : '#ffffff' }, textColor: dark ? '#aab3c5' : '#445' },
      grid: { vertLines: { color: dark ? '#222a3a' : '#eef1f6' }, horzLines: { color: dark ? '#222a3a' : '#eef1f6' } },
      timeScale: { timeVisible: Number(tf) < 1440, secondsVisible: false, borderColor: '#2a3345' },
      rightPriceScale: { borderColor: '#2a3345' },
      crosshair: { mode: 0 },
      localization: { locale: 'en-US' },
    });
    const candles = chart.addCandlestickSeries({ upColor: '#26a69a', downColor: '#ef5350', borderVisible: false, wickUpColor: '#26a69a', wickDownColor: '#ef5350' });
    const vol = chart.addHistogramSeries({ priceFormat: { type: 'volume' }, priceScaleId: 'vol' });
    chart.priceScale('vol').applyOptions({ scaleMargins: { top: 0.85, bottom: 0 } });
    const prim = new PositionPrimitive(tf); candles.attachPrimitive(prim); prim.setDraws(DRAWS);
    const panel = { tf, label, card, chart, candles, vol, prim, lines: [], extra: [], sub: null, subDiv: null };
    PANELS.push(panel);
    const reload = () => { store.set('win_' + tf, { before: +card.querySelector('.b').value, after: +card.querySelector('.a').value }); loadPanel(panel); };
    card.querySelector('.b').onchange = reload; card.querySelector('.a').onchange = reload;
    card.querySelector('.fit').onclick = () => chart.timeScale().fitContent();
    const offIn = card.querySelector('.off'), offAuto = card.querySelector('.offauto');
    const putOffset = async v => {
      await api('/api/offset', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ symbol: CUR.symbol, value: v }) });
      PANELS.forEach(loadPanel);                                  // every timeframe of this symbol uses the same offset
    };
    offIn.onchange = () => putOffset(offIn.value === '' ? null : +offIn.value);
    offAuto.onclick = () => putOffset(null);
    card.querySelector('.png').onclick = () => { const c = chart.takeScreenshot(); const a = document.createElement('a'); a.download = `${CUR.symbol.replace(':', '_')}_${label}_${CUR.id}.png`; a.href = c.toDataURL(); a.click(); };
    chart.subscribeClick(param => onChartClick(panel, param));
    chart.subscribeCrosshairMove(param => onChartMove(panel, param));
    el.classList.toggle('drawing', !!DRAW.tool);
    pend.push(loadPanel(panel));
  }
  Promise.allSettled(pend).then(refreshExc);
}

async function loadPanel(p) {
  const tok = p.tok = (p.tok || 0) + 1;
  const before = +p.card.querySelector('.b').value, after = +p.card.querySelector('.a').value;
  const id = CUR.id;
  const d = await api(`/api/trades/${id}/candles?tf=${p.tf}&before=${before}&after=${after}&${toolsQuery()}`);
  if (!CUR || CUR.id !== id || !PANELS.includes(p) || p.tok !== tok) return;   // trade changed or charts were rebuilt while loading
  const warn = p.card.querySelector('.warn'), info = p.card.querySelector('.info'), chartEl = p.card.querySelector('.chart');
  p.card.querySelector('.chart-msg')?.remove();
  p.lines.forEach(l => p.candles.removePriceLine(l)); p.lines = [];
  clearExtras(p);
  if (d.error) {
    p.candles.setData([]); p.vol.setData([]); p.candles.setMarkers([]); p.prim.set(null);
    chartEl.style.display = 'none'; warn.hidden = true;
    const m = document.createElement('div'); m.className = 'chart-msg'; m.textContent = d.error; p.card.appendChild(m);
    info.textContent = ''; return;
  }
  chartEl.style.display = '';
  const S = t => shift(t, p.tf);
  p.candles.setData(d.candles.map(c => ({ ...c, time: S(c.time) })));
  p.vol.setData(d.volume.map(v => ({ time: S(v.time), value: v.value, color: v.up ? '#26a69a55' : '#ef535055' })));
  const long = d.side === 'LONG';
  const A = d.analysis || {};
  const lastC = d.candles[d.candles.length - 1].time;
  const sh = x => ({ ...x, t1: S(x.t1), t2: S(x.t2) });
  p.prim.set({ pos: { t1: S(d.entry_time), t2: S(d.exit_time ?? lastC), entry: d.entry_price, exit: d.exit_price, sl: d.stop_loss, tp: d.take_profit, long, pnl: CUR.pnl },
               zones: (A.zones || []).map(sh), bands: [...(A.bands || []).map(sh), ...newsBands(d, S)], lastT: S(lastC) });
  // swing highs / lows as markers
  p.baseMarkers = ((A.swings || []).map(w => ({ time: S(w.time), position: w.type === 'high' ? 'aboveBar' : 'belowBar', color: w.major ? '#ffd166' : '#8a95aa',
    shape: w.major ? (w.type === 'high' ? 'arrowDown' : 'arrowUp') : 'circle', size: w.major ? 1.2 : 0.5, text: w.major ? (w.type === 'high' ? 'MH' : 'ML') : '' })).sort((x, y) => x.time - y.time));
  p.candles.setMarkers(p.baseMarkers);
  // previous day / week levels
  for (const lv of A.levels || []) p.lines.push(p.candles.createPriceLine({ price: lv.price, color: '#8a95aa', lineWidth: 1, lineStyle: 2, axisLabelVisible: true, title: lv.name }));
  // overlay indicators on the price pane
  let ci = 0;
  for (const [name, pts] of Object.entries(A.lines || {})) {
    const color = name === 'VWAP' ? '#ff9f43' : EMA_COLORS[ci++ % EMA_COLORS.length];
    const ls = p.chart.addLineSeries({ color, lineWidth: 1.5, priceLineVisible: false, lastValueVisible: false, title: name, crosshairMarkerVisible: false });
    ls.setData(pts.map(x => ({ time: S(x.time), value: x.value })));
    p.extra.push(ls);
  }
  // RSI / ATR in a synced sub-chart under the main chart
  const subs = Object.entries(A.sub || {});
  if (subs.length) {
    const div = document.createElement('div'); div.className = 'chart sub'; p.card.appendChild(div); p.subDiv = div;
    const dark = !matchMedia('(prefers-color-scheme: light)').matches;
    const sc = LightweightCharts.createChart(div, { autoSize: true, handleScroll: TOUCH_SCROLL, handleScale: TOUCH_SCALE, layout: { background: { color: dark ? '#171c26' : '#ffffff' }, textColor: dark ? '#aab3c5' : '#445' },
      grid: { vertLines: { color: dark ? '#222a3a' : '#eef1f6' }, horzLines: { color: dark ? '#222a3a' : '#eef1f6' } },
      timeScale: { visible: false, borderColor: '#2a3345' }, rightPriceScale: { borderColor: '#2a3345', minimumWidth: 70 }, localization: { locale: 'en-US' } });
    subs.forEach(([name, pts], i) => {
      const ls = sc.addLineSeries({ color: i ? '#4c8dff' : '#b388ff', lineWidth: 1.5, title: name, priceLineVisible: false });
      ls.setData(pts.map(x => ({ time: S(x.time), value: x.value })));
      if (name.startsWith('RSI')) { ls.createPriceLine({ price: 70, color: '#ef535088', lineWidth: 1, lineStyle: 2, axisLabelVisible: false }); ls.createPriceLine({ price: 30, color: '#26a69a88', lineWidth: 1, lineStyle: 2, axisLabelVisible: false }); }
    });
    p.chart.applyOptions({ rightPriceScale: { minimumWidth: 70 } });
    const f1 = r => r && sc.timeScale().setVisibleLogicalRange(r), f2 = r => r && p.chart.timeScale().setVisibleLogicalRange(r);
    p.chart.timeScale().subscribeVisibleLogicalRangeChange(f1); sc.timeScale().subscribeVisibleLogicalRangeChange(f2);
    p.sub = { chart: sc, f1, f2 };
    requestAnimationFrame(() => { const r = p.chart.timeScale().getVisibleLogicalRange(); if (r) sc.timeScale().setVisibleLogicalRange(r); });
  }
  // price-axis labels only (no full-width lines), like TradingView's position tool
  const line = (price, color, title) => price != null && p.lines.push(p.candles.createPriceLine({ price, color, lineWidth: 1, lineVisible: false, axisLabelVisible: true, title }));
  line(d.entry_price, '#4c8dff', 'Entry'); line(d.exit_price, d.exit_price != null && (long ? d.exit_price > d.entry_price : d.exit_price < d.entry_price) ? '#26a69a' : '#ef5350', 'Exit');
  line(d.stop_loss, '#ef5350', 'SL'); line(d.take_profit, '#26a69a', 'TP');
  p.prim.setDraws(DRAWS);
  await CustomInd.render(p, d, S, tok);
  if (!CUR || CUR.id !== id || !PANELS.includes(p) || p.tok !== tok) return;
  p.chart.timeScale().fitContent();
  const msgs = [...d.warnings, ...(p.cErrors || []).map(e => 'Indicator error - ' + e)];
  warn.hidden = !msgs.length; warn.textContent = msgs.join(' ');
  if (d.warnings.some(w => w.includes('timezone'))) { const b = document.createElement('button'); b.textContent = '🔧 Auto-calibrate time & price'; b.style.marginInlineStart = '10px'; b.onclick = () => $('#btnCal').click(); warn.appendChild(b); }
  const short = (before > d.candles_before_available) ? ` · only ${d.candles_before_available} candles available before` : '';
  const oi = p.card.querySelector('.off'), oa = p.card.querySelector('.offauto');
  if (oi && document.activeElement !== oi) { oi.value = d.offset_mode === 'manual' ? (+d.price_offset).toFixed(2) : ''; oi.placeholder = d.offset_mode === 'applied' ? (+d.price_offset).toFixed(2) : '0'; }
  if (oa) oa.hidden = d.offset_mode !== 'manual';
  if (oi) oi.parentElement.classList.toggle('manual', d.offset_mode === 'manual');
  const sug = d.suggested_offset != null ? ` · ⚠ your fills sit ${d.suggested_offset > 0 ? '+' : ''}${d.suggested_offset} from this feed's candles (use exact OANDA candles via OANDA_TOKEN, or type that value in Offset)` : '';
  info.textContent = `${d.source ? ({ mt5: 'MetaTrader 5 (live)', mt: 'MetaTrader', csv: 'your CSV', oanda: 'OANDA', dukascopy: 'Dukascopy', yahoo: 'Yahoo', binance: 'Binance' }[d.source] || d.source) + ' · ' : ''}${d.candles.length} candles · ${d.candles_before_available} before / ${d.candles_after_available} after entry${short}${sug}`;
}

function newsBands(d, S) {               // one thin band per high-impact event, snapped to the candle that contains it
  const cs = d.candles; if (!(d.news || []).length || !cs.length) return [];
  return d.news.map(n => { let c = null; for (const k of cs) { if (k.time <= n.t) c = k.time; else break; } if (c == null) return null;
    return { t1: S(c), t2: S(c), color: '#f2b84b', name: `${n.currency} ${n.title}` }; }).filter(Boolean);
}

function clearExtras(p) {
  CustomInd.clear(p);
  (p.extra || []).forEach(x => { try { p.chart.removeSeries(x); } catch {} }); p.extra = [];
  if (p.sub) { try { p.chart.timeScale().unsubscribeVisibleLogicalRangeChange(p.sub.f1); p.sub.chart.remove(); } catch {} p.sub = null; }
  if (p.subDiv) { p.subDiv.remove(); p.subDiv = null; }
}

function updateR() {
  const f = $('#journalForm'), t = CUR; if (!t) return;
  const sl = parseFloat(f.stop_loss.value), e = t.entry_price, x = t.exit_price;
  const risk = Math.abs(e - sl);
  $('#rMult').value = (!isNaN(sl) && risk > 0 && x != null) ? (((t.side === 'LONG' ? x - e : e - x)) / risk).toFixed(2) + ' R' : '';
}

/* ---------- events ---------- */
$('#journalForm').oninput = updateR;
$('#journalForm').onsubmit = async ev => {
  ev.preventDefault();
  const body = {};
  for (const el of ev.target.elements) if (el.name) body[el.name] = ['stop_loss', 'take_profit'].includes(el.name) ? (el.value === '' ? null : +el.value) : el.value;
  body.tags = TAGS.join(',');
  body.mistake_tags = MTAGS.join(',');
  body.exec_score = body.exec_score === '' ? null : +body.exec_score;
  body.checklist = JSON.stringify([...CHK]);
  const id = CUR.id;
  await api('/api/trades/' + id, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  Object.assign(CUR, body);
  $('#saved').textContent = 'Saved ✓';
  loadTrades(id);
};
$('#btnDelete').onclick = async () => {
  if (!confirm('Delete this trade?')) return;
  await api('/api/trades/' + CUR.id, { method: 'DELETE' }); CUR = null; loadTrades();
};
$('#gApply').onclick = () => {
  const w = { before: +$('#gBefore').value, after: +$('#gAfter').value };
  CONFIG.all_timeframes.forEach(t => store.set('win_' + t.tf, w));
  PANELS.forEach(p => { p.card.querySelector('.b').value = w.before; p.card.querySelector('.a').value = w.after; loadPanel(p); });
};
$('#tz').innerHTML = TZS.map(z => `<option value="${z}">${z === 'local' ? 'Local (browser)' : z}</option>`).join('');
$('#tz').value = TZ;
$('#csvTz').innerHTML = TZS.map(z => `<option value="${z}">${z === 'local' ? 'Local (browser: ' + Intl.DateTimeFormat().resolvedOptions().timeZone + ')' : z}</option>`).join('');
$('#csvTz').value = store.get('csvtz', 'local');
$('#tz').onchange = e => { TZ = e.target.value; store.set('tz', TZ); if (CUR) { openTrade(CUR.id); loadTrades(CUR.id); } };

/* ---------- analysis toolbar ---------- */
for (const el of document.querySelectorAll('#tools [data-k]')) {
  const k = el.dataset.k;
  if (el.type === 'checkbox') el.checked = !!TOOLS[k]; else el.value = TOOLS[k] ?? '';
  el.onchange = () => {
    TOOLS[k] = el.type === 'checkbox' ? el.checked : (el.type === 'number' ? +el.value : el.value.trim());
    store.set('tools', TOOLS); PANELS.forEach(loadPanel);
  };
}

/* ---------- setup tags ---------- */
const PRESET_TAGS = ['OB', 'FVG', 'BB', 'Sweep', 'BOS', 'MSS/CHoCH', 'Premium/Discount', 'Killzone', 'Counter-trend', 'News', 'A+ Setup', 'FOMO', 'Early entry'];
let TAGS = [];
function renderTags() {
  $('#tagBox').innerHTML = TAGS.map(t => `<span class="chip on" data-t="${t}">${t} <b>✕</b></span>`).join('');
  $('#tagBox').querySelectorAll('.chip').forEach(e => e.onclick = () => { TAGS = TAGS.filter(x => x !== e.dataset.t); renderTags(); });
  $('#tagPresets').innerHTML = PRESET_TAGS.filter(t => !TAGS.includes(t)).map(t => `<span class="chip" data-t="${t}">+ ${t}</span>`).join('');
  $('#tagPresets').querySelectorAll('.chip').forEach(e => e.onclick = () => { TAGS.push(e.dataset.t); renderTags(); });
  const known = new Set([...PRESET_TAGS, ...TRADES.flatMap(t => (t.tags || '').split(',').map(x => x.trim()).filter(Boolean))]);
  $('#tagList').innerHTML = [...known].map(t => `<option value="${t}">`).join('');
}
$('#tagInput').onkeydown = e => {
  if (e.key !== 'Enter') return;
  e.preventDefault();
  const v = e.target.value.trim().replace(/,/g, ' ');
  if (v && !TAGS.includes(v)) TAGS.push(v);
  e.target.value = ''; renderTags();
};

/* ---------- setup statistics ---------- */
async function loadStats() {
  const d = await api('/api/stats/groups?by=' + $('#statsBy').value);
  const f = (v, dg = 2) => v == null ? '—' : Number(v).toFixed(dg);
  $('#statsTable').innerHTML = '<tr><th>Group</th><th>Trades</th><th>Win rate</th><th>Avg R</th><th>Total R</th><th>Avg MFE</th><th>Avg MAE</th><th>Total P&L*</th></tr>' +
    d.groups.map(g => `<tr><td dir="auto">${g.name}</td><td>${g.n}</td><td>${g.win_rate.toFixed(0)}%</td><td class="${g.avg_r > 0 ? 'pos' : g.avg_r < 0 ? 'neg' : ''}">${f(g.avg_r)}${g.n_r < g.n ? ` <small>(${g.n_r})</small>` : ''}</td><td>${f(g.total_r)}</td><td>${f(g.avg_mfe_r)}</td><td>${f(g.avg_mae_r)}</td><td>${f(g.pnl)}</td></tr>`).join('');
}
$('#btnStats').onclick = () => { $('#statsDlg').showModal(); loadStats(); };
$('#statsBy').onchange = loadStats;
$('#statsClose').onclick = () => $('#statsDlg').close();

/* ---------- import dialog ---------- */
const dlg = $('#importDlg');
$('#btnImport').onclick = () => { refreshAvail(); oandaStatus(); mt5Status(); dlg.showModal(); };
$('#closeDlg').onclick = () => dlg.close();
async function refreshAvail() {
  const d = await api('/api/data');
  $('#availData').innerHTML = d.length ? '<b>Available candles:</b><br>' + d.map(s => `<span dir="ltr">${s.symbol_dir}: ${s.timeframes.map(t => `${t.label} (${t.candles})`).join(', ')}</span>`).join('<br>') : '';
}
async function postFile(url, file) {
  return api(url, { method: 'POST', headers: { 'Content-Type': 'text/csv' }, body: await file.arrayBuffer() });
}
$('#fTrades').onchange = async e => {
  const m = $('#tradesMsg'); m.className = 'msg';
  try {
    store.set('csvtz', $('#csvTz').value);
    const r = await postFile('/api/import/trades?tz=' + encodeURIComponent($('#csvTz').value === 'local' ? Intl.DateTimeFormat().resolvedOptions().timeZone : $('#csvTz').value), e.target.files[0]);
    m.textContent = `${r.imported} trades imported. Candles are fetched automatically when you open each trade.`; m.classList.add('ok');
    dlg.close(); await loadTrades();
  } catch (x) { m.textContent = x.message; m.classList.add('err'); }
};
async function mt5Status() {
  try { const o = await api('/api/mt5/status'); $('#mt5Msg').textContent = (o.connected ? '✓ ' : '✗ ') + o.message + (o.broker ? ` (${o.broker})` : ''); } catch (e) { /* ignore */ }
}
async function oandaStatus() {
  try { const o = await api('/api/oanda'); $('#oandaRemove').hidden = !o.configured; $('#oandaMsg').textContent = o.configured ? 'OANDA token saved - OANDA candles are used for OANDA symbols.' : ''; } catch (e) { /* ignore */ }
}
$('#oandaSave').onclick = async () => {
  const msg = $('#oandaMsg'); msg.textContent = 'Testing the token with OANDA...'; $('#oandaSave').disabled = true;
  try {
    const r = await api('/api/oanda', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ token: $('#oandaToken').value }) });
    $('#oandaToken').value = ''; msg.textContent = r.message + ' Opening a trade (or "Fetch candles automatically") replaces the old candles.'; $('#oandaRemove').hidden = false;
  } catch (e) { msg.textContent = e.message; }
  $('#oandaSave').disabled = false;
};
$('#oandaRemove').onclick = async () => { await api('/api/oanda', { method: 'DELETE' }); $('#oandaMsg').textContent = 'Token removed.'; $('#oandaRemove').hidden = true; };
$('#btnFetch').onclick = async () => {
  const m = $('#fetchMsg'); m.className = 'msg'; m.textContent = 'Fetching... (this may take a few minutes)';
  $('#btnFetch').disabled = true;
  try {
    const r = await api('/api/fetch', { method: 'POST' });
    m.textContent = r.results.map(x => `${x.ok ? '✓' : '✗'} ${x.symbol} ${x.tf}: ${x.msg}`).join('\n');
    m.classList.add(r.results.every(x => x.ok) ? 'ok' : 'err');
    refreshAvail(); if (CUR) PANELS.forEach(loadPanel);
  } catch (x) { m.textContent = x.message; m.classList.add('err'); }
  $('#btnFetch').disabled = false;
};
let chartFiles = [];
$('#fCharts').onchange = async e => {
  chartFiles = [...e.target.files];
  const rows = await Promise.all(chartFiles.map(async f => ({ f, g: await api('/api/guess?filename=' + encodeURIComponent(f.name)) })));
  $('#chartRows').innerHTML = rows.map((r, i) => `<tr><td dir="ltr">${r.f.name}</td><td><input class="sym" placeholder="OANDA:XAUUSD" value="${r.g.symbol || ''}"></td><td style="width:90px"><input class="tf" placeholder="60 / 5 / D" value="${r.g.timeframe || ''}"></td></tr>`).join('');
  $('#btnChartImport').hidden = !rows.length;
};
$('#btnChartImport').onclick = async () => {
  const m = $('#chartsMsg'); m.className = 'msg'; m.textContent = '';
  const trs = [...document.querySelectorAll('#chartRows tr')];
  let out = [], bad = false;
  for (let i = 0; i < chartFiles.length; i++) {
    const sym = trs[i].querySelector('.sym').value.trim(), tf = trs[i].querySelector('.tf').value.trim();
    try {
      const r = await postFile(`/api/import/chart?symbol=${encodeURIComponent(sym)}&timeframe=${encodeURIComponent(tf)}&mt_tz=${encodeURIComponent($('#mtTz').value)}`, chartFiles[i]);
      const mt = r.metatrader ? ` · MetaTrader server time = ${r.server_tz}` + (r.fit != null ? `, ${Math.round(r.fit * 100)}% of your ${r.fills_checked} fills sit inside their candles` + (r.fit < 0.8 ? ' ⚠ low - check the time zone or the symbol' : '') : ' (none of your trades fall in this range, so it could not be verified)') : '';
      out.push(`✓ ${chartFiles[i].name}: ${r.candles_total} candles total${mt}` + ((r.dropped_other_feeds || []).length ? `\n   (removed downloaded ${r.dropped_other_feeds.join(', ')} candles of this symbol: they came from another price feed. Import those timeframes from MetaTrader too, or they are built from the 5m file.)` : ''));
    } catch (x) { bad = true; out.push(`✗ ${chartFiles[i].name}: ${x.message}`); }
  }
  m.textContent = out.join('\n'); m.classList.add(bad ? 'err' : 'ok');
  refreshAvail(); if (CUR) PANELS.forEach(loadPanel);
};

let CAL = null;
$('#btnCal').onclick = async () => {
  $('#calDlg').showModal(); $('#calApply').hidden = true; $('#calBody').className = 'msg'; $('#calBody').textContent = 'Calculating...';
  CAL = await api('/api/calibrate');
  if (CAL.error) { $('#calBody').textContent = CAL.error; return; }
  const better = CAL.score_best < CAL.score_zero * 0.6;
  const sh = better ? CAL.best_shift_hours : 0;
  const offs = better ? CAL.offsets_at_best : CAL.offsets_at_zero;
  CAL.plan = { shift_hours: sh, offsets: offs };
  const fmtOff = o => 'UTC' + (o >= 0 ? '+' : '') + o;
  const ZN = { '-4': 'New York (summer)', '-5': 'New York (winter)', '0': 'UTC / London (winter)', '1': 'London (summer)', '3.5': 'Tehran', '3': 'Moscow / Istanbul', '2': 'Central Europe (summer)' };
  const tops = (CAL.top_shifts || []).map(t => `  ${fmtOff(t.file_offset)}${ZN[String(t.file_offset)] ? ' (' + ZN[String(t.file_offset)] + ')' : ''}  ← error ${t.score}`).join('\n');
  $('#calBody').textContent = `File was imported with timezone “${CAL.import_tz}”.\nComparing your fills with the candles, your file's clock is most likely ${fmtOff(CAL.implied_file_offset_hours)}.\nOptions (lower error = better):\n${tops}\n\n` + (better
    ? `Times match your real fills better with a ${sh > 0 ? '+' : ''}${sh} h shift (error ${CAL.score_zero.toFixed(2)} → ${CAL.score_best.toFixed(2)}). The timezone chosen at import was probably wrong.`
    : `Times look correct (error ${CAL.score_zero.toFixed(2)}).`)
    + '\n\nSuggested price offset (added to candle prices):\n' + Object.entries(offs).map(([k, v]) => `${k}: ${v > 0 ? '+' : ''}${v}`).join('\n')
    + '\n\nBest 5 time shifts (lower = better):\n' + Object.entries(CAL.scores_by_shift).sort((a, b) => a[1] - b[1]).slice(0, 5).map(([h, v]) => `${h > 0 ? '+' : ''}${h} h: ${v}`).join('\n')
    + '\n\nAfter applying, do not re-import the same file (times have been corrected).';
  $('#calManual').hidden = false; $('#calShift').value = sh; showScore();
  $('#calApply').hidden = false;
};
function showScore() {
  const v = parseFloat($('#calShift').value) || 0, k = String(Number(v).toFixed(1));
  const sc = CAL.scores_by_shift && CAL.scores_by_shift[k];
  $('#calShiftScore').textContent = sc == null ? '' : `(match error at this value: ${sc}; lower is better, under 0.5 is good)`;
}
$('#calShift').oninput = showScore;
$('#calApply').onclick = async () => {
  const sh = parseFloat($('#calShift').value) || 0, k = sh.toFixed(1);
  const offsets = {};
  for (const [sym, byShift] of Object.entries(CAL.offsets_by_shift || {})) offsets[sym] = byShift[k] ?? 0;
  await api('/api/calibrate/apply', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ shift_hours: sh, offsets }) });
  $('#calDlg').close(); loadTrades(CUR && CUR.id);
};
$('#calReset').onclick = async () => {
  if (!confirm('Delete all trades and price offsets? (Downloaded candles are kept; written journal entries are deleted.)')) return;
  await api('/api/reset', { method: 'POST' }); $('#calDlg').close(); CUR = null; loadTrades();
};
$('#calClose').onclick = () => $('#calDlg').close();


/* ---------- timeframe picker ---------- */
function renderTfChips() {
  $('#tfChips').innerHTML = CONFIG.all_timeframes.slice().reverse().map(x => `<span class="chip${ACTIVE.includes(x.tf) ? ' on' : ''}" data-tf="${x.tf}">${x.label}</span>`).join(' ');
  $('#tfChips').querySelectorAll('.chip').forEach(e => e.onclick = () => {
    const tf = e.dataset.tf;
    if (ACTIVE.includes(tf)) { if (ACTIVE.length === 1) return; ACTIVE = ACTIVE.filter(x => x !== tf); } else ACTIVE = [...ACTIVE, tf];
    store.set('tfs', ACTIVE); renderTfChips(); if (CUR) buildPanels();
  });
}

/* ---------- drawing tools (stored per trade, shown on every timeframe) ---------- */
const unshift = (ts, tf) => Number(tf) >= 1440 ? ts : ts - offsetSec(ts - offsetSec(ts));
async function saveDraws() {
  if (!CUR) return;
  CUR.drawings = JSON.stringify(DRAWS);
  PANELS.forEach(p => p.prim.setDraws(DRAWS));
  await api('/api/trades/' + CUR.id, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ drawings: CUR.drawings }) });
}
function setTool(t) {
  DRAW.tool = t; DRAW.first = null; PANELS.forEach(p => { p.prim.setPreview(null); p.card.querySelector('.chart').classList.toggle('drawing', !!t); });
  document.querySelectorAll('#drawBtns button').forEach(b => b.classList.toggle('on', b.dataset.draw === t));
}
document.querySelectorAll('#drawBtns button').forEach(b => b.onclick = () => setTool(b.dataset.draw));
function onChartClick(p, param) {
  if (!DRAW.tool || !param.point || param.time == null) return;
  const price = p.candles.coordinateToPrice(param.point.y); if (price == null) return;
  const t = unshift(param.time, p.tf), color = $('#drawColor').value;
  if (DRAW.tool === 'hline') { DRAWS.push({ type: 'hline', price, color }); saveDraws(); return; }
  if (DRAW.tool === 'text') { const text = prompt('Text'); if (text) { DRAWS.push({ type: 'text', t1: t, p1: price, text, color }); saveDraws(); } return; }
  if (!DRAW.first) { DRAW.first = { t, price }; DRAW.panel = p; return; }
  DRAWS.push({ type: DRAW.tool, t1: DRAW.first.t, p1: DRAW.first.price, t2: t, p2: price, color });
  DRAW.first = null; p.prim.setPreview(null); saveDraws();
}
function onChartMove(p, param) {
  if (!DRAW.first || DRAW.panel !== p || !param.point || param.time == null) return;
  const price = p.candles.coordinateToPrice(param.point.y); if (price == null) return;
  p.prim.setPreview({ type: DRAW.tool, t1: DRAW.first.t, p1: DRAW.first.price, t2: unshift(param.time, p.tf), p2: price, color: $('#drawColor').value });
}
$('#drawUndo').onclick = () => { DRAWS.pop(); saveDraws(); };
$('#drawClear').onclick = () => { if (DRAWS.length && confirm('Remove all drawings of this trade?')) { DRAWS = []; saveDraws(); } };
document.addEventListener('keydown', e => { if (e.key === 'Escape' && DRAW.tool) setTool(''); });

/* ---------- one PNG with all charts ---------- */
$('#btnSnap').onclick = () => {
  if (!CUR || !PANELS.length) return;
  const shots = PANELS.map(p => ({ label: p.label, c: p.chart.takeScreenshot() }));
  const W = Math.max(...shots.map(s => s.c.width)), head = 54, bar = 28;
  const cv = document.createElement('canvas'); cv.width = W; cv.height = head + shots.reduce((a, s) => a + s.c.height + bar, 0);
  const g = cv.getContext('2d'), t = CUR;
  g.fillStyle = '#0f1218'; g.fillRect(0, 0, cv.width, cv.height); g.fillStyle = '#e4e8f0'; g.font = 'bold 20px sans-serif'; g.textBaseline = 'middle';
  g.fillText(`${t.symbol} ${t.side}   P&L ${fmt(t.pnl)}${t.r != null ? '   ' + t.r.toFixed(2) + 'R' : ''}`, 12, 20);
  g.fillStyle = '#8a95aa'; g.font = '14px sans-serif'; g.fillText(`Entry ${fmt(t.entry_price, 5)} @ ${fmtTime(t.entry_time)}   Exit ${fmt(t.exit_price, 5)} @ ${fmtTime(t.exit_time)}   (${realTz()})`, 12, 42);
  let y = head;
  for (const s of shots) { g.fillStyle = '#e4e8f0'; g.font = 'bold 15px sans-serif'; g.fillText(s.label, 12, y + bar / 2); g.drawImage(s.c, 0, y + bar); y += bar + s.c.height; }
  const a = document.createElement('a'); a.download = `${t.symbol.replace(':', '_')}_${t.id}_all.png`; a.href = cv.toDataURL('image/png'); a.click();
};

/* ---------- MFE / MAE ---------- */
function renderExc() {
  const x = CUR && CUR.excursion, el = $('#tExc');
  if (!x) { el.textContent = ''; return; }
  const r = v => v == null ? '' : ` (${v.toFixed(2)}R)`;
  el.innerHTML = `MFE <b>${fmt(x.mfe, 5)}</b>${r(x.mfe_r)} &nbsp;|&nbsp; MAE <b>${fmt(x.mae, 5)}</b>${r(x.mae_r)}` +
    (x.capture != null ? ` &nbsp;|&nbsp; Captured <b>${x.capture.toFixed(0)}%</b> of the move` : '') +
    (x.post_exit != null ? ` &nbsp;|&nbsp; Price ran <b>${fmt(x.post_exit, 5)}</b>${r(x.post_exit_r)} further in your favour within 4h after exit` : '') + ` <small>(${x.tf === '5' ? '5m' : '1H'} candles)</small>`;
}
async function refreshExc() {
  if (!CUR || CUR.excursion) return renderExc();
  const id = CUR.id;
  try { const x = await api(`/api/trades/${id}/excursion`); if (CUR && CUR.id === id) { CUR.excursion = x; renderExc(); } } catch {}
}

/* ---------- pre-trade checklist ---------- */
function renderChk() {
  const items = [...CHECKLIST, ...[...CHK].filter(x => !CHECKLIST.includes(x))];
  $('#chkBox').innerHTML = items.map((x, i) => `<label><input type="checkbox" data-i="${i}" ${CHK.has(x) ? 'checked' : ''}> ${x.replace(/</g, '&lt;')}</label>`).join('');
  $('#chkBox').querySelectorAll('input').forEach(c => c.onchange = () => { const x = items[+c.dataset.i]; c.checked ? CHK.add(x) : CHK.delete(x); });
}

/* ---------- performance: equity curve + P&L calendar ---------- */
let EQ = null, CALM = null;
const perfRows = () => { const sym = $('#perfSymbol').value; return TRADES.filter(t => t.exit_price != null && t.entry_time && (!sym || t.symbol === sym)); };
const perfVal = t => { const m = $('#perfMetric').value; return m === 'r' ? t.r : m === 'pct' ? t.pnl_pct : t.pnl; };
const perfUnit = () => { const m = $('#perfMetric').value; return m === 'r' ? 'R' : m === 'pct' ? '%' : ''; };
function renderPerf() {
  const rows = perfRows(), unit = perfUnit();
  const asc = [...rows].filter(t => perfVal(t) != null).sort((a, b) => (a.exit_time || a.entry_time).localeCompare(b.exit_time || b.entry_time));
  let cum = 0, last = 0; const pts = [];
  for (const t of asc) { cum += perfVal(t); let ts = Math.floor(new Date(t.exit_time || t.entry_time).getTime() / 1000); ts += offsetSec(ts); if (ts <= last) ts = last + 1; last = ts; pts.push({ time: ts, value: +cum.toFixed(4) }); }
  if (EQ) { EQ.remove(); EQ = null; }
  const el = $('#equity'); el.innerHTML = '';
  const dark = !matchMedia('(prefers-color-scheme: light)').matches;
  EQ = LightweightCharts.createChart(el, { autoSize: true, layout: { background: { color: dark ? '#171c26' : '#fff' }, textColor: dark ? '#aab3c5' : '#445' },
    grid: { vertLines: { color: dark ? '#222a3a' : '#eef1f6' }, horzLines: { color: dark ? '#222a3a' : '#eef1f6' } }, timeScale: { timeVisible: true, borderColor: '#2a3345' }, rightPriceScale: { borderColor: '#2a3345' }, localization: { locale: 'en-US' } });
  const s = EQ.addAreaSeries({ lineColor: '#4c8dff', topColor: '#4c8dff55', bottomColor: '#4c8dff05', lineWidth: 2, priceLineVisible: false });
  s.setData(pts); if (pts.length) EQ.timeScale().fitContent();
  let peak = 0, dd = 0, c2 = 0; asc.forEach(t => { c2 += perfVal(t); peak = Math.max(peak, c2); dd = Math.max(dd, peak - c2); });
  $('#perfSummary').textContent = `${asc.length} trades · total ${cum.toFixed(2)}${unit} · max drawdown ${dd.toFixed(2)}${unit}`;
  renderCal();
}
function renderCal() {
  const rows = perfRows().filter(t => perfVal(t) != null), unit = perfUnit();
  const days = {};
  rows.forEach(t => { const k = dateKey(t.entry_time); const g = days[k] ||= { v: 0, n: 0 }; g.v += perfVal(t); g.n++; });
  if (!CALM) { const ks = Object.keys(days).sort(); const k = ks.length ? ks[ks.length - 1] : new Date().toISOString().slice(0, 10); CALM = { y: +k.slice(0, 4), m: +k.slice(5, 7) - 1 }; }
  const { y, m } = CALM, first = new Date(Date.UTC(y, m, 1)), nd = new Date(Date.UTC(y, m + 1, 0)).getUTCDate(), lead = (first.getUTCDay() + 6) % 7;
  let mt = 0, mn = 0, h = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'].map(d => `<div class="dow">${d}</div>`).join('') + '<div></div>'.repeat(lead);
  for (let d = 1; d <= nd; d++) {
    const k = `${y}-${String(m + 1).padStart(2, '0')}-${String(d).padStart(2, '0')}`, g = days[k];
    if (g) { mt += g.v; mn += g.n; }
    h += `<div class="day${g ? ' has ' + (g.v > 0 ? 'win' : g.v < 0 ? 'loss' : '') : ''}" data-k="${k}">${d}${g ? `<b>${g.v > 0 ? '+' : ''}${g.v.toFixed(2)}${unit}</b>${g.n} trade${g.n > 1 ? 's' : ''}` : ''}</div>`;
  }
  $('#calTitle').textContent = `${MONTHS_EN[m]} ${y}  ·  ${mn} trades  ·  ${mt > 0 ? '+' : ''}${mt.toFixed(2)}${unit}`;
  $('#pnlCal').innerHTML = h;
  $('#pnlCal').querySelectorAll('.day.has').forEach(e => e.onclick = () => {
    FILTERS.from = FILTERS.to = e.dataset.k; store.set('filters', FILTERS); $('#fFrom').value = $('#fTo').value = e.dataset.k; renderList(); $('#perfDlg').close();
  });
}
$('#btnPerf').onclick = () => {
  const syms = [...new Set(TRADES.map(t => t.symbol))].sort();
  $('#perfSymbol').innerHTML = '<option value="">All symbols</option>' + syms.map(x => `<option>${x}</option>`).join('');
  CALM = null; $('#perfDlg').showModal(); renderPerf();
};
$('#perfMetric').onchange = $('#perfSymbol').onchange = () => { CALM = null; renderPerf(); };
$('#calPrev').onclick = () => { CALM.m--; if (CALM.m < 0) { CALM.m = 11; CALM.y--; } renderCal(); };
$('#calNext').onclick = () => { CALM.m++; if (CALM.m > 11) { CALM.m = 0; CALM.y++; } renderCal(); };
$('#perfClose').onclick = () => $('#perfDlg').close();

/* ---------- data dialog: export, backup, checklist ---------- */
$('#btnData').onclick = () => { $('#chkEdit').value = CHECKLIST.join('\n'); $('#dataMsg').textContent = ''; $('#dataDlg').showModal(); };
$('#dataClose').onclick = () => $('#dataDlg').close();
$('#bkCandles').onchange = e => $('#bkLink').href = '/api/backup' + (e.target.checked ? '?candles=1' : '');
$('#chkSave').onclick = async () => {
  const r = await api('/api/checklist', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ items: $('#chkEdit').value.split('\n') }) });
  CHECKLIST = r.items; renderChk(); $('#dataMsg').className = 'msg ok'; $('#dataMsg').textContent = 'Checklist saved.';
};
$('#restoreFile').onchange = async e => {
  const f = e.target.files[0]; if (!f || !confirm('Restore this backup? Current journal data will be overwritten.')) { e.target.value = ''; return; }
  const m = $('#dataMsg'); m.className = 'msg';
  try { const r = await api('/api/restore', { method: 'POST', body: await f.arrayBuffer() }); m.classList.add('ok'); m.textContent = `Restored ${r.restored_files} files. Reloading...`; setTimeout(() => location.reload(), 900); }
  catch (x) { m.classList.add('err'); m.textContent = x.message; }
};

/* ---------- custom indicators: chips (hide / unhide) + editor dialog ---------- */
const reloadAll = () => PANELS.forEach(loadPanel);
function renderIndChips() {
  const L = CustomInd.list;
  $('#indChips').innerHTML = L.length ? L.map(i => `<span class="chip${i.visible === false ? ' off' : ' on'}" data-id="${i.id}" title="Click to ${i.visible === false ? 'show' : 'hide'}">${i.visible === false ? '🚫' : '👁'} ${i.name.replace(/</g, '&lt;')}</span>`).join('') : '<span class="hint">none yet</span>';
  $('#indChips').querySelectorAll('.chip').forEach(e => e.onclick = async () => toggleInd(e.dataset.id));
}
async function toggleInd(id) {
  const i = CustomInd.list.find(x => x.id === id); if (!i) return;
  i.visible = i.visible === false; renderIndChips(); renderIndList(); await CustomInd.save(); reloadAll();
}
let IND_SEL = null;
function renderIndList() {
  $('#indList').innerHTML = CustomInd.list.map(i => `<div class="ind${i.id === IND_SEL ? ' sel' : ''}" data-id="${i.id}"><button type="button" class="eye" title="Hide / show on charts">${i.visible === false ? '🚫' : '👁'}</button><span>${i.name.replace(/</g, '&lt;')}</span></div>`).join('') || '<div class="hint">No indicators yet. Pick a preset and press “+ New”, or import a .js file.</div>';
  $('#indList').querySelectorAll('.ind').forEach(e => {
    e.onclick = () => { IND_SEL = e.dataset.id; renderIndList(); loadIndEditor(); };
    e.querySelector('.eye').onclick = ev => { ev.stopPropagation(); toggleInd(e.dataset.id); };
  });
}
function loadIndEditor() {
  const i = CustomInd.list.find(x => x.id === IND_SEL), has = !!i;
  ['#indName', '#indCode'].forEach(s => $(s).disabled = !has); $('#indSave').disabled = $('#indDelete').disabled = !has;
  $('#indName').value = has ? i.name : ''; $('#indCode').value = has ? i.code : ''; $('#indMsg').textContent = ''; $('#indMsg').className = 'msg';
  renderIndInputs();
}
function renderIndInputs() {
  const i = CustomInd.list.find(x => x.id === IND_SEL); if (!i) { $('#indInputs').innerHTML = ''; return; }
  const meta = CustomInd.parseMeta($('#indCode').value), vals = CustomInd.inputValues({ code: $('#indCode').value, params: i.params });
  $('#indInputs').innerHTML = meta.inputs.map(x => `<label>${x.key} <input data-k="${x.key}" ${typeof x.def === 'number' ? 'type="number" step="any"' : /^#[0-9a-f]{6}$/i.test(x.def) ? 'type="color"' : 'type="text"'} value="${String(vals[x.key]).replace(/"/g, '&quot;')}"></label>`).join('');
  $('#indInputs').querySelectorAll('input').forEach(e => e.onchange = () => { (i.params ||= {})[e.dataset.k] = e.value; });
}
$('#indCode').oninput = renderIndInputs;
function syntheticCandles(n = 300) {
  const o = [], h = [], l = [], c = [], v = [], t = []; let p = 100;
  for (let k = 0; k < n; k++) { const q = p, r = p + Math.sin(k / 9) * 1.2 + (Math.random() - 0.5) * 2; o.push(q); c.push(r); h.push(Math.max(q, r) + Math.random()); l.push(Math.min(q, r) - Math.random()); v.push(100 + Math.random() * 50); t.push(1700000000 + k * 300); p = r; }
  return { time: t, open: o, high: h, low: l, close: c, volume: v };
}
$('#btnInd').onclick = () => {
  $('#indPreset').innerHTML = CustomInd.PRESETS.map((x, k) => `<option value="${k}">${x.name}</option>`).join('');
  if (!IND_SEL && CustomInd.list.length) IND_SEL = CustomInd.list[0].id;
  renderIndList(); loadIndEditor(); $('#indDlg').showModal();
};
$('#indManage').onclick = () => $('#btnInd').click();
$('#indClose').onclick = () => $('#indDlg').close();
async function addInd(name, code) {
  const meta = CustomInd.parseMeta(code), ind = { id: 'ind' + Date.now(), name: meta.name || name, code, visible: true, params: {} };
  CustomInd.list = [...CustomInd.list, ind]; IND_SEL = ind.id;
  await CustomInd.save(); renderIndChips(); renderIndList(); loadIndEditor(); reloadAll();
}
$('#indNew').onclick = () => { const p = CustomInd.PRESETS[+$('#indPreset').value]; addInd(p.name, p.code); };
$('#indFile').onchange = async e => { const f = e.target.files[0]; if (!f) return; await addInd(f.name.replace(/\.\w+$/, ''), await f.text()); e.target.value = ''; };
$('#indSave').onclick = async () => {
  const i = CustomInd.list.find(x => x.id === IND_SEL); if (!i) return;
  const m = $('#indMsg'); m.className = 'msg'; m.textContent = 'Checking script...';
  const code = $('#indCode').value, r = await CustomInd.runScript(code, syntheticCandles(), CustomInd.inputValues({ code, params: i.params }));
  if (!r.ok) { m.classList.add('err'); m.textContent = 'Script error: ' + r.error + ' (not saved)'; return; }
  i.code = code; i.name = $('#indName').value.trim() || CustomInd.parseMeta(code).name || 'Indicator';
  await CustomInd.save(); renderIndChips(); renderIndList(); renderIndInputs(); reloadAll();
  m.classList.add('ok'); m.textContent = 'Saved and applied to all charts.';
};
$('#indDelete').onclick = async () => {
  const i = CustomInd.list.find(x => x.id === IND_SEL); if (!i || !confirm(`Delete indicator "${i.name}"?`)) return;
  CustomInd.list = CustomInd.list.filter(x => x !== i); IND_SEL = CustomInd.list[0]?.id || null;
  await CustomInd.save(); renderIndChips(); renderIndList(); loadIndEditor(); reloadAll();
};

/* ---------- keyboard: ↑ / ↓ (or k / j) walk through the trade list ---------- */
document.addEventListener('keydown', e => {
  if (e.ctrlKey || e.metaKey || e.altKey || e.target.closest('input,textarea,select,[contenteditable]') || document.querySelector('dialog[open]')) return;
  if (!['ArrowDown', 'ArrowUp', 'j', 'k'].includes(e.key)) return;
  const items = [...document.querySelectorAll('.trade-item')]; if (!items.length) return;
  const cur = items.findIndex(x => +x.dataset.id === (CUR && CUR.id)), down = e.key === 'ArrowDown' || e.key === 'j';
  const next = down ? Math.min(items.length - 1, cur + 1) : Math.max(0, cur < 0 ? 0 : cur - 1);
  e.preventDefault(); items[next].scrollIntoView({ block: 'nearest' }); items[next].click();
});

(async () => {
  CONFIG = await api('/api/config');
  renderTfChips();
  await CustomInd.load(); renderIndChips();
  try { CHECKLIST = (await api('/api/checklist')).items; } catch {}
  $('#gBefore').value = store.get('win_1440', null)?.before ?? CONFIG.before;
  $('#gAfter').value = store.get('win_1440', null)?.after ?? CONFIG.after;
  loadTrades();
})();
