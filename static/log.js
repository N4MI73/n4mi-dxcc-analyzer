// Log check: worked, not confirmed (D62). Upload ADIF exports; review the
// contacts that would fill a still-needed slot; add the ones worth chasing
// as WORKED. Nothing from the log is kept on the server except the contacts
// added and the date of the last log import.

const state = { last: null, rep: null, view: 'all', hideAdded: true, picked: new Set(), busy: false };
const $ = (id) => document.getElementById(id);
const rowKey = (r) => [r.dxcc, r.band || '', r.mode, r.call, r.qso_date, r.time_on].join('|');
const fillChips = (r) => `<span class="fill">${r.fills.map((f) => `<span class="chip2${r.open.includes(f) ? '' : ' cov'}" title="${r.open.includes(f) ? 'Still needed' : 'Already covered'}">${esc(f === 'MIXED' ? 'Mixed' : label(f))}</span>`).join('')}</span>`;

function statusOf(r) {
  if (r.added) return '<span class="tag worked">WORKED · added</span>';
  const cov = Object.values(r.covered || {}).flat();
  const out = [];
  if (cov.includes('awaiting')) out.push('<span class="tag await">AWAITING</span>');
  if (cov.includes('card')) out.push(`<span class="tag card">${CARD_ICON}CARD</span>`);
  if (cov.includes('worked')) out.push('<span class="tag worked">WORKED</span>');
  if (out.length && !r.open.length) out.push('<span class="muted small">already covered</span>');
  return out.join(' ');
}

function rowHtml(r, i) {
  const can = !r.added && r.open.length > 0;
  const k = rowKey(r);
  return `<tr class="${r.added ? 'added' : ''}"><td class="chk"><input type="checkbox" data-i="${i}" aria-label="Add ${esc(r.call)} ${esc(r.qso_date)}"${can ? '' : ' disabled'}${can && state.picked.has(k) ? ' checked' : ''}></td>
    <td class="px">${esc(r.prefix || '—')}</td><td><a href="/entity#${r.dxcc}">${esc(r.name)}</a></td>
    <td class="num">${esc(r.call)}</td><td class="num">${esc(r.qso_date)}${r.time_on ? ` ${esc(r.time_on)}` : ''}</td>
    <td class="num">${r.band ? esc(label(r.band)) : '—'}</td><td class="num" title="Logged as ${esc(r.logged_mode)}">${esc(label(r.mode))}</td>
    <td>${fillChips(r)}</td><td>${statusOf(r)}</td></tr>`;
}

function uploadPanel() {
  return `<section class="panel" style="display:flex;flex-direction:column;gap:14px">
    <h2>Check a log</h2>
    <div class="small muted">Export your log as ADIF (.adi) from N3FJP, QRZ.com or any logger, and choose one or more files (up to 5, 25 MB each).
      Only contacts made as your callsign from the matrix are checked. The app keeps nothing from the files except the contacts you add below.</div>
    <div class="uprow">
      <input type="file" id="files" accept=".adi,.adif,.txt" multiple>
      <button class="btn primary" id="run">Check log</button>
      <span class="lastimp">Last log import: <b>${state.last ? esc(state.last) : 'never'}</b>${state.last ? ' · start your next export from this date' : ''}</span>
    </div>
    <div id="runmsg" role="status"></div>
  </section>`;
}

