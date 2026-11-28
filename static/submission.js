// Submission advisor (D24, D64): would submitting the pending confirmations
// (awaiting marks and paper cards) reach a new award or endorsement level?
// Read-only except for the "Held" tick boxes, which never change a count.

const $ = (id) => document.getElementById(id);
const n = (x) => Number(x).toLocaleString();
let data = null;

function chip(r) {
  if (r.crosses && r.crosses.length) return `<span class="chipx cross">→ ${n(r.crosses[r.crosses.length - 1])}</span>`;
  if (r.status === 'done') return r.unknown_above ? '<span class="chipx far" title="ARRL\'s step rule above 300 is unclear">?</span>' : '<span class="chipx far">complete</span>';
  return `<span class="chipx ${r.status === 'close' ? 'near' : 'far'}">${n(r.to_go)} to go</span>`;
}

function heldTag(x) {
  if (x.held) return '<span class="tag held">HELD</span>';
  if (x.earned) return '<span class="tag earned" title="You qualify, but haven\'t ticked Held">EARNED · NOT CLAIMED</span>';
  return '';
}

function heldBox(id, checked) {
  return `<label class="chk small heldbox"><input type="checkbox" data-held="${esc(id)}"${checked ? ' checked' : ''}> Held</label>`;
}

function bar(r) {
  const top = r.next || r.if_submitted || 1;
  const w = Math.min(100, Math.round((r.if_submitted / top) * 100));
  return `<div class="bar"><i class="${r.pending ? 'p' : ''}" style="width:${w}%"></i></div>`;
}

function rowHtml(r) {
  const nextTxt = r.next ? `${n(r.next)}${r.next === r.base && !r.earned ? ' <span class="muted small">award</span>' : ''}` : '—';
  return `<tr><td>${esc(r.label)} ${heldTag(r)}</td><td class="n">${n(r.credited)}</td>
    <td class="n${r.pending ? ' pend' : ''}">${r.pending ? '+' + n(r.pending) : '—'}</td><td class="n">${n(r.if_submitted)}</td>
    <td class="n">${nextTxt}</td><td>${bar(r)}</td><td>${chip(r)}</td><td>${heldBox(r.id, r.held)}</td></tr>`;
}

function banner(d) {
  if (d.crossing.length) {
    return `<section class="notice ok"><div><div class="t">Submit now: this would reach ${d.crossing.length === 1 ? 'a new level' : 'new levels'}</div>
      <div class="small" style="margin-top:6px">${d.crossing.map((c) => `<span class="chipx cross">${esc(c)}</span>`).join(' ')}
      · from ${n(d.pending_total)} pending credit${d.pending_total === 1 ? '' : 's'}</div></div></section>`;
  }
  const close = d.closest.map((c) => `<b>${esc(c.label)}</b> needs ${n(c.to_go)} more for ${n(c.next)}`).join('; ');
  return `<section class="notice held"><div><div class="t">Not yet: submitting now would not reach a new award or endorsement</div>
    <div class="small" style="margin-top:6px">${n(d.pending_total)} pending credit${d.pending_total === 1 ? '' : 's'} (awaiting marks and paper cards).${close ? ` Closest: ${close}.` : ''}</div></div></section>`;
}

