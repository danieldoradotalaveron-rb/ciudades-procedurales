# Estudio: análisis del código y plan de integración (S1)

Escrito el 25 oct sobre `generator` (d1c42ed). Todo lo de abajo sale de leer el código; las cifras de tiempo
marcadas con «medido» las he medido, las demás son del manifiesto o están por medir en S2.

## 1. Qué hay y cómo se llama desde el estudio

| Pieza | Entrada pública | Qué hace | Coste | GPU |
| --- | --- | --- | --- | --- |
| Estado de etapas | `pipeline.run.plan()`, `graph.stage_keys` | claves y cuántos frames hay en caché por etapa | ms | no |
| Manifiesto | `pipeline.run.read_manifest(p)` | `stages.<etapa>.{key,path,frames,status,seconds,s_per_frame}`, `versions`, `relief` | ms | no |
| Validar | `src.scene.__main__ validate` | esquema v2, referencias, módulos, 3 siluetas | <1 s | no |
| Crear escena | `agent.new_scene.create_scene` / `cli new` | prepara keys, geocodifica (Nominatim, caché), escribe `scene.json`+`brief.md`, `layout` | segundos + red | no |
| Datos del lugar | `cli fetch` | OSM + DEM en `scenes/<slug>/data` | segundos–minutos, red; Overpass falla a veces | no |
| Layout | `agent.layout.layout_scene` / `cli layout` (`--refine`) | rellena bloques de capa; devuelve parche | segundos | no |
| Cámara | `agent.camera_fit.fit_scene` / `cli camera-fit` | un parche de cámara que ajusta el landmark a las 3 keys (proxy de proyección, `--render` ≤30 frames) | ~10–60 s | solo `--render` |
| Frame | `pipeline.preview.frames(f, stage)` | un frame en `viewport` / `blocking` / `final` | ~1 s/frame + arranque GL | **sí** |
| Playblast | `pipeline.preview.playblast` | 450 frames de arcilla 270×480 + mp4 con marcas; escribe `previews/playblast_frames/fNNNN.png` y `focus_fNNNN.png` | por medir (minutos) | **sí** |
| Render | `pipeline.run.render` | AOV `.npz` por frame a `renders/aov/<key>/`; manifiesto: 0,246 s/frame con 4 workers (París) | ~2 min la película | **sí**, con lease (`acquire_gpu("render", 3000*w)`) |
| Post | `pipeline.run.post` / `compositor.post.PostPipeline(cfg).process(aov, with_text)` | AOV → frame final (grade, pixel art, texto) | **medido 1,2 s/frame** (1 hilo); 0,43 s/frame con 12 procesos | no |
| Loops/Entrega | `run.deliver` | loops por idioma, encode IG, créditos, verify | minutos | no |
| Evaluar | `agent.evaluate.evaluate_scene` / `cli evaluate` | curvas, hallazgos con `requires` y `suggestion`, hoja de siluetas, hoja A/B; ~100 s con 450 frames | ~100 s | no |
| Evaluar playblast | `agent.playblast_eval` | movimiento, costura, gancho, IoU de keys sobre arcilla | segundos | no |
| Cadena | `agent.runner.run_chain` / `cli run --until` | validate→fetch→playblast→render→post→evaluate→deliver con puertas; `steps` inyectables | suma | según etapa |
| Cambio | `agent.patch.plan_change` / `apply_patch` | Merge Patch RFC 7386, etapas que se rehacen, frames, segundos (de `s_per_frame`); `apply` valida, escribe, anota `brief.md` y guarda `patches/` | ms | no |
| Versiones | `run.version`, `agent.versions` | snapshot inmutable `versions/vNNN` (resolved.json, claves, manifiesto, notas); `compare_versions` | ms | no |
| Catálogo | `catalog.entries/rank`, `cli catalog --for` | TF-IDF sobre módulos, capas, regiones, landmarks (con miniatura), looks, entrega, escenas | <1 s | no |
| Biblioteca | `planes_lib.expand_recipe(name, seed, density)`, `events_lib.expand(recipe, seed, t_s, ctx)`, `people.build`, `presets/atmospheres/*.json` (`now`) | datos para planos, eventos, personas y atmósferas | ms | no |
| Inferencia | `infer.Router.run(capability, value)`; `CapabilityRegistry(dir)` acepta **otra carpeta** de TOML | Ollama local; esquema + validador; telemetría en `~/.cache/paris-after-collapse/infer/calls.jsonl`; lease de GPU (`acquire_gpu`) | 1–20 s por llamada | sí (VRAM del modelo) |
| Keys | `keys_prep.prepare_key`, `scene.keys.check_key_image`, `keyfit.decompose` (manchas) | contrato de silueta y descomposición | <1 s | no |

