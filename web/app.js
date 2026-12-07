const $ = (s) => document.querySelector(s);
const api = async (path, opts) => {
  const r = await fetch('/api' + path, opts);
  if (!r.ok) throw Object.assign(new Error(r.statusText), { status: r.status, body: await r.json().catch(() => null) });
  return r.json();
};
const post = (path, body) => api(path, { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(body || {}) });
const esc = (s) => String(s ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));

const S = { slug: null, info: null, tab: 'frame', frame: 0, jobs: new Map(), round: null, axis: '', picked: new Set(), stage: localStorage.getItem('studio.stage') || 'look', rounds: [] };
const STAGES = [['look', 'Look'], ['camera', 'Cámara'], ['planes', 'Planos'], ['timeline', 'Timeline'], ['text', 'Texto'], ['intent', 'Intención']];

async function loadScenes() {
  const scenes = await api('/scenes');
  $('#scene').innerHTML = scenes.map((s) => `<option value="${esc(s.slug)}">${esc(s.slug)}${s.read_only ? ' (lectura)' : ''}</option>`).join('');
  $('#scene').onchange = () => open($('#scene').value);
  return scenes;
}

async function boot() {
  const scenes = await loadScenes();
  const saved = localStorage.getItem('studio.scene');
  const pick = scenes.find((s) => s.slug === saved) || scenes[0];
  if (pick) { $('#scene').value = pick.slug; await open(pick.slug); }
  listen();
  (await api('/jobs')).forEach((j) => S.jobs.set(j.id, j));
  renderJobs();
}

async function open(slug) {
  S.slug = slug; localStorage.setItem('studio.scene', slug);
  S.info = await api(`/scenes/${encodeURIComponent(slug)}`);
  S.frame = S.info.keys[0]?.frame ?? 0;
  S.tab = 'frame';
  renderScene();
  await renderTree(); await renderQuestions();
  S.rounds = await api(`/scenes/${encodeURIComponent(slug)}/rounds`);
  await loadRound();
}

function renderScene() {
  const i = S.info, n = i.output?.frames || 0;
  $('#where').textContent = i.errors.length ? i.errors.join(' · ') : `${i.output?.width}×${i.output?.height} · ${i.output?.fps} fps · ${n} frames`;
  const tabs = [['frame', 'Frame final'], ['playblast', 'Playblast'], ['keys', 'Keys'], ['previews', 'Previsualizaciones'], ['sheets', 'Hojas'], ['audio', 'Sonido']];
  $('#tabs').innerHTML = tabs.map(([k, t]) => `<button data-t="${k}" class="${S.tab === k ? 'on' : ''}">${t}</button>`).join('');
  $('#tabs').querySelectorAll('button').forEach((b) => (b.onclick = () => { S.tab = b.dataset.t; renderScene(); }));
  const m = $('#media'), base = `/api/scenes/${encodeURIComponent(S.slug)}`;
  const file = (p) => `${base}/file?path=${encodeURIComponent(p)}`;
  if (S.tab === 'frame') m.innerHTML = `<img alt="frame ${S.frame}" src="${base}/frame/${S.frame}" onerror="this.replaceWith(Object.assign(document.createElement('div'),{className:'empty',textContent:'Ese frame no está en la caché de post.'}))">`;
  else if (S.tab === 'playblast') m.innerHTML = i.previews.playblast ? `<video controls loop src="${file(i.previews.playblast)}"></video>` : '<div class="empty">Sin playblast.</div>';
  else if (S.tab === 'keys') m.innerHTML = i.previews.keys.length ? i.previews.keys.map((k) => `<img style="max-height:50vh;margin:4px" src="${file(k)}" alt="${esc(k)}">`).join('') : '<div class="empty">Esta escena no tiene siluetas.</div>';
  else if (S.tab === 'sheets') m.innerHTML = i.previews.sheets.length ? i.previews.sheets.map((k) => `<img style="max-height:60vh;margin:4px" src="${file(k)}" alt="${esc(k)}">`).join('') : '<div class="empty">Aún no hay hojas: lanza «Evaluar».</div>';
  else if (S.tab === 'audio') { audioPanel(m, i, file); }
  else m.innerHTML = i.previews.frames.length ? i.previews.frames.map((k) => `<img style="max-height:50vh;margin:4px" src="${file(k)}" alt="${esc(k)}">`).join('') : '<div class="empty">Sin previsualizaciones.</div>';
  renderTimeline(); renderStages();
}

