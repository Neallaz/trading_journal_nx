/* Risk settings, economic-news calendar, mistake tags and the weekly / monthly review.
   Loaded after app.js (uses its globals: $, api, TRADES, CUR, TZS, fmt, dateKey, openTrade, loadTrades, MONTHS_EN). */

const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const putJson = (url, obj) => api(url, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(obj) });
let SET = { account_size: 10000, risk_pct: 1, news_window: 30 };

/* ---------- risk and news facts shown in the trade header ---------- */
function riskMeta(t) {
  if (t.risk_pct == null) return '';
  const money = t.risk_amt >= 100 ? Math.round(t.risk_amt).toLocaleString('en') : t.risk_amt.toFixed(2);
  return `<span class="${t.over_risk ? 'warnchip' : ''}">Risk <b>${t.risk_pct.toFixed(2)}%</b> (${money} of ${Number(SET.account_size).toLocaleString('en')}, plan ${SET.risk_pct}%)${t.over_risk ? ' · over plan' : ''}</span>`;
}
function newsMeta(t) {
  return (t.near_news || []).slice(0, 2).map(n => `<span class="warnchip">📰 ${esc(n.title)} (${esc(n.currency)}) ${Math.abs(n.mins)} min ${n.mins < 0 ? 'before' : 'after'} entry</span>`).join('');
}

/* ---------- mistake tags (journal form) ---------- */
const PRESET_MISTAKES = ['FOMO', 'Moved SL', 'Early entry', 'Late entry', 'Oversized', 'No confirmation', 'Revenge trade', 'Took profit early', 'Held a loser', 'Broke the plan', 'Traded the news'];
let MTAGS = [];
function renderMTags() {
  $('#mistakeBox').innerHTML = MTAGS.map(t => `<span class="chip on" data-t="${esc(t)}">${esc(t)} <b>✕</b></span>`).join('');
  $('#mistakeBox').querySelectorAll('.chip').forEach(e => e.onclick = () => { MTAGS = MTAGS.filter(x => x !== e.dataset.t); renderMTags(); });
  $('#mistakePresets').innerHTML = PRESET_MISTAKES.filter(t => !MTAGS.includes(t)).map(t => `<span class="chip" data-t="${esc(t)}">+ ${esc(t)}</span>`).join('');
  $('#mistakePresets').querySelectorAll('.chip').forEach(e => e.onclick = () => { MTAGS.push(e.dataset.t); renderMTags(); });
}
$('#mistakeInput').onkeydown = e => {
  if (e.key !== 'Enter') return;
  e.preventDefault();
  const v = e.target.value.trim().replace(/,/g, ' ');
  if (v && !MTAGS.includes(v)) MTAGS.push(v);
  e.target.value = ''; renderMTags();
};

/* ---------- account & risk settings, news calendar (⚙ Data dialog) ---------- */
async function loadSettings() { try { SET = await api('/api/settings'); } catch {} }
async function showNewsInfo() {
  try {
    const n = await api('/api/news');
    $('#newsInfo').className = 'msg';
    $('#newsInfo').textContent = n.count ? `${n.count} events stored (${n.high} high impact), ${n.first.slice(0, 10)} to ${n.last.slice(0, 10)}.` : 'No events imported yet.';
  } catch {}
}
$('#newsTz').innerHTML = TZS.map(z => `<option value="${z}">${z === 'local' ? 'Local (browser: ' + Intl.DateTimeFormat().resolvedOptions().timeZone + ')' : z}</option>`).join('');
$('#newsTz').value = 'UTC';
$('#btnData').addEventListener('click', async () => {
  await loadSettings();
  $('#setAcct').value = SET.account_size; $('#setRisk').value = SET.risk_pct; $('#setNewsWin').value = SET.news_window; $('#setMsg').textContent = '';
  showNewsInfo();
});
$('#setSave').onclick = async () => {
  const m = $('#setMsg'); m.className = 'msg';
  try {
    SET = await putJson('/api/settings', { account_size: +$('#setAcct').value, risk_pct: +$('#setRisk').value, news_window: +$('#setNewsWin').value });
    m.classList.add('ok'); m.textContent = 'Saved.'; await loadTrades(CUR && CUR.id);
  } catch (x) { m.classList.add('err'); m.textContent = x.message; }
};
$('#newsFile').onchange = async e => {
  const f = e.target.files[0]; if (!f) return;
  const m = $('#newsInfo'); m.className = 'msg'; m.textContent = 'Importing...';
  const tz = $('#newsTz').value === 'local' ? Intl.DateTimeFormat().resolvedOptions().timeZone : $('#newsTz').value;
  try {
    const r = await api('/api/news/import?tz=' + encodeURIComponent(tz), { method: 'POST', body: await f.arrayBuffer() });
    m.classList.add('ok'); m.textContent = `${r.imported} events imported (${r.total} stored, ${r.high} high impact).`; await loadTrades(CUR && CUR.id);
  } catch (x) { m.classList.add('err'); m.textContent = x.message; }
  e.target.value = '';
};
$('#newsClear').onclick = async () => {
  if (!confirm('Remove all imported news events?')) return;
  await api('/api/news', { method: 'DELETE' }); showNewsInfo(); await loadTrades(CUR && CUR.id);
};