Hechos que condicionan el diseño:

1. **Las etapas GPU abren `mp.Pool(spawn)`**: el estudio las lanza **como subproceso** (`python -m src.cli ...`) con
   su propio grupo de procesos. El progreso sale de stdout (`[render] frame 12 done…`, `[post] 50/450`), y cancelar es
   `killpg`. Lo barato y puro (post de pocos frames, catálogo, `plan_change`, `apply_patch`, expansión de recetas,
   modelos locales) va **en proceso**.
2. **El render de París en caché está obsoleto respecto a la clave actual** (`status`: render `a44f72e8…`, 0/450;
   el AOV en disco es `eab448f6…`). Un cambio de look no depende de eso (la clave de post solo cambia con los
   bloques de look), pero el estudio no puede asumir «el AOV de la clave actual existe». Regla: para las rondas de
   look se usa la caché del **último render registrado en el manifiesto** (`stages.render.path`) y se avisa en la
   tarjeta («sobre AOV de la clave eab448f6, anterior al motor actual»). El render nuevo, que sí es caro, solo se pide
   con confirmación.
3. **`cli version` fija las cachés** (`clean` no borra lo que una versión referencia) y una caché de París pesa
   ~29 GB. Una versión por cada elección de una ronda de looks pinearía decenas de directorios de post. Decisión:
   el árbol del estudio guarda su propio **snapshot ligero por decisión** (`scene.json` completo + parche + claves,
   unos KB) en `scenes/<slug>/studio/states/`; `cli version` se llama en las puertas ★ (cierre de etapa y entrega) y
   cuando el usuario pide «guardar versión». Volver atrás = restaurar el snapshot, validar y recalcular claves.
   Es una desviación del texto de AGENTE_STUDIO §3.1 y la dejo documentada aquí.
4. **París no debe tocarse y la ronda de looks hay que hacerla sobre París.** Se resuelve con una **escena
   bifurcada** (`fork`): `scenes/<slug>-studio/` con copia de `scene.json`/`translations.json` y enlaces simbólicos a
   `data/`, `cache/` y `renders/aov`. La clave de render hashea la escena resuelta y el extracto OSM, no la ruta; hay
   que confirmar con A que el `slug` no entra en la clave (petición S→A abajo). Si no, la ronda se hace en lectura
   solo-miniaturas y «elegir» exige bifurcar.
5. **París es v1**: sin `keys`, sin siluetas. Sirve para etapa 7, 8, 9 y 10–11; las etapas 1–6 se prueban con
   `barcelona-sagrada` y escenas nuevas.
6. `src/infer` tiene hoy **dos** capacidades (`echo_structured`, `scene_patch` con `qwen3.5:9b/4b`, `gpt-oss:20b`).
   `ollama` **no está instalado** en esta máquina: el estudio funciona sin él (todo lo determinista) y marca las
   funciones de texto libre como «necesita modelo local».
7. **FastAPI/uvicorn no están en `.venv`** ni en `requirements.txt`. Los instalo con `uv pip` en el venv
   y los declaro en `src/studio/REQUIREMENTS.txt`.
8. Contrato de la sesión: `scene.json` solo lo escribe el estudio vía `apply_patch` (validación + `brief.md` +
   `patches/`), nunca a mano, y solo cuando el usuario elige.

## 2. Etapa por etapa

Escalera de coste: arcilla < blocking < frame final < playblast < post sobre caché. «Barato» = no GPU o <~10 s.