async function audioPanel(m, i, file) {
  m.innerHTML = `<div>${i.previews.audio ? `<audio controls loop src="${file(i.previews.audio)}?t=${Date.now()}"></audio><div class="muted" id="ameas"></div>` : '<div class="empty">Sin audio de previsualización.</div>'}
    <div class="row" style="justify-content:center;margin-top:8px"><button id="mkaudio">Generar audio (CPU)</button></div></div>`;
  $('#mkaudio').onclick = () => post('/jobs', { kind: 'audio', slug: S.slug }).catch((e) => alert(e.body?.detail || e.message));
  if (i.previews.audio) {
    const a = await api(`/scenes/${encodeURIComponent(S.slug)}/audio`);
    if ($('#ameas') && a.lufs !== undefined) $('#ameas').textContent = `${a.seconds} s · ${a.lufs} LUFS · pico ${a.true_peak_dbtp} dBTP · ${a.channels} canales`;
  }
}

function renderTimeline() {
  const i = S.info, n = i.output?.frames || 1, fps = i.output?.fps || 30, dur = n / fps;
  const x = (t) => `${Math.min(100, (t / dur) * 100)}%`;
  $('#marks').innerHTML = [...i.events.map((e) => ({ ...e, key: false })), ...i.keys.map((k) => ({ id: k.id, t_s: k.t_s, key: true }))]
    .filter((e) => typeof e.t_s === 'number')
    .map((e) => `<div class="mark ${e.key ? 'key' : ''}" style="left:${x(e.t_s)}">${esc(e.id)}<i></i></div>`).join('');
  $('#cursor').style.left = `${(S.frame / n) * 100}%`;
  $('#timeline').onclick = (ev) => {
    const r = $('#timeline').getBoundingClientRect();
    S.frame = Math.max(0, Math.min(n - 1, Math.round(((ev.clientX - r.left) / r.width) * n)));
    S.tab = 'frame'; renderScene();
  };
}

function renderStages() {
  const rows = Object.entries(S.info.stages).map(([k, v]) => {
    const cls = v.stale ? 'stale' : v.cached === v.of ? 'ok' : v.cached ? 'part' : 'stale';
    const note = v.stale ? ' · caché de otra clave' : '';
    return `<tr><th>${k}</th><td class="${cls}">${v.cached}/${v.of}${note}</td><td class="muted">${v.s_per_frame ? v.s_per_frame + ' s/frame' : ''}</td></tr>`;
  });
  const acts = [['validate', 'Validar', ''], ['fetch', 'Datos OSM', ''], ['playblast', 'Playblast', 'GPU'], ['frame', 'Frame de arcilla', 'GPU'], ['post', 'Post', '']];
  $('#stages').innerHTML = (rows.length ? `<table>${rows.join('')}</table>` : '') +
    `<div class="row" id="acts">${acts.map(([k, t, g]) => `<button data-job="${k}">${t}${g ? ` <span class="tag">${g}</span>` : ''}</button>`).join('')}</div>`;
  document.querySelectorAll('[data-job]').forEach((b) => (b.onclick = () => {
    const body = { kind: b.dataset.job, slug: S.slug };
    if (body.kind === 'frame') { body.frames = [S.frame]; body.stage = 'blocking'; }
    post('/jobs', body).catch((e) => alert(e.body?.detail?.why || e.body?.detail || e.message));
  }));
}

