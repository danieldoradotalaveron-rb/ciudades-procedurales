# Presupuesto y velocidad (P3)

Para quién: el usuario y los dueños de cada pieza. Dónde se va el tiempo entre la petición y el vídeo, qué cachés
fallan y qué mejoras compensan más por esfuerzo. Datos: `docs/ENSAYO_2026-10-25.md` (tres ciudades, renders cortos),
`docs/PRUEBA_CIEGA.md` (10 ciudades, render completo a mano), la prueba de aceptación de STUDIO (*Coordinación*, S→A) y
`docs/PARALELIZACION.md` (agente de rendimiento, árbol principal, sin versionar; sus medidas de CPU por etapa son las
que cito). Agente PRODUCTOR (P), 25 oct 2026.

## 1. Dónde se va el tiempo

Meta de `AGENTE_PRODUCTOR.md`: primera arcilla en minutos, vídeo entregado en menos de una hora de reloj.

| Tramo | Medido | Quién manda en el reloj | GPU |
| --- | --- | --- | --- |
| `cli new` | 0,3–24 s (0,3 s con `--latlon`; 24 s geocodificando y buscando agua) | Nominatim y Overpass (agua) | no |
| `cli fetch` | 187–222 s con Overpass sano; **1.359 s hasta fallar** con los tres espejos caídos; 26 s con el extracto en caché (solo DEM) | Overpass: una sola consulta de edificios de 20–30 MB, timeout de 400 s × 2 intentos × 3 espejos | no |
| `cli layout --write` | 40–81 s | CPU: coloca 11 bloques aunque solo 5 capas estén activas; proyección por key | no |
| `cli frame --stage viewport` (5 frames) | 8–23 s | arranque de `FrameContext` (12–15 s de capas `static` por proceso) | sí, < 1 s |
| `key-fit` | 29–51 s (197 evaluaciones de arcilla a 270×480) | CPU + GPU; ya usa el mapa de clases de A16 | sí |
| playblast (450 frames de arcilla + métrica) | 65–97 s | render de arcilla y Farnebäck sobre 450 frames | sí, ~40 s |
| render de 5 frames + post | 8–31 s | arranque del pool (12–19 s) más 0,6–1,5 s/frame | sí |
| `evaluate` sobre 5 frames | 7–36 s | hojas de siluetas y flujo óptico | no |
| **Petición → primera arcilla** | **2,1 / 5,3 / 4,3 min** (Barcelona con caché / Porto / Florencia) | Overpass + layout | |
| **Petición → evaluar 5 frames** | **5,9 / 7,6 / 6,9 min** | Overpass + layout + playblast | |
| Render completo (450 AOV) | 60–150 s (prueba a ciegas); 338 s con la máquina cargada (STUDIO) | 0,6 s/frame en régimen; GPU al ~10 % | sí |
| Post (450) | 171–382 s | CPU puro, 1,1–1,5 s/frame, AOV de 54 MB sin comprimir | no |
| `evaluate` (450) | 108–445 s | Farnebäck 48 s, lectura 22 s, saliencia 11 s (medida del agente de rendimiento: 108 s wall) | no |
| Bucles + audio + prep + encode | 490 s (STUDIO); prep Instagram 1,1 s/frame × 1.350 (pool de 8), x264 `slow` a 19,8 fps, audio 75 s en serie | CPU | no |
| **Petición → vídeo (si las puertas pasaran a la primera)** | **≈ 20–30 min** | post + evaluate + entrega: 15–20 min de CPU | |

Lectura: **la GPU está ociosa más del 90 % del tiempo**; la hora de reloj se la comen la red, el CPU en serie y, sobre
todo, **las vueltas**: cada iteración de cámara o capas repite playblast (1,5 min) y, si llega, render + post (5–10 min).
Hoy ninguna de las tres ciudades pasó la puerta de `evaluate`, así que el coste real de un vídeo es el de N vueltas, no
el de una.

## 2. Cachés que fallan o no existen

| Caché | Estado | Efecto |
| --- | --- | --- |
| Extracto OSM | por escena (`scenes/<slug>/data/*.json`); dos escenas con el mismo origen y cuña repiten la descarga | Barcelona repitió lo que `smoke-barcelona` ya tenía; con Overpass caído, 23 min perdidos |
| DEM | compartida en `~/.cache/pac/dem` | bien: 20 s la primera vez, 0 después |
| Agua (`sea_point`) | consulta a Overpass en `new`, sin reintento en `fetch` | Florencia se quedó sin agua por un HTTPError |
| Capas estáticas (`FrameContext`) | `cache/static_*.npz` por configuración; se reconstruye por proceso y se invalida con cualquier cambio de escena | 12–19 s por worker y por comando; `key-fit`, playblast, `frame` y `render` lo pagan cada uno |
| AOV | por clave de contenido; 54 MB/frame sin comprimir | 380–470 MB por escena con 5 frames; un render completo son ~24 GB |
| Clave de render | cualquier edición fuera de `NOT_ENGINE` la cambia (S→A pendiente para `src/studio`; `src/silgen` y `src/validation` también la mueven, aviso del agente de rendimiento) | caché de AOV huérfana mientras otros agentes editan |
| Fit (`cache/fit.json`) | por hash de `scene.json` + keys | bien: en el segundo `run` no repitió `key-fit` |
| Playblast | por clave de etapa | bien (cacheado en el segundo `run`) |

