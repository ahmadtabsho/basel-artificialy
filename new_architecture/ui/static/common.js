/* Shared by every page: the top bar, your name, icons, formatting. */
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
const fmtN = (v, d = 0) => v == null ? '—' : Number(v).toLocaleString('de-CH', { minimumFractionDigits: d, maximumFractionDigits: d });
const money = (v, c) => v == null ? '—' : `${c || 'CHF'} ${fmtN(v, 2)}`;
const moneyMap = m => { const e = Object.entries(m || {}); return e.length ? e.map(([c, v]) => `${c} ${fmtN(v)}`).join(' · ') : '—'; };
const fmtMs = ms => ms == null ? '—' : ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(2)} s`;
const fmtP = p => p == null ? '—' : p < 0.0001 ? '< 0.0001' : p > 0.9999 ? '> 0.9999' : p.toFixed(4);
const when = s => (s || '').replace('T', ' ').slice(0, 16);
const STATUS = { needs_review: 'To review', approved: 'Approved', rejected: 'Stopped', paid: 'Paid', queued: 'Queued', error: 'Error' };

/* Line icons, 24 × 24, drawn with the current text colour. */
const ICONS = {
  invoices: '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6"/><path d="M16 13H8M16 17H8M10 9H8"/>',
  review: '<rect x="8" y="2" width="8" height="4" rx="1"/><path d="M16 4h2a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h2"/><path d="m9 14 2 2 4-4"/>',
  chart: '<path d="M3 3v18h18"/><path d="M18 17V9M13 17V5M8 17v-3"/>',
  vendors: '<rect x="4" y="2" width="16" height="20" rx="2"/><path d="M9 22v-4h6v4"/><path d="M8 6h.01M12 6h.01M16 6h.01M8 10h.01M12 10h.01M16 10h.01M8 14h.01M12 14h.01M16 14h.01"/>',
  report: '<path d="M4 19.5V4.5A2.5 2.5 0 0 1 6.5 2H20v20H6.5a2.5 2.5 0 0 1 0-5H20"/><path d="M8 7h8M8 11h6"/>',
  upload: '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><path d="m17 8-5-5-5 5"/><path d="M12 3v12"/>',
  download: '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><path d="m7 10 5 5 5-5"/><path d="M12 15V3"/>',
  search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>',
  split: '<rect x="3" y="3" width="18" height="18" rx="2"/><path d="M9 3v18"/>',
  table: '<rect x="3" y="3" width="18" height="18" rx="2"/><path d="M3 9h18M3 15h18"/>',
  board: '<rect x="3" y="3" width="18" height="18" rx="2"/><path d="M8 7v7M12 7v4M16 7v9"/>',
  left: '<path d="m15 18-6-6 6-6"/>', right: '<path d="m9 18 6-6-6-6"/>', up: '<path d="m18 15-6-6-6 6"/>', down: '<path d="m6 9 6 6 6-6"/>',
  minus: '<circle cx="12" cy="12" r="9"/><path d="M8 12h8"/>', plus: '<circle cx="12" cy="12" r="9"/><path d="M8 12h8M12 8v8"/>',
  external: '<path d="M15 3h6v6"/><path d="M10 14 21 3"/><path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/>',
  print: '<path d="M6 9V2h12v7"/><path d="M6 18H4a2 2 0 0 1-2-2v-5a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2v5a2 2 0 0 1-2 2h-2"/><rect x="6" y="14" width="12" height="8"/>',
  mail: '<rect x="2" y="4" width="20" height="16" rx="2"/><path d="m22 7-10 6L2 7"/>',
  calendar: '<rect x="3" y="4" width="18" height="18" rx="2"/><path d="M16 2v4M8 2v4M3 10h18"/>',
  hash: '<path d="M4 9h16M4 15h16M10 3 8 21M16 3l-2 18"/>',
  money: '<rect x="2" y="6" width="20" height="12" rx="2"/><circle cx="12" cy="12" r="2"/><path d="M6 12h.01M18 12h.01"/>',
  check: '<circle cx="12" cy="12" r="9"/><path d="m8.5 12 2.5 2.5 4.5-5"/>',
  x: '<circle cx="12" cy="12" r="9"/><path d="m15 9-6 6M9 9l6 6"/>',
  close: '<path d="M18 6 6 18M6 6l12 12"/>',
  alert: '<path d="M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z"/><path d="M12 9v4M12 17h.01"/>',
  bulb: '<path d="M9 18h6M10 22h4"/><path d="M12 2a7 7 0 0 0-4 12.7V17h8v-2.3A7 7 0 0 0 12 2z"/>',
  thumb: '<path d="M7 10v12"/><path d="M15 5.9 14 10h5.8a2 2 0 0 1 2 2.3l-1.4 8A2 2 0 0 1 18.4 22H7V10l4-8a3 3 0 0 1 4 3.9z"/>',
  scan: '<path d="M3 7V5a2 2 0 0 1 2-2h2M17 3h2a2 2 0 0 1 2 2v2M21 17v2a2 2 0 0 1-2 2h-2M7 21H5a2 2 0 0 1-2-2v-2"/><path d="M7 12h10"/>',
  text: '<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/><path d="M8 8h8M8 12h5"/>',
  shield: '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/><path d="m9 12 2 2 4-4"/>',
  pulse: '<path d="M22 12h-4l-3 9L9 3l-3 9H2"/>',
  stamp: '<path d="M5 22h14"/><path d="M19.3 13.7a2.5 2.5 0 0 0-1.8-.7h-11A2.5 2.5 0 0 0 4 15.5V17a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-1.5c0-.7-.3-1.3-.7-1.8z"/><path d="M14 13V8.5C14 7 15 7 15 5a3 3 0 0 0-6 0c0 2 1 2 1 3.5V13"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  user: '<circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0 1 16 0"/>',
  pencil: '<path d="M17 3a2.8 2.8 0 1 1 4 4L7.5 20.5 2 22l1.5-5.5z"/>',
  ban: '<circle cx="12" cy="12" r="9"/><path d="m5.7 5.7 12.6 12.6"/>',
  layers: '<path d="m12 2 10 5-10 5L2 7z"/><path d="m2 17 10 5 10-5M2 12l10 5 10-5"/>',
  type: '<path d="M4 7V4h16v3M9 20h6M12 4v16"/>',
  box: '<path d="M3 7V5a2 2 0 0 1 2-2h2M17 3h2a2 2 0 0 1 2 2v2M21 17v2a2 2 0 0 1-2 2h-2M7 21H5a2 2 0 0 1-2-2v-2"/><rect x="7" y="8" width="10" height="8" rx="1"/>',
  sort: '<path d="m7 15 5 5 5-5M7 9l5-5 5 5"/>',
  play: '<path d="m6 4 14 8-14 8z"/>',
  key: '<circle cx="7.5" cy="15.5" r="5.5"/><path d="m21 2-9.6 9.6M15.5 7.5l3 3L22 7l-3-3"/>',
  undo: '<path d="M3 7v6h6"/><path d="M21 17a9 9 0 0 0-15-6.7L3 13"/>',
  inbox: '<path d="M22 12h-6l-2 3h-4l-2-3H2"/><path d="M5.5 5.1 2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.5-6.9A2 2 0 0 0 16.8 4H7.2a2 2 0 0 0-1.7 1.1z"/>',
};
const icon = (n, cls = '') => `<svg class="ic ${cls}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ICONS[n] || ''}</svg>`;
const LOGO = '<i class="sq"></i>';