/* ---------- weekly / monthly review ---------- */
let REV = { mode: 'W', start: null, notes: {} };
const dstr = d => d.toISOString().slice(0, 10);
const addDays = (d, n) => new Date(d.getTime() + n * 86400000);
const mondayOf = s => { const d = new Date(s + 'T00:00:00Z'); return addDays(d, -((d.getUTCDay() + 6) % 7)); };
function isoWeek(d) { const t = new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate())); const dn = (t.getUTCDay() + 6) % 7; t.setUTCDate(t.getUTCDate() - dn + 3); const y = t.getUTCFullYear(); const f = new Date(Date.UTC(y, 0, 4)); return { y, w: 1 + Math.round(((t - f) / 86400000 - 3 + ((f.getUTCDay() + 6) % 7)) / 7) }; }
function revRange() {
  const s = REV.start;
  if (REV.mode === 'W') { const e = addDays(s, 6), iw = isoWeek(s); return { from: dstr(s), to: dstr(e), key: `W:${iw.y}-W${String(iw.w).padStart(2, '0')}`, label: `Week ${iw.w}, ${iw.y}  (${dstr(s)} to ${dstr(e)})` }; }
  const e = new Date(Date.UTC(s.getUTCFullYear(), s.getUTCMonth() + 1, 0));
  return { from: dstr(s), to: dstr(e), key: `M:${s.getUTCFullYear()}-${String(s.getUTCMonth() + 1).padStart(2, '0')}`, label: `${MONTHS_EN[s.getUTCMonth()]} ${s.getUTCFullYear()}` };
}
function revSetLatest() {
  const ds = TRADES.filter(t => t.entry_time).map(t => dateKey(t.entry_time)).sort(), last = ds.length ? ds[ds.length - 1] : dstr(new Date());
  REV.start = REV.mode === 'W' ? mondayOf(last) : new Date(last.slice(0, 7) + '-01T00:00:00Z');
}
function groupBy(rows, keysOf) {
  const g = {};
  for (const t of rows) for (const k of keysOf(t)) { const x = g[k] ||= { name: k, n: 0, w: 0, r: 0, nr: 0, pct: 0 }; x.n++; x.w += t.pnl > 0 ? 1 : 0; if (t.r != null) { x.r += t.r; x.nr++; } x.pct += t.pnl_pct || 0; }
  return Object.values(g);
}
const sgn = (v, d = 2) => (v > 0 ? '+' : '') + v.toFixed(d);
const cls = v => v > 0 ? 'pos' : v < 0 ? 'neg' : '';
function revTable(title, groups, hint) {
  if (!groups.length) return '';
  let g = [...groups].sort((a, b) => b.r - a.r);
  if (g.length > 6) g = [...g.slice(0, 3), ...g.slice(-3)];
  return `<div class="revbox"><h4>${title}</h4><table class="rows stats"><tr><th>${hint || 'Group'}</th><th>Trades</th><th>Win rate</th><th>Total R</th></tr>${g.map(x => `<tr><td dir="auto">${esc(x.name)}</td><td>${x.n}</td><td>${(x.w / x.n * 100).toFixed(0)}%</td><td class="${cls(x.r)}">${x.nr ? sgn(x.r) + 'R' : '—'}</td></tr>`).join('')}</table></div>`;
}
function renderReview() {
  const R = revRange(); $('#revTitle').textContent = R.label;
  const rows = TRADES.filter(t => t.exit_price != null && t.entry_time && dateKey(t.entry_time) >= R.from && dateKey(t.entry_time) <= R.to);
  const body = $('#revBody');
  $('#revNotes').value = REV.notes[R.key] || ''; $('#revSaved').textContent = '';
  if (!rows.length) { body.innerHTML = '<p class="empty" style="margin:30px 0">No closed trades in this period.</p>'; return; }
  const n = rows.length, wins = rows.filter(t => t.pnl > 0).length, rs = rows.filter(t => t.r != null), totR = rs.reduce((a, t) => a + t.r, 0);
  const pct = rows.reduce((a, t) => a + (t.pnl_pct || 0), 0);
  const rated = rows.filter(t => t.plan_followed), followed = rated.filter(t => t.plan_followed === 'yes').length;
  const sc = rows.filter(t => t.exec_score), avgSc = sc.length ? sc.reduce((a, t) => a + t.exec_score, 0) / sc.length : null;
  const over = rows.filter(t => t.over_risk).length, news = rows.filter(t => (t.near_news || []).length);
  const tagsOf2 = t => (t.tags || '').split(',').map(x => x.trim()).filter(Boolean);
  const mist = groupBy(rows, t => (t.mistake_tags || '').split(',').map(x => x.trim()).filter(Boolean)).sort((a, b) => a.r - b.r);
  const tags = groupBy(rows, t => tagsOf2(t)), sess = groupBy(rows, t => [t.session || '?']), syms = groupBy(rows, t => [t.symbol]);
  const best = [...rs].sort((a, b) => b.r - a.r)[0], worst = [...rs].sort((a, b) => a.r - b.r)[0];
  const kpi = (l, v, c = '') => `<div class="kpi"><span>${l}</span><b class="${c}">${v}</b></div>`;
  const ins = [];
  if (mist.length && mist[0].r < 0) ins.push(`Most costly mistake: <b>${esc(mist[0].name)}</b> (${sgn(mist[0].r)}R over ${mist[0].n} trade${mist[0].n > 1 ? 's' : ''}).`);
  const tb = [...tags].sort((a, b) => b.r - a.r); if (tb.length && tb[0].r > 0) ins.push(`Best setup tag: <b>${esc(tb[0].name)}</b> (${sgn(tb[0].r)}R, ${tb[0].n} trade${tb[0].n > 1 ? 's' : ''}).`);
  const sw = [...sess].sort((a, b) => a.r - b.r); if (sw.length > 1 && sw[0].r < 0) ins.push(`Weakest session: <b>${esc(sw[0].name)}</b> (${sgn(sw[0].r)}R).`);
  if (rated.length && followed < rated.length) ins.push(`You broke or only partly followed the plan on ${rated.length - followed} of ${rated.length} rated trades.`);
  if (over) ins.push(`${over} trade${over > 1 ? 's' : ''} risked more than the planned ${SET.risk_pct}%.`);
  if (news.length) ins.push(`${news.length} trade${news.length > 1 ? 's were' : ' was'} open near high-impact news (${sgn(news.reduce((a, t) => a + (t.r || 0), 0))}R).`);
  const link = (t, l) => t ? `<a href="#" data-open="${t.id}">${l}: ${esc(t.symbol)} ${t.side} ${dateKey(t.entry_time)} (${sgn(t.r)}R)</a>` : '';
  body.innerHTML = `<div class="kpis">${kpi('Trades', n)}${kpi('Win rate', (wins / n * 100).toFixed(0) + '%')}${kpi('Total R', rs.length ? sgn(totR) + 'R' : '—', cls(totR))}${kpi('Avg R', rs.length ? sgn(totR / rs.length) + 'R' : '—', cls(totR))}${kpi('Account', sgn(pct) + '%', cls(pct))}${kpi('Plan followed', rated.length ? (followed / rated.length * 100).toFixed(0) + '%' : '—')}${kpi('Avg execution', avgSc != null ? avgSc.toFixed(1) + ' / 5' : '—')}${kpi('Over plan risk', over)}</div>
    ${ins.length ? `<ul class="insights">${ins.map(i => `<li>${i}</li>`).join('')}</ul>` : ''}
    <div class="revgrid">${revTable('Mistakes (most costly first)', mist, 'Mistake')}${revTable('Setup tags', tags, 'Tag')}${revTable('Sessions', sess, 'Session')}${revTable('Symbols', syms, 'Symbol')}</div>
    <p class="hint">${link(best, 'Best trade')}${best && worst ? ' &nbsp;·&nbsp; ' : ''}${link(worst, 'Worst trade')}</p>`;
  body.querySelectorAll('[data-open]').forEach(a => a.onclick = e => { e.preventDefault(); $('#revDlg').close(); openTrade(+a.dataset.open); });
}
$('#btnReview').onclick = async () => {
  try { REV.notes = await api('/api/reviews'); } catch { REV.notes = {}; }
  await loadSettings(); revSetLatest(); renderReview(); $('#revDlg').showModal();
};
document.querySelectorAll('#revMode button').forEach(b => b.onclick = () => {
  REV.mode = b.dataset.m; document.querySelectorAll('#revMode button').forEach(x => x.classList.toggle('on', x === b)); revSetLatest(); renderReview();
});
const revStep = k => { const s = REV.start; REV.start = REV.mode === 'W' ? addDays(s, 7 * k) : new Date(Date.UTC(s.getUTCFullYear(), s.getUTCMonth() + k, 1)); renderReview(); };
$('#revPrev').onclick = () => revStep(-1); $('#revNext').onclick = () => revStep(1);
$('#revSave').onclick = async () => {
  const R = revRange(), text = $('#revNotes').value;
  await putJson('/api/reviews', { key: R.key, text }); if (text.trim()) REV.notes[R.key] = text; else delete REV.notes[R.key];
  $('#revSaved').textContent = 'Saved ✓';
};
$('#revClose').onclick = () => $('#revDlg').close();

loadSettings();
