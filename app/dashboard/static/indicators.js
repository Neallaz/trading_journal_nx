/* Custom indicators: user scripts (JavaScript) executed in a sandboxed Web Worker on the candles shown in each chart.
 *
 * A script is the BODY of a function  (candles, ta, input) => result   where
 *   candles = { time, open, high, low, close, volume, hl2, hlc3, ohlc4 }   (arrays, one value per candle)
 *   ta      = helper functions (sma, ema, rma, wma, rsi, atr, tr, stdev, highest, lowest, change, crossover, crossunder, macd, bb, vwap)
 *   input   = values of the `// @input name = default` lines at the top of the script
 * and it returns   { overlay, plots, markers, hlines, boxes, bgcolor }   (see the template below).
 */
const CustomInd = (() => {
  const TEMPLATE = `// @name My EMA cross
// @input fast = 9
// @input slow = 21
// @input colorFast = #f2b84b
// @input colorSlow = #4c8dff

const f = ta.ema(candles.close, input.fast);
const s = ta.ema(candles.close, input.slow);
const markers = [];
for (let i = 1; i < candles.close.length; i++) {
  if (ta.crossover(f, s, i)) markers.push({ index: i, position: 'below', shape: 'arrowUp', color: '#26a69a', text: 'X' });
  if (ta.crossunder(f, s, i)) markers.push({ index: i, position: 'above', shape: 'arrowDown', color: '#ef5350', text: 'X' });
}
return {
  overlay: true,                       // true = on the price chart, false = in its own pane below
  plots: [
    { title: 'Fast', data: f, color: input.colorFast, width: 1.5 },
    { title: 'Slow', data: s, color: input.colorSlow, width: 1.5 },
  ],
  markers,                             // { index, position: 'above'|'below', shape: 'arrowUp'|'arrowDown'|'circle'|'square', color, text }
};
/* Other result fields:
   plots[i].type  : 'line' (default) | 'histogram' | 'area'
   hlines : [{ price: 70, color: '#ef5350' }]                      horizontal levels
   boxes  : [{ from: 10, to: 25, top: 4180, bottom: 4170, color: '#4c8dff', text: 'Zone' }]   price boxes (overlay only)
   bgcolor: [{ index: 12, color: 'rgba(76,141,255,0.15)' }]      candle background (overlay only)
   Values are arrays aligned with candles; use null where there is no value. */
`;

  const PRESETS = [
    { name: 'My EMA cross', code: TEMPLATE },
    { name: 'MACD', code: `// @name MACD
// @input fast = 12
// @input slow = 26
// @input signal = 9
const m = ta.macd(candles.close, input.fast, input.slow, input.signal);
return { overlay: false, plots: [
  { title: 'Hist', data: m.hist, type: 'histogram', color: '#8a95aa' },
  { title: 'MACD', data: m.macd, color: '#4c8dff' },
  { title: 'Signal', data: m.signal, color: '#f2b84b' } ] };
` },
    { name: 'Bollinger Bands', code: `// @name Bollinger Bands
// @input length = 20
// @input mult = 2
const b = ta.bb(candles.close, input.length, input.mult);
return { overlay: true, plots: [
  { title: 'Upper', data: b.upper, color: '#8a95aa' },
  { title: 'Basis', data: b.basis, color: '#f2b84b' },
  { title: 'Lower', data: b.lower, color: '#8a95aa' } ] };
` },
    { name: 'Inside bar marker', code: `// @name Inside bars
const m = [];
for (let i = 1; i < candles.high.length; i++)
  if (candles.high[i] < candles.high[i - 1] && candles.low[i] > candles.low[i - 1]) m.push({ index: i, position: 'above', shape: 'circle', color: '#ffd166', text: 'IB' });
return { overlay: true, markers: m };
` },
  ];

  /* ----- worker source (the helper library lives here so scripts can use it) ----- */
  const WORKER_SRC = `
const nul = n => new Array(n).fill(null);
const ta = {
  sma(a, n) { const o = nul(a.length); let s = 0, c = 0; for (let i = 0; i < a.length; i++) { if (a[i] != null) { s += a[i]; c++; } if (i >= n && a[i - n] != null) { s -= a[i - n]; c--; } if (i >= n - 1 && c === n) o[i] = s / n; } return o; },
  ema(a, n) { const o = nul(a.length), k = 2 / (n + 1); let prev = null, seed = [], j = 0; for (let i = 0; i < a.length; i++) { if (a[i] == null) continue; if (prev == null) { seed.push(a[i]); if (seed.length === n) { prev = seed.reduce((x, y) => x + y, 0) / n; o[i] = prev; } } else { prev = a[i] * k + prev * (1 - k); o[i] = prev; } } return o; },
  rma(a, n) { const o = nul(a.length); let prev = null, seed = []; for (let i = 0; i < a.length; i++) { if (a[i] == null) continue; if (prev == null) { seed.push(a[i]); if (seed.length === n) { prev = seed.reduce((x, y) => x + y, 0) / n; o[i] = prev; } } else { prev = (prev * (n - 1) + a[i]) / n; o[i] = prev; } } return o; },
  wma(a, n) { const o = nul(a.length), d = n * (n + 1) / 2; for (let i = n - 1; i < a.length; i++) { let s = 0, ok = true; for (let j = 0; j < n; j++) { const v = a[i - n + 1 + j]; if (v == null) { ok = false; break; } s += v * (j + 1); } if (ok) o[i] = s / d; } return o; },
  change(a, n = 1) { return a.map((v, i) => i >= n && v != null && a[i - n] != null ? v - a[i - n] : null); },
  stdev(a, n) { const o = nul(a.length); for (let i = n - 1; i < a.length; i++) { let s = 0, ok = true; for (let j = i - n + 1; j <= i; j++) { if (a[j] == null) { ok = false; break; } s += a[j]; } if (!ok) continue; const m = s / n; let q = 0; for (let j = i - n + 1; j <= i; j++) q += (a[j] - m) ** 2; o[i] = Math.sqrt(q / n); } return o; },
  highest(a, n) { const o = nul(a.length); for (let i = n - 1; i < a.length; i++) { let m = -Infinity; for (let j = i - n + 1; j <= i; j++) if (a[j] != null && a[j] > m) m = a[j]; o[i] = m === -Infinity ? null : m; } return o; },
  lowest(a, n) { const o = nul(a.length); for (let i = n - 1; i < a.length; i++) { let m = Infinity; for (let j = i - n + 1; j <= i; j++) if (a[j] != null && a[j] < m) m = a[j]; o[i] = m === Infinity ? null : m; } return o; },
  tr(C) { return C.high.map((h, i) => i === 0 ? h - C.low[i] : Math.max(h - C.low[i], Math.abs(h - C.close[i - 1]), Math.abs(C.low[i] - C.close[i - 1]))); },
  atr(C, n = 14) { return ta.rma(ta.tr(C), n); },
  rsi(a, n = 14) { const up = a.map((v, i) => i ? Math.max(0, v - a[i - 1]) : null), dn = a.map((v, i) => i ? Math.max(0, a[i - 1] - v) : null); const u = ta.rma(up, n), d = ta.rma(dn, n); return u.map((x, i) => x == null || d[i] == null ? null : d[i] === 0 ? 100 : 100 - 100 / (1 + x / d[i])); },
  crossover(a, b, i) { return i > 0 && a[i] != null && b[i] != null && a[i - 1] != null && b[i - 1] != null && a[i] > b[i] && a[i - 1] <= b[i - 1]; },
  crossunder(a, b, i) { return i > 0 && a[i] != null && b[i] != null && a[i - 1] != null && b[i - 1] != null && a[i] < b[i] && a[i - 1] >= b[i - 1]; },
  macd(a, f = 12, s = 26, g = 9) { const ef = ta.ema(a, f), es = ta.ema(a, s), m = ef.map((v, i) => v != null && es[i] != null ? v - es[i] : null), sg = ta.ema(m, g); return { macd: m, signal: sg, hist: m.map((v, i) => v != null && sg[i] != null ? v - sg[i] : null) }; },
  bb(a, n = 20, k = 2) { const b = ta.sma(a, n), sd = ta.stdev(a, n); return { basis: b, upper: b.map((v, i) => v == null ? null : v + k * sd[i]), lower: b.map((v, i) => v == null ? null : v - k * sd[i]) }; },
  vwap(C) { let pv = 0, vv = 0, day = null; return C.close.map((c, i) => { const d = Math.floor((C.time[i] - 17 * 3600) / 86400); if (d !== day) { day = d; pv = vv = 0; } const v = C.volume[i] || 1; pv += C.hlc3[i] * v; vv += v; return pv / vv; }); },
};
onmessage = e => {
  const { code, candles, input } = e.data;
  try {
    const C = candles; C.hl2 = C.high.map((h, i) => (h + C.low[i]) / 2); C.hlc3 = C.high.map((h, i) => (h + C.low[i] + C.close[i]) / 3); C.ohlc4 = C.high.map((h, i) => (C.open[i] + h + C.low[i] + C.close[i]) / 4);
    const fn = new Function('candles', 'ta', 'input', '"use strict";' + code);
    const r = fn(C, ta, input) || {};
    postMessage({ ok: true, result: JSON.parse(JSON.stringify(r, (k, v) => typeof v === 'number' && !isFinite(v) ? null : v)) });
  } catch (err) { postMessage({ ok: false, error: (err && err.message) || String(err) }); }
};`;
  const workerUrl = URL.createObjectURL(new Blob([WORKER_SRC], { type: 'text/javascript' }));

  function runScript(code, candles, input, timeoutMs = 4000) {
    return new Promise(resolve => {
      let w; try { w = new Worker(workerUrl); } catch (e) { resolve({ ok: false, error: 'Web Worker unavailable: ' + e.message }); return; }
      const timer = setTimeout(() => { w.terminate(); resolve({ ok: false, error: `Script took longer than ${timeoutMs / 1000}s and was stopped (infinite loop?)` }); }, timeoutMs);
      w.onmessage = e => { clearTimeout(timer); w.terminate(); resolve(e.data); };
      w.onerror = e => { clearTimeout(timer); w.terminate(); resolve({ ok: false, error: e.message || 'Script error' }); };
      w.postMessage({ code, candles, input });
    });
  }

  /* ----- metadata parsed from comment lines ----- */
  const parseMeta = code => {
    const name = (code.match(/^\s*\/\/\s*@name\s+(.+)$/m) || [])[1];
    const inputs = [];
    for (const m of code.matchAll(/^\s*\/\/\s*@input\s+(\w+)\s*=\s*(.+?)\s*$/gm)) {
      const raw = m[2]; const num = raw !== '' && !isNaN(+raw);
      inputs.push({ key: m[1], def: num ? +raw : raw === 'true' ? true : raw === 'false' ? false : raw.replace(/^["']|["']$/g, '') });
    }
    return { name: name ? name.trim() : '', inputs };
  };
  const inputValues = ind => {
    const meta = parseMeta(ind.code), out = {};
    for (const i of meta.inputs) { const v = (ind.params || {})[i.key]; out[i.key] = v === undefined ? i.def : (typeof i.def === 'number' ? (isNaN(+v) ? i.def : +v) : v); }
    return out;
  };

  /* ----- state ----- */
  let LIST = [];
  const palette = ['#f2b84b', '#4c8dff', '#b388ff', '#ff7aa2', '#7ddc9a', '#4dd0e1'];
  const get = () => LIST;
  async function load() {
    try { LIST = (await (await fetch('/api/indicators')).json()).items || []; } catch { LIST = []; }
    return LIST;
  }
  async function save() {
    await fetch('/api/indicators', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ items: LIST }) });
  }

  /* ----- rendering on a chart panel ----- */
  function clear(p) {
    (p.cExtra || []).forEach(x => { try { x.chart.removeSeries(x.s); } catch {} }); p.cExtra = [];
    if (p.cSubs) for (const s of p.cSubs) { try { p.chart.timeScale().unsubscribeVisibleLogicalRangeChange(s.f1); s.chart.remove(); s.div.remove(); } catch {} } p.cSubs = [];
    p.cErrors = [];
    p.prim && p.prim.setCustom([], []);
  }
  const mkSub = (p, title) => {
    const div = document.createElement('div'); div.className = 'chart sub custom-sub'; p.card.appendChild(div);
    const lab = document.createElement('span'); lab.className = 'sublabel'; lab.textContent = title; div.appendChild(lab);
    const dark = !matchMedia('(prefers-color-scheme: light)').matches;
    const sc = LightweightCharts.createChart(div, { autoSize: true, layout: { background: { color: dark ? '#171c26' : '#ffffff' }, textColor: dark ? '#aab3c5' : '#445' },
      grid: { vertLines: { color: dark ? '#222a3a' : '#eef1f6' }, horzLines: { color: dark ? '#222a3a' : '#eef1f6' } },
      timeScale: { visible: false, borderColor: '#2a3345' }, rightPriceScale: { borderColor: '#2a3345', minimumWidth: 70 }, localization: { locale: 'en-US' } });
    p.chart.applyOptions({ rightPriceScale: { minimumWidth: 70 } });
    const f1 = r => r && sc.timeScale().setVisibleLogicalRange(r), f2 = r => r && p.chart.timeScale().setVisibleLogicalRange(r);
    p.chart.timeScale().subscribeVisibleLogicalRangeChange(f1); sc.timeScale().subscribeVisibleLogicalRangeChange(f2);
    const sub = { chart: sc, div, f1, f2 };
    requestAnimationFrame(() => { const r = p.chart.timeScale().getVisibleLogicalRange(); if (r) sc.timeScale().setVisibleLogicalRange(r); });
    return sub;
  };

  async function render(p, d, S, tok) {
    clear(p);
    const active = LIST.filter(i => i.visible !== false);
    if (!active.length || !d.candles || !d.candles.length) return;
    const cs = d.candles, vol = new Map((d.volume || []).map(v => [v.time, v.value]));
    const candles = { time: cs.map(c => c.time), open: cs.map(c => c.open), high: cs.map(c => c.high), low: cs.map(c => c.low), close: cs.map(c => c.close), volume: cs.map(c => vol.get(c.time) || 0) };
    const T = i => cs[i] ? S(cs[i].time) : null;
    const markers = [], boxes = [], bgs = [];
    let ci = 0;
    for (const ind of active) {
      const r = await runScript(ind.code, candles, inputValues(ind));
      if (tok !== undefined && p.tok !== tok) return;
      if (!r.ok) { p.cErrors.push(`${ind.name}: ${r.error}`); continue; }
      const res = r.result || {}, overlay = res.overlay !== false;
      let sub = null; const target = () => overlay ? p.chart : (sub ||= mkSub(p, ind.name), sub && sub.chart);
      for (const pl of res.plots || []) {
        if (!Array.isArray(pl.data)) continue;
        const color = pl.color || palette[ci++ % palette.length], type = pl.type || 'line', ch = target();
        let s;
        const opts = { priceLineVisible: false, lastValueVisible: !overlay, title: pl.title || '', crosshairMarkerVisible: false };
        if (type === 'histogram') s = ch.addHistogramSeries({ ...opts, color });
        else if (type === 'area') s = ch.addAreaSeries({ ...opts, lineColor: color, topColor: color + '55', bottomColor: color + '05', lineWidth: pl.width || 1.5 });
        else s = ch.addLineSeries({ ...opts, color, lineWidth: pl.width || 1.5 });
        const pts = []; pl.data.forEach((v, i) => { if (v != null && T(i) != null) pts.push({ time: T(i), value: v, ...(type === 'histogram' && pl.colors && pl.colors[i] ? { color: pl.colors[i] } : {}) }); });
        s.setData(pts); p.cExtra.push({ chart: ch, s });
        for (const h of res.hlines || []) if (!overlay) s.createPriceLine({ price: h.price, color: h.color || '#8a95aa88', lineWidth: 1, lineStyle: 2, axisLabelVisible: false });
      }
      if (overlay) {
        for (const h of res.hlines || []) p.lines.push(p.candles.createPriceLine({ price: h.price, color: h.color || '#8a95aa', lineWidth: 1, lineStyle: 2, axisLabelVisible: true, title: h.title || '' }));
        for (const m of res.markers || []) if (T(m.index) != null) markers.push({ time: T(m.index), position: m.position === 'below' ? 'belowBar' : 'aboveBar', shape: m.shape || 'circle', color: m.color || '#ffd166', text: m.text || '' });
        for (const b of res.boxes || []) if (T(b.from) != null) boxes.push({ t1: T(b.from), t2: T(Math.min(b.to ?? cs.length - 1, cs.length - 1)), top: b.top, bottom: b.bottom, color: b.color || '#4c8dff', text: b.text || '' });
        for (const g of res.bgcolor || []) if (T(g.index) != null) bgs.push({ t: T(g.index), color: g.color || 'rgba(76,141,255,0.15)' });
      }
      if (sub) p.cSubs.push(sub);
    }
    p.prim.setCustom(boxes, bgs);
    if (markers.length) {                       // merged with the swing markers already set by the analysis
      const prev = p.baseMarkers || [];
      p.candles.setMarkers([...prev, ...markers].sort((a, b) => a.time - b.time));
    }
  }

  return { TEMPLATE, PRESETS, load, save, get, render, clear, runScript, parseMeta, inputValues,
           set list(v) { LIST = v; }, get list() { return LIST; } };
})();
