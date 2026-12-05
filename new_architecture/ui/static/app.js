/* Elsinore desk.
   Invoices wait in the inbox; each one is run by the server (POST /api/jobs) and its progress arrives as
   Server-Sent Events. Every event type has one handler below that updates the page, the desk and the ledger. */
(() => {
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => [...r.querySelectorAll(s)];
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
  const motion = !matchMedia('(prefers-reduced-motion: reduce)').matches;
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  const PACE = { fast: .3, normal: 1, presenter: 1.8 };
  let INSTANT = false;   // true while a stored run is re-opened: no animation, no pacing
  const pace = () => INSTANT ? 0 : (PACE[$('#pace').value] || 1);

  const FIELDS = [ // key, label, wide
    ['issuer.name', 'Vendor', true], ['issuer.uid', 'UID'], ['number', 'Invoice number'],
    ['issuer.address.street', 'Street'], ['issuer.address.house_number', 'House no.'],
    ['issuer.address.zip', 'ZIP'], ['issuer.address.city', 'City'], ['issuer.address.country', 'Country'],
    ['issued_on', 'Issued'], ['due_on', 'Due'], ['currency', 'Currency'], ['subtotal', 'Subtotal'],
    ['vat', 'VAT'], ['total', 'Total'], ['payment.iban', 'IBAN', true], ['payment.reference', 'Reference', true],
    ['recipient', 'Billed to', true],
  ];
  const LABEL = Object.fromEntries(FIELDS.map(f => [f[0], f[1]]));
  const STAGE_CARD = { ingest: 'Reading', extract: 'Apertus', audit: 'Checking', classify: 'TabPFN', decide: 'Deciding' };

  // ================================================================ state
  let S;
  const fresh = () => ({ pages: new Map(), fields: {}, status: {}, boxes: [], checks: [], checkById: {}, calls: new Map(),
    expl: null, truth: null, ext: null, words: 0, engine: '', t0: performance.now(), logN: 0, sel: null });
  S = fresh();
  let queue = [], busy = false, cards = {}, zoom = 1, es = null;
  const WS = { invoices: [], counts: {}, tab: 'mail', editing: false, intake: {}, pending: 0, poll: null, q: '', rows: [],
    view: 'split', pane: 'summary', sort: { k: 'updated_at', dir: -1 }, page: 0 };
  const STATUS = { needs_review: 'To review', approved: 'Approved', rejected: 'Stopped', paid: 'Paid', queued: 'Queued', error: 'Error' };
  const TAB_STATUS = { review: 'needs_review', approved: 'approved', paid: 'paid', rejected: 'rejected' };
  const fmtDate = s => { if (!s) return ''; const d = new Date(String(s).slice(0, 10) + 'T00:00:00'); return isNaN(d) ? String(s).slice(0, 10) : d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' }); };
  const routeLabel = r => !r ? '' : /misread\[/.test(r) ? 'Possible misread' : /ood\[/.test(r) ? 'Unlike training data' : /hard-rule\+tabpfn/.test(r) ? 'Rule + TabPFN' : /hard-rule/.test(r) ? 'Hard rule' : /low-risk|high-risk/.test(r) ? 'TabPFN' : /adjudic/.test(r) ? 'Apertus judge' : r;
  const cap1 = s => s ? String(s).charAt(0).toUpperCase() + String(s).slice(1) : '';
  const invTitle = (num, vendor) => num ? (/^[A-Za-z]/.test(num) ? String(num) : 'No. ' + num) : (vendor || 'Invoice');

  // ================================================================ detail header
  function head(o) {
    if (o.title !== undefined) $('#dTitle').textContent = o.title;
    if (o.sub !== undefined) $('#dSub').textContent = o.sub;
    if (o.pill !== undefined) {
      const p = $('#dPill');
      p.hidden = !o.pill; p.textContent = o.pill || ''; p.className = 'pill ' + (o.cls || '');
    }
  }
  function showPane(p) {
    WS.pane = p;
    $$('.dtabs [data-pane]').forEach(b => b.setAttribute('aria-selected', String(b.dataset.pane === p)));
    $$('.pane').forEach(s => { s.hidden = s.dataset.pane !== p; });
  }

  // ================================================================ inbox, queue, stats
  function addCard(key, who, meta, title) {
    if (cards[key]) return cards[key];
    const b = document.createElement('button');
    b.className = 'card arrive';
    b.dataset.id = key;
    b.innerHTML = `<span class="ctop"><span class="st">New</span><span class="date">${esc(fmtDate(new Date().toISOString()))}</span></span><span class="who">${esc(who)}</span><span class="meta">${esc(meta)}</span>`;
    if (title) b.title = title;
    b.addEventListener('click', () => { const it = b._item; if (it) { enqueue(it, true); } });
    $('.empty-list', $('#inbox'))?.remove();
    $('#inbox').appendChild(b);
    cards[key] = b;
    $('#tMailN').textContent = String(Object.keys(cards).length);
    return b;
  }
  function setCard(key, cls, st, who, meta) {
    const c = cards[key]; if (!c) return;
    c.className = 'card ' + cls; $('.st', c).textContent = st;
    if (who) $('.who', c).textContent = who;
    if (meta) $('.meta', c).textContent = meta;
  }
  function enqueue(item, front) {
    if (front) queue.unshift(item); else queue.push(item);
    stats(); drain();
  }
  async function drain() {
    if (busy) return;
    busy = true; $('#go').disabled = true;
    while (queue.length) { const it = queue.shift(); stats(); await process(it); }
    busy = false; $('#go').disabled = false; goLabel();
    stats();
  }
  function goLabel() { $('#go').innerHTML = `${icon('mail')}Open sample mail`; }
  function stats() {
    const c = WS.counts || {};
    const appr = WS.invoices.filter(r => r.status === 'approved');
    const sum = {};
    appr.forEach(r => { if (r.amount != null) sum[r.currency || 'CHF'] = (sum[r.currency || 'CHF'] || 0) + r.amount; });
    const amt = Object.entries(sum).map(([k, v]) => `${k} ${Math.round(v).toLocaleString('de-CH')}`).join(' + ');
    $('#headSub').textContent = WS.total
      ? `${c.needs_review || 0} to review · ${appr.length} approved${amt ? ` (${amt})` : ''} · ${c.rejected || 0} stopped`
      : 'Accounts payable';
    const n = v => v ? String(v) : '';
    $('#navReviewN').textContent = n(c.needs_review); $('#tReviewN').textContent = n(c.needs_review);
    $('#tApprovedN').textContent = n(c.approved); $('#tPaidN').textContent = n(c.paid); $('#tRejectedN').textContent = n(c.rejected);
    $('#tAllN').textContent = n(WS.total); $('#tMailN').textContent = n(Object.keys(cards).length);
  }
  function markActive(id) {
    $$('.card').forEach(c => c.classList.toggle('active', c.dataset.id === id));
  }

  // ================================================================ one invoice
  async function process(item) {
    if (WS.view !== 'split') switchView('split');
    resetDesk();
    S.item = item;
    $('#empty').hidden = true;
    markActive(item.key);
    setCard(item.key, 'busy active', 'Reading');
    const known = WS.invoices.find(r => r.id === (item.id || item.key));
    head({ title: known ? invTitle(known.number, known.vendor) : cards[item.key] ? $('.who', cards[item.key]).textContent : 'Invoice',
      sub: known ? `${known.vendor || ''} · ${known.id}` : item.id || item.file?.name || '', pill: item.jobId ? 'Re-checking' : 'Processing', cls: 's-busy' });
    cards[item.key]?.scrollIntoView({ block: 'nearest', behavior: motion ? 'smooth' : 'auto' });
    let jobId = item.jobId;
    if (!jobId) {
      const fd = new FormData();
      fd.append('pace', $('#pace').value);
      if (item.file) fd.append('file', item.file); else fd.append('doc_id', item.id);
      try {
        const r = await fetch('/api/jobs', { method: 'POST', body: fd });
        const j = await r.json();
        if (!r.ok) throw new Error(j.detail || j.error || `HTTP ${r.status}`);
        jobId = j.job_id; item.id = j.doc_id; S.item = item;
      } catch (e) {
        status(String(e.message || e).includes('fetch') ? 'Server unreachable: start it with python -m ui.server' : 'Error: ' + e.message, true);
        setCard(item.key, '', 'error'); return;
      }
    }
    await follow(jobId);
    await refreshWorkspace();
    if (!item.jobId && queue.length) await sleep(pace() * 2200);
  }
  function follow(jobId) {
    return new Promise(resolve => {
      es = new EventSource(`/api/jobs/${jobId}/events`);
      es.onmessage = m => { let e; try { e = JSON.parse(m.data); } catch { return; } handle(e); };
      es.addEventListener('end', () => { es.close(); resolve(); });
      es.onerror = () => { if (es.readyState === 2) resolve(); };
    });
  }

  // ================================================================ workspace: stored invoices, review, ledger
  async function refreshWorkspace() {
    try {
      const d = await (await fetch('/api/invoices?limit=400')).json();
      WS.invoices = d.invoices; WS.counts = d.counts; WS.total = d.total;
    } catch { return; }
    stats(); renderViews();
  }
  function renderViews() {
    renderQueue();
    if (WS.view === 'table') renderTable();
    if (WS.view === 'board') renderBoard();
  }
  function setTab(tab) {
    WS.tab = tab; WS.page = 0;
    $$('.tabsrow [data-tab]').forEach(b => b.setAttribute('aria-selected', String(b.dataset.tab === tab)));
    $('#inbox').hidden = tab !== 'mail'; $('#queue').hidden = tab === 'mail';
    renderViews();
  }
  function switchView(v) {
    WS.view = v; WS.page = 0;
    if (v !== 'split' && WS.tab === 'mail') { WS.tab = 'all'; $$('.tabsrow [data-tab]').forEach(b => b.setAttribute('aria-selected', String(b.dataset.tab === 'all'))); $('#inbox').hidden = true; $('#queue').hidden = false; }
    localStorage.setItem('elsinore.view', v);
    $$('.seg [data-v]').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.v === v)));
    $('#splitView').hidden = v !== 'split'; $('#tableView').hidden = v !== 'table'; $('#boardView').hidden = v !== 'board';
    $('.tabsrow .utabs').hidden = v === 'board';
    renderViews();
  }
  const amountOf = r => r.amount != null ? money(r.amount, r.currency) : '';
  const whyOf = r => r.failed?.length ? cap1(r.failed.map(c => FAILTXT[c] || c).join('; ')) : (r.flags?.length ? 'Flag: ' + r.flags.map(c => FAILTXT[c] || c).join('; ') : r.machine_decision ? 'All checks passed' : '');
  const matches = r => { const ql = WS.q.toLowerCase(); return !ql || `${r.vendor || ''} ${r.id} ${r.number || ''} ${r.filename || ''} ${r.iban || ''}`.toLowerCase().includes(ql); };
  const isRunning = r => WS.intake[r.id] === 'running' || (S.item?.id === r.id && busy);
  function filtered() {
    const st = TAB_STATUS[WS.tab];
    return WS.invoices.filter(r => (!st || r.status === st) && matches(r));
  }
  function renderQueue() {
    if (WS.tab === 'mail') { WS.rows = WS.invoices.filter(r => r.machine_decision); return; }
    const rows = filtered();
    WS.rows = rows;
    const box = $('#queue');
    if (!rows.length) {
      const msg = WS.q ? ['No match', `Nothing in this list matches “${WS.q}”.`]
        : { review: ['Nothing waits for review', 'Invoices the machine is unsure about, flagged ones and amounts above the approval limit land here.'],
            approved: ['Nothing approved and unpaid', 'Approved invoices wait here until they are marked paid.'],
            paid: ['No payment recorded', 'Mark an approved invoice paid to see it here.'],
            rejected: ['Nothing stopped', 'Invoices that fail a hard rule or score high risk land here.'] }[WS.tab] || ['No invoice yet', 'Open the sample mail or upload PDFs.'];
      box.innerHTML = `<div class="empty-list"><b>${esc(msg[0])}</b>${esc(msg[1])}</div>`;
      return;
    }
    box.innerHTML = rows.map(r => {
      const running = isRunning(r);
      const st = running ? 'Reading' : STATUS[r.status] || r.status;
      const why = r.status === 'queued' ? (r.filename || 'In the queue') : cap1(r.status_reason);
      return `<button class="card ws s-${running ? 'busy' : r.status}${S.item?.id === r.id ? ' active' : ''}" data-id="${esc(r.id)}" title="${esc(r.id)}">
        <span class="ctop"><span class="st">${esc(st)}</span><span class="date">${esc(fmtDate(r.issued_on || r.created_at))}</span></span>
        <span class="who">${esc(r.vendor || r.filename || r.id)}</span>
        <span class="meta">${r.number ? `<span>${icon('hash')}${esc(r.number)}</span>` : ''}${r.amount != null ? `<span>${icon('money')}${esc(amountOf(r))}</span>` : ''}${why ? `<span class="why">${esc(why)}</span>` : ''}</span></button>`;
    }).join('');
    $$('.card.ws', box).forEach(b => b.addEventListener('click', () => openStored(b.dataset.id)));
  }

  // ---------------------------------------------------------------- table view
  const COLS = [ // key, label, sortable, numeric
    ['vendor', 'Invoice', true], ['amount', 'Amount', true, true], ['issued_on', 'Issued', true], ['due_on', 'Due', true],
    ['machine_decision', 'Machine', true], ['status', 'Status', true], ['why', 'Reason'], ['p', 'P(not pay)', true, true], ['act', ''],
  ];
  const PER = 15;
  function renderTable() {
    const { k, dir } = WS.sort;
    const rows = filtered().sort((a, b) => {
      const x = a[k] ?? '', y = b[k] ?? '';
      return (typeof x === 'number' && typeof y === 'number' ? x - y : String(x).localeCompare(String(y))) * dir;
    });
    const pages = Math.max(1, Math.ceil(rows.length / PER));
    WS.page = Math.min(WS.page, pages - 1);
    const show = rows.slice(WS.page * PER, WS.page * PER + PER);
    $('#tCount').textContent = rows.length ? `Showing ${WS.page * PER + 1}–${WS.page * PER + show.length} of ${rows.length}` : '';
    $('#ledger').tHead.innerHTML = `<tr>${COLS.map(([key, label, sortable, num]) => `<th class="${num ? 'n' : ''}">${sortable
      ? `<button data-sort="${key}" class="${k === key ? 'on' : ''}" aria-label="Sort by ${esc(label)}">${esc(label)}${icon('sort')}</button>` : esc(label)}</th>`).join('')}</tr>`;
    $('#ledger').tBodies[0].innerHTML = show.length ? show.map(r => {
      const running = isRunning(r);
      const dec = r.machine_decision;
      return `<tr data-id="${esc(r.id)}" title="${esc(r.id)}">
        <td><b>${esc(r.vendor || r.filename || r.id)}</b><span class="t2">${esc(r.number ? 'No. ' + r.number : r.id)}</span></td>
        <td class="n">${esc(amountOf(r)) || '—'}</td><td>${esc(fmtDate(r.issued_on)) || '—'}</td><td>${esc(fmtDate(r.due_on)) || '—'}</td>
        <td>${dec ? `<span class="dec ${dec}">${icon(dec === 'pay' ? 'check' : 'x')}${dec === 'pay' ? 'Pay' : 'Not pay'}</span>` : '—'}</td>
        <td><span class="pill s-${running ? 'busy' : r.status}">${esc(running ? 'Reading' : STATUS[r.status] || r.status)}</span>${r.status_by && r.status_by !== 'system' ? `<span class="by">by ${esc(r.status_by)}</span>` : ''}</td>
        <td class="why">${esc(whyOf(r))}</td><td class="n">${fmtP(r.p)}</td>
        <td>${dec ? `<a class="ib0" href="/audit/${esc(r.id)}" target="_blank" rel="noopener" aria-label="Audit report" title="Audit report">${icon('external')}</a>` : ''}</td></tr>`;
    }).join('') : `<tr class="none"><td colspan="${COLS.length}">${WS.q ? `Nothing matches “${esc(WS.q)}”.` : 'No invoice in this list yet.'}</td></tr>`;
    $$('#ledger tbody tr[data-id]').forEach(tr => tr.addEventListener('click', ev => { if (ev.target.closest('a')) return; openStored(tr.dataset.id); }));
    $$('#ledger [data-sort]').forEach(b => b.addEventListener('click', () => {
      const key = b.dataset.sort;
      WS.sort = { k: key, dir: WS.sort.k === key ? -WS.sort.dir : (['amount', 'p', 'issued_on', 'due_on'].includes(key) ? -1 : 1) };
      renderTable();
    }));
    const pg = $('#pager');
    if (pages < 2) { pg.innerHTML = ''; return; }
    const nums = [...Array(pages).keys()].filter(i => i < 2 || i > pages - 3 || Math.abs(i - WS.page) < 2);
    let last = -1, html = `<button class="nb" data-pg="${WS.page - 1}" ${WS.page ? '' : 'disabled'} aria-label="Previous page">${icon('left')}</button>`;
    for (const i of nums) { if (i - last > 1) html += '<span class="note">…</span>'; html += `<button data-pg="${i}" aria-current="${i === WS.page}">${i + 1}</button>`; last = i; }
    pg.innerHTML = html + `<button class="nb" data-pg="${WS.page + 1}" ${WS.page < pages - 1 ? '' : 'disabled'} aria-label="Next page">${icon('right')}</button>`;
    $$('[data-pg]', pg).forEach(b => b.addEventListener('click', () => { WS.page = +b.dataset.pg; renderTable(); }));
  }

  // ---------------------------------------------------------------- board view
  const BOARD = [['busy', 'Processing', 'scan'], ['needs_review', 'To review', 'review'], ['approved', 'Approved', 'check'], ['paid', 'Paid', 'money'], ['rejected', 'Stopped', 'ban']];
  function renderBoard() {
    const rows = WS.invoices.filter(matches);
    const col = st => rows.filter(r => st === 'busy' ? (r.status === 'queued' || isRunning(r)) : (r.status === st && !isRunning(r)));
    $('#boardView').innerHTML = BOARD.map(([st, label, ic]) => {
      const list = col(st);
      return `<section class="bcol" aria-label="${esc(label)}"><div class="bhead s-${st}">${icon(ic)}${esc(label)} <span class="n">${list.length}</span></div>
        ${list.map(r => `<button class="bcard" data-id="${esc(r.id)}" title="${esc(r.id)}">
          <span class="r1">${esc(fmtDate(r.issued_on || r.created_at))}${r.route ? `<span class="dot"></span><span class="pill">${esc(routeLabel(r.route))}</span>` : ''}</span>
          <span class="who">${esc(r.vendor || r.filename || r.id)}</span>
          <span class="r3">${r.number ? `<span>${icon('hash')}${esc(r.number)}</span>` : ''}${r.amount != null ? `<span>${icon('money')}${esc(amountOf(r))}</span>` : ''}${r.due_on ? `<span>${icon('calendar')}due ${esc(fmtDate(r.due_on))}</span>` : ''}</span>
          ${r.status_reason && st !== 'busy' ? `<span class="why">${esc(cap1(r.status_reason))}${r.status_by && r.status_by !== 'system' ? ' · ' + esc(r.status_by) : ''}</span>` : ''}</button>`).join('') || '<p class="bempty">Nothing here.</p>'}</section>`;
    }).join('');
    $$('.bcard').forEach(b => b.addEventListener('click', () => openStored(b.dataset.id)));
  }
  const FAILTXT = {
    mandatory: 'mandatory field missing', vendor_known: 'unknown vendor', uid_checksum: 'UID check digit', iban_checksum: 'IBAN check digits',
    blacklist: 'blacklisted', iban_master: 'IBAN ≠ master', iban_owner: "another vendor's IBAN", duplicate: 'already paid',
    vat_sum: 'VAT sum', vat_rate: 'VAT rate', decimal_shift: 'decimal shift', dates: 'due before issue', qr_amount: 'QR amount',
    qr_iban: 'QR IBAN', recipient: 'addressee', vat_vs_rate: 'VAT vs rate', batch_dup: 'duplicate in batch', address_master: 'address ≠ master',
    instructions: 'unusual instructions',
  };
  async function openStored(id) {
    if (busy) { status('Wait for the invoice on the desk to finish.', true); return; }
    let d;
    try {
      const r = await fetch(`/api/invoices/${encodeURIComponent(id)}`);
      d = await r.json();
      if (!r.ok) throw new Error(d.detail || 'not found');
    } catch (e) { status('Cannot open: ' + e.message, true); return; }
    if (!d.events.length) { status(d.invoice.status === 'queued' ? 'Still in the queue: it opens once it has been read.' : 'No stored run for this invoice.', true); return; }
    if (WS.view !== 'split') switchView('split');
    resetDesk();
    S.item = { key: id, id };
    $('#empty').hidden = true;
    markActive(id);
    INSTANT = true;
    try { d.events.forEach(handle); } finally { INSTANT = false; }
    renderWorkflow(d.invoice, d.actions);
    const done = d.events.find(e => e.type === 'done');
    status(`Stored run of ${d.run.created_at?.replace('T', ' ') || ''}${done ? ' · pipeline compute ' + fmtMs(done.total_ms) : ''}`);
  }
  async function loadWorkflow(id) {
    try {
      const d = await (await fetch(`/api/invoices/${encodeURIComponent(id)}`)).json();
      if (d.invoice) renderWorkflow(d.invoice, d.actions);
    } catch {}
  }
  function renderWorkflow(inv, actions) {
    const w = $('#wf');
    S.inv = inv;
    $('#editBtn').hidden = !inv.machine_decision || WS.editing;
    const st = inv.status, m = inv.machine_decision;
    head({ title: invTitle(inv.number, inv.vendor), sub: `${inv.vendor || inv.filename || ''} · ${inv.id}`, pill: STATUS[st] || st, cls: 's-' + st });
    const au = $('#dAudit'); au.hidden = !m; au.href = `/audit/${encodeURIComponent(inv.id)}`;
    // the reason the invoice is where it is
    const wy = $('#wfWhy');
    wy.hidden = !inv.status_reason;
    wy.innerHTML = `${esc(cap1(inv.status_reason))}${inv.status_by && inv.status_by !== 'system' ? ` <span class="by">· ${esc(inv.status_by)}</span>` : inv.status_by === 'system' ? ' <span class="by">· automatic</span>' : ''}`;
    // footer actions, as in a review queue: destructive on the left, the next step on the right
    const btn = (act, label, cls, ic) => `<button class="btn sm ${cls}" data-act="${act}">${ic ? icon(ic) : ''}${label}</button>`;
    let left = [], right = [];
    if (st === 'needs_review') { left = [btn('reject', 'Reject', 'plain red', 'x')]; right = [btn('approve', 'Approve for payment', '', 'check')]; }
    if (st === 'approved') { left = [btn('reject', 'Reject', 'plain red', 'x'), btn('reopen', 'Back to review', 'plain', 'undo')]; right = [btn('pay', 'Mark as paid', '', 'money')]; }
    if (st === 'rejected') { left = [btn('reopen', 'Back to review', 'plain', 'undo')]; right = [btn('approve', 'Override and approve', 'sec', 'check')]; }
    if (st === 'paid') { right = [btn('reopen', 'Reopen (undo payment)', 'sec', 'undo')]; }
    const need = st === 'rejected' || (st !== 'paid' && m === 'not_pay');
    w.hidden = !(left.length || right.length);
    w.innerHTML = `<input class="in" id="wfReason" maxlength="600" placeholder="${need ? 'Reason, required to go against the machine' : 'Note for the record (optional)'}" aria-label="Reason or note">
      <p class="err" id="wfErr" hidden></p>
      <div class="row">${left.join('')}<span class="sp"></span>${right.join('')}</div>`;
    $$('[data-act]', w).forEach(b => b.addEventListener('click', () => act(inv.id, b.dataset.act)));
    // history
    const corr = Object.keys(inv.corrections || {});
    const people = (actions || []).filter(a => a.actor !== 'system').length;
    $('#histBadge').textContent = people ? String(people) : '';
    $('#history').innerHTML = (corr.length ? `<p class="note" style="margin-bottom:12px">Corrected by a reviewer: ${corr.map(k => esc(LABEL[k] || k)).join(', ')}</p>` : '') +
      (actions?.length ? `<ol class="tl">${[...actions].reverse().map(a => `<li class="${a.actor === 'system' ? 'sys' : ''}"><span class="t">${esc(fmtDate(a.at))} ${esc((a.at || '').slice(11, 16))}</span><b>${esc(a.actor === 'system' ? 'PrismAI' : a.actor)}</b> ${esc(a.action)}${a.reason ? `<span class="note">“${esc(a.reason)}”</span>` : ''}${actDetail(a)}</li>`).join('')}</ol>`
        : '<p class="note">No action yet.</p>');
  }
  function actDetail(a) {
    if (a.action === 'fields corrected') return '<span class="note">' + Object.entries(a.detail || {}).map(([k, v]) => `${esc(LABEL[k] || k)}: ${esc(fmtAny(v.before))} → ${esc(fmtAny(v.after))}`).join('; ') + '</span>';
    return '';
  }
  const fmtAny = v => v == null ? '—' : typeof v === 'number' ? v.toLocaleString('de-CH', { minimumFractionDigits: 2 }) : String(v);
  function actor() {
    const a = $('#actor').value.trim();
    if (!a) openMe(true);
    return a;
  }
  async function act(id, action) {
    const who = actor(); const err = $('#wfErr');
    if (!who) { err.hidden = false; err.textContent = 'Enter your name (top right): every action is attributed.'; return; }
    const r = await fetch(`/api/invoices/${encodeURIComponent(id)}/action`, { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ action, actor: who, reason: $('#wfReason')?.value || '' }) });
    const d = await r.json();
    if (!r.ok) { err.hidden = false; err.textContent = d.detail || 'failed'; $('#wfReason')?.focus(); return; }
    renderWorkflow(d.invoice, d.actions);
    if (S.item?.key && cards[S.item.key]) setCard(S.item.key, 'active s-' + d.invoice.status, STATUS[d.invoice.status] || '');
    await refreshWorkspace();
  }

  // ---------------------------------------------------------------- correcting fields
  function startEdit() {
    if (!S.inv || busy) return;
    showPane('summary');
    WS.editing = true; $('#editBar').hidden = false; $('#editBtn').hidden = true;
    renderFields(false);
    const first = $('#fields input');
    if (first) { first.focus({ preventScroll: true }); first.scrollIntoView({ block: 'center', behavior: motion ? 'smooth' : 'auto' }); }
  }
  function stopEdit() { WS.editing = false; $('#editBar').hidden = true; $('#editBtn').hidden = !S.inv; renderFields(false); }
  const rawVal = v => v == null ? '' : String(v);
  async function saveEdit() {
    const who = actor();
    if (!who) { status('Enter your name (top right): corrections are attributed.', true); return; }
    const corr = {};
    $$('#fields input[data-key]').forEach(i => { const f = S.fields[i.dataset.key]; if (i.value.trim() !== rawVal(f?.value)) corr[i.dataset.key] = i.value; });
    if (!Object.keys(corr).length) { stopEdit(); return; }
    const r = await fetch(`/api/invoices/${encodeURIComponent(S.inv.id)}/reaudit`, { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ corrections: corr, actor: who, reason: $('#editReason').value, pace: 'fast' }) });
    const d = await r.json();
    if (!r.ok) { status(d.detail || 'Re-check failed', true); return; }
    $('#editReason').value = ''; WS.editing = false; $('#editBar').hidden = true;
    const id = S.inv.id;
    queue.unshift({ key: id, id, jobId: d.job_id }); drain();
  }

  // ================================================================ event handlers
  const H = {
    job(e) {
      S.job = e;
      status(`${e.mode === 'live' ? 'Live run' : 'Replay from cache'} · ${e.doc_id} · ${e.split}${e.model_ready ? '' : ' · warming up TabPFN'}`);
    },
    queued(e) { status(e.message); },
    info(e) { status(e.message); },
    stage(e) {
      const st = $(`.step[data-s="${e.stage}"]`);
      if (e.state === 'start') {
        let seen = false;
        $$('.step').forEach(s => { if (s === st) { s.className = 'step now'; seen = true; } else if (!seen) s.className = 'step done'; });
        setCard(S.item.key, 'busy active', STAGE_CARD[e.stage]);
      } else {
        st.className = 'step done';
        $('.timing', st).textContent = e.stage === 'ingest' && e.cached ? 'from cache' : e.stage === 'extract' && e.cached ? 'from cache' : fmtMs(e.ms);
        if (e.stage === 'ingest') {
          const scan = S.job?.mode === 'live' ? `Scanned in ${fmtMs(e.ms)}` : `Replayed scan${S.origSec ? ` (OCR took ${S.origSec} s in the batch run)` : ''}`;
          badge(`${scan} · ${S.engine} · ${S.words} words found${e.qr ? ' · QR-bill decoded' : ''}`);
        }
      }
    },
    page(e) { ensureSheet(e); },
    scan(e) {
      const sh = S.pages.get(e.page); if (!sh) return;
      sh.el.classList.remove('scanned', 'sweeping'); sh.el.classList.add('reading');
      if (!INSTANT) $('#sheets').scrollTo({ top: sh.el.offsetTop - 18, behavior: motion ? 'smooth' : 'auto' });
      status(`Page ${e.page + 1} · ${e.engine}${e.live ? ' · reading on this machine…' : ''}`);
    },
    words(e) {
      const sh = S.pages.get(e.page); if (!sh) return;
      const sweep = Math.max(500, e.sweep_ms || 1200);
      sh.el.style.setProperty('--sweep', sweep + 'ms');
      const ov = $('.ov.w', sh.el);
      ov.innerHTML = e.words.map(([x0, y0, x1, y1]) =>
        `<div class="wb" style="left:${x0 * 100}%;top:${y0 * 100}%;width:${(x1 - x0) * 100}%;height:${(y1 - y0) * 100}%;--d:${Math.round(y0 * sweep)}ms"></div>`).join('') +
        (sh.qr || []).map(q => `<div class="qrb" style="left:${(q[0] - .004) * 100}%;top:${(q[1] - .004) * 100}%;width:${(q[2] - q[0] + .008) * 100}%;height:${(q[3] - q[1] + .008) * 100}%;--d:${Math.round(q[3] * sweep)}ms"><span>Swiss QR-bill decoded</span></div>`).join('');
      if (INSTANT) { sh.el.classList.remove('reading', 'sweeping'); sh.el.classList.add('scanned'); }
      else {
        sh.el.classList.remove('reading'); void sh.el.offsetWidth; sh.el.classList.add('sweeping');
        clearTimeout(sh.t); sh.t = setTimeout(() => { sh.el.classList.replace('sweeping', 'scanned'); }, sweep + 100);
      }
      S.words += e.words.length; S.engine = e.engine; S.origSec = e.original_seconds;
      status(`Page ${e.page + 1} · ${e.words.length} words · ${e.engine.startsWith('PDF') ? 'text layer, no OCR needed' : 'mean confidence ' + e.mean_score.toFixed(3)}${e.ms ? ' · ' + fmtMs(e.ms) : ''}`);
      log('words', `page ${e.page + 1}: ${e.words.length} words · ${e.engine}`);
    },
    qr(e) { log('qr', e.found ? 'Swiss QR-bill decoded' : 'no QR-bill'); },
    llm(e) { renderCall(e); },
    extraction(e) {
      S.ext = e.extraction;
      e.fields.forEach(f => { S.fields[f.key] = f; });
      renderFields(true);
      const n = e.fields.filter(f => present(f.value)).length;
      const calls = [...S.calls.values()].filter(c => c.purpose?.startsWith('span'));
      const live = calls.find(c => c.ms);
      $('#exNote').textContent = `${n} fields · ` + (live ? `Apertus ${fmtMs(live.ms)} live` : 'Apertus answer from cache') + (e.rescue ? ' · rescue OCR pass' : '');
      if (e.qr) $('#qr').textContent = `QR-bill: ${e.qr.creditor || ''} · ${e.qr.amount != null ? money(e.qr.amount, e.qr.currency) : 'no amount'} · ${e.qr.iban || ''}`;
      const v = e.extraction?.issuer?.name;
      setCard(S.item.key, 'busy active', 'Checking', v);
      head({ title: invTitle(e.extraction?.number, v), sub: `${v || 'Unknown vendor'} · ${S.item.id || ''}` });
      status(`Apertus returned ${n} fields`);
    },
    boxes(e) {
      S.boxes = e.boxes;
      $('#sheets').classList.add('marked');
      e.boxes.forEach((b, i) => {
        const sh = S.pages.get(b.page); if (!sh) return;
        const m = document.createElement('div');
        m.className = 'mk pending'; m.dataset.key = b.key;
        const pad = 0.004, [x0, y0, x1, y1] = b.box;
        const x = Math.max(0, x0 - pad), y = Math.max(0, y0 - pad), w = Math.min(1 - x, x1 - x0 + 2 * pad), h = Math.min(1 - y, y1 - y0 + 2 * pad);
        Object.assign(b, { x, y, w, h });
        m.style.cssText = `left:${x * 100}%;top:${y * 100}%;width:${w * 100}%;height:${h * 100}%;--d:${i * 60}ms`;
        m.innerHTML = `<span class="lb">${esc(LABEL[b.key] || b.key)}</span>`;
        m.addEventListener('mouseenter', () => tip(b.key, m));
        m.addEventListener('mouseleave', () => tip(null));
        m.addEventListener('click', () => select(b.key));
        $('.ov.m', sh.el).appendChild(m);
        b.el = m;
      });
      log('marks', `${new Set(e.boxes.map(b => b.key)).size} fields located on the page`);
    },
    audit(e) {
      S.checks = e.checks; S.checkById = Object.fromEntries(e.checks.map(c => [c.id, c]));
      S.findings = e.findings; S.ctx = e.context;
      renderChecks();
      log('audit', `hard rules: ${e.hard.join(', ') || 'none'}`);
    },
    verdicts(e) {
      S.status = e.status;
      const firstOf = {};
      for (const b of S.boxes) {
        if (!b.el) continue;
        const st = e.status[b.key]?.status || 'ok';
        const fc = failCheck(b.key);
        const isFirst = !firstOf[b.key]; firstOf[b.key] = true;
        const name = esc(LABEL[b.key] || b.key);
        if (st === 'fail') {
          if (isFirst) {
            const sh = S.pages.get(b.page);
            b.el.className = 'mk bad';
            b.el.style.backgroundImage = `url(${sh.url})`;
            b.el.style.backgroundSize = `${100 / b.w}% ${100 / b.h}%`;
            b.el.style.backgroundPosition = `${b.w < 1 ? b.x / (1 - b.w) * 100 : 0}% ${b.h < 1 ? b.y / (1 - b.h) * 100 : 0}%`;
            b.el.style.transformOrigin = (b.x + b.w / 2 > .5 ? 'right' : 'left') + ' center';
            b.el.innerHTML = `<span class="lb">${name} ✗${fc ? `<small>${esc(fc.short || fc.label)}</small>` : ''}</span>`;
          } else {
            b.el.className = 'mk bad2';
            b.el.innerHTML = `<span class="lb">${name} ✗</span>`;
          }
        } else if (st === 'warn') {
          b.el.className = 'mk warn';
          b.el.innerHTML = `<span class="lb">${name} !${fc ? ' · ' + esc(fc.short || fc.label) : ''}</span>`;
        } else {
          b.el.className = 'mk ok';
          b.el.innerHTML = `<span class="lb">${name} ✓</span>`;
        }
      }
      renderFields(false);
      const bad = S.boxes.find(b => b.el?.classList.contains('bad')) || S.boxes.find(b => b.el?.classList.contains('warn'));
      if (bad) setTimeout(() => scrollViewerTo(bad.el), 300);
      else setTimeout(() => $('#sheets').scrollTo({ top: 0, behavior: motion ? 'smooth' : 'auto' }), 300);
    },
    tabpfn(e) { renderPfn(e); },
    decision(e) {
      const pay = e.disposition === 'pay';
      const ext = S.ext || {};
      const amount = ext.total != null ? money(ext.total, ext.currency) : '';
      const stamp = $('#stamp');
      stamp.textContent = pay ? 'PAY' : 'NOT PAY';
      stamp.className = 'stamp ' + e.disposition + ' on';
      const v = $('#verdict');
      v.className = 'verdict on ' + e.disposition;
      $('#vIc').innerHTML = icon(pay ? 'check' : 'x');
      $('#vBig').textContent = pay ? `Pay ${amount}` : 'Do not pay';
      head({ pill: pay ? 'Pay' : 'Not pay', cls: 'd-' + e.disposition });
      const fails = S.checks.filter(c => c.status === 'fail');
      const warns = S.checks.filter(c => c.status === 'warn');
      $('#vWhy').innerHTML = pay
        ? `<li>Every decisive check passed: the vendor is known, the IBAN is theirs, the amounts add up.</li>${warns.map(c => `<li>Flag: ${esc(c.fail || c.label)}${c.detail ? ` <span class="note">(${esc(c.detail)})</span>` : ''}</li>`).join('')}`
        : (fails.length ? fails.map(c => `<li>${esc(c.fail || c.label)}${c.detail ? ` <span class="note">(${esc(c.detail)})</span>` : ''}</li>`).join('') : `<li>${esc(e.judge?.rationale || 'High risk according to TabPFN')}</li>`);
      const how = /misread\[/.test(e.route) ? `Possible misread (${(e.misread || []).join(', ')}), ${/adjudic/.test(e.route) ? 'adjudicated by Apertus' : 'a person checks'}` : /ood\[/.test(e.route) ? `Unlike the training data, ${/adjudic/.test(e.route) ? 'adjudicated by Apertus' : 'a person checks'}` : /hard-rule\+tabpfn/.test(e.route) ? 'Hard rule and TabPFN agree' : /hard-rule/.test(e.route) ? 'Decided by a veto rule' : /low-risk/.test(e.route) ? 'TabPFN: low risk' : /high-risk/.test(e.route) ? 'TabPFN: high risk' : /adjudic/.test(e.route) ? 'Adjudicated by Apertus' : e.route;
      $('#vMeta').textContent = `${how} · P(not pay) ${fmtP(e.p)}` + (e.judge ? ` · judge: ${e.judge.decision}, ${e.judge.confidence} confidence` : '');
      $$('.step').forEach(s => { s.className = 'step done'; });
      const reason = pay ? 'All checks passed' : (fails[0] ? (fails[0].fail || fails[0].label) : e.route);
      setCard(S.item.key, e.disposition + ' active', pay ? 'Pay' : 'Not pay', ext.issuer?.name, pay ? amount : reason);
      status(`Decision: ${pay ? 'pay' : 'not pay'} · ${e.route} · Apertus is writing the explanation…`);
    },
    explanation(e) {
      S.expl = e;
      $('#vHead').textContent = e.headline || '';
      renderExplanation(e);
      renderFields(false);
    },
    truth(e) {
      S.truth = e;
      renderFields(false);
      $('#vMeta').textContent += ` · label ${e.disposition.replace('_', ' ')} ${e.decision_match ? '✓' : '✗'} · fields ${e.n_match}/${e.n_fields} match`;
    },
    done(e) {
      status(`pipeline compute ${fmtMs(e.total_ms)}`);
    },
    workflow(e) {
      if (S.item?.id) loadWorkflow(S.item.id);
      if (S.item?.key && cards[S.item.key]) setCard(S.item.key, 'active s-' + e.status, STATUS[e.status] || e.status);
    },
    error(e) {
      status('Error: ' + e.message, true);
      setCard(S.item.key, 's-error', 'Error');
      head({ pill: 'Error', cls: 's-error' });
      $('#verdict').className = 'verdict on not_pay'; $('#vIc').innerHTML = icon('alert'); $('#vBig').innerHTML = `<span class="err">${esc(e.message)}</span>`;
      if (e.trace) log('trace', e.trace, true);
    },
  };
  function handle(e) {
    if (!['words', 'llm'].includes(e.type)) log(e.type, summary(e));
    (H[e.type] || (() => {}))(e);
  }

  // ================================================================ desk reset
  function resetDesk() {
    S = fresh();
    $('#sheets').innerHTML = ''; $('#sheets').classList.remove('marked'); $('#sheets').scrollTop = 0;
    $('#stamp').className = 'stamp'; $('#badge').className = 'badge';
    $('#verdict').className = 'verdict'; $('#vIc').innerHTML = ''; $('#vBig').textContent = ''; $('#vWhy').innerHTML = ''; $('#vHead').textContent = ''; $('#vMeta').textContent = '';
    $$('.step').forEach(s => { s.className = 'step'; $('.timing', s).textContent = ''; });
    $('#checks').innerHTML = '<li class="grp">Waiting for the extraction</li>';
    $('#ckNote').textContent = ''; $('#ckBadge').textContent = ''; $('#ckBadge').className = ''; $('#exNote').textContent = ''; $('#qr').textContent = '';
    $('#pfn').innerHTML = '<p class="note">Waiting for the audit features.</p>'; $('#pfnNote').textContent = 'waiting';
    $('#calls').innerHTML = ''; $('#llmNote').textContent = 'none yet'; $('#llmBadge').textContent = '';
    $('#analysis').innerHTML = '<p class="note">Apertus explains the decision once it is made: a summary, the fields at fault and what to do next.</p>';
    $('#history').innerHTML = '<p class="note">Approvals, rejections, payments and corrections appear here with who and why.</p>'; $('#histBadge').textContent = '';
    $('#log').innerHTML = ''; $('#logNote').textContent = '0 events';
    $('#wf').hidden = true; $('#wf').innerHTML = ''; $('#wfWhy').hidden = true; S.inv = null;
    $('#dAudit').hidden = true;
    WS.editing = false; $('#editBar').hidden = true; $('#editBtn').hidden = true;
    renderFields(false); tip(null); pageInfo();
  }

  // ================================================================ viewer: pages and zoom
  function sheetList() { return [...S.pages.entries()].sort((a, b) => a[0] - b[0]).map(x => x[1]); }
  function currentPage() {
    const box = $('#sheets'), list = sheetList();
    if (!list.length) return -1;
    const mid = box.scrollTop + box.clientHeight / 3;
    let i = 0;
    list.forEach((sh, k) => { if (sh.el.offsetTop <= mid) i = k; });
    return i;
  }
  function pageInfo() {
    const list = sheetList(), i = currentPage();
    $('#pgInfo').textContent = list.length ? `${i + 1} of ${list.length}` : '–';
    $('#pgPrev').disabled = i <= 0; $('#pgNext').disabled = i < 0 || i >= list.length - 1;
    const a = $('#pgOpen');
    if (list[i]?.url) { a.href = list[i].url; a.removeAttribute('aria-disabled'); } else { a.removeAttribute('href'); a.setAttribute('aria-disabled', 'true'); }
  }
  function goPage(d) {
    const list = sheetList(), i = currentPage() + d;
    if (list[i]) $('#sheets').scrollTo({ top: list[i].el.offsetTop - 20, behavior: motion ? 'smooth' : 'auto' });
  }

  // ================================================================ document
  function ensureSheet(e) {
    let sh = S.pages.get(e.page);
    if (!sh) {
      const el = document.createElement('div');
      el.className = 'sheet';
      el.innerHTML = `<img alt="Page ${e.page + 1} of the invoice"><div class="ov w"></div><div class="ov m"></div><div class="beam"></div>`;
      const after = [...S.pages.keys()].filter(k => k < e.page).sort((a, b) => b - a)[0];
      if (after === undefined) $('#sheets').prepend(el); else S.pages.get(after).el.after(el);
      sh = { el }; S.pages.set(e.page, sh);
    }
    Object.assign(sh, { qr: e.qr, w: e.w, h: e.h, url: e.url });
    const img = $('img', sh.el);
    img.style.aspectRatio = `${e.w} / ${e.h}`; img.src = e.url;
    pageInfo();
  }
  function scrollViewerTo(el) {
    const box = $('#sheets'), r = el.getBoundingClientRect(), b = box.getBoundingClientRect();
    box.scrollTo({ top: box.scrollTop + (r.top - b.top) - b.height / 2 + r.height / 2, behavior: motion ? 'smooth' : 'auto' });
  }
  function badge(t) { const b = $('#badge'); b.textContent = t; b.className = 'badge on'; }
  function select(key) {
    S.sel = key;
    $$('.mk.sel').forEach(m => m.classList.remove('sel'));
    const ms = S.boxes.filter(b => b.key === key && b.el);
    ms.forEach(b => b.el.classList.add('sel'));
    $$('.f').forEach(f => f.classList.toggle('sel', f.dataset.key === key));
    if (ms[0]) scrollViewerTo(ms[0].el);
  }
  const tipEl = $('#tip');
  function tip(key, anchor) {
    if (!key) { tipEl.style.display = 'none'; return; }
    const f = S.fields[key]; if (!f) return;
    const st = S.status[key]?.status;
    const fc = failCheck(key), x = explFor(key), gt = S.truth?.fields?.[key];
    const passed = (S.status[key]?.passed || []).map(i => S.checkById[i]?.label).filter(Boolean);
    tipEl.innerHTML = `<span class="k">${esc(LABEL[key] || key)} · ${esc(f.source || 'Apertus')}</span><b>${esc(fmtVal(key, f.value))}</b>` +
      (st === 'fail' || st === 'warn' ? `<span class="why ${st}">${esc(fc ? (fc.fail || fc.label) + (fc.detail ? ' (' + fc.detail + ')' : '') : '')}</span>` : '') +
      (st === 'ok' ? `<span class="ok">✓ ${esc(passed.join(' · ') || 'present and consistent')}</span>` : '') +
      (x ? `<span class="ai">${esc(x.reason)}</span>` : '') +
      (gt ? `<span class="k" style="display:block;margin-top:4px">Ground truth: ${gt.match ? '✓ matches' : '✗ ' + esc(JSON.stringify(gt.truth))}</span>` : '');
    const d = $('#doc').getBoundingClientRect(), a = anchor.getBoundingClientRect();
    tipEl.style.display = 'block';
    const left = Math.min(Math.max(8, a.left - d.left), d.width - tipEl.offsetWidth - 8);
    let top = a.bottom - d.top + 10;
    if (top + tipEl.offsetHeight > d.height - 10) top = Math.max(8, a.top - d.top - tipEl.offsetHeight - 30);
    tipEl.style.left = left + 'px'; tipEl.style.top = top + 'px';
  }

  // ================================================================ fields
  const present = v => v !== null && v !== undefined && v !== '';
  function fmtVal(key, v) {
    if (!present(v)) return 'not found';
    if (typeof v === 'number') return v.toLocaleString('de-CH', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    if (key === 'payment.iban' || key === 'payment.reference') return String(v).replace(/(.{4})/g, '$1 ').trim();
    return String(v);
  }
  function failCheck(key) {
    const ids = S.status[key]?.checks || [];
    const cs = ids.map(i => S.checkById[i]).filter(Boolean);
    return cs.find(c => c.status === 'fail') || cs.find(c => c.status === 'warn');
  }
  function explFor(key) { return (S.expl?.fields || []).find(x => x.field === key); }
  function renderFields(flash) {
    const any = Object.keys(S.fields).length;
    if (!any && !S.item) { $('#fields').innerHTML = '<p class="note" style="grid-column:1/-1">Vendor, amounts, dates, IBAN and reference appear here as Apertus reads them, each checked against the books.</p>'; return; }
    if (WS.editing && any) {
      $('#fields').innerHTML = FIELDS.map(([key, label, wide]) => {
        const f = S.fields[key];
        return `<label class="f edit${wide ? ' wide' : ''}"><span>${esc(label)}${f?.source === 'reviewer' ? ' <em class="src rv" style="font-style:normal">reviewer</em>' : ''}</span>
          <input data-key="${key}" value="${esc(rawVal(f?.value))}" placeholder="${['issued_on', 'due_on'].includes(key) ? 'YYYY-MM-DD' : 'not found'}" spellcheck="false"${['subtotal', 'vat', 'total'].includes(key) ? ' inputmode="decimal"' : ''}></label>`;
      }).join('');
      $$('#fields input').forEach(i => i.addEventListener('keydown', ev => { if (ev.key === 'Enter') saveEdit(); if (ev.key === 'Escape') stopEdit(); }));
      return;
    }
    $('#fields').innerHTML = FIELDS.map(([key, label, wide]) => {
      const f = S.fields[key];
      const st = S.status[key]?.status || '';
      const mark = { ok: icon('check'), fail: icon('x'), warn: icon('alert') }[st] || '';
      const gt = S.truth?.fields?.[key];
      const val = f ? fmtVal(key, f.value) : 'waiting';
      const src = f?.source ? `<em class="src ${f.source === 'QR-bill' ? 'qr' : f.source === 'reviewer' ? 'rv' : ''}" style="font-style:normal">${esc(f.source)}</em>` : '';
      return `<div class="f${wide ? ' wide' : ''} ${st}${S.sel === key ? ' sel' : ''}" data-key="${key}" tabindex="0" role="button" aria-label="${esc(label)}: ${esc(val)}">
        <span>${mark}${esc(label)} ${src}${gt ? `<em class="gt ${gt.match ? 'y' : 'x'}" style="font-style:normal" title="${gt.match ? 'matches the label' : 'label: ' + esc(JSON.stringify(gt.truth))}">GT ${gt.match ? '✓' : '✗'}</em>` : ''}</span>
        <b class="${!f || !present(f.value) ? 'none' : ''}${flash && f && present(f.value) ? ' new' : ''}">${esc(val)}</b></div>`;
    }).join('');
    if (!any) return;
    $$('.f').forEach(el => {
      el.addEventListener('click', () => select(el.dataset.key));
      el.addEventListener('keydown', ev => { if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); select(el.dataset.key); } });
      el.addEventListener('mouseenter', () => { const b = S.boxes.find(x => x.key === el.dataset.key && x.el); if (b) b.el.classList.add('sel'); });
      el.addEventListener('mouseleave', () => S.boxes.forEach(x => { if (x.el && x.key !== S.sel) x.el.classList.remove('sel'); }));
    });
  }

  // ================================================================ checks
  async function renderChecks() {
    const ul = $('#checks');
    const order = [...S.checks].sort((a, b) => rank(a) - rank(b));
    const GRP = { fail: 'Failed', warn: 'Flagged', pass: 'Passed', na: 'Not applicable' };
    let last = '';
    ul.innerHTML = order.map(c => {
      const cls = { pass: 'ok', fail: 'bad', warn: 'warn', na: 'na' }[c.status];
      const mk = icon({ pass: 'check', fail: 'x', warn: 'alert', na: 'minus' }[c.status]);
      const small = (c.status === 'fail' || c.status === 'warn') ? `<small>${esc(c.fail || '')}${c.detail ? ' · ' + esc(c.detail) : ''}</small>` : '';
      const grp = c.status !== last ? `<li class="grp">${GRP[c.status]}</li>` : '';
      last = c.status;
      return `${grp}<li class="${cls}" title="${esc(c.detail || '')}"><i>${mk}</i><span>${esc(c.label)}${c.status === 'fail' && c.hard ? '<span class="hr">Hard rule</span>' : ''}${small}</span></li>`;
    }).join('');
    const f = S.checks.filter(c => c.status === 'fail').length, w = S.checks.filter(c => c.status === 'warn').length;
    $('#ckNote').textContent = f ? `${f} failed${w ? ` · ${w} flagged` : ''}` : (w ? `All passed · ${w} flagged` : 'All passed');
    const bd = $('#ckBadge'); bd.textContent = f ? String(f) : w ? String(w) : ''; bd.className = f ? 'bad' : '';
    const p = pace();
    for (const li of ul.children) { li.classList.add('shown'); if (p) await sleep(p * 110); }
  }
  const rank = c => ({ fail: 0, warn: 1, pass: 2, na: 3 })[c.status];

  // ================================================================ TabPFN
  function renderPfn(e) {
    const p = $('#pfn');
    if (e.state === 'start') { $('#pfnNote').textContent = `running on ${e.device.split(' · ')[0]}…`; p.innerHTML = '<p class="note">Conditioning on the labelled invoices…</p>'; return; }
    if (e.state === 'error') { $('#pfnNote').textContent = 'error'; p.innerHTML = `<p class="err">${esc(e.error)}</p>`; return; }
    const lo = e.thresholds.low, hi = e.thresholds.high;
    $('#pfnNote').textContent = `${fmtMs(e.ms)} · ${e.device.split(' · ')[0]}`;
    const pill = { decisive: 'decides (fast path)', overridden: 'veto rule decides', uncertain: 'uncertain → Apertus judges' }[e.status];
    const cols = e.columns;
    p.innerHTML = `<div class="pfn-top"><span class="pfn-p">${fmtP(e.p)}</span><span class="note">P(not pay)</span><span class="pill ${e.status}">${pill}</span></div>
      <div class="meter" aria-hidden="true">
        <span class="lab" style="left:${lo * 50}%">pay</span><span class="lab" style="left:${(lo + hi) * 50}%">Apertus judges</span><span class="lab" style="left:${(hi + 1) * 50}%">not pay</span>
        <div class="track"><div class="zone z1" style="width:${lo * 100}%"></div><div class="zone z2" style="width:${(hi - lo) * 100}%"></div><div class="zone z3" style="flex:1"></div></div>
        <div class="pin" id="pin" style="left:0%"></div>
        ${[0, lo, .5, hi, 1].map(v => `<span class="ax" style="left:${v * 100}%">${v}</span>`).join('')}
      </div>
      <p class="note">${esc(e.note)}</p>
      ${driftHtml(e.ood)}
      <dl class="facts"><div><dt>Model</dt><dd>TabPFN ${esc(e.version || e.model)}</dd></div><div><dt>Device</dt><dd>${esc(e.device.replace('cuda · NVIDIA GeForce ', 'cuda · '))}</dd></div>
      <div><dt>Context</dt><dd>${e.n_train} invoices${e.n_reviewed ? ` <span class="rvn">(${e.n_reviewed} from your reviews)</span>` : ''}</dd></div><div><dt>Labels</dt><dd>${e.n_pay} pay · ${e.n_not_pay} not</dd></div>
      <div><dt>Features</dt><dd>${e.n_features}</dd></div><div><dt>Fit + predict</dt><dd>${fmtMs(e.ms)}</dd></div></dl>
      <p class="sub">The table entry: this invoice joins the labelled rows</p>
      <div class="scrollx"><table class="ctx"><thead><tr><th>Invoice</th><th>Label</th>${cols.map(c => `<th title="${esc(c)}">${esc(short(c))}</th>`).join('')}</tr></thead><tbody>
      ${e.context.map(r => `<tr class="${r.reviewed ? 'rvw' : ''}"><td>${esc(r.id.slice(0, 12))}${r.reviewed ? ' ✎' : ''}</td><td class="${r.label}">${r.label.replace('_', ' ')}</td>${r.values.map(v => `<td>${fmtF(v)}</td>`).join('')}</tr>`).join('')}
      <tr class="gap"><td colspan="${cols.length + 2}">… ${e.n_train - e.context.length} more labelled rows …</td></tr>
      <tr class="me"><td>this invoice</td><td>P ${fmtP(e.p)}</td>${e.row.map(v => `<td>${fmtF(v)}</td>`).join('')}</tr></tbody></table></div>
      <details class="more"><summary>All ${e.n_features} features, against the class medians</summary><div class="scrollx"><table class="vec"><thead><tr><th>Feature</th><th>This invoice</th><th>Median pay</th><th>Median not pay</th></tr></thead><tbody>
      ${e.vector.map(v => {
        const np = v.value !== null && v.pay !== null && v.not_pay !== null && v.pay !== v.not_pay && Math.abs(v.value - v.not_pay) < Math.abs(v.value - v.pay);
        return `<tr class="${np ? 'np' : ''}"><td>${esc(v.name)}</td><td>${fmtF(v.value)}</td><td>${fmtF(v.pay)}</td><td>${fmtF(v.not_pay)}</td></tr>`;
      }).join('')}</tbody></table></div><p class="note" style="margin-top:4px">Red: closer to the not-pay median than to the pay median.</p></details>`;
    requestAnimationFrame(() => requestAnimationFrame(() => { const pin = $('#pin'); if (pin) pin.style.left = (e.p * 100).toFixed(2) + '%'; }));
    status(`TabPFN · P(not pay) = ${fmtP(e.p)} · ${pill}`);
  }
  function driftHtml(o) {
    if (!o) return '';
    const head = o.ood ? `<p class="note drift on">Unlike the training rows: ${o.n} features drift (${o.min_drift} or more means TabPFN is unsure), so this score is not evidence.</p>`
      : `<p class="note drift">Drift check: ${o.n ? `${o.n} feature${o.n > 1 ? 's' : ''} outside the training rows, under the limit of ${o.min_drift}` : 'every feature lies within the training rows'}.</p>`;
    if (!o.drift.length) return head;
    const why = { blank: 'empty, never empty in training', unseen: 'value never seen in training', range: 'outside the training range' };
    return head + `<div class="scrollx"><table class="vec"><thead><tr><th>Feature</th><th>This invoice</th><th>Why</th><th>Training</th></tr></thead><tbody>
      ${o.drift.map(d => `<tr class="np"><td>${esc(d.feature)}</td><td>${d.value === null ? '–' : fmtF(d.value)}</td><td>${esc(why[d.why] || d.why)}</td><td>${esc(d.train)}</td></tr>`).join('')}</tbody></table></div>`;
  }
  const short = c => c.replace('iban_of_other_vendor', 'iban_other').replace('amt_log_ratio_median', 'amt_ratio').replace('qr_amount_mismatch', 'qr_amount').replace(/_/g, ' ');

  // ================================================================ Apertus calls
  function renderCall(e) {
    let c = S.calls.get(e.id);
    if (!c) {
      $$('#calls details.call').forEach(d => { d.open = false; });
      const el = document.createElement('details');
      el.className = 'call pending'; el.open = true;
      $('#calls').appendChild(el);
      c = { el }; S.calls.set(e.id, c);
      $('#llmNote').textContent = `${S.calls.size} call${S.calls.size > 1 ? 's' : ''}`;
      $('#llmBadge').textContent = String(S.calls.size);
    }
    c.purpose = e.purpose;
    if (e.state === 'start') {
      const r = e.request;
      c.el.innerHTML = `<summary><b>${esc(cap(e.purpose))}</b><span class="meta">${esc(r.model)} · waiting…</span></summary><div class="body">
        <details class="req"><summary>Request: ${esc(r.decoding)} · T=${r.temperature} · ${r.messages.map(m => `${m.role} ${m.chars.toLocaleString()} chars`).join(' · ')}</summary>
        ${r.schema_fields?.length ? `<p class="note" style="margin:6px 0 0">Schema: ${r.schema_fields.map(esc).join(', ')}</p>` : ''}
        ${r.messages.map(m => `<p class="k2">${esc(m.role)}</p><pre>${esc(m.content)}</pre>`).join('')}</details>
        <p class="k2">Response</p><pre class="json"></pre></div>`;
      status(`Apertus · ${e.purpose} · ${r.model}…`);
      log('llm', `→ ${e.purpose}`);
    } else if (e.state === 'done') {
      c.ms = e.ms;
      c.el.classList.remove('pending');
      $('.meta', c.el).textContent = (e.replay ? 'replayed from cache' : e.cached ? 'cache hit' : `${fmtMs(e.ms)} · live`);
      typeJson($('pre.json', c.el), e.response);
      if (e.note) $('.body', c.el).insertAdjacentHTML('beforeend', `<p class="note" style="margin-top:6px">${esc(e.note)}</p>`);
      log('llm', `← ${e.purpose} · ${e.replay || e.cached ? 'cache' : fmtMs(e.ms)}`);
    } else {
      c.el.classList.remove('pending');
      $('.meta', c.el).textContent = 'error';
      $('pre.json', c.el).innerHTML = `<span class="err">${esc(e.error)}</span>`;
      log('llm', `✗ ${e.purpose}: ${e.error}`, true);
    }
  }
  function renderExplanation(e) {
    const fs = e.fields || [];
    const bad = fs.filter(x => x.verdict !== 'suspicious'), sus = fs.filter(x => x.verdict === 'suspicious');
    const card = (x, cls) => `<div class="an-c ${cls}"><b>${esc(LABEL[x.field] || x.field)}</b>: ${esc(x.reason)}${x.evidence ? `<small>Evidence: ${esc(x.evidence)}</small>` : ''}</div>`;
    const fallback = String(e.source || '').startsWith('fallback');
    $('#analysis').innerHTML = `<div class="an-sum"><div class="an-ic">${icon('text')}</div><h4>${esc(e.headline || 'Summary')}</h4>
        ${e.decision_reason ? `<p>${esc(e.decision_reason)}</p>` : ''}
        <span class="pill ${fallback ? 'amber' : ''}">${fallback ? 'Rule-based text: Apertus unavailable' : 'Written by Apertus, schema-constrained'}</span></div>
      ${bad.length ? `<p class="an-h red">${icon('alert')}Anomalies detected</p>${bad.map(x => card(x, 'red')).join('')}` : ''}
      ${sus.length ? `<p class="an-h amber">${icon('bulb')}Worth a look</p>${sus.map(x => card(x, 'amber')).join('')}` : ''}
      ${e.recommended_action ? `<p class="an-h blue">${icon('thumb')}Recommendation</p><div class="an-c blue">${esc(e.recommended_action)}</div>` : ''}`;
  }
  function jsonLines(v, ind = '', key = null, last = true) {
    const k = key !== null ? `<span class="k">"${esc(key)}"</span>: ` : '';
    const c = last ? '' : ',';
    if (v === null) return [`${ind}${k}<span class="z">null</span>${c}`];
    if (Array.isArray(v)) {
      if (!v.length) return [`${ind}${k}[]${c}`];
      if (v.every(x => typeof x !== 'object' || x === null) && JSON.stringify(v).length < 60) return [`${ind}${k}[${v.map(scalar).join(', ')}]${c}`];
      return [`${ind}${k}[`, ...v.flatMap((x, i) => jsonLines(x, ind + '  ', null, i === v.length - 1)), `${ind}]${c}`];
    }
    if (typeof v === 'object') {
      const e = Object.entries(v);
      if (!e.length) return [`${ind}${k}{}${c}`];
      return [`${ind}${k}{`, ...e.flatMap(([kk, x], i) => jsonLines(x, ind + '  ', kk, i === e.length - 1)), `${ind}}${c}`];
    }
    return [`${ind}${k}${scalar(v)}${c}`];
  }
  function scalar(x) {
    if (x === null) return '<span class="z">null</span>';
    if (typeof x === 'number') return `<span class="n">${x}</span>`;
    if (typeof x === 'boolean') return `<span class="b">${x}</span>`;
    return `<span class="s">"${esc(x)}"</span>`;
  }
  function typeJson(pre, v) {
    const lines = typeof v === 'string' ? v.replace(/(?:\\n|\s){6,}/g, ' … ').split('\n').map(esc) : jsonLines(v);
    if (!motion || INSTANT) { pre.innerHTML = lines.map(l => `<div>${l}</div>`).join(''); return; }
    let i = 0;
    const step = () => {
      const n = Math.max(1, Math.ceil(lines.length / 36));
      pre.insertAdjacentHTML('beforeend', lines.slice(i, i + n).map(l => `<div class="ln">${l || '&nbsp;'}</div>`).join(''));
      i += n;
      if (i < lines.length) setTimeout(step, 24);
    };
    step();
  }

  // ================================================================ log + status
  function log(type, text, err) {
    if (!text && !err) return;
    const t = ((performance.now() - S.t0) / 1000).toFixed(2);
    $('#log').insertAdjacentHTML('beforeend', `<div class="${err ? 'e' : ''}"><span class="t">${t}s</span><span class="y">${esc(type)}</span><span>${esc(text)}</span></div>`);
    $('#logNote').textContent = `${++S.logN} events`;
  }
  function summary(e) {
    switch (e.type) {
      case 'stage': return `${e.stage} ${e.state}${e.ms !== undefined ? ' · ' + fmtMs(e.ms) : ''}`;
      case 'page': return `page ${e.page + 1} · ${e.source === 'native' ? 'born-digital' : 'scan'} · ${e.w}×${e.h}px`;
      case 'scan': return `scanner on page ${e.page + 1}`;
      case 'extraction': return `${e.fields.filter(f => present(f.value)).length} fields`;
      case 'tabpfn': return e.state === 'done' ? `P(not pay) = ${fmtP(e.p)} · ${e.status}` : e.state;
      case 'decision': return `${e.disposition} · ${e.route}`;
      case 'explanation': return `${e.source} · ${e.headline || ''}`;
      case 'truth': return `label ${e.disposition} · ${e.decision_match ? 'match' : 'MISMATCH'} · fields ${e.n_match}/${e.n_fields}`;
      case 'job': return `${e.doc_id} · ${e.mode} · ${e.split}`;
      case 'done': return `pipeline compute ${fmtMs(e.total_ms)}`;
      case 'boxes': case 'audit': case 'verdicts': case 'qr': return '';
      default: return e.message || '';
    }
  }
  function status(t, err) { const s = $('#status'); s.textContent = t; s.classList.toggle('err', !!err); }
  const cap = s => s.charAt(0).toUpperCase() + s.slice(1);
  const fmtMs = ms => ms === null || ms === undefined ? '—' : ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(ms < 10000 ? 2 : 1)} s`;
  const fmtP = p => p === null || p === undefined ? '—' : p < 0.0001 ? '< 0.0001' : p > 0.9999 ? '> 0.9999' : p.toFixed(4);
  const fmtF = v => v === null || v === undefined ? '<span style="color:#a7abb3">—</span>' : Number.isInteger(v) ? String(v) : Math.abs(v) >= 100 ? v.toFixed(1) : v.toFixed(3);
  const money = (v, c) => `${c || ''} ${Number(v).toLocaleString('de-CH', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`.trim();

  // ================================================================ controls
  // icons on the static controls
  const setIc = (sel, name, label = '') => { const el = $(sel); if (el) el.innerHTML = icon(name) + esc(label); };
  setIc('#icSearch', 'search'); setIc('#vSplit', 'split'); setIc('#vTable', 'table'); setIc('#vBoard', 'board');
  setIc('#uploadLbl', 'upload', 'Upload invoice'); goLabel();
  setIc('#pgPrev', 'up'); setIc('#pgNext', 'down'); setIc('#zoomOut', 'minus'); setIc('#zoomIn', 'plus');
  setIc('#tWords', 'type', 'Words'); setIc('#tMarks', 'box', 'Fields'); setIc('#pgOpen', 'external');
  setIc('#dAudit', 'report'); setIc('#dPrev', 'left'); setIc('#dNext', 'right'); setIc('#emptyIc', 'inbox');
  setIc('#expCsv', 'download', 'CSV'); setIc('#expJson', 'download', 'JSON'); setIc('#editBtn', 'pencil', 'Correct fields');

  let SAMPLES = [];
  function inboxEmpty() {
    const box = $('#inbox');
    if (!Object.keys(cards).length && !$('.empty-list', box))
      box.innerHTML = '<div class="empty-list"><b>No new mail</b>Upload invoices to read them here, or open the sample mail for a demo run.</div>';
  }
  $('#go').addEventListener('click', () => {
    setTab('mail');
    $('.empty-list', $('#inbox'))?.remove();
    const items = SAMPLES.map(s => {
      const c = addCard(s.id, 'New invoice', s.label, `${s.id}${s.hard ? ' · ' + s.hard : ''}`);
      c._item = { key: s.id, id: s.id };
      c.className = 'card'; $('.st', c).textContent = 'Queued';
      return c._item;
    });
    queue = items;
    stats(); drain();
  });
  $$('.tabsrow [data-tab]').forEach(b => b.addEventListener('click', () => setTab(b.dataset.tab)));
  $$('.seg [data-v]').forEach(b => b.addEventListener('click', () => switchView(b.dataset.v)));
  $$('.dtabs [data-pane]').forEach(b => b.addEventListener('click', () => showPane(b.dataset.pane)));
  const step = d => {   // previous / next invoice in the list being shown
    const ids = (WS.tab === 'mail' ? WS.invoices.filter(r => r.machine_decision) : WS.rows).map(r => r.id);
    if (!ids.length) return;
    const i = ids.indexOf(S.item?.id);
    const j = i < 0 ? 0 : i + d;
    if (ids[j]) openStored(ids[j]);
  };
  $('#dPrev').addEventListener('click', () => step(-1));
  $('#dNext').addEventListener('click', () => step(1));
  $('#pgPrev').addEventListener('click', () => goPage(-1));
  $('#pgNext').addEventListener('click', () => goPage(1));
  $('#sheets').addEventListener('scroll', () => { cancelAnimationFrame(WS.pgRaf); WS.pgRaf = requestAnimationFrame(pageInfo); }, { passive: true });
  $('#editBtn').addEventListener('click', startEdit);
  $('#editCancel').addEventListener('click', stopEdit);
  $('#editSave').addEventListener('click', saveEdit);

  const fileIn = $('#file');
  const isPdf = f => f.type === 'application/pdf' || f.name.toLowerCase().endsWith('.pdf');
  const isZip = f => /zip/.test(f.type) || f.name.toLowerCase().endsWith('.zip');
  function upload(f) {   // one PDF: read it live, on the desk
    const key = 'f' + Date.now();
    const c = addCard(key, f.name, 'uploaded · live run');
    c._item = { key, file: f };
    setTab('mail');
    enqueue(c._item, true);
  }
  function intake(files) {   // several PDFs or a ZIP: the server reads them in the background
    const ok = files.filter(f => isPdf(f) || isZip(f));
    if (!ok.length) { status('Only PDF or ZIP files can be read.', true); return; }
    if (ok.length === 1 && isPdf(ok[0])) { upload(ok[0]); return; }
    const fd = new FormData();
    ok.forEach(f => fd.append('files', f));
    status(`Uploading ${ok.length} file${ok.length > 1 ? 's' : ''}…`);
    fetch('/api/intake', { method: 'POST', body: fd }).then(r => r.json()).then(d => {
      if (!d.added) { status('Upload failed: ' + (d.detail || d.error || ''), true); return; }
      status(`${d.added.length} invoice${d.added.length === 1 ? '' : 's'} queued for background reading${d.skipped.length ? ` · ${d.skipped.length} skipped (${d.skipped.map(x => x.file + ': ' + x.why).join('; ')})` : ''}. You can close this tab.`, !!d.skipped.length && !d.added.length);
      setTab('all'); pollIntake();
    }).catch(e => status('Upload failed: ' + e.message, true));
  }
  async function pollIntake() {
    try {
      const d = await (await fetch('/api/intake')).json();
      WS.intake = Object.fromEntries(d.items.filter(x => x.state === 'running' || x.state === 'queued').map(x => [x.doc_id, x.state]));
      WS.pending = d.pending;
      const n = $('#intakeNote');
      const running = d.items.find(x => x.state === 'running');
      n.hidden = !d.pending;
      n.textContent = d.pending ? `Reading in the background: ${d.pending} left${running ? ' · now ' + running.filename : ''}` : '';
      await refreshWorkspace();
    } catch {}
    clearTimeout(WS.poll);
    if (WS.pending) WS.poll = setTimeout(pollIntake, 2500);
  }
  fileIn.addEventListener('change', () => { intake([...fileIn.files]); fileIn.value = ''; });
  $('#uploadLbl').addEventListener('keydown', e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); fileIn.click(); } });
  const doc = $('#doc');
  ['dragenter', 'dragover'].forEach(t => doc.addEventListener(t, e => { e.preventDefault(); doc.classList.add('dragging'); }));
  ['dragleave', 'drop'].forEach(t => doc.addEventListener(t, e => { e.preventDefault(); if (t === 'drop' || !doc.contains(e.relatedTarget)) doc.classList.remove('dragging'); }));
  doc.addEventListener('drop', e => intake([...(e.dataTransfer?.files || [])]));
  function openId(id, back) {
    if (!/^(doc|up)-[0-9a-f]{12}$/.test(id)) { status('Invoice ids look like doc-0533b72473e4', true); return; }
    const c = addCard(id, 'Invoice ' + id.slice(4, 10), id);
    c._item = { key: id, id };
    setTab('mail');
    enqueue(c._item, !back);
  }
  const ID_RE = /^(doc|up)-[0-9a-f]{12}$/;
  $('#docInput').addEventListener('keydown', e => {
    if (e.key !== 'Enter') return;
    const v = e.target.value.trim().split(/\s/)[0];
    if (ID_RE.test(v)) {
      if (WS.invoices.some(r => r.id === v && r.machine_decision)) openStored(v); else openId(v);
      e.target.value = ''; WS.q = ''; renderViews();
    }
  });
  $('#docInput').addEventListener('input', e => {
    const v = e.target.value.trim();
    if (ID_RE.test(v.split(/\s/)[0])) return;
    WS.q = v; WS.page = 0;
    if (WS.tab === 'mail' && v) setTab('all'); else renderViews();
  });
  const setZoom = z => { zoom = Math.min(2.2, Math.max(.6, z)); $('#sheets').style.setProperty('--zoom', zoom); $('#zoomInfo').textContent = Math.round(zoom * 100) + '%'; };
  $('#zoomIn').addEventListener('click', () => setZoom(zoom + .2));
  $('#zoomOut').addEventListener('click', () => setZoom(zoom - .2));
  const toggle = (id, cls) => $(id).addEventListener('click', () => {
    const on = $(id).getAttribute('aria-pressed') !== 'true';
    $(id).setAttribute('aria-pressed', String(on)); doc.classList.toggle(cls, !on);
  });
  toggle('#tWords', 'nowords'); toggle('#tMarks', 'nomarks');

  // ================================================================ boot: inbox from the samples, library for search
  async function boot(retry = 0) {
    try {
      const list = await (await fetch('/api/samples')).json();
      if (!list.length && retry < 30) { status('Warming up: building the ERP feature table and loading TabPFN…'); return setTimeout(() => boot(retry + 1), 2000); }
      SAMPLES = list;   // shown in the inbox only when the sample mail is opened
      inboxEmpty();
      status('Ready. Upload invoices, pick one from a list, or open the sample mail.');
      const lib = await (await fetch('/api/library?limit=600')).json();
      $('#docList').innerHTML = lib.map(d => `<option value="${esc(d.id)}">${esc(d.split)}${d.label ? ' · ' + d.label.replace('_', ' ') : ''}${d.hard ? ' · ' + esc(d.hard) : ''}</option>`).join('');
      // presenter links: /#run=doc-…  or  /?ids=doc-a,doc-b&auto=1
      const qs = new URLSearchParams(location.search);
      const m = location.hash.match(/run=((?:doc|up)-[0-9a-f]{12})/);
      if (m) openId(m[1]);
      else if (qs.get('open')) openStored(qs.get('open'));
      else if (qs.get('ids')) { qs.get('ids').split(',').forEach(id => openId(id.trim(), true)); }
      else if (qs.get('auto')) setTimeout(() => $('#go').click(), 600);
    } catch (e) {
      status('Server offline: run python -m ui.server from the repository root.', true);
    }
  }
  resetDesk();
  status('Starting…');
  {
    const qs = new URLSearchParams(location.search);
    const v = qs.get('view') || localStorage.getItem('elsinore.view') || 'split';
    switchView(['split', 'table', 'board'].includes(v) && !qs.get('open') && !location.hash ? v : 'split');
  }
  refreshWorkspace().then(() => {
    const tab = new URLSearchParams(location.search).get('tab');
    if (tab in TAB_STATUS || tab === 'all') setTab(tab);
    if (tab === 'review') { $('#navReview').classList.add('on'); $('#navDesk').classList.remove('on'); }
  });
  pollIntake();
  boot();
})();
