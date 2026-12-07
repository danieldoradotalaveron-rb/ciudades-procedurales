# INFER: benchmarks de infraestructura (medidos en esta máquina)

RTX 5070 Ti 16 GB (16.303 MiB; el escritorio ocupa 789 MiB), driver 595.99.02, Ollama 0.40.11 en espacio de usuario con
`OLLAMA_HOST=127.0.0.1:11434`, `OLLAMA_NO_CLOUD=1`, `MAX_LOADED_MODELS=1`, `NUM_PARALLEL=1`, `CONTEXT_LENGTH=8192`,
`FLASH_ATTENTION=1`, `KV_CACHE_TYPE=q8_0`, `KEEP_ALIVE=60s`. Script: `scripts/infer/benchmark.py`; datos crudos y CSV de
`nvidia-smi` cada 250 ms en `docs/infer_bench/2026-10-25-light/`. Cifras medidas, no los presupuestos del informe.

## Tanda ligera (2026-10-25): carga, descarga, VRAM

Cinco cargas en frío por modelo (descarga explícita entre ellas), 20 peticiones calientes de `echo_structured` por el router
real (lease `llm`, reloj de carga, muestreador de VRAM).

| Modelo | Carga en frío p50 / p95 | VRAM residente (GPU entera) | Sobre el escritorio | Recuperación tras descargar | VRAM tras descargar | Petición caliente p50 / p95 | Fallos |
| --- | --- | --- | --- | --- | --- | --- | --- |
| qwen3.5:4b | 5,3 s / 5,8 s | 4.808 MiB | +4,0 GB | 0,23 s (máx. 0,31 s) | 789–800 MiB | 0,23 s / 0,26 s | 0 |
| qwen3.5:9b | 5,0 s / 6,3 s | 7.415 MiB | +6,6 GB | 0,23 s (máx. 0,31 s) | 789–793 MiB | 0,27 s / 0,34 s | 0 |

- **Criterio «VRAM tras descargar ≤ línea base + 512 MiB en ≤ 15 s»: cumplido con holgura** (≤ +11 MiB en ≤ 0,31 s).
- La primera petición tras cargar tarda 4–6 s (compilación del esquema/gramática); las 19 siguientes, ≈ 0,25 s. Por eso el
  reloj de carga se mide aparte y `p95` de generación no incluye esa primera. En el registro del router aparece como
  `load_ms` + latencia; la primera llamada de una ráfaga es la cara.
- Con 4,0 / 6,6 GB residentes quedan 11,5 / 8,9 GB libres, por encima de la reserva del 20 % (3,2 GB): la convivencia con una
  preview es plausible para ambos, pero **no está medida todavía**; `preview_shared` del 9B sigue en `false`.
- Presupuestos del informe (carga 30/60 s) son 5–10× lo medido; se mantienen como mínimos hasta tener el *soak*.

## Línea base del render (sin servidor ni modelo)

`cli frame --stage blocking` de 5 frames (0, 100, 200, 300, 400) de París, proceso nuevo cada vez, 3 repeticiones, con los
ganchos de `preview` activos: fotograma p50 0,63 s / p95 0,92 s; pared del proceso (arranque del contexto incluido) 15,1 s
(mín. 14,4 s; la primera repetición 34,6 s por caché fría). Tres repeticiones no bastan para un p95 fiable: el criterio
«preview p95 ≤ +15 %» se evaluará con 100 repeticiones en la tanda de convivencia.

## Pendiente (necesita más GPU; el usuario decide)

| Medida | Criterio del informe | Estado |
| --- | --- | --- |
| Preview + 4B ×100 y + 9B ×100 | p95 de la preview ≤ +15 % | pendiente |
| Render completo tras descargar ×10 | ≤ +5 % frente a la línea base | pendiente (línea base completa sin medir) |
| gpt-oss:20b (carga, VRAM, descarga) | exclusivo | pendiente |
| 8k de contexto ×20, esquema inválido ×20, reinicio del backend, timeout | recuperación | pendiente |
| *Soak* de 1.000 transiciones plan → preview → plan → render | 0 OOM | pendiente |

Hasta que se miden, el estado de `approved` de los modelos sigue siendo `false` para todas las capacidades: la promoción la
hace el arnés (I7) con los casos congelados de B, G y S.