/* The top bar, and the page in the frame below it. */
function shell(active) {
  const pages = [['/', 'Invoices', 'invoices', 'navDesk'], ['/?tab=review', 'Review', 'review', 'navReview'], ['/dashboard', 'Dashboard', 'chart', 'navDash'],
                 ['/vendors', 'Vendors', 'vendors', 'navVendors'], ['/report', 'Method', 'report', 'navReport']];
  const frame = document.createElement('div');
  frame.className = 'frame';
  [...document.body.children].filter(el => el.tagName !== 'SCRIPT' && !el.classList.contains('float')).forEach(el => frame.appendChild(el));
  const app = document.createElement('div');
  app.className = 'app';
  app.innerHTML = `<nav class="topnav" aria-label="Pages">
      <a class="brand" href="/" aria-label="PrismAI, home"><img class="logo" src="/static/prismai-mark.svg" alt=""><img class="word" src="/static/prismai-word.svg" alt="PrismAI"></a>
      <div class="nlinks">
        ${pages.map(([h, l, i, id]) => `<a href="${h}" id="${id}" class="ri${l === active || (active === 'Method & figures' && l === 'Method') ? ' on' : ''}"${l === active ? ' aria-current="page"' : ''}>${icon(i)}${l}${id === 'navReview' ? '<b id="navReviewN"></b>' : ''}</a>`).join('')}
        <button class="me" id="meBtn" aria-haspopup="dialog" aria-expanded="false" aria-controls="mePop" title="Your name"><span id="meInit">${icon('user')}</span></button>
      </div>
    </nav>
    <div class="mepop" id="mePop" role="dialog" aria-label="Your name" hidden>
      <label for="actor" class="lbl">Your name</label>
      <input id="actor" class="in" placeholder="e.g. Anna Keller" autocomplete="name" maxlength="60">
      <p>Recorded with every approval, rejection, correction and IBAN change.</p>
    </div>`;
  app.appendChild(frame);
  const bar = document.createElement('footer');
  bar.className = 'statusbar';
  bar.setAttribute('aria-label', 'System status');
  bar.innerHTML = '<span>Apertus-70B</span><span class="k">TabPFN v2</span><span>Data stays on-prem</span><span class="sp"></span><span class="plain">PrismAI · Elsinore Research AG, Basel</span>';
  app.appendChild(bar);
  document.body.prepend(app);
  const a = $('#actor'), pop = $('#mePop'), btn = $('#meBtn');
  const initials = () => {
    const v = a.value.trim();
    $('#meInit').innerHTML = v ? esc(v.split(/\s+/).map(w => w[0]).join('').slice(0, 2).toUpperCase()) : icon('user');
    btn.classList.toggle('set', !!v); btn.title = v || 'Your name';
  };
  a.value = localStorage.getItem('elsinore.actor') || '';
  initials();
  a.addEventListener('input', () => { localStorage.setItem('elsinore.actor', a.value.trim()); initials(); });
  a.addEventListener('keydown', e => { if (e.key === 'Enter' || e.key === 'Escape') closeMe(); });
  btn.addEventListener('click', () => pop.hidden ? openMe() : closeMe());
  document.addEventListener('mousedown', e => { if (!pop.hidden && !pop.contains(e.target) && !btn.contains(e.target)) closeMe(); });
}
function openMe(need) {
  const pop = $('#mePop'); if (!pop) return;
  pop.hidden = false; $('#meBtn').setAttribute('aria-expanded', 'true');
  pop.classList.toggle('need', !!need);
  $('#actor').focus();
}
function closeMe() { const pop = $('#mePop'); if (!pop) return; pop.hidden = true; pop.classList.remove('need'); $('#meBtn').setAttribute('aria-expanded', 'false'); }
function actor() {
  const a = $('#actor').value.trim();
  if (!a) openMe(true);
  localStorage.setItem('elsinore.actor', a);
  return a;
}
async function api(url, body) {
  const r = await fetch(url, body === undefined ? {} : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(d.detail || d.error || `HTTP ${r.status}`);
  return d;
}
