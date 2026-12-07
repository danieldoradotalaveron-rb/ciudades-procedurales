---
name: new-scene
description: Etapas 1 y 2 (brief y lugar). Crea una escena nueva a partir de un prompt, tres siluetas y un mood, geocodifica, elige el héroe, descarga OSM y DEM, rellena las capas y deja una scene.json válida y un brief.md. Úsala cuando el usuario pide una animación nueva o de otra ciudad.
---

# new-scene: brief y lugar (etapas 1 y 2)

Antes: `CLAUDE.md` (reglas 5, 6 y 8) y la sección «Entrada obligatoria: tres siluetas clave» de `PLAN.md`. Qué piezas
existen (con cifras comprobadas): `docs/BIBLIOTECA.md`; qué formas aún no se pueden dibujar: `docs/HUECOS_BIBLIOTECA.md`.
Medido (`docs/ENSAYO_2026-10-25.md`): estas dos etapas tardan de 2 a 5 min con Overpass sano, y 23 min cuando cae.

## 1. Siluetas: sin tres no hay escena
- Si el usuario no las trae, pídelas (`docs/GUIA_SILUETAS.md`). No las inventes. Si quiere que se las propongas,
  `src.silgen.propose_keys(intent, family, tone)` da hasta 5 tríos del tema, y se marcan como `PROVISIONAL` en
  `brief.md` (así `cli run` avisa del IoU en vez de parar).
- Dibujos, JPG o fotos: `python -m src.keys_prep a.jpg b.png c.png --out scenes/<slug>/keys` (sale con 1 si alguna
  falla). Contrato (`src/scene/keys.py`): PNG de un canal, solo 0 y 255 (0,5 % de grises de tolerancia), 9:16, negro = la forma.
- Lo que una silueta pide tiene que poder dibujarlo la escena: héroe + masa baja + humo o cielo. Un skyline en alzado
  con decenas de edificios (las del pack `data/silhouettes/pack_v1`) no lo alcanza ningún landmark: dilo antes de empezar.
  `cli key-fit` lo dirá igual con su bloque `no alcanzable` (ver `place-and-camera` y `docs/GUIA_SILUETAS.md`), pero cuesta
  GPU: avisar antes es más barato.

## 2. Tiempos
Sin `--times`, `new` propone 2,5 / 8,6 / 12,4 s. Si el prompt sugiere otros, dalos: separados ≥ 2 s, entre 1,0 y
14,0 s, y justifícalos en el brief.

## 3. Elegir antes de crear (lo que el comando no pregunta)
1. **Héroe.** `python -m src.cli catalog --for "<brief>" --kind landmark --top 3`. Si el mejor no pasa de 0,4, o el
   brief habla de un material o forma que el preset no tiene (hierro frente a piedra, cúpula frente a huella), enseña
   los tres al usuario y pásalo con `--landmark tipo/preset`. Sin `--landmark`, `new` toma el mejor si pasa de 0,25 y,
   si no, extruye la huella OSM del lugar geocodificado (una caja sin cúpula ni agujas). Hoy el catálogo tiene 43
   presets de `procgen` y 10 kits con 43 variantes (`presets/kits`, landmark `{"type": "kit", "preset": "<kit>/<preset>"}`).
   Si `catalog` dice «no matches» (estatua, pagoda, estupa, mezquita con minaretes, teleférico), es un hueco ya
   anotado en `docs/HUECOS_BIBLIOTECA.md`: usa la familia más cercana que el catálogo propone por sinónimos, dilo en el
   brief y no escribas código. El catálogo indexa además detalles, personas, eventos, atmósferas y planos:
   `cli catalog --for "<brief>" --kind detail|people|event|atmosphere|plane` (no indexa moods, daño ni cámaras).
2. **Mood.** `python -m src.cli mood --list` (9): look + atmósfera + daño + cámara + recetas de plano + eventos de
   una vez. Elige el que más se acerque al tono pedido y pásalo con `--mood`; es más barato que componerlo a mano.
3. **Región.** `--region` si existe en `presets/regions` (barcelona, lisbon, madrid, new_york, paris, tokyo); si no, `new`
   aplica `generic` (fachadas, alturas y farolas neutras): anótalo como hueco de biblioteca, no escribas código.
4. **Lugar.** `--place "Monumento, Ciudad"` geocodifica (y elige la cadena DEM por país o región). Con `--latlon` no
   se geocodifica: la cadena DEM cae a `default` aunque exista una mejor (p. ej. ICGC en Cataluña), y el héroe solo
   puede venir del catálogo.

## 4. Comando (etapa 1 ★)
`python -m src.cli new <slug> --keys k1.png,k2.png,k3.png --place "…" [--times …] --brief "…" --mood <m> [--landmark t/p] [--region id] [--look id]`

Lee las líneas `[new]` y el `brief.md`: cadena DEM, agua encontrada (mar o río), héroe elegido y por qué. La plantilla
trae además la timeline de París (`flash_0`, `flare`, `blast_1` a 8,6 s): quítala con un parche si el brief no la
pide. **Puerta ★:** una sola pregunta al usuario con el brief resumido: lugar, héroe (nombre del preset), mood, qué
forma cada silueta y en qué `t_s`, texto previsto. Anota la respuesta en `brief.md`.

## 5. Lugar (etapa 2)
1. `python -m src.cli fetch <slug>`: extracto OSM (3–4 min) y DEM (20 s la primera vez). Mira el informe: edificios
   > 0 en la cuña, relieve con fuente, agua. Si Overpass falla (502, 504, timeouts de 400 s), no insistas: comprueba
   si otra escena (las carpetas `smoke-*` y `ensayo-*` de `scenes`, fuera de git) tiene el mismo origen y cuña y copia su `data/*.json`; si no,
   espera y repite. `cli layout` sin OSM revienta con traceback.
2. `python -m src.cli layout <slug> --write` (40–80 s): rellena los bloques de todas las capas; solo se dibujan las de
   `scene.json::layers` (la plantilla activa `fires`, `dieselpunk`, `hero_pass`, `weather`, `horizon`). Lee los
   `skipped` (sin plaza, sin puente) y lo que avisa de «fuera de cuadro».
3. `python -m src.cli validate <slug>`.

## Cuándo pasar a la etapa 3 (`place-and-camera`)
Las tres siluetas pasan el contrato, `validate` en verde, OSM con edificios, héroe y mood confirmados por el usuario,
y `brief.md` con el porqué de cada elección. Nada propio de la ciudad ha entrado en `src/`.