function reportHtml() {
  const r = state.rep;
  if (!r) return '';
  const skipped = Object.entries(r.skipped_calls || {});
  const notes = [
    `${r.records.toLocaleString()} records in ${r.files.length} file${r.files.length > 1 ? 's' : ''}`,
    r.duplicates ? `${r.duplicates.toLocaleString()} duplicates removed` : '',
    skipped.length ? `skipped (other callsign): ${skipped.map(([c, n]) => `${esc(c)} ${n}`).join(', ')}` : '',
    r.credited ? `${r.credited.toLocaleString()} add nothing new` : '',
    r.outside ? `${r.outside} outside your profile` : '',
    r.partial ? '<span class="amber">a file ended part-way through a contact; that contact was ignored</span>' : '',
  ].filter(Boolean).join(' · ');
  const cands = r.candidates;
  const nNew = cands.filter((x) => x.new).length;
  const shown = cands.filter((x) => (state.view === 'all' || (state.view === 'new') === x.new) && !(state.hideAdded && x.added));
  const groups = [['NEW ENTITIES', 'each confirmation adds Mixed, its band and its mode', shown.filter((x) => x.new)],
    ['BAND AND MODE SLOTS', 'entities you already have, on a band or mode still needed', shown.filter((x) => !x.new)]];
  const body = groups.filter((g) => g[2].length).map(([h, sub, rows]) =>
    `<tr class="grp"><td colspan="9">${h} · ${rows.length} contact${rows.length > 1 ? 's' : ''} · ${sub}</td></tr>${rows.map((x) => rowHtml(x, cands.indexOf(x))).join('')}`).join('');
  const markIt = r.mark_it.length ? `<section class="notice held"><div style="min-width:0;flex:1">
      <div class="t">Mark it: ${r.mark_it.length} contact${r.mark_it.length > 1 ? 's' : ''} your log shows as LoTW-confirmed, but the slot isn't credited or marked</div>
      <div class="small" style="margin:6px 0 10px">Probably awaiting credit. Setting an Awaiting mark keeps the Account Status check in step. The matrix stays the authority.</div>
      <div class="tblwrap"><table class="adv" style="min-width:0"><tr><th>Prefix</th><th>Entity</th><th>Call</th><th>Date</th><th>Band</th><th>Mode</th><th>Would fill</th><th></th></tr>
      ${r.mark_it.map((x, i) => `<tr><td class="px">${esc(x.prefix || '—')}</td><td><a href="/entity#${x.dxcc}">${esc(x.name)}</a></td><td class="num">${esc(x.call)}</td>
        <td class="num">${esc(x.qso_date)}</td><td class="num">${x.band ? esc(label(x.band)) : '—'}</td><td class="num">${esc(label(x.mode))}</td><td>${fillChips(x)}</td>
        <td>${x.marked ? '<span class="tag await">AWAITING</span>' : `<button class="btn small" data-mark="${i}">Mark awaiting</button>`}</td></tr>`).join('')}
      </table></div></div></section>` : '';
  const unplaced = r.unplaced.length ? `<details class="panel"><summary><b>Couldn't place: ${r.unplaced.length} contact${r.unplaced.length > 1 ? 's' : ''}</b> <span class="muted small">· listed, never guessed</span></summary>
      <div class="tblwrap"><table class="adv" style="min-width:0;margin-top:10px"><tr><th>Call</th><th>Date</th><th>Band</th><th>Mode</th><th>Reason</th></tr>
      ${r.unplaced.map((u) => `<tr><td class="num">${esc(u.call || '—')}</td><td class="num">${esc(u.qso_date || '—')}</td><td class="num">${esc(u.band || '—')}</td><td class="num">${esc(u.mode || '—')}</td><td class="small">${esc(u.reason)}</td></tr>`).join('')}
      </table></div></details>` : '';
  const picked = state.picked.size;
  return `
    <section class="stats" aria-label="Summary">
      <div class="stat panel"><div class="k">CONTACTS READ</div><div class="v">${r.read.toLocaleString()}</div></div>
      <div class="stat panel${cands.length ? ' hot' : ''}"><div class="k">COULD FILL A SLOT</div><div class="v">${cands.length} <small>contacts</small></div></div>
      <div class="stat panel"><div class="k">NEW ENTITIES</div><div class="v">${r.new_entities} <small>entities</small></div></div>
      <div class="stat panel"><div class="k">COULDN'T PLACE</div><div class="v">${r.unplaced.length} <small>contacts</small></div></div>
    </section>
    <div class="small muted">${notes}</div>
    ${markIt}
    <section class="panel" style="display:flex;flex-direction:column;gap:14px">
      <div class="actions"><h2>Could fill a slot if confirmed</h2>
        <div class="filters2">
          <button class="btn pill small" data-view="all" aria-pressed="${state.view === 'all'}">All ${cands.length}</button>
          <button class="btn pill small" data-view="new" aria-pressed="${state.view === 'new'}">New entities ${nNew}</button>
          <button class="btn pill small" data-view="slots" aria-pressed="${state.view === 'slots'}">Band and mode slots ${cands.length - nNew}</button>
          <label class="chk small"><input type="checkbox" id="hideadded"${state.hideAdded ? ' checked' : ''}> Hide contacts already added</label>
        </div></div>
      ${body ? `<div class="tblwrap"><table class="adv"><tr><th></th><th>Prefix</th><th>Entity</th><th>Call</th><th>Date (UTC)</th><th>Band</th><th>Mode</th><th>Would fill</th><th>Status</th></tr>${body}</table></div>`
        : '<p class="muted">Nothing to show here.</p>'}
      <div class="actions">
        <div class="uprow"><button class="btn primary" id="add"${picked && !state.busy ? '' : ' disabled'}>Add ${picked || ''} selected as WORKED</button>
          <button class="btn small" id="csv">Download CSV</button><span id="addmsg" role="status" class="small"></span></div>
        <div class="muted small">WORKED is never a credit. It clears itself when an import shows the slot credited.</div>
      </div>
    </section>
    ${unplaced}
    <div class="small muted">Not checked: whether a contact was made before an entity became valid for DXCC (rare; see the guide).</div>`;
}