async function renderTree() {
  const t = await api(`/scenes/${encodeURIComponent(S.slug)}/tree`);
  const depth = (n) => { let d = 0, p = n; const by = Object.fromEntries(t.nodes.map((x) => [x.id, x])); while (p.parent && by[p.parent]) { d++; p = by[p.parent]; } return d; };
  $('#tree').innerHTML = t.nodes.length
    ? t.nodes.map((n) => `<div class="node ${n.id === t.head ? 'head' : ''}" style="padding-left:${depth(n) * 12}px" data-id="${n.id}" title="${esc(n.ts)}">${esc(n.stage)} · ${esc(n.title)} <span class="muted">${esc(n.by)}</span></div>`).join('')
    : 'Sin decisiones todavía.';
  $('#ro').hidden = !t.read_only;
  document.querySelectorAll('.node').forEach((el) => (el.onclick = async () => {
    if (t.read_only) return;
    if (!confirm(`Volver a ${el.dataset.id}? scene.json se restaura; lo siguiente que elijas abrirá otra rama.`)) return;
    try { await post(`/scenes/${encodeURIComponent(S.slug)}/checkout`, { id: el.dataset.id }); await open(S.slug); } catch (e) { alert(e.body?.detail || e.message); }
  }));
}

async function renderQuestions() {
  const qs = (await api(`${sc()}/questions`)).filter((q) => q.status === 'open');
  $('#qcount').hidden = !qs.length; $('#qcount').textContent = qs.length;
  const img = (q) => { const i = q.context?.image; if (!i) return ''; const url = i.file ? fileUrl(i.file) : `/api${sc()}/frame/${i.frame}`; return `<img class="qimg" src="${url}" alt="frame ${i.frame}" onerror="this.remove()">`; };
  const opt = (q, o) => `<button class="${o.recommended ? 'rec' : ''}" data-q="${q.id}" data-c="${esc(o.id)}" ${o.text ? 'data-text="1"' : ''}>${esc(o.label)}${o.recommended ? ' ★' : ''}${o.cost && !o.cost.error ? ` <span class="muted">${o.cost.stages.join('+')} ~${o.cost.seconds} s</span>` : ''}</button>`;
  $('#questions').innerHTML = (qs.length ? qs.map((q) => `<div class="q">${img(q)}<b>${esc(q.question)}</b>${q.blocks ? `<span class="tag">bloquea ${esc(q.blocks)}</span>` : ''}<div class="muted">${esc(q.by)}</div><div class="opts">${q.options.map((o) => opt(q, o)).join('')}</div><input class="qtext" data-for="${q.id}" placeholder="Escribe aquí si eliges «Otra cosa»"></div>`).join('') : 'Nada pendiente.')
    + `<div class="row"><button id="evaluate">Evaluar</button><button id="render">Render…</button><button id="deliver">Entregar…</button></div>`;
  document.querySelectorAll('[data-q]').forEach((b) => (b.onclick = async () => {
    const text = document.querySelector(`.qtext[data-for="${b.dataset.q}"]`)?.value || null;
    try { await post(`${sc()}/questions/${b.dataset.q}/answer`, { choice: b.dataset.c, text }); await open(S.slug); } catch (e) { alert(e.body?.detail || e.message); }
  }));
  $('#evaluate').onclick = () => post('/jobs', { kind: 'evaluate', slug: S.slug }).catch((e) => alert(e.body?.detail || e.message));
  $('#render').onclick = async () => { try { await post(`${sc()}/render-request`); await renderQuestions(); } catch (e) { alert(e.body?.detail || e.message); } };
  $('#deliver').onclick = async () => { try { await post(`${sc()}/deliver-request`); await renderQuestions(); } catch (e) { alert(e.body?.detail || e.message); } };
}

function renderJobs() {
  const js = [...S.jobs.values()].reverse().slice(0, 12);
  $('#jobs').innerHTML = js.length ? js.map((j) => `<div class="job"><div class="row"><b>${esc(j.title)}</b><span class="grow"></span><span class="tag">${esc(j.lane)}</span> <span class="${j.status === 'done' ? 'ok' : j.status === 'failed' ? 'stale' : 'part'}">${esc(j.status)}</span>${['queued', 'running'].includes(j.status) ? `<button data-cancel="${j.id}">cancelar</button>` : ''}</div>${j.status === 'running' ? `<progress max="1" ${j.progress != null ? `value="${j.progress}"` : ''}></progress>` : ''}<div class="muted">${esc((j.log || []).slice(-1)[0] || '')}${j.estimate_s ? ` · est. ${j.estimate_s} s` : ''}</div></div>`).join('') : 'Vacía.';
  document.querySelectorAll('[data-cancel]').forEach((b) => (b.onclick = () => post(`/jobs/${b.dataset.cancel}/cancel`)));
}

