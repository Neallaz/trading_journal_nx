/* Journal images: add (button, paste, drag-and-drop), view in a lightbox, delete. Files live on the server in DATA_DIR/attachments/<trade id>/. */
(function () {
  const box = document.getElementById('attach'), list = document.getElementById('attList'), msg = document.getElementById('attMsg'), input = document.getElementById('attFile');
  if (!box) return;
  const esc = s => String(s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const tid = () => (typeof CUR !== 'undefined' && CUR) ? CUR.id : null;
  const say = (t, bad) => { msg.textContent = t || ''; msg.style.color = bad ? 'var(--red)' : ''; };

  async function load() {
    const id = tid(); list.innerHTML = ''; say('');
    if (!id) return;
    try {
      const r = await fetch(`/api/trades/${id}/attachments`); const j = await r.json();
      if (tid() !== id) return;                                   // user switched trade meanwhile
      list.innerHTML = (j.items || []).map(a => `<div class="att" data-id="${a.id}"><img loading="lazy" src="${a.url}" alt="${esc(a.name)}" title="${esc(a.name)}"><button type="button" title="Delete image" aria-label="Delete image">✕</button></div>`).join('');
    } catch (e) { say('Could not load images: ' + e.message, true); }
  }

  async function upload(files) {
    const id = tid(); if (!id) return;
    const imgs = [...files].filter(f => f.type.startsWith('image/'));
    if (!imgs.length) { say('Only image files can be added.', true); return; }
    let n = 0;
    for (const f of imgs) {
      say(`Uploading ${++n} of ${imgs.length}...`);
      try {
        const r = await fetch(`/api/trades/${id}/attachments?name=${encodeURIComponent(f.name || 'pasted image')}`, { method: 'POST', body: f });
        if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
      } catch (e) { say(`${f.name || 'image'}: ${e.message}`, true); await load(); return; }
    }
    await load(); say(`${imgs.length} image${imgs.length > 1 ? 's' : ''} added.`);
  }

  const pick = document.getElementById('attPick'); if (pick) pick.onclick = () => input.click();
  input.onchange = () => { upload(input.files); input.value = ''; };
  box.addEventListener('dragover', e => { e.preventDefault(); box.classList.add('drop'); });
  box.addEventListener('dragleave', () => box.classList.remove('drop'));
  box.addEventListener('drop', e => { e.preventDefault(); box.classList.remove('drop'); upload(e.dataTransfer.files); });
  document.addEventListener('paste', e => {                        // Ctrl+V of a screenshot anywhere while a trade is open
    const detail = document.getElementById('detail');
    if (!detail || detail.hidden || document.querySelector('dialog[open]')) return;
    const files = [...(e.clipboardData?.files || [])].filter(f => f.type.startsWith('image/'));
    if (files.length) { e.preventDefault(); upload(files); }
  });

  let dlg;
  function view(src, name) {
    if (!dlg) {
      dlg = document.createElement('dialog'); dlg.id = 'imgDlg';
      dlg.innerHTML = '<div class="bar"><span></span><button type="button">Close</button></div><img alt="">';
      dlg.onclick = e => { if (e.target === dlg || e.target.tagName === 'BUTTON') dlg.close(); };
      document.body.appendChild(dlg);
    }
    dlg.querySelector('img').src = src; dlg.querySelector('span').textContent = name; dlg.showModal();
  }
  list.addEventListener('click', async e => {
    const card = e.target.closest('.att'); if (!card) return;
    if (e.target.tagName === 'BUTTON') {
      if (!confirm('Delete this image?')) return;
      const r = await fetch(`/api/trades/${tid()}/attachments/${card.dataset.id}`, { method: 'DELETE' });
      if (r.ok) card.remove(); else say('Could not delete the image.', true);
    } else if (e.target.tagName === 'IMG') view(e.target.src, e.target.alt);
  });

  const orig = window.openTrade;                                    // reload the images whenever another trade is opened
  if (typeof orig === 'function') window.openTrade = async function (id) { const r = await orig.apply(this, arguments); load(); return r; };
})();