function render() {
  $('main').innerHTML = uploadPanel() + reportHtml();
  wire();
}

function csv() {
  const q = (v) => `"${String(v ?? '').replace(/"/g, '""')}"`;
  const lines = [['Entity', 'Prefix', 'DXCC', 'Call', 'Date', 'Time', 'Band', 'Mode', 'Logged mode', 'Would fill', 'Still open', 'Status'].map(q).join(',')];
  for (const r of state.rep.candidates) {
    const st = r.added ? 'WORKED' : Object.values(r.covered || {}).flat().join(' ');
    const f = (xs) => xs.map((x) => (x === 'MIXED' ? 'Mixed' : label(x))).join(' ');
    // A leading '=' etc. is neutralised so a spreadsheet never runs it as a formula.
    lines.push([r.name, r.prefix, r.dxcc, r.call, r.qso_date, r.time_on, r.band ? label(r.band) : '', label(r.mode), r.logged_mode,
      f(r.fills), f(r.open), st].map((v) => q(/^[=+\-@]/.test(String(v)) ? `'${v}` : v)).join(','));
  }
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([lines.join('\r\n') + '\r\n'], { type: 'text/csv' }));
  a.download = `log_check_${(state.rep.last_import || 'report')}.csv`;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}

async function run() {
  const files = $('files').files;
  if (!files.length) { $('runmsg').innerHTML = '<span class="err">Choose one or more ADIF files first.</span>'; return; }
  const fd = new FormData();
  for (const f of files) fd.append('files', f);
  $('run').disabled = true;
  $('runmsg').innerHTML = '<span class="muted">Reading the log…</span>';
  try {
    state.rep = await api('/api/logcheck', { method: 'POST', body: fd });
    state.last = state.rep.last_import;
    state.picked.clear();
    render();
  } catch (err) {
    $('run').disabled = false;
    $('runmsg').innerHTML = `<div class="notice bad" role="alert"><div><div class="t">The log wasn't read</div><div>${esc(err.message)}</div></div></div>`;
  }
}

async function addPicked() {
  const rows = state.rep.candidates.filter((r) => state.picked.has(rowKey(r)));
  state.busy = true;
  $('add').disabled = true;
  try {
    const res = await postJSON('/api/worked', { contacts: rows.map((r) => ({ dxcc: r.dxcc, band: r.band, mode: r.mode,
      call: r.call, qso_date: r.qso_date, time_on: r.time_on })) });
    rows.forEach((r) => { r.added = true; });
    state.picked.clear();
    state.busy = false;
    render();
    $('addmsg').textContent = `Added ${res.added} as WORKED.`;
  } catch (err) {
    state.busy = false;
    $('add').disabled = false;
    $('addmsg').innerHTML = `<span class="err">${esc(err.message)}</span>`;
  }
}

async function markAwaiting(i, btn) {
  const r = state.rep.mark_it[i];
  btn.disabled = true;
  const note = `Log check: ${r.call} ${r.qso_date}`;
  const errs = [];
  for (const c of r.open) {
    try { await postJSON('/api/marks', { dxcc: r.dxcc, category: c, state: 'awaiting', note }); }
    catch (err) { errs.push(`${c === 'MIXED' ? 'Mixed' : label(c)}: ${err.message}`); }
  }
  if (errs.length) { btn.disabled = false; btn.title = errs.join('\n'); btn.textContent = 'Retry'; return; }
  r.marked = true;
  render();
}

function wire() {
  $('run').onclick = run;
  if (!state.rep) return;
  document.querySelectorAll('[data-view]').forEach((b) => (b.onclick = () => { state.view = b.dataset.view; render(); }));
  $('hideadded').onchange = (e) => { state.hideAdded = e.target.checked; render(); };
  document.querySelectorAll('input[data-i]').forEach((b) => (b.onchange = () => {
    const k = rowKey(state.rep.candidates[Number(b.dataset.i)]);
    if (b.checked) state.picked.add(k); else state.picked.delete(k);
    const n = state.picked.size;
    $('add').disabled = !n || state.busy;
    $('add').textContent = `Add ${n || ''} selected as WORKED`;
  }));
  $('add').onclick = addPicked;
  $('csv').onclick = csv;
  document.querySelectorAll('[data-mark]').forEach((b) => (b.onclick = () => markAwaiting(Number(b.dataset.mark), b)));
}

(async function init() {
  renderChrome({ title: 'Log check', subtitle: 'Worked, not yet confirmed: contacts in your log that would fill a still-needed slot' });
  try {
    state.last = (await api('/api/logcheck')).last_import;
    render();
  } catch (err) { showError('main', err); }
})();