async function loadRound() {
  const rs = S.rounds.filter((r) => r.stage === S.stage);
  S.round = rs.length ? await api(`/scenes/${encodeURIComponent(S.slug)}/rounds/${rs[rs.length - 1].id}`) : null;
  S.picked.clear();
  renderProposals();
}

const AXES = [['', 'todos los ejes'], ['structural', 'estructural'], ['aesthetic', 'estético'], ['narrative', 'narrativo']];
const sc = () => `/scenes/${encodeURIComponent(S.slug)}`;
const fileUrl = (p) => `/api${sc()}/file?path=${encodeURIComponent(p)}`;
const fmtCost = (c) => !c ? '' : c.error ? esc(c.error) : `${c.stages.join('+') || 'nada'} · ~${c.seconds} s`;
const byLabel = (b) => b.kind === 'model' ? `modelo local ${esc(b.model)} · ${b.latency_ms} ms · ${b.tokens} tok` : `código · ${esc(b.how || '')}`;

function renderProposals() {
  const el = $('#proposals'), r = S.round;
  const ro = !$('#ro').hidden;
  const tabs = `<div class="tabs">${STAGES.map(([k, t]) => `<button data-stage="${k}" class="${S.stage === k ? 'on' : ''}">${t}</button>`).join('')}</div>`;
  const axisSel = `<select id="axis" title="En qué eje varía la ronda">${AXES.map(([k, t]) => `<option value="${k}" ${S.axis === k ? 'selected' : ''}>${t}</option>`).join('')}</select>`;
  const head = tabs + (ro ? `<div class="row"><span class="muted">París es de solo lectura.</span><button id="fork">Bifurcar para trabajar</button></div>`
    : `<div class="row">${axisSel}<button id="start">${r ? 'Nueva ronda' : 'Proponer 5'}</button></div>`);
  if (!r) { el.innerHTML = head + '<div class="muted">Aún no hay una ronda de esta etapa.</div>'; wire(); return; }
  const cards = r.proposals.map((p, i) => `<div class="card ${S.picked.has(i + 1) ? 'sel' : ''}" data-n="${i + 1}">
      <div class="thumbs">${p.thumbs.map((t) => `<img loading="lazy" src="${fileUrl(t)}" alt="">`).join('') || '<div class="empty">sin miniatura (rehace el render)</div>'}</div>
      <div class="ctitle">${i + 1}. ${esc(p.title)}</div>
      <div class="muted">${esc(fmtCost(p.cost))}</div>${p.metrics?.iou ? `<div class="muted">IoU ${p.metrics.iou.join(' / ')}</div>` : ''}<div class="muted note">${esc((p.note || '').slice(0, 90))}</div><div class="muted">${byLabel(p.by)}${p.preview_s ? ` · ${p.preview_s} s` : ''}</div>
      <div class="row"><button data-a="choose">Esta</button><button data-a="more">Más como esta</button><label class="muted"><input type="checkbox" data-a="pick" ${S.picked.has(i + 1) ? 'checked' : ''}> mezclar</label></div></div>`).join('');
  el.innerHTML = `${head}<div class="muted">Ronda ${r.id} · ${r.action}${r.axis ? ' · eje ' + r.axis : ''}${r.taste ? ' · <b class="ok">sesgada por tu gusto</b>' : ''}${r.frames?.length ? ' · frames ' + r.frames.join(', ') : ''}</div>
    <div class="cards"><div class="card base"><div class="thumbs">${r.baseline.map((t) => `<img src="${fileUrl(t)}" alt="">`).join('')}</div><div class="ctitle">Actual</div></div>${cards}</div>
    <div class="row"><button id="other">Otra tanda</button><button id="mix" ${S.picked.size === 2 ? '' : 'disabled'}>Mezclar 2 elegidas</button></div>
    <div class="row"><input id="freetext" placeholder="Ajuste en texto libre: «más oscuro, menos contraste»"><button id="text">Ajustar</button></div>`;
  wire();
}