| # | Etapa | Generador de 5 | Cómo se ven | Coste de la ronda | Preguntas posibles | Qué falta |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | Brief | `catalog.rank(brief)` por familias: región, landmark, look, atmósfera, eventos → 5 combinaciones coherentes distintas; título/descr. de cada una con modelo local (opcional) | tarjetas de texto + las 3 keys (`keys_prep`) | ms (+ modelo) | ¿tono?, ¿qué ciudad?, ¿qué forma tiene cada silueta si la descomposición duda? | `silhouette_read` (B); capacidades de redacción (mías) |
| 2 | Lugar | geocodificación con varios resultados + espacios abiertos/landmarks de OSM cercanos | mapa/miniatura de arcilla (frame `viewport` a baja resolución) | red + ~1 s/miniatura GPU | «¿Esta Barcelona o la de Venezuela?» | `geocode` solo devuelve el primer resultado → **S→B** `geocode_candidates` |
| 3 | Sujeto | `catalog.rank` sobre landmarks + `keyfit.footprints` (K0) contra la silueta de la key | silueta del preset sobre la key (miniatura de `catalog.thumbs`) | ms | ¿landmark real de OSM (`osm_extrude`) o preset genérico? | K0 todavía no es público (`footprints.py` en B) |
| 4 | Cámara / key-fit | 5 parches de cámara con semilla/restricción distintas | arcilla 270×480 en las 3 keys con IoU | ~10–60 s ajuste + ≤30 frames de arcilla (GPU) | «ninguna solución pasa IoU 0,45: ¿mover la key 2 o abrir el plano?» | `camera-fit` devuelve **un** parche; piden `n` soluciones → **S→B**. `cli key-fit` (K1) no existe aún |
| 5 | Planos | 5 combinaciones de `planes_lib` (una receta por plano, semillas) fusionadas con `merge_into_scene` | frame en `blocking` | 1–3 frames de GPU por tarjeta (~1 s c/u) | densidad, qué plano manda | `people`/`events` de recetas aún no los consume el motor (A11/A14) |
| 6 | Timeline | 5 timelines con `events_lib.expand` / kicks, `at_s` ancladas a keys | tira de tiempos + playblast | ms (tira); playblast = GPU minutos, solo del elegido | evento fuera de las keys, solapes | `plan_change` ya da el coste; falta nada |
| 7 | Look | 5 `presets/looks/*.json` distintos + atmósferas `now`; «más como esta» = jitter acotado del grade | **post sobre AOV en caché, CPU** | 5×2–3 frames × 1,2 s en 5 procesos ≈ 5–8 s | «el humo tapa el monumento: ¿menos humo o…?» (de `evaluate`) | AOV al clave del manifiesto (hecho 2); `PostPipeline` importado de A, hay que mantenerlo estable |
| 8 | Texto | variantes de frase (modelo local + plantillas), posición dentro de `safe_top..safe_bottom`, fuente | frame de post con el texto (solo etapa `loops`/texto horneado) | segundos CPU | idioma base, tono | `text.lineN` ya puede faltar y leerse de `translations.json` |
| 9 | Sonido | parámetros de `src/audio` (mezcla, ambiente, música) | clip de audio + LUFS | segundos CPU | tipo de ambiente | no hay API pública de mezcla en memoria → **S→A** |
| 10–11 | Render/entrega | una sola propuesta con coste: `plan_change` + `s_per_frame`; hallazgos de `evaluate` | hoja de siluetas, hoja A/B, contact sheet | render GPU ~2 min (París), post 3 min, encode | confirmar GPU, entregar, aceptar hallazgo | las puertas y `--allow-full` ya existen |

Reglas transversales de las rondas:

- **Propuesta = parche + semilla + cómo se genera.** Se guarda en `studio/proposals/<ronda>/<n>/proposal.json`
  (`patch`, `seed`, `generator`, `cost`, `title`, `by`) más la miniatura. Regenerable.
- **Diversidad.** En `src/metrics` no hay métrica de distinción todavía (B anunció C10). Hasta entonces:
  distancia entre parches (hojas diferentes de `merge_patch` aplanadas, normalizadas por rango) más distancia de
  imagen (miniaturas 32×56 en CIE-Lab). Se seleccionan 5 de ~12–20 candidatos con una selección «el más lejano»
  (farthest-point). Se enchufa C10 cuando exista.
- **«Mezcla N y M»** = `merge_patch(patch_N, patch_M)` y `plan_change`; si dos parches tocan la misma hoja, se
  pregunta cuál manda (pregunta tipo 2 opciones).
- **«Más como esta»** = candidatos con jitter acotado sobre la elegida y la misma selección de diversidad, con un
  radio menor.
- **Texto libre** = capacidad `scene_patch` (existe) + `plan_change` como validador final; sin Ollama, se avisa.
- **Quién la generó** (código | modelo local | Claude) y el coste (s, tokens, €, de `calls.jsonl`) se leen de la
  telemetría y del tiempo medido y van en cada tarjeta.

## 3. Arquitectura que sale del análisis

```
web/ (HTML+ES modules, sin build)   ⇄   src/studio/app.py (FastAPI, 127.0.0.1)
                                           ├─ scenes.py     escenas, estado (decisions/questions/proposals), fork
                                           ├─ jobs.py       cola: worker GPU (lease) y worker CPU; subprocesos; SSE; cancelar
                                           ├─ rounds/       un módulo por etapa: propose(state)->[Proposal]
                                           ├─ questions.py  bandeja; mensaje común; reanudar
                                           ├─ tree.py       decisiones, snapshots, volver atrás, ramas
                                           ├─ agents.py     capacidades locales y telemetría visible
                                           └─ pipeline.py   adaptadores finos sobre src.cli / src.agent / src.pipeline
```

- Todo el estado en `scenes/<slug>/studio/`: `decisions.jsonl` (id, padre, ronda, parche, snapshot, claves),
  `questions.jsonl`, `proposals/`, `states/`, `jobs.jsonl`. Reabrir = releer.
