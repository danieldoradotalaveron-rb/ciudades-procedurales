const $ = (s) => document.querySelector(s);
const api = async (path, opts) => {
  const r = await fetch('/api' + path, opts);
  if (!r.ok) throw Object.assign(new Error(r.statusText), { body: await r.json().catch(() => null) });
  return r.json();
};
const post = (path, body) => api(path, { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(body || {}) });
const esc = (s) => String(s ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const STAGES = [['brief', '1 · Brief'], ['place', '2 · Lugar'], ['subject', '3 · Sujeto'], ['keys', '4 · Siluetas']];
const W = { slug: null, stage: 'brief', round: null, doc: null };
const dr = () => `/drafts/${encodeURIComponent(W.slug)}`;
const msg = (e) => alert(e.body?.detail?.why || e.body?.detail || e.message);

async function list() {
  const ds = await api('/drafts');
  $('#wdrafts').innerHTML = '<option value="">Continuar un borrador…</option>' + ds.map((d) => `<option value="${esc(d.slug)}">${esc(d.slug)} · ${esc(d.prompt.slice(0, 40))}</option>`).join('');
}
async function open(slug) {
  W.slug = slug; W.doc = await api(dr());
  $('#wbody').hidden = false; $('#wtitle').textContent = W.doc.slug + ' — ' + W.doc.prompt;
  $('#wquery').value = W.doc.choices.place_query || '';
  $('#wkeys').textContent = W.doc.keys.length + '/3';
  const c = W.doc.choices;
  $('#wchoices').textContent = ['look', 'place', 'landmark', 'keys'].map((k) => `${k}: ${c[k] ? (c[k].name || c[k].family || c[k]) : '—'}`).join(' · ');
  await loadRound();
}
async function loadRound() {
  const rs = (await api(`${dr()}/rounds`)).filter((r) => r.stage === W.stage);
  W.round = rs.length ? await api(`${dr()}/rounds/${rs[rs.length - 1].id}`) : null;
  render();
}
function render() {
  $('#wtabs').innerHTML = STAGES.map(([k, t]) => `<button data-s="${k}" class="${W.stage === k ? 'on' : ''}">${t}</button>`).join('');
  $('#wtabs').querySelectorAll('button').forEach((b) => (b.onclick = async () => { W.stage = b.dataset.s; await loadRound(); }));
  const r = W.round;
  $('#wcards').innerHTML = r ? `<div class="cards">${r.proposals.map((p, i) => `<div class="card"><div class="thumbs">${p.thumbs.map((t) => `<img src="/api${dr()}/file?path=${encodeURIComponent(t)}" alt="">`).join('')}</div>
    <div class="ctitle">${i + 1}. ${esc(p.title)}</div><div class="muted note">${esc((p.note || '').slice(0, 140))}</div><div class="muted note">${esc(p.by.how || p.by.kind)}${p.metrics?.shape_iou != null ? ' · encaje ' + p.metrics.shape_iou : ''}</div>
    <div class="row"><button data-n="${i + 1}">Esta</button></div></div>`).join('')}</div>`
    : '<div class="muted">Pulsa «Otra tanda» para proponer 5.</div>';
  $('#wcards').querySelectorAll('[data-n]').forEach((b) => (b.onclick = async () => {
    try { await post(`${dr()}/rounds/${r.id}/choose`, { n: Number(b.dataset.n) }); await open(W.slug); } catch (e) { msg(e); }
  }));
}
async function propose(action) {
  try { await post(`${dr()}/rounds`, { stage: W.stage, action }); } catch (e) { msg(e); }
}

$('#newvideo').onclick = async () => { await list(); $('#wizard').showModal(); };
$('#wclose').onclick = () => $('#wizard').close();
$('#wdrafts').onchange = () => $('#wdrafts').value && open($('#wdrafts').value);
$('#wcreate').onclick = async () => {
  try { await post('/drafts', { slug: $('#wslug').value.trim(), prompt: $('#wprompt').value.trim() }); await open($('#wslug').value.trim()); } catch (e) { msg(e); }
};
['wtone', 'wprog'].forEach((id) => ($('#' + id).onchange = async () => { await post(`${dr()}/set`, { tone: $('#wtone').value || undefined, progression: $('#wprog').value }); }));
$('#wsetq').onclick = async () => { await post(`${dr()}/set`, { place_query: $('#wquery').value }); await open(W.slug); };
[1, 2, 3].forEach((n) => ($(`#wfile${n}`).onchange = async (ev) => {
  const f = ev.target.files[0]; if (!f) return;
  try { await api(`${dr()}/keys/${n}`, { method: 'PUT', body: await f.arrayBuffer() }); await open(W.slug); } catch (e) { msg(e); }
}));
$('#wmore').onclick = () => propose(W.round ? 'other' : 'start');
$('#wmake').onclick = async () => { try { await post(`${dr()}/create-scene`); $('#wizard').close(); } catch (e) { msg(e); } };
new EventSource('/api/events').onmessage = (m) => {
  const ev = JSON.parse(m.data);
  if (ev.type === 'job' && ev.job.kind === 'round' && ev.job.status === 'done' && W.slug && $('#wizard').open) loadRound();
  if (ev.type === 'job' && ev.job.kind === 'new' && ev.job.status === 'done') location.reload();
};