function render() {
  const d = data;
  if (d.no_data) {
    $('main').innerHTML = '<section class="panel"><p>No matrix imported yet. <a href="/import">Import your LoTW matrix</a> first.</p></section>';
    return;
  }
  const rows = d.rows;
  const group = (g) => rows.filter((r) => r.group === g).map(rowHtml).join('');
  const chal = rows.find((r) => r.id === 'CHALLENGE');
  const hrm = d.honor_roll.find((h) => h.id === 'HR_MIXED');
  const f = d.five_band;
  const box = (x) => `<div class="${x.done ? 'ok' : ''}"><b>${esc(x.label)}</b><div class="small">${n(x.if_submitted)}${x.done ? ' ✓' : x.crosses ? ' → 100' : ` · ${n(x.to_go)} to go`}</div></div>`;
  $('main').innerHTML = `
    ${banner(d)}
    <section class="stats">
      <div class="stat panel"><div class="k">PENDING CREDITS</div><div class="v">${n(d.pending_total)} <small>slots</small></div><div class="small muted">awaiting marks + paper cards</div></div>
      <div class="stat panel${d.crossing.length ? ' hot' : ''}"><div class="k">WOULD CROSS A LEVEL</div><div class="v">${d.crossing.length} <small>award${d.crossing.length === 1 ? '' : 's'}</small></div></div>
      <div class="stat panel"><div class="k">CHALLENGE</div><div class="v">${n(chal.if_submitted)} <small>if submitted</small></div><div class="small muted">${n(chal.credited)} credited · next ${chal.next ? n(chal.next) : '—'}</div></div>
      <div class="stat panel"><div class="k">HONOR ROLL (MIXED)</div><div class="v">${n(hrm.hr_to_go)} <small>to go</small></div><div class="small muted">${n(hrm.if_submitted)} if submitted · ${n(hrm.honor_roll)} needed</div></div>
    </section>
    <section class="panel" style="display:flex;flex-direction:column;gap:12px">
      <div class="head"><h2>Awards and endorsements</h2><span class="small muted">one row per award in your profile</span></div>
      <div class="tblwrap"><table class="adv">
        <tr><th>Award</th><th class="n">Credited</th><th class="n">Pending</th><th class="n">If submitted</th><th class="n">Next level</th><th>Progress</th><th>Status</th><th></th></tr>
        <tr class="grp"><td colspan="8">MODE AWARDS · stickers every 50 to 250, every 25 to 300, then every 5</td></tr>${group('mode')}
        <tr class="grp"><td colspan="8">BAND AWARDS · 40–10 m as above; 160, 80, 6 m (and 2 m, Satellite) every 25 from 125, every 10 above 200, every 5 from 250</td></tr>${group('band')}
        <tr class="grp"><td colspan="8">DXCC CHALLENGE · band slots 160–6 m, levels every 500 from 1,000</td></tr>${group('challenge')}
      </table></div>
      <div class="legend2"><span><span class="chipx cross">→ 300</span> submitting reaches this level</span><span><span class="chipx near">2 to go</span> within ${d.close}</span><span><span class="pend">+3</span> pending: awaiting marks and paper cards (in hand or submitted)</span></div>
    </section>
    <div class="two">
      <section class="panel" style="display:flex;flex-direction:column;gap:12px">
        <div class="head"><h2>5-Band DXCC</h2><span>${f.held ? '<span class="tag held">HELD</span>' : f.qualified ? '<span class="tag earned">QUALIFIED · NOT CLAIMED</span>' : f.crosses ? '<span class="chipx cross">→ QUALIFIES</span>' : ''} ${heldBox('5BDXCC', f.held)}</span></div>
        <div class="small muted">100 current entities on each of 80, 40, 20, 15 and 10 m. Band endorsements: 100 on 160, 30, 17, 12 or 6 m (2 m too, if it's in your profile).</div>
        <div class="bandgrid">${f.bands.map(box).join('')}</div>
        ${f.endorsements.length ? `<div class="small muted">Endorsement bands</div><div class="bandgrid">${f.endorsements.map(box).join('')}</div>` : ''}
      </section>
      <section class="panel" style="display:flex;flex-direction:column;gap:12px">
        <div class="head"><h2>Honor Roll</h2><span class="small muted">top 10 of the ${n(d.current_entities)} current entities: ${n(hrm.honor_roll)}</span></div>
        <div class="tblwrap"><table class="adv" style="min-width:0">
          <tr><th>Award</th><th class="n">If submitted</th><th class="n">Honor Roll</th><th class="n">#1 Honor Roll</th><th></th></tr>
          ${d.honor_roll.map((h) => `<tr><td>${esc(h.label)} ${heldTag(h)}</td><td class="n">${n(h.if_submitted)}</td>
            <td class="n">${h.hr_to_go ? n(h.hr_to_go) + ' to go' : '✓'}</td><td class="n">${h.one_to_go ? n(h.one_to_go) + ' to go' : '✓'}</td><td>${heldBox(h.id, h.held)}</td></tr>`).join('')}
        </table></div>
        <div class="small muted">Honor Roll exists for Mixed, Phone, CW and Digital only.</div>
      </section>
    </div>
    <div class="small muted">Levels come from ARRL's DXCC endorsement and award pages and live in a data file. Pending is never counted as credit; this page only shows "if submitted". Won't-submit marks and Log check WORKED contacts are left out. The next level is the one above your credited count, so it reflects stickers you've earned whether or not you've claimed them. <b>Held</b> is your own note that an award was issued; it never changes a count. <span id="heldmsg" role="status"></span></div>`;
  document.querySelectorAll('[data-held]').forEach((b) => (b.onchange = saveHeld));
}

async function saveHeld() {
  const boxes = [...document.querySelectorAll('[data-held]')];
  boxes.forEach((b) => { b.disabled = true; });
  // Keep awards held but not shown (for example a band since removed from the profile).
  const shown = new Set(boxes.map((b) => b.dataset.held));
  const held = (data.held || []).filter((x) => !shown.has(x))
    .concat(boxes.filter((b) => b.checked).map((b) => b.dataset.held));
  try {
    const res = await api('/api/settings/held', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ held }) });
    data.held = res.held;
  } catch (err) {
    boxes.forEach((b) => { b.disabled = false; });
    $('heldmsg').innerHTML = `<span class="err">Not saved: ${esc(err.message)}</span>`;
    return;
  }
  try {
    data = await api('/api/submission');
    render();
  } catch (err) {
    boxes.forEach((b) => { b.disabled = false; });
    $('heldmsg').innerHTML = `<span class="err">Saved, but the page couldn't refresh: ${esc(err.message)}</span>`;
  }
}

(async function init() {
  renderChrome({ title: 'Submission advisor', subtitle: 'What submitting your pending confirmations would earn' });
  try {
    data = await api('/api/submission');
    render();
  } catch (err) { showError('main', err); }
})();