- Cola: dos hilos (`gpu`, `cpu`); el de GPU toma `acquire_gpu` solo en trabajos que no lo toman ya dentro del
  subproceso (`run.render` lo toma por sí mismo; el estudio lo toma para sus miniaturas de arcilla y modelos locales).
  Avisa antes de trabajos largos (>60 s) con la estimación de `plan_change`.
- Estimación de coste: `plan_change(slug, patch)` para parches de escena; `s_per_frame` del manifiesto o el valor por
  defecto de B si no hay medidas.
- El arranque `python -m src.studio` sirve `web/` como estático y la API en `127.0.0.1:8765`; `--host 0.0.0.0` solo con
  el flag explícito (red local), nunca por defecto.
- Pruebas: pipeline simulado inyectable (como `run_chain` con `steps`), y escena real opt-in con `PAC_STUDIO=1`.

## 4. Orden y riesgos

1. **S2** esqueleto (FastAPI, cola, SSE, escenas, árbol, página). Primer reto: instalar dependencias y medir el
   playblast real.
2. **S3** etapa 7 sobre París bifurcado. Riesgo: que la clave de render no sea independiente del slug (petición a A);
   alternativa: lectura de miniaturas sin bifurcar.
3. **S4** preguntas desde `evaluate` (`findings[*].suggestion` ya trae parches; las alternativas las construyo yo).
4. **S5** el resto de etapas. Riesgo mayor: etapa 4 depende de que B exponga varias soluciones.

## 5. Peticiones (copiadas a *Coordinación* de BLOQUE_FINAL.md)

S→A:
1. Confirmar que el slug de la escena **no** entra en `stage_keys['render']` (para bifurcar París con enlaces a
   su caché de AOV) y que `PostPipeline(cfg).process(aov, with_text)` y `rendering.aov.load` son API estable para
   miniaturas de look.
2. API en memoria de mezcla de audio (`src/audio`) que devuelva el clip y las medidas LUFS/pico sin escribir `renders/audio`.
3. Que `FrameContext(cfg, stage="viewport"|"blocking")` acepte un `cfg` resuelto en memoria (parche aplicado) sin
   escribir `scene.json`, para miniaturas de arcilla de propuestas.

S→B:
1. `geocode_candidates(place, limit=5) -> [{name, lat, lon, kind, importance}]` (etapa 2).
2. `camera_fit.fit_camera(..., n_solutions=5, seeds=...)` o `cli camera-fit --n 5 --json` que devuelva las N mejores
   soluciones distintas (parche + IoU por key); y cuando exista, lo mismo para `cli key-fit`.
3. Ruta pública de la métrica de distinción (C10) y de `keyfit.footprints` (K0).
4. Salida JSON de `cli evaluate` con `alternatives` por hallazgo (varios parches con su nota), no solo `suggestion`.
5. Confirmar que añadir capacidades en `src/studio/capabilities/*.toml` (leídas con `CapabilityRegistry(dir)`) y
   registrar validadores en `SEMANTIC_VALIDATORS` desde `src/studio` es el camino previsto.

## 6. Resultados de S3 (ronda de looks, medido sobre París)

- Ronda `start`: 12 presets + el estado actual, 2 frames (112 y 258) cada uno, **12,8 s** en un pool de 6 procesos de CPU, sin GPU;
  las rondas siguientes reutilizan la caché de miniaturas (`studio/thumbcache/`, clave = escena + AOV + parche + frame).
  «Más como esta»: 10,6 s.
- **La clave de render y la de post de la escena bifurcada (`<slug>-studio`) son idénticas a las de París** (comprobado
  con `stage_keys`), así que el fork comparte su caché de AOV por enlace simbólico; esto contesta a la petición S→A (1).
- Los 5 elegidos se seleccionan por distancia máxima (farthest-point) sobre miniaturas en Lab, y el primero es el más
  lejano al estado actual. Los looks de `presets/looks` cambian valor, contraste y reparto de color, pero el
  compositor ajusta a una paleta fija (limitación de motor ya anotada por C), por eso las cinco se parecen más de lo
  deseable; las variantes de «más como esta» son vecinas a propósito.
- Elegir aplica el parche con `apply_patch` (validado, anotado en `brief.md`), guarda el snapshot y crea el nodo del árbol.
  El texto libre pasa por la capacidad `scene_patch`; sin modelo local (aquí no hay Ollama) la propuesta falla con un
  mensaje y el resto del estudio sigue funcionando.
- Las atmósferas (`presets/atmospheres/*.now`) cambian el render, no el post, así que no entran en rondas «baratas»;
  se ofrecerán en la etapa 5/7b con coste de render explícito.
