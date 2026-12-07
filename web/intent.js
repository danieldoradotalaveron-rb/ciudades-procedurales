const $ = (s) => document.querySelector(s);
const api = async (path, opts) => {
  const r = await fetch('/api' + path, opts);
  if (!r.ok) throw Object.assign(new Error(r.statusText), { body: await r.json().catch(() => null) });
  return r.json();
};
const post = (path, body) => api(path, { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(body || {}) });
const esc = (s) => String(s ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const slug = () => document.querySelector('#scene').value;
const sc = () => `/scenes/${encodeURIComponent(slug())}`;
const I = { intent: null };
const ICON = { ok: '✔', approximate: '≈', missing: '✘', info: '·' };
const msg = (e) => alert(e.body?.detail?.why || (typeof e.body?.detail === 'string' ? e.body.detail : '') || e.message);
const DIMS = [['world', 'Mundo'], ['props', 'Objetos'], ['events', 'Eventos'], ['style', 'Estilo'], ['motion', 'Movimiento'], ['composition', 'Composición']];

function lockedPaths() { return new Set((I.intent?.locks || []).map((l) => l.path)); }
function leafPaths(it) {
  const out = [];
  const walk = (o, p) => { for (const [k, v] of Object.entries(o || {})) { const q = p ? `${p}.${k}` : k; if (v && typeof v === 'object' && !Array.isArray(v)) walk(v, q); else if (v !== null && v !== '' && !(Array.isArray(v) && !v.length)) out.push([q, v]); } };
  for (const [d] of DIMS) if (it[d] !== undefined) walk({ [d]: it[d] }, '');
  return out;
}

function renderIntent() {
  const it = I.intent; if (!it) { $('#iform').innerHTML = ''; return; }
  const locked = lockedPaths();
  const chips = (key, label) => `<div class="row"><b>${label}</b>${(it[key] || []).map((a, i) => `<span class="chip">${esc(a)}<button data-del="${key}:${i}">×</button></span>`).join('')}<input class="chipin" data-add="${key}" placeholder="añadir"></div>`;
  const leaves = leafPaths(it).map(([p, v]) => `<span class="chip ${locked.has(p) ? 'lock' : ''}" title="${esc(JSON.stringify(v))}">${locked.has(p) ? '🔒 ' : ''}${esc(p)} = ${esc(Array.isArray(v) ? v.map((x) => x.recipe || x.id || x).join(', ') : v)} <button data-lock="${esc(p)}">${locked.has(p) ? 'soltar' : 'fijar'}</button></span>`).join('');
  $('#iform').innerHTML = chips('adjectives', 'Adjetivos') + chips('must_have', 'Debe estar') + chips('must_not', 'No debe aparecer') +
    `<div class="row"><b>Seis dimensiones</b> <span class="muted">(fijar = candado: ningún agente lo cambia)</span></div><div>${leaves}</div>`;
  document.querySelectorAll('[data-del]').forEach((b) => (b.onclick = () => { const [k, i] = b.dataset.del.split(':'); it[k].splice(Number(i), 1); renderIntent(); }));
  document.querySelectorAll('[data-add]').forEach((inp) => (inp.onkeydown = (ev) => { if (ev.key === 'Enter' && inp.value.trim()) { it[inp.dataset.add].push(inp.value.trim().toLowerCase()); renderIntent(); } }));
  document.querySelectorAll('[data-lock]').forEach((b) => (b.onclick = () => {
    const p = b.dataset.lock; const i = it.locks.findIndex((l) => l.path === p);
    if (i >= 0) it.locks.splice(i, 1); else it.locks.push({ path: p, reason: 'fijado en el editor' });
    renderIntent();
  }));
}

function renderReport(rep) {
  if (!rep || !rep.issues?.length) { $('#ireport').innerHTML = rep ? '<div class="st-ok">La intención es coherente y se puede representar entera.</div>' : ''; return; }
  $('#ireport').innerHTML = rep.issues.map((i, n) => `<div class="q"><span class="${i.severity === 'error' ? 'st-missing' : 'st-approximate'}">[${esc(i.severity)}]</span> ${esc(i.path || '')}: ${esc(i.message)}${i.owner ? ` <span class="tag">${esc(i.owner)}</span>` : ''}
    <div>${(i.alternatives || []).map((a, j) => `<button data-alt="${n}:${j}">usar ${esc(a.path)} = ${esc(JSON.stringify(a.value))}</button><span class="muted"> ${esc(a.why || '')}</span> `).join('')}</div></div>`).join('');
  document.querySelectorAll('[data-alt]').forEach((b) => (b.onclick = () => {
    const [n, j] = b.dataset.alt.split(':').map(Number); const a = rep.issues[n].alternatives[j];
    const parts = a.path.split('.'); let cur = I.intent; parts.slice(0, -1).forEach((k) => (cur = cur[k])); cur[parts.at(-1)] = a.value;
    renderIntent(); check();
  }));
}

async function check() { try { renderReport(await post(`${sc()}/intent/check`, { intent: I.intent })); } catch (e) { msg(e); } }

function renderExplanation(r) {
  const cost = r.cost ? (r.cost.error ? esc(r.cost.error) : `rehace ${r.cost.stages.join('+') || 'nada'} · ~${r.cost.seconds} s`) : '';
  $('#iexpl').innerHTML = `<div class="muted">${cost}</div><table>${r.explanation.map((e) => `<tr><td class="st-${e.status}">${ICON[e.status] || '·'} ${esc(e.asked)}</td><td>${esc(e.piece)}</td><td class="muted">${esc(e.note || '')}</td></tr>`).join('')}</table>`;
}

$('#iparse').onclick = async () => {
  const text = $('#itext').value.trim(); if (!text) return;
  try {
    const r = await post(`${sc()}/intent/parse`, { text });
    I.intent = r.intent;
    $('#iinfo').textContent = `Leído con ${r.info.model ? 'el modelo ' + r.info.model + ' y ' : ''}reglas · ${r.info.reason}`;
    $('#iev').innerHTML = r.evidence.map((e) => `<span class="chip" title="${esc(e.kind)}">${esc(e.text)} → ${esc(e.as)}</span>`).join('') + (r.leftovers.length ? `<div class="st-approximate">Sin reconocer: ${r.leftovers.map(esc).join(' · ')}</div>` : '');
    renderIntent(); renderReport(r.report); $('#iexpl').innerHTML = '';
  } catch (e) { msg(e); }
};
$('#icompose').onclick = async () => { if (!I.intent) return; try { renderExplanation(await post(`${sc()}/intent/compose`, { intent: I.intent, keep_hero: $('#ikeep').checked })); } catch (e) { msg(e); } };
$('#iapply').onclick = async () => {
  if (!I.intent) return;
  const body = { intent: I.intent, keep_hero: $('#ikeep').checked };
  try { await post(`${sc()}/intent/apply`, body); location.reload(); }
  catch (e) {
    const d = e.body?.detail;
    if (d?.needs_confirm && confirm(`Esto rehace el render (~${d.cost.seconds} s). ¿Continuar?`)) { try { await post(`${sc()}/intent/apply`, { ...body, confirm: true }); location.reload(); } catch (e2) { msg(e2); } }
    else if (!d?.needs_confirm) msg(e);
  }
};
document.querySelector('#intentd').addEventListener('toggle', async (ev) => {
  if (!ev.target.open || I.intent) return;
  try { const r = await api(`${sc()}/intent`); if (r.intent) { I.intent = r.intent; $('#itext').value = r.intent.prompt; renderIntent(); renderReport(r.report); } } catch (e) { /* no intent yet */ }
});
