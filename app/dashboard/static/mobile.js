/* Phone / tablet app shell: bottom tab bar, trade-list drawer, "More" sheet, one chart at a time, install prompt.
   Loaded last; does nothing on wide screens (CSS hides all of this above 860px). */
(function () {
  const $ = s => document.querySelector(s), body = document.body;
  const narrow = () => matchMedia('(max-width:860px)').matches;
  const scrim = $('#scrim'), tabs = [...document.querySelectorAll('#tabbar [data-tab]')];

  const setDrawer = on => { body.classList.toggle('drawer-open', on); setTab(on ? 'trades' : currentTab); };
  const setSheet = on => { body.classList.toggle('sheet-open', on); if (on) body.classList.remove('drawer-open'); setTab(on ? 'more' : currentTab); };
  let currentTab = 'charts';
  function setTab(t) { tabs.forEach(b => b.classList.toggle('on', b.dataset.tab === t)); }
  function closeAll() { body.classList.remove('drawer-open', 'sheet-open'); setTab(currentTab); }

  scrim.onclick = closeAll;
  $('#drawerClose').onclick = closeAll;
  document.addEventListener('keydown', e => { if (e.key === 'Escape') closeAll(); });
  $('#sidebar').addEventListener('click', e => { if (narrow() && e.target.closest('.trade-item')) { currentTab = 'charts'; closeAll(); scrollTo({ top: 0 }); } });
  matchMedia('(min-width:861px)').addEventListener('change', e => { if (e.matches) closeAll(); });

  tabs.forEach(b => b.onclick = () => {
    const t = b.dataTab = b.dataset.tab;
    if (t === 'trades') return setDrawer(!body.classList.contains('drawer-open'));
    if (t === 'more') return setSheet(!body.classList.contains('sheet-open'));
    closeAll();
    if (t === 'stats') return $('#btnPerf').click();
    currentTab = t;
    const target = t === 'charts' ? ($('#mTfBar') || $('#charts')) : $('#journalForm');
    if ($('#detail').hidden) return setDrawer(true);       // nothing selected yet: pick a trade first
    setTab(t);
    target.scrollIntoView({ behavior: 'smooth', block: 'start' });
  });

  document.querySelectorAll('#moreSheet [data-go]').forEach(b => b.onclick = () => { closeAll(); setTimeout(() => $('#' + b.dataset.go).click(), 120); });

  // ---- one chart at a time (segmented control built from the chart cards)
  const charts = $('#charts'); let activeLabel = null;
  function buildSeg() {
    let bar = $('#mTfBar');
    const cards = [...charts.querySelectorAll('.chart-card')];
    if (!cards.length) { if (bar) bar.remove(); return; }
    const labels = cards.map(c => c.querySelector('.tfname').textContent.trim());
    if (!labels.includes(activeLabel)) activeLabel = labels.includes('1H') ? '1H' : labels[0];
    if (!bar) { bar = document.createElement('div'); bar.id = 'mTfBar'; charts.parentNode.insertBefore(bar, charts); }
    if (bar.dataset.k !== labels.join()) {
      bar.dataset.k = labels.join();
      bar.innerHTML = labels.map(l => `<button type="button" data-l="${l}">${l}</button>`).join('');
      bar.onclick = e => { const b = e.target.closest('button'); if (b) { activeLabel = b.dataset.l; apply(); } };
    }
    apply();
  }
  function apply() {
    const bar = $('#mTfBar'); if (!bar) return;
    bar.querySelectorAll('button').forEach(b => b.classList.toggle('on', b.dataset.l === activeLabel));
    charts.querySelectorAll('.chart-card').forEach(c => {
      const off = c.querySelector('.tfname').textContent.trim() !== activeLabel;
      if (c.classList.contains('m-off') !== off) c.classList.toggle('m-off', off);
    });
    window.dispatchEvent(new Event('resize'));              // let lightweight-charts re-measure the newly shown chart
  }
  new MutationObserver(() => { if (narrow()) buildSeg(); }).observe(charts, { childList: true });
  matchMedia('(max-width:860px)').addEventListener('change', e => {
    if (e.matches) buildSeg(); else charts.querySelectorAll('.m-off').forEach(c => c.classList.remove('m-off'));
  });
  if (narrow()) buildSeg();

  // first visit with nothing selected: open the list
  window.addEventListener('load', () => setTimeout(() => {
    if (narrow() && !$('#empty').hidden && document.querySelector('.trade-item')) setDrawer(true);
  }, 400));
  setTab('charts');

  // ---- install as an app
  const ib = $('#installBtn'), hint = $('#installHint'); let deferred = null;
  const standalone = matchMedia('(display-mode:standalone)').matches || navigator.standalone;
  window.addEventListener('beforeinstallprompt', e => { e.preventDefault(); deferred = e; ib.hidden = false; });
  ib.onclick = async () => { if (deferred) { deferred.prompt(); deferred = null; ib.hidden = true; } };
  window.addEventListener('appinstalled', () => { ib.hidden = true; hint.hidden = true; });
  if (!standalone) {
    hint.hidden = false;
    hint.textContent = window.isSecureContext
      ? (/iPhone|iPad/.test(navigator.userAgent) ? 'To install: tap Share, then "Add to Home Screen".' : 'To install: browser menu, then "Install app" / "Add to Home screen".')
      : 'Installing as a full-screen app needs an HTTPS address (see README, "Using it on your phone"). Over plain http this page works as a normal website.';
  }
  if ('serviceWorker' in navigator && window.isSecureContext) navigator.serviceWorker.register('/sw.js').catch(() => {});
})();