## 3. Mejoras, ordenadas por ganancia sobre esfuerzo

Cada una va a *Coordinación* como `P→<dueño>`; los números son los de la sección 1.

| # | Mejora | Ganancia | Esfuerzo | Dueño |
| --- | --- | --- | --- | --- |
| 1 | **Una sola definición de la máscara de silueta** para `key-fit`, la puerta del playblast y `evaluate` (luminancia final a tamaño móvil, polaridad fijada por key). Hoy key-fit da 0,73–0,80, el playblast 0,57–0,77 con `void`, y los frames finales 0,38–0,52 (F8) | Evita el render completo que la puerta cara va a rechazar: 5–10 min por vuelta y la confianza del usuario en la escalera | medio: la arcilla necesita una luminancia aproximada (A) y las tres funciones un módulo común (B) | B, A |
| 2 | **`fetch` robusto**: tope total de 5 min, extracto compartido por origen + cuña entre escenas (`~/.cache/pac/osm/<hash>`), consultas por teselas o sin geometría completa, reintento del agua, y un extracto local (Geofabrik) como reserva | 23 min → 3 min en el peor caso; 0 s cuando otra escena ya lo tiene | medio | B |
| 3 | **`layout` solo para las capas de `scene.json::layers`** y aviso de qué capas más podrían activarse (F15) | 40–80 s → ~20–40 s y un `scene.json` sin números de París | bajo | B |
| 4 | **Héroe con confirmación**: `new` enseña los 3 mejores con puntuación y pregunta si el mejor no pasa de 0,4; las palabras del brief pesan más que el nombre del lugar (F7, F16) | Evita la vuelta más cara de todas (cambiar de landmark rehace todo) | bajo | B |
| 5 | **Paralelizar lo que ya está medido**: inicializador común de pools, `cpus-2` en post/loops/prep, máster y reel en paralelo, memo de Farnebäck en `evaluate`, caché en disco de capas estáticas, `fetch` con 2 hilos (plan 1–6 y 10 de `docs/PARALELIZACION.md`, rama `perf/parallel`) | post −25 %, prep 3 → 1 min, evaluate 108 → 15 s, −12 s por worker y comando | ya en marcha; falta fusionar y pasar la puerta dorada `--fresh` | agente de rendimiento (A) |
| 6 | **Playblast con zancada** para la puerta (cada 3er frame, 150 frames) y el completo solo a petición | 65–97 s → ~25 s por vuelta | bajo | B |
| 7 | **Estimación honesta** en `run`: la negativa a renderizar dice minutos de render + post + entrega con el `s_per_frame` del manifiesto; `plan-change` deja de sobrestimar ×40 (F10) | El usuario decide con un número | bajo | B |
| 8 | **Previsualización fiel**: `cli frame` pinta el bloque de texto aunque no se hornee (F12); `evaluate --json` sin `KeyError` (F11); `layout` sin OSM con mensaje (F3) | Menos vueltas por sorpresas en la puerta de texto | bajo | B |
| 9 | **Plantilla sin la película de París**: timeline vacía salvo lo que pida el mood (F5); el motor no debe exigir `flare` (B→A URGENTE de hoy) | Escenas limpias; menos eventos que explicar | bajo | B, A |
| 10 | **Tests sin efectos fuera del repo**: telemetría temporal en los tests de gramática e infer (F4) | `cli infer report` vuelve a ser creíble | bajo | G, I |

Fuera de velocidad pero decisivas para «publicable»: paleta por look en el compositor (F13, A), héroe con detalle de
fachada (F14, A y preset), ríos en `new`/`fetch` (F18, B), geocodificación inversa para `--latlon` (F2, B).

## 4. Qué pasaría con las cinco primeras

Petición → evaluar 5 frames: de 6–8 min a **≈ 3 min** (fetch compartido o rápido, layout a la mitad, playblast con
zancada). Petición → vídeo con una sola vuelta: de 20–30 min a **≈ 12–15 min** (post y entrega paralelos). Y lo más
importante: la vuelta que hoy se descubre en `evaluate` tras el render completo se descubriría en el playblast, antes de
pagar la GPU.