function wire() {
  const submit = async (body) => { try { await post(`${sc()}/rounds`, { stage: S.stage, ...(S.axis ? { axis: S.axis } : {}), ...body }); } catch (e) { alert(e.body?.detail || e.message); } };
  const on = (id, fn) => { const b = document.getElementById(id); if (b) b.onclick = fn; };
  document.querySelectorAll('[data-stage]').forEach((b) => (b.onclick = async () => { S.stage = b.dataset.stage; localStorage.setItem('studio.stage', S.stage); await loadRound(); }));
  on('fork', async () => { const r = await post(`${sc()}/fork`); await loadScenes(); $('#scene').value = r.slug; await open(r.slug); });
  const ax = document.getElementById('axis'); if (ax) ax.onchange = () => { S.axis = ax.value; };
  on('start', () => submit({ action: 'start' }));
  on('other', () => submit({ action: 'other' }));
  on('mix', () => submit({ action: 'mix', of: S.round.id, mix: [...S.picked] }));
  on('text', () => { const t = $('#freetext').value.trim(); if (t) submit({ action: 'text', text: t }); });
  document.querySelectorAll('.card[data-n]').forEach((c) => {
    const n = Number(c.dataset.n);
    c.querySelector('[data-a=choose]').onclick = async () => {
      try { await post(`${sc()}/rounds/${S.round.id}/choose`, { n }); await open(S.slug); }
      catch (e) {
        if (e.body?.detail?.needs_confirm && confirm(`Esto rehace el render (${fmtCost(e.body.detail.cost)}). ¿Continuar?`)) { await post(`${sc()}/rounds/${S.round.id}/choose`, { n, confirm: true }); await open(S.slug); }
        else if (!e.body?.detail?.needs_confirm) alert(e.body?.detail?.why || e.body?.detail || e.message);
      }
    };
    c.querySelector('[data-a=more]').onclick = () => submit({ action: 'more_like', of: S.round.id, n });
    c.querySelector('[data-a=pick]').onchange = (ev) => { ev.target.checked ? S.picked.add(n) : S.picked.delete(n); if (S.picked.size > 2) S.picked.delete([...S.picked][0]); renderProposals(); };
  });
}

function listen() {
  const es = new EventSource('/api/events');
  es.onopen = () => { $('#live').textContent = 'en vivo'; $('#live').classList.add('on'); };
  es.onerror = () => { $('#live').textContent = 'sin conexión'; $('#live').classList.remove('on'); };
  es.onmessage = (m) => {
    const ev = JSON.parse(m.data);
    if (ev.type === 'job') {
      S.jobs.set(ev.job.id, ev.job); renderJobs();
      if (['done', 'failed', 'cancelled'].includes(ev.job.status) && ev.job.slug === S.slug) { S.picked.clear(); open(S.slug); renderTaste().catch(() => {}); }
    }
  };
}

boot().catch((e) => { $('#media').innerHTML = `<div class="empty">${esc(e.message)}</div>`; });

async function renderTaste() {
  const t = await api('/taste');
  $('#tasteoff').textContent = t.enabled ? 'desactivar' : 'activar';
  $('#tasteoff').onclick = async () => { await post('/taste/enabled', { enabled: !t.enabled }); renderTaste(); };
  const row = (r) => `<div class="row"><span>${esc(r.feature)}</span><span class="muted">${r.weight}${r.active ? '' : ' (poca evidencia)'}</span><span class="grow"></span><button class="mini" data-forget="${esc(r.feature)}">olvidar</button></div>`;
  $('#taste').innerHTML = t.choices ? `<div class="muted">${t.choices} elecciones · peso 0,5 = neutro</div>${[...t.likes, ...t.dislikes].map(row).join('') || 'Sin rasgos con evidencia todavía.'}<div class="row"><button class="mini" id="forgetall">olvidar todo</button></div>` : 'Todavía no sé nada de tu gusto.';
  document.querySelectorAll('[data-forget]').forEach((b) => (b.onclick = async () => { await post('/taste/forget', { feature: b.dataset.forget }); renderTaste(); }));
  const fa = $('#forgetall'); if (fa) fa.onclick = async () => { if (confirm('¿Borrar todo lo aprendido?')) { await post('/taste/forget'); renderTaste(); } };
}
renderTaste().catch(() => {});
