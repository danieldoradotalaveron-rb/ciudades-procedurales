# Generador agéntico de animaciones 3D — Plan de arquitectura

Oct 25, 2026 · @Dani

## Resumen

Convertimos el pipeline de *Paris, After the Collapse* en un generador: describes una animación en lenguaje natural y Claude Code, ejecutándose en tu PC con tu GPU, sigue el mismo procedimiento por etapas que usamos para París y entrega el mismo paquete (mp4 de Instagram, reel, portada, preview, wav, contact sheet, créditos). El objetivo es un vídeo publicable e iterable: cada petición de cambio reutiliza todo lo que no toca.

Decisiones tomadas:

- **Alcance:** cualquier ciudad real con datos de OpenStreetMap y relieve de un DEM real, con un repertorio de fuentes ordenado por calidad. El monumento protagonista es un *landmark* intercambiable.
- **Pipeline modular de punta a punta:** lugar, set, capas, cámara, luz, render, postpro, estilo y paleta, texto, audio y entrega son módulos intercambiables, con prácticas de estudio (escena por capas, presets, versiones, AOVs, gestión de color, caché por contenido). El estilo por defecto sigue siendo el actual.
- **Biblioteca reutilizable:** las capas narrativas y los assets se reutilizan entre peticiones. El agente consulta un catálogo de lo que hay, sabe crear capas nuevas, conectarlas y añadirlas al catálogo.
- **Agente:** Claude Code orquesta siempre, a través de los MCPs del pipeline. Los modelos locales (Ollama primero) forman una capa de inferencia delegada para operaciones acotadas, con contrato, validación, presupuesto y telemetría.
- **Generalizar y ser eficiente:** perfiles regionales, solver de colocación, cachés compartidas, workers GPU persistentes y previews baratas. El ML local (inferencia delegada, crítico visual, Optuna) solo decide y comprueba; la geometría sigue siendo procedural.
- **Piloto:** Barcelona (cambiado el 25 de octubre; antes Madrid, Plaza de Cibeles). Lugar propuesto: la Sagrada Família vista sobre la cuadrícula del Eixample, pendiente de confirmar. Todo el trabajo en la rama `generator`.

Qué cambia, en una frase: la película deja de estar escrita en Python y pasa a vivir en `scenes/<slug>/scene.json`. El código pasa a ser una biblioteca de capas reutilizables, y el agente escribe escenas, no código, salvo cuando haga falta una capa nueva.

La regla que protege todo el trabajo: **París tiene que seguir saliendo bit a bit idéntico** después de cada fase del refactor.

## Principios de producción

El producto es un **vídeo terminado y publicable en Instagram**, no una escena 3D. Y la prioridad por encima de todo es que sea **iterable**: «me gusta, pero acerca la cámara, que los drones salgan antes y más oscuro» tiene que reutilizar todo lo posible de la versión anterior.

1. **Vídeo primero.** Toda decisión (colocación, cámara, densidad del humo, timeline) se evalúa por cómo se ve en el vídeo final en un móvil, a lo largo del tiempo, con las zonas de interfaz de Instagram encima.
2. **Iterable.** Cada producción deja un estado persistente y un manifiesto. Un cambio se traduce en un parche, el sistema calcula qué invalida y regenera solo eso.
3. **Bucle cerrado con presupuesto.** Evaluar resultados intermedios, corregir lo localizado y continuar. Cada bucle tiene un máximo de iteraciones, un presupuesto de tiempo y una condición de parada. Nunca hay autocorrección ilimitada.
4. **El coste está en regenerar, no en los tokens.** Una decisión mala que obliga a re-renderizar 450 frames cuesta más que cualquier ahorro entre un modelo de 4B y uno de 9B. Por eso pesan más la invalidación fina y el render progresivo que la elección de LLM.

5. **Tres siluetas mandan.** Ver la sección siguiente.
6. **Generalizar, no sobreajustar.** El objetivo es un generador que haga cualquier ciudad y cualquier idea sin que un agente tenga que programar piezas grandes para cada petición. Barcelona es la *prueba* del generador, no su objetivo. Ver *Regla contra el sobreajuste*.

## Regla contra el sobreajuste

Rige para todo el trabajo, de cualquier agente, y para el piloto en particular.

- **Lo propio de un lugar es dato, nunca código.** Medidas de manzana, alturas, estilos, landmarks concretos, nombres de calle y colores del alumbrado van en `presets/` (regiones, landmarks, looks) o en `scene.json`. En el código no aparece ningún nombre de ciudad, monumento o calle.
- **El código nuevo tiene que ser genérico.** Un generador o una capa nueva solo entra en la biblioteca si sirve, solo con parámetros, para al menos otros dos lugares o ideas plausibles distintos del que lo motivó. Ejemplos: no `ensanche_block`, sino una manzana de cuadrícula parametrizada (chaflán, patio y alturas como parámetros) que también haga Manhattan o el Cerdà de otra ciudad; no `basilica.py`, sino un generador de agrupaciones de torres o agujas que haga la Sagrada Família, una catedral gótica o un skyline de rascacielos según sus datos.
- **Los adaptadores de fuentes son la excepción razonable.** Un adaptador por proveedor de datos (ICGC, IGN, USGS…) es fontanería reutilizable para todo su territorio, no un ajuste a una escena.
- **La prueba de que funciona.** El piloto de Barcelona se da por bueno solo si la escena se monta con datos (perfil regional, preset de landmark, `scene.json`) y módulos ya genéricos, sin una línea de código que solo valga para Barcelona. Todo lo que falte para conseguirlo es un hueco de la biblioteca: se documenta y se cierra con una pieza genérica.
- **El test de humo lo vigila.** `test_cities_smoke` monta varias ciudades con los mismos módulos. Una pieza que solo funciona en una de ellas está sobreajustada.


## Entrada obligatoria: tres siluetas clave

Decisión de diseño del 25 de octubre. **Una petición de generación solo se acepta si llega acompañada de tres imágenes en blanco y negro puro**, cada una con la silueta de la idea principal en un momento clave del vídeo. Las tres se reparten a lo largo del bucle y la animación tiene que cumplirlas: en esos tres instantes, la forma que lee el espectador en el frame coincide con la silueta. El texto del prompt dice qué pasa, dónde y con qué tono; las siluetas dicen cómo se ve en los momentos que importan. De momento las imágenes las entregas tú; más adelante podrán salir de otra herramienta, pero el contrato es el mismo.

**Contrato de las imágenes**

| Regla | Detalle |
| --- | --- |
| Número | Exactamente 3. Sin ellas, `cli new` no crea la escena y el agente te las pide |
| Color | Blanco y negro puro: cada píxel es 0 o 255. Negro = la silueta (lo que se lee), blanco = el resto. Se rechaza una imagen con grises (tolerancia: ≤ 0,5 % de píxeles intermedios por antialias, que se umbralizan a 128) |
| Formato | PNG con el aspecto del perfil de entrega (9:16 en `ig_story_reel`). Si no coincide se rechaza, nunca se recorta en silencio |
| Momento | Cada imagen lleva su `t_s`. Si no lo das, el agente propone uno en el brief a partir del prompt, con los tres separados al menos 2 s y lejos de la costura del bucle (no antes de 1,0 s ni después de 14,0 s en un bucle de 15 s) |
| Dónde se guardan | `scenes/<slug>/keys/k1.png`, `k2.png`, `k3.png`, inmutables. Si se cambia una, se crea una versión nueva de la escena |

En `scene.json` aparecen como un bloque `keys` que la timeline puede referenciar como cualquier evento:

```json
"keys": [
  {"id": "k1", "t_s": 2.5,  "image": "keys/k1.png", "note": "la torre entera recortada contra el humo"},
  {"id": "k2", "t_s": 8.6,  "image": "keys/k2.png", "note": "la explosión abre un hueco a la derecha"},
  {"id": "k3", "t_s": 12.4, "image": "keys/k3.png", "note": "el bombardero cruza delante de la torre"}
]
```

**Cómo condiciona la animación**

- **Cámara.** La pose de cámara en los tres `t_s` es una restricción dura: el rig (`orbit_pivot`, `spline`…) se ajusta para que el foco caiga donde está la silueta. Con `spline`, los tres momentos son keyframes fijados.
- **Colocación.** El solver recibe la silueta como máscara objetivo. El foco y las capas que forman la forma (landmark, humo, multitudes, aviones…) se puntúan por cómo rellenan el negro y dejan limpio el blanco en ese frame.
- **Timeline.** Los eventos que forman parte de una silueta (una explosión, una pasada) se anclan a la key con `{"event": "k2"}`, así que mover la key mueve el evento.
- **Luz y look.** En blanco y negro la silueta es una lectura de valor. La métrica se calcula sobre la luminancia del frame final reducido a tamaño de móvil, después del grade y del pixel art. No se calcula sobre la geometría.

**Cómo se comprueba**

Es una métrica más de la evaluación temporal (sección *Evaluación técnica y perceptual en el tiempo*):

| Pregunta | Métrica | Umbral inicial (a calibrar con París) |
| --- | --- | --- |
| ¿El frame clave lee la silueta? | IoU entre la silueta y la máscara del frame. La máscara se obtiene umbralizando la luminancia con Otsu, eligiendo la polaridad que mejor encaja y con un desenfoque de 2 px en ambas | IoU ≥ 0,6 en el frame de cada key |
| ¿Se sostiene? | IoU en ±0,3 s alrededor de cada key | ≥ 0,5 en toda la ventana: la forma se lee, no es un frame suelto |
| ¿El texto la rompe? | Solape del bloque de texto con el negro de la silueta | ≤ 5 % |

Las tres keys entran en la contact sheet, junto a su silueta y la máscara medida, y salen en cada hoja A/B entre versiones. Un IoU por debajo del umbral es un hallazgo de severidad alta, localizado en el tiempo de la key. Bloquea el paso de la etapa 4 (blocking) y de la 7 (look).

**Preguntas abiertas:** si el negro puede ser también «vacío» (una silueta en negativo, el hueco de luz) y cómo se declara (`"polarity": "figure" | "void"`); y si algún día habrá más de tres keys o planos con su propio trío.

Del documento de objetivo final se toman: el estado de producción separado en tres partes, el manifiesto, la evaluación temporal con hallazgos localizados, el *playblast* como escalón barato, el contexto mínimo por delegación, la entrega con o sin música y la verificación del archivo final con ffprobe. Se rechaza lo que presupone Blender (`.blend`, render físico, servicios separados): aquí todo vive en un proceso y en archivos, y el motor es el tuyo.

## Estado actual

El motor ya es general: renderizado diferido en GLSL, volúmenes, compositor de pixel art, grade, tipografía, audio procedural y codificación para Instagram no saben nada de París. Lo que está atado a París es la *película*: dónde está el origen, qué monumento hay, qué pasa y cuándo. Está repartido en una docena de sitios del código.

| Área | Dónde | Qué está fijo en código | Qué hacer |
| --- | --- | --- | --- |
| Origen del mundo | `core/common.py`, `geography/fetch_osm.py` | `LAT0, LON0` = base de la torre Eiffel, duplicado en dos archivos | `place.origin` en la escena; un único `geo.py` |
| Relieve | `core/common.py::terrain_height` | Cinco gaussianas a mano (Trocadéro, Passy, Montparnasse…) | DEM real (SRTM/Copernicus 30 m) cacheado por escena; las gaussianas quedan como relieve opcional |
| Río | `core/common.py::_river_grid` | Extensión del ráster fija (−8000…, −2400…) y caché global | Extensión derivada del recorte OSM; caché por escena |
| Datos OSM | `fetch_osm.py` | Cuña apuntando a la torre; consulta de *landmarks* con ids de París (way 5013364, Chaillot, Pont d'Iéna…) | Cuña hacia `camera.look_at`; landmarks como lista en la escena; salida en `scenes/<slug>/data/` |
| Monumento | `scene/build.py`, `architecture/eiffel.py` | `build_tower(0, 0)` siempre, en el origen | Capa `landmark` con tipos (`eiffel`, `tower_generic`, `osm_extrude`, ninguno) y posición |
| Ensamblado | `render_frame.py::FrameContext` | Cada sistema se construye a mano, en orden; presupuesto de luces y spots escrito a mano | Registro de capas + presupuesto genérico por prioridad |
| Eventos | `src/events.py` | Flash 0,55 s, apagón 5,6–7 s, bengala 3 s, explosión 8,6 s en (−135, 465), gas, cargas, cócteles molotov | Bloque `timeline` en la escena; funciones puras parametrizadas |
| Colocación relativa a cámara | `press/placements.py::LAYOUT`, `DroneSystem.PATHS`, `FlightSystem.PATHS`, `HeroPass.PATH` | Distancias y offsets ajustados para yaw ≈ 129° y FOV 30° | Mover a la escena; un *solver* de colocación que puntue candidatos (generalizar `rave/placement.py`) |
| Calles con nombre | `armour` («Avenue du Général Margueritte»), barricadas | Nombres de calles de París | Selección de calle por criterio (clase, distancia, franja de pantalla) o por nombre en la escena |
| Audio | `audio/synth.py` y módulos | Lee los mismos tiempos fijos; capas con nombre de la película | Que lea la `timeline` y las capas activas; cada capa declara sus fuentes de sonido |
| Salidas | `validation/encode.py`, `render_all.py` | `output/paris_after_collapse_*`, `renders/frames`, `previews/` | Todo bajo `scenes/<slug>/` (`renders/`, `previews/`, `output/`) |
| Texto | `text` + `typography/translations.json` | Frase y traducciones de esta película | Por escena (`scenes/<slug>/translations.json`) |

Ya existen tres piezas que facilitan el cambio. `load_config(path)` acepta una ruta (nadie la usa todavía). Casi todas las capas tienen `enabled`. Y cada capa ya documenta su contrato en `INTEGRATION.md` (materiales, FX, luces, texturas), que es justo la interfaz que hay que formalizar.

## Arquitectura objetivo

Una película = una carpeta. El agente escribe `scene.json` (y, como mucho, capas nuevas); el motor la lee y la convierte en el mismo paquete de entrega que París.

&#91;embedded content: arquitectura objetivo · escena → capas → motor → entrega, con el bucle de revisión del agente\]

El agente nunca toca el motor para hacer una película nueva: mira las previews, ajusta la escena y vuelve a renderizar.

**1. Carpeta por escena.** `scenes/<slug>/` contiene `scene.json`, `brief.md` (tu prompt original y las decisiones del agente), `data/` (OSM y DEM cacheados), `cache/` (geometría estática .npz), `renders/`, `previews/`, `output/` y `translations.json`. Se elige con `--scene <slug>` o con la variable `SCENE`. Sin escena, el comportamiento por defecto es `scenes/paris-after-collapse`, el actual `config/scene.json` movido de sitio.

**2. SceneContext.** Un objeto que se construye una vez por proceso con todo lo estático: proyección local (origen de la escena), OSM, relieve, `GroundMap`, cámara, timeline y semilla. Sustituye a las constantes globales `LAT0/LON0`, `terrain_height` y `_river_grid`, y es lo que reciben todas las capas.

**3. Registro de capas.** Cada capa es una clase con un contrato fijo, formalizando lo que ya documentan los `INTEGRATION.md`:

```python
class Layer:
    name: str                     # "rave", "armour", "landmark"...
    ids: LayerIds                 # rangos de material / FX que reserva
    def build(self, ctx) -> StaticGeom          # una vez: geometría estática a subir
    def frame(self, t, cam) -> LayerFrame       # por frame: verts, fx, luces, spots, haces, uniforms
    def audio(self, ctx) -> list[SoundSource]   # fuentes con posición y tiempos
    def check(self, ctx) -> list[Issue]         # ¿está en cuadro, a oscuras, fuera del texto?
```

`FrameContext` pasa a recorrer `scene.layers` en orden. Las luces y spots llevan prioridad, y el recorte al límite de 192 luces y 4 spots es genérico (hoy está escrito a mano). El registro rechaza dos capas que reclamen el mismo id de material o FX.

**4. Timeline declarativa.** Los eventos de `events.py` pasan a ser entradas con tipo, tiempo y posición (`flash`, `blackout_wave`, `flare`, `explosion`, `landmark_lights_fail`, `teargas_volley`…). Las funciones siguen siendo puras en *t*. La cámara (kicks), las capas y el audio leen la misma lista, así que mover la explosión mueve también el golpe de cámara y el estampido que llega *d*/340 s después.

**5. Landmark.** El monumento es una capa más, con tipos: `eiffel` (el actual), `tower_generic` (torre de celosía parametrizada), `osm_extrude` (el edificio OSM con altura y tejado) o `none`. La cámara puede apuntar a un landmark o a un punto cualquiera.

**6. Solver de colocación.** `rave/placement.py` ya hace lo que necesita cualquier ciudad: proyectar candidatos con la cámara de la película a lo largo de todo el bucle y puntuarlos (en cuadro, franja de pantalla, oscuridad, distancia a fuegos y al bloque de texto, suelo real). Se generaliza a `src/core/placement.py` para que el agente coloque estatua, rave, barricadas o columnas de tanques en cualquier ciudad pidiendo «franja inferior, x 0,6–0,9, lejos de fuegos» en vez de escribir coordenadas.

**7. Audio.** `synth.py` deja de importar tiempos fijos: monta el bus con las `SoundSource` que devuelven las capas activas más los eventos de la timeline. La física que ya existe (340 m/s, Doppler, binaural, bucle circular) no cambia.

## Módulos del pipeline

Cada etapa es una *ranura* con implementaciones intercambiables. La escena elige una implementación por ranura, o una cadena ordenada en cámara y postpro, y cada módulo declara su esquema de parámetros. Es el modelo de nodos de Nuke y Houdini, reducido a lo que necesita una película de 15 s.

&#91;embedded content: módulos del pipeline · 11 etapas en 3 departamentos\]

El cambio más rentable es la caché de AOVs: hoy cambiar el grade o la paleta obliga a volver a renderizar en GPU. Con la caché, el agente prueba diez looks sobre los mismos 450 frames en minutos de CPU.

| Ranura | De serie (sale de París) | Añadir |
| --- | --- | --- |
| `place` | `osm` (Overpass + caché) | `dem` (relieve real), `procedural` (ciudad inventada sin geografía) |
| `set` | `osm_city` (bloques Haussmann), `ground_map`, `dressing` | estilos de bloque por región (`haussmann`, `ensanche`, `soviet`, `brutalist`) |
| `landmark` | `eiffel` | `lattice_tower`, `osm_extrude`, `dome`, `bridge`, `none` |
| `layers` | fuegos, humo, multitudes, blindados, drones, dieselpunk, prensa, rave, clima, horizonte | vía la skill `new-layer` |
| `camera.rig` | `orbit_pivot` (el `drama` actual), `circle` (el bucle antiguo) | `static`, `dolly`, `crane`, `spline` (keyframes Catmull-Rom cerrados para el bucle), `street_flythrough` (sigue una calle OSM) |
| `camera.modifiers` | `shake`, `kicks` (por evento) | `look_at` (landmark o evento), `rack_zoom`, `loop_close` (fuerza que el último frame sea el primero) |
| `lighting` | cielo nocturno, fuegos, presupuesto 192 luces / 4 spots | `moon`, `dawn`, `overcast`; prioridades por capa |
| `render` | `deferred_gl` (etapas `blocking`, `lit`, `final`), `viewport` | `aov_only` (solo escribe la caché); en el futuro, un puente opcional a Blender/Cycles |
| `post` (cadena) | `agx`/`hable`, exposición con respiración, bloom, halation, sombras tintadas, curva S, viñeta, cromática, grano, `matrix`, `mobile_read`, `tower_glitch` | `aces` (tonemap), `cdl` (ASC CDL), `lut3d` (.cube), `glitch` genérico por material |
| `style` | `pixel_art` (rejilla 540×960, clases, paleta Oklab \~150) | `none` (salida fotográfica limpia), `posterize`, `halftone` |
| `style.palette` | `oklab_classes` (la actual) | `fixed` (archivos .hex/.gpl de `presets/palettes/`), `ramp` (gradient map), `from_image` (extraída de una referencia tuya) |
| `style.dither` | ordenado y ruido azul por clase | `bayer4`, `bayer8`, `none` |
| `text` | 9 idiomas, zonas seguras, estática entre idiomas | plantillas (`statement`, `title_card`, `lower_third`) |
| `audio` | síntesis procedural completa | catálogo de fuentes por capa; perfiles de mezcla |
| `deliver` | `ig_story_reel` (el perfil actual), preview, portada | `youtube_16x9`, `tiktok`, `gif_loop`, `master_png_exr` |

El formato deja de estar fijo en 9:16. Resolución, aspecto y zonas seguras salen del perfil de entrega, y cámara, texto y `check` las leen de ahí.

Un módulo se registra así:

```python
@register("camera.rig", "spline")
class SplineRig(Module):
    class Params(BaseModel):          # pydantic: validación + JSON Schema para el agente
        keys: list[CamKey]            # t_s, posición (xy/lat-lon/landmark), objetivo, vfov
        closed: bool = True           # bucle sin costura
    def describe(self) -> str: ...    # una línea + ejemplo: lo que lee el LLM en list_modules
    def evaluate(self, t, ctx) -> CamState: ...
```

`describe()` y el JSON Schema son lo que permite que un LLM, local o no, descubra qué puede usar sin leer el código.

## Prácticas de la industria que adoptamos

Son las de un estudio de animación o VFX, a escala de una persona y un agente. Ninguna exige software nuevo pesado: todo es Python, JSON y archivos.

| Práctica | De dónde viene | Cómo queda aquí |
| --- | --- | --- |
| Descripción de escena por capas con *overrides* | USD (Pixar): capas que se sobrescriben con un orden fijo | `defaults del módulo ← presets (extends) ← scene.json ← override de versión`. Se resuelve a `resolved.json`, que es lo único que lee el render |
| Biblioteca de presets | Look files, rigs de cámara, LUTs de estudio | `presets/looks/`, `presets/cameras/`, `presets/palettes/`, `presets/deliver/`. **El look de París se guarda como `looks/collapse-noir-pixel` y es el estilo por defecto de toda escena nueva** |
| Versiones inmutables y dailies | ShotGrid / ftrack | `scenes/<slug>/versions/v003/` con `resolved.json`, commit de git, métricas, contact sheet, preview y `notes.md`. Una versión nunca se sobrescribe; el agente compara v003 con v002 en una hoja A/B |
| AOVs y caché por etapa | Render en pases (EXR multicapa) y comp en Nuke | `render` escribe beauty HDR, profundidad, normal, material, clase y transmitancia volumétrica en EXR half comprimido (aprox. 3–6 GB por versión; `cli clean` los borra). Postpro, estilo y texto se recalculan sin GPU |
| Gestión de color | OCIO / ACES | Espacio de trabajo lineal (primarios Rec.709, como ahora). La transformación de visualización es un módulo explícito (`agx`, `hable`, `aces`), los LUT .cube son nodos de postpro y el encode etiqueta bt709. Config OCIO opcional, no obligatoria |
| Grafo de tareas con caché por contenido | Make, Bazel, gestores de granja | Cada etapa declara entradas y salidas; la clave de caché es el hash de su config resuelta más sus entradas. `cli run <slug> --until post` solo recalcula lo que cambió |
| Granja de render | Deadline, Tractor | Los frames son tareas: 4 workers EGL, reanudable, reintento por frame y log por frame (extiende el `render_all.py` actual) |
| Determinismo | Requisito de cualquier pipeline reproducible | Semilla por módulo (`rng(seed, module_id, salt)`), funciones puras de *t* (ya es así) y tests dorados |
| QC automatizado | Revisión técnica antes de entregar | `verify` y `check` devuelven JSON: proporción de oscuros, uso de paleta, zonas seguras, costura del bucle, LUFS, true peak. Sirve al agente y a ti |
| Procedencia y créditos | Requisitos legales de entrega | Créditos generados: atribución OSM (ODbL), licencias de fuentes, origen de cada paleta y el descargo de ficción |

Mantener el estilo general actual significa que, si no pides otra cosa, una escena nueva hereda `collapse-noir-pixel`: noche, \~70 % de oscuros, rampa de fuego cálida, neutros fríos, rejilla de pixel art de 540×960 y texto nítido encima. Las alternativas (otra paleta, `style: none`, otro aspecto) existen, pero son decisiones explícitas.

## Producción iterable

Una petición de cambio debe costar lo que cambia, no la película entera. Para eso hacen falta tres piezas: estado persistente, invalidación por dependencias y render progresivo.

**Estado de producción y manifiesto**

Cada escena (`scenes/<slug>/`) separa tres estados, siempre en archivos:

| Estado | Contenido | Archivo |
| --- | --- | --- |
| Producción | Objetivo, perfil de entrega, duración, presupuesto, etapa actual, decisiones | `production.json` + `brief.md` |
| Escena | Lugar, capas, cámara, timeline, look, texto, audio | `scene.json` → `resolved.json` |
| Evaluación | Comprobaciones, hallazgos, decisiones sobre ellos, aprobaciones ★ | `evaluations/*.json` |

`manifest.json` relaciona cada artefacto (caché de geometría, AOVs, frames, audio, entregables) con la versión, el hash de los parámetros que lo produjeron, sus dependencias y su estado de validación. Al retomar una producción en otra sesión, Claude lee el manifiesto en vez de reconstruir de memoria lo que pasó.

**Qué invalida cada cambio**

El grafo de tareas ya cachea por contenido. Lo que se añade es granularidad **por frame**: cada capa declara su ventana temporal activa, y la clave de un frame es el hash de lo global más lo de las capas activas en ese instante.

| Cambio | Se rehace | Se conserva |
| --- | --- | --- |
| Encode, portada, perfil de entrega | Encode | Todo lo demás |
| Música o mezcla | Audio + encode | Todos los frames |
| Texto | Texto + encode | Render, postpro y estilo |
| Look: grade, paleta, dither, postpro | Postpro y estilo sobre la caché de AOVs | Geometría y render |
| Un evento o capa con ventana temporal («los drones antes») | Solo los frames donde la ventana vieja o la nueva están activas | El resto de frames, la geometría estática |
| Cámara | Render de todos los frames | Geometría estática, simulaciones, audio salvo la espacialización |
| Lugar, landmark, set | Geometría estática y todo lo que sigue | OSM y DEM en caché |

Antes de ejecutar, `cli plan-change <slug> <parche>` devuelve qué etapas y cuántos frames se reharán y una estimación de tiempo. Claude decide con ese dato, y la cifra aparece en el resumen que te da.

**Escalera de render progresivo**

| Escalón | Qué comprueba | Coste aproximado |
| --- | --- | --- |
| Validación de escena | Esquema, solver, `check` geométrico | Segundos, sin GPU |
| Contact sheet | 5–16 frames clave en `blocking` o `final@half` | Segundos |
| **Playblast** | Los 450 frames en `viewport` a 270×480 con la timeline marcada: cámara, ritmo, duración, bucle | Menos de 1 min (a medir) |
| Preview | Frames clave en `final`, métricas temporales sobre una muestra | Minutos |
| Render final | Los frames invalidados, en 4 workers | \~4 min completo |
| Encode y QC | ffprobe en JSON: códecs, dimensiones, fps, duración, streams; perfil IG | Segundos |

No se sube un escalón sin pasar el anterior. El playblast es la pieza nueva: decide la cámara y el ritmo antes de pagar luz y volúmenes.

**Flujo de una petición de cambio**

1. Tu mensaje («más cerca del edificio central, drones antes, más oscuro») → Claude lo traduce a un parche sobre `scene.json`: `camera.rig.distance_m`, `drones.t0`, `grading.exposure`.
2. `plan-change` → «cámara: rehace 450 frames; drones: incluido; exposición: postpro sobre la caché. \~5 min».
3. Playblast si cambia la cámara o el ritmo; después solo los escalones necesarios.
4. Nueva versión `v00N` con la hoja A/B frente a la anterior y los hallazgos resueltos.

**Entrega**

Perfil de Instagram desde el principio (1080×1920, 9:16, 30 fps, H.264 + AAC, SDR Rec.709, portada y máscaras de interfaz por superficie: Reels y Stories). Las variantes de entrega salen del mismo render. El audio se entrega como `full` (banda sonora completa), `sfx_only` (sin la música de la rave, por si añades música desde Instagram) o `none`.

## Evaluación técnica y perceptual en el tiempo

Que el render termine sin errores no significa que el vídeo funcione. Hay dos evaluaciones independientes, las dos sobre la secuencia completa y no sobre un frame representativo.

- **Técnica, siempre determinista:** `check`, `verify`, la costura del bucle, `audio.analyze` y ffprobe. Nunca se pregunta a un LLM lo que puede medir el código.
- **Perceptual:** primero métricas temporales deterministas, después el VLM solo para lo que no se mide, y tú en las puertas ★. El VLM nunca aprueba un vídeo por sí solo: sus hallazgos son propuestas que se contrastan con criterios explícitos.

**Métricas perceptuales que salen gratis de los AOVs**

Nuestro motor guarda por frame el material de cada píxel, la profundidad y la transmitancia del humo. Con eso, preguntas que en otros pipelines requieren un modelo se convierten en cálculos:

| Pregunta | Métrica por frame | Ejemplo de fallo que detecta |
| --- | --- | --- |
| ¿Se ve el protagonista? | % visible del foco = máscara de material × transmitancia | El humo tapa el landmark de 8,0 a 10,5 s |
| ¿Engancha el primer segundo? | Foco visible y energía de movimiento en los frames 0–30 | Los primeros segundos no muestran nada reconocible |
| ¿Pasa algo? | Energía de movimiento por segundo (flujo óptico) | Tramos muertos; cámara demasiado lenta |
| ¿Se percibe cada evento? | Cambio de luminancia y movimiento dentro de la ventana de cada evento de la timeline | Una explosión que no se nota |
| ¿Mira el ojo al sitio correcto? | Saliencia frente a la máscara del foco o del evento activo | El detalle importante pierde contra un fuego de fondo |
| ¿Lo tapa la interfaz? | Solape del foco y del texto con las máscaras de Reels y Stories | Texto bajo los botones de Reels |
| ¿Se lee en un móvil? | Contraste del foco reducido a tamaño de móvil; proporción de oscuros | Funciona en el monitor y no en el teléfono |
| ¿Cierra el bucle? | Diferencia entre el frame 449 y el 0 | Salto visible en la costura |

El VLM recibe tiras de frames (por ejemplo a 2 fps, en rejillas de 6), el tramo de la timeline que cubren y las curvas de métricas de ese tramo. Responde solo a la rúbrica que las métricas no cubren: composición, interés, claridad de lo que cuenta el plano.

**Hallazgos localizados**

Métricas, VLM y tus comentarios producen el mismo tipo de hallazgo:

```json
{"time_range_s": [8.0, 10.5], "component": "smoke", "finding": "oclusión del foco (visible 12 %)",
 "severity": "media", "evidence": {"metric": "focus_visible", "frames": [240, 315]},
 "suggested_patch": {"smoke.density": 0.8}, "requires": ["render:240-315", "post", "encode"],
 "source": "metric"}
```

`requires` sale de la tabla de invalidación, así que cada hallazgo dice cuánto cuesta arreglarlo. Claude decide si acepta el parche, pide otra inferencia o lo deja estar.

**Límites del bucle:** como máximo 3 rondas de corrección por etapa, con presupuesto de tiempo de GPU. El bucle para cuando no quedan hallazgos de severidad alta, o cuando se agota el presupuesto: entonces te pregunta.

**Contexto mínimo por delegación:** cada capacidad de `infer` declara un selector de contexto. Por ejemplo, el crítico de un tramo recibe ese rango de tiempo, las capas activas en él y sus curvas, unos cientos de tokens más las imágenes, nunca `scene.json` entero. Los modelos delegados devuelven propuestas; solo el pipeline las valida y las aplica al estado.

## De la silueta al blocking (25 oct)

Las tres siluetas son la dirección artística. Hasta ahora solo se ajustaba la cámara para que el monumento se pareciera a ellas (`cli camera-fit`), y una silueta con masas, humo o derrumbes quedaba «inalcanzable». La solución tiene tres fases. Todas producen **parámetros para el motor procedural**: ninguna genera imagen, vídeo ni malla con IA generativa.

| Fase | Qué hace | Coste | Quién |
| --- | --- | --- | --- |
| K1. Descomponer y sintetizar (sin ML) | (1) Trocear la silueta en manchas y clasificarlas por forma y posición (alta y fina: torre o columna de humo; ancha y baja abajo: masa o escombros; masa en el cielo: humo o explosión). (2) Asignar cada mancha a un elemento de la biblioteca (landmarks, personas y masas, detalles, eventos). (3) Proyectar de pantalla a mundo con la cámara. (4) Optimizar a la vez la cámara y los elementos (CMA-ES u Optuna) renderizando en arcilla con el mapa de clases (≈0,1 s por intento), maximizando el IoU por key | Días; determinista | B (optimizador, `cli key-fit`); A (render de arcilla con clases, proyección inversa, elementos de blocking movibles) |
| K2. Interpretación con un modelo de visión local | Qwen 3.5 (Ollama, ya integrado en `src/infer`) describe la silueta («aguja a la izquierda, masa abajo, penacho a la derecha») y propone los elementos y sus papeles. Solo decide: la geometría sigue siendo procedural y K1 la verifica | Horas; GPU compartida con el lease | B |
| K3. Modelo propio con datos sintéticos del motor | El motor fabrica pares ilimitados: escenas aleatorias de cualquier ciudad → arcilla con mapa de clases → silueta. Una red pequeña (encoder CNN + cabezas para la cámara y para el mapa de clases) aprende el problema inverso. En inferencia da un blocking inicial en milisegundos, que K1 afina | 50.000 pares ≈ 1–2 h de GPU; entrenamiento en local (16 GB) | B (datos y entrenamiento); A (generador de escenas aleatorias y render de clases por lotes) |

Reglas:
- **Una silueta sin solución en una ciudad real** se informa como «no alcanzable», con la alternativa más cercana y su IoU. Nunca se inventa geometría.
- **Descartado:** los generadores de mallas 3D por imagen (TRELLIS, Hunyuan3D, TripoSG), porque hacen objetos sueltos y no escenas, y rozan la regla de no IA generativa. Solo se usarían con permiso explícito del usuario.
- **Cada elemento de la biblioteca** declara su «huella de silueta»: qué forma de pantalla puede producir (alto/ancho, apoyado en el suelo o en el cielo, rango de tamaños por distancia), para que K1 y K3 sepan qué usar.

## Catálogo y reutilización

Todo lo que existe en el repo, sea módulo, capa, asset, preset o escena anterior, aparece en un catálogo que el agente consulta antes de decidir nada. Así, en cada petición nueva sabe qué tiene, qué puede reutilizar tal cual y qué le falta por construir.

**Qué entra en el catálogo** (`catalog/` + `python -m src.cli catalog`, generado, nunca escrito a mano):

| Tipo | Ejemplos | Ficha que ve el agente |
| --- | --- | --- |
| Módulo | `camera.rig/spline`, `post/bloom`, `style.palette/fixed` | `describe()`, JSON Schema de parámetros, ejemplo mínimo |
| Capa | `rave`, `press`, `armour`, `dieselpunk`, `weather`, `horizon` | Qué añade, ids de material y FX, luces y spots, fuentes de audio, peticiones al solver, miniatura |
| Asset | `eiffel`, insignias EAST/WEST, estatua con chaleco, fuentes, traducciones | Tipo, licencia y origen, escenas que lo usan, miniatura |
| Preset | `looks/collapse-noir-pixel`, `cameras/orbit-tower`, `palettes/…`, `deliver/ig_story_reel` | Parámetros y contact sheet de referencia |
| Escena | `paris-after-collapse`, `barcelona-…` | Brief, versión entregada, capas usadas, notas y lecciones |

**Cómo lo usa el agente**

1. En la etapa 1 lee `cli catalog --for "<brief>"`: una lista corta y ordenada de lo que encaja (capas, looks, cámaras y escenas parecidas).
2. Si algo encaja, lo reutiliza por referencia (`{"use": "rave"}`, `"extends": ["looks/collapse-noir-pixel"]`), nunca copiando código.
3. Si falta algo, sigue la skill `new-layer`: plantilla de capa, reserva de ids (el registro rechaza colisiones), shader snippets si hace falta, `INTEGRATION.md`, un `preview.py` aislado como los que ya tienes, y un test.
4. Las capas y assets nuevos nacen dentro de la escena (`scenes/<slug>/layers/`). Cuando funcionan, `cli promote <slug> <capa>` los pasa a `src/layers/` y al catálogo, con su ficha y su miniatura. En la siguiente petición ya forman parte del repertorio.
5. Al entregar, el agente escribe en `scenes/<slug>/notes.md` qué funcionó y qué no, por ejemplo «las figuras a menos de 3 px no se leen». Esas lecciones entran en el catálogo, así que la experiencia de París le sirve en Barcelona.

Las capas narrativas de París (rave, prensa, dieselpunk, horizonte, clima) pasan a ser biblioteca. Lo que hoy las ata a París (calles con nombre, `LAYOUT` relativo a la cámara, la estatua de la República) se convierte en parámetros y peticiones al solver.

## Generalizar entre ciudades y ser eficiente

Una ciudad nueva no debe exigir código nuevo, y una iteración del agente debe costar segundos, no minutos. Estas son las piezas que lo garantizan.

**Relieve real: un repertorio de DEM con cadena de prioridad**

Los edificios ya se extruyen desde OSM, así que el relieve tiene que ser un modelo *del terreno* (DTM, suelo desnudo). Si fuera de *superficie* (DSM), los edificios saldrían con su altura sumada dos veces. El módulo `place.relief` prueba las fuentes en este orden y anota en los créditos cuál usó:

| Prioridad | Fuente | Resolución | Tipo | Cobertura | Notas |
| --- | --- | --- | --- | --- | --- |
| 1 | LiDAR nacional: [CNIG MDT05/MDT02](https://centrodedescargas.cnig.es) (España), IGN RGE ALTI (Francia), USGS 3DEP (EE. UU.)… | 1–5 m | DTM | Por país | La mejor opción; un adaptador por país, se añaden cuando se necesitan. Barcelona usa el MET 2 m del ICGC (Catalunya, CC BY 4.0) y, como respaldo, el MDT05 |
| 2 | [FABDEM](https://gee-community-catalog.org/projects/fabdem/) | 30 m | DTM (Copernicus sin edificios ni árboles) | Global | Licencia CC BY-NC-SA 4.0: **no comercial**; solo si la pieza no es comercial |
| 3 | [Copernicus GLO-30](https://registry.opendata.aws/copernicus-dem/) | 30 m | DSM | Casi global, en S3 público sin credenciales | Se « aplana »: se rellena bajo las huellas de los edificios OSM interpolando desde el suelo libre, y se suaviza |
| 4 | Copernicus GLO-90 | 90 m | DSM | Global | Último recurso |

Todas se reproyectan al plano local de la escena (tangente en `place.origin`), igual que el `to_local` de hoy, y se cachean por tesela en una caché compartida entre escenas. El río y los muelles siguen tallándose desde los polígonos de agua de OSM sobre el DEM, como hace ahora `terrain_height`. París conserva su modelo de gaussianas como relieve `analytic` para no romper la puerta de «idéntico», y podrá pasar a RGE ALTI en una versión nueva.

**Perfiles regionales en vez de ciudades programadas**

Lo que cambia de una ciudad a otra se describe como datos en `presets/regions/`: estilo de bloque y tejados, alturas típicas cuando OSM no trae `height`, anchos de calle por clase, especies y marcos de arbolado, mobiliario, idioma y tipografía de la señalética, y el color del alumbrado. Se crea `barcelona` para el piloto (`madrid` ya existe y queda en la biblioteca), y `paris` sale de lo que ya está en el código.

**El solver hace el trabajo que antes se hacía a mano**

Ninguna capa lleva distancias ni nombres de calle fijos. Pide «franja inferior, oscuro, sobre una calzada principal, a más de 100 m de los fuegos» y el solver busca sobre los datos OSM de la ciudad.

**Prueba de generalización**

Un test de humo, `test_cities_smoke`, monta una escena mínima en 4 o 5 ciudades muy distintas (París, Barcelona —que ya es la de cuadrícula—, Madrid, una asiática densa y una con relieve fuerte). Renderiza un frame en blocking y comprueba que no hay errores, que hay edificios, que el landmark está en cuadro y que no hay geometría flotando ni hundida (la comprobación `test_ground_function_consistency` que ya existe, ahora en todas las ciudades).

**Eficiencia**

| Palanca | Qué ahorra |
| --- | --- |
| Cachés compartidas por contenido: teselas OSM y DEM por bbox, geometría estática por hash, AOVs por versión | No se descarga ni reconstruye dos veces lo mismo, tampoco entre escenas |
| Workers GPU persistentes (`cli serve`): contexto GL, shaders y geometría cargados una vez | Hoy cada comando paga el arranque de `FrameContext`; con el servidor, una preview de un frame tarda lo que tarda el frame |
| Calidades de preview: `viewport` < `blocking` < `final@half` (rejilla a la mitad, 1 tap de SSAO, volúmenes a 1/4) < `final` | El agente itera en las baratas y solo usa `final` en los frames clave y en el render completo |
| Frames clave en vez de la secuencia: 0, momento clave, 225, 449 + la costura | La mayoría de decisiones se toman con 5 frames |
| Postpro y estilo en CPU sobre la caché de AOVs, en paralelo por frame | Cambiar el look o la paleta no toca la GPU |
| LOD por distancia y recorte de la cuña de cámara (ya existe la idea con `detail_m`) | Ciudades más densas que París caben en el mismo presupuesto |
| Presupuesto de tiempo por etapa en `check` (más de X s por frame = aviso) | Una capa nueva lenta se detecta antes del render completo |

Objetivo para el piloto en tu RTX 5070 Ti: una preview de 5 frames clave en menos de 30 s con el servidor ya caliente, un cambio de look sobre la caché en menos de 2 min para los 450 frames, y el render completo en el orden de los \~4 min actuales. Son objetivos, no mediciones: se miden en la fase 0 y se vigilan en cada fase.

## Enfoques de ML y generación, priorizados

El ML entra para decidir y comprobar, no para generar la imagen, y todo corre en local. De 26 ideas estudiadas entran 12; la comparación completa está en Investigación ML y generación.

&#91;embedded content: bucle de decisión de cada etapa · ML para decidir y comprobar\]

Cada etapa del agente sigue este bucle. Las métricas deterministas filtran primero y el crítico visual solo juzga lo que no se puede medir. Cuando algo no pasa, el optimizador prueba variantes en vez de que el LLM adivine números.

**Lo que entra, en orden de prioridad**

1. **Alturas reales de edificios** (fase 1): Catastro INSPIRE (plantas sobre rasante) y Overture buildings, con imputación por gradient boosting para los huecos. Es la mejora más barata y visible para Barcelona: Catastro cubre toda España.
2. **Grafo de calles con OSMnx** (fase 1): rutas de convoyes, multitudes y la cámara `street_flythrough`.
3. **Métricas clásicas de visión** (fase 3): saliencia, parpadeo por flujo óptico e histogramas Oklab, sobre la caché de AOVs.
4. **Grafo de escena → restricciones → solver** (fase 4): el LLM escribe relaciones y el solver encuentra posiciones. Es la idea de SceneCraft y SceneX aplicada a nuestro `rave/placement.py`.
5. **Generadores procedurales** (fase 5 nueva): gramáticas de volumetría y tejados por región, SDF + marching cubes (las torres de la Sagrada Família; la fuente de Cibeles ya está hecha y queda en la biblioteca), destrucción paramétrica y máscaras de deterioro con autómatas.
6. **Inferencia delegada, crítico y optimizador** (fase 6): primero la infraestructura de inferencia delegada (MCP infer), evaluada con Qwen3.5 4B, Qwen3.5 9B y gpt-oss 20B. Después, como primeras capacidades, el crítico visual y los embeddings del catálogo; Optuna para ajustar parámetros; y los MCPs `pipeline`, `geo`, infer, `critic`, `catalog` y `optimize`.

**Aplazado, con condición para volver:** WFC 3D (ciudades inventadas), Blender como taller de assets (un landmark que no salga con SDF), PyBullet para escombros cercanos, QLoRA de un modelo local (cuando haya cientos de sesiones), erosión (terrenos inventados) y TripoSG (apagado; requiere tu permiso porque roza la regla de no IA generativa).

**Descartado:** Cycles como renderizador, Infinigen/ProcFunc como dependencia, TRELLIS.2 (24 GB), Hunyuan3D (licencia excluye la UE), UrbanWorld2.0 como sistema, NeRF/Gaussian Splatting, fluidos de Blender, cámaras con RL y upscalers neuronales.

## Esquema de la escena (scene.json v2)

La v2 conserva todos los bloques que ya funcionan (`output`, `atmosphere`, `smoke`, `grading`, `pixel_art`, `text`, `ground`…) y añade cinco: `place`, `keys` (las tres siluetas, ver *Entrada obligatoria*), `landmarks`, `timeline` y `layers`. La cámara deja de depender de lat/lon a mano y puede apuntar a un landmark. El ejemplo es un borrador del piloto en Barcelona. Hereda el look de París y el perfil regional `barcelona` (por crear), reutiliza la rave tal cual y usa un landmark genérico (`spire_cluster`, agrupación de torres o agujas) con la Sagrada Família descrita como datos en `presets/landmarks/spire_cluster/sagrada_familia.json`:

```json
{
  "version": 2,
  "slug": "barcelona-sagrada-apagon",
  "extends": ["looks/collapse-noir-pixel", "regions/barcelona", "deliver/ig_story_reel"],
  "seed": 2207,
  "place": {
    "name": "Barcelona, Sagrada Família",
    "origin": {"lat": 41.40363, "lon": 2.17436},
    "relief": {"sources": ["icgc_met2", "cnig_mdt05", "copernicus_glo30"], "sea": {"osm": "coastline"}},
    "osm": {"half_angle_deg": 19, "far_m": 7000, "detail_m": 3500}
  },
  "keys": [
    {"id": "k1", "t_s": 2.5, "image": "keys/k1.png"},
    {"id": "k2", "t_s": 8.6, "image": "keys/k2.png"},
    {"id": "k3", "t_s": 12.4, "image": "keys/k3.png"}
  ],
  "landmarks": [
    {"id": "sagrada", "type": "spire_cluster", "preset": "landmarks/spire_cluster/sagrada_familia", "osm": {"name": "Sagrada Família"}, "role": "hero"}
  ],
  "camera": {
    "rig": {"use": "orbit_pivot",
            "from": {"bearing_deg": 225, "distance_m": 900, "height_m": 140},
            "look_at": {"landmark": "sagrada", "z_m": 90}, "vfov_deg": 32},
    "modifiers": [{"use": "shake", "pos_m": 0.15},
                  {"use": "kicks", "events": ["blast_1"]},
                  {"use": "loop_close"}]
  },
  "timeline": [
    {"id": "flash_0", "type": "flash", "t_s": 0.55, "dur_s": 0.28, "amp": 0.42},
    {"id": "wave", "type": "blackout_wave", "t_s": 5.6, "dur_s": 1.4, "end_s": 7.0,
     "from_m": 3200, "centre": {"landmark": "sagrada"}},
    {"id": "blast_1", "type": "explosion", "t_s": {"event": "k2"},
     "at": {"place": {"band": "mid", "x": [0.55, 0.75]}}}
  ],
  "layers": [
    {"use": "fires", "large": [{"at": {"event": "blast_1"}, "radius": 48}]},
    {"use": "crowds", "area": {"osm": {"name": "Avinguda de Gaudí"}}},
    {"use": "rave", "at": {"place": {"band": "low", "dark": true, "far_from": "fires"}}},
    {"use": "weather", "rain_strength": 0.6},
    {"use": "drones", "count": 2}
  ],
  "post": {"overrides": {"grade": {"saturation": 1.05}}},
  "style": {"use": "pixel_art", "palette": {"use": "oklab_classes"}}
}
```

Tres reglas del esquema:

- **Posiciones flexibles.** Cualquier `at` acepta coordenadas locales `{"xy": [..]}`, geográficas `{"lat", "lon"}`, un landmark, un evento o una petición al solver `{"place": {...}}`. El solver resuelve y escribe el resultado en `scenes/<slug>/resolved.json`, así que el render es reproducible aunque el agente pida «franja inferior, a oscuras».
- **Valores por defecto en las capas.** Cada capa trae sus defaults en el código y la escena solo guarda lo que cambia. París migrado debería quedar en un JSON parecido al actual, pero el de una escena nueva cabe en una pantalla.
- **Validación.** Un `jsonschema` (o modelos pydantic) por bloque. `python -m src.scene validate <slug>` da errores legibles para el agente antes de gastar GPU.

**El tiempo como dato de primera clase.** El esquema incluye desde el principio `shots` (por defecto uno, en bucle), `transitions`, `loop` (el último frame enlaza con el primero), la sincronización del audio con los eventos (con el retardo físico de 340 m/s que ya existe) y una ventana `active_s` en cada capa. Esa ventana es la que permite invalidar frames sueltos. El montaje de varios planos se implementa después del piloto, pero el esquema ya lo admite.

## El agente

El agente es Claude Code abierto en la raíz del repo, y puede delegar operaciones acotadas en modelos locales (ver abajo). Le das un brief y recorre once etapas. En cada una hace un render barato, lo mira (Claude Code puede leer PNG) y comprueba unos criterios medibles antes de pasar a la siguiente. Solo te pregunta en las tres puertas marcadas con ★, o si una decisión no tiene vuelta atrás.

**Qué hay en el repo para guiarlo**

- `CLAUDE.md`: qué es el proyecto, las reglas fijas (nada de IA generativa de imagen, vídeo ni audio; determinismo; bucle perfecto; París no se rompe), dónde está cada cosa y la lista de etapas.
- `.claude/skills/`: una skill por etapa con mucho oficio, escrita a partir de lo que aprendimos con París: `new-scene`, `place-and-camera`, `layout-layers`, `look-dev`, `timeline-and-text`, `soundtrack`, `deliver`. Y una más, `new-layer`, para cuando el brief pide algo que no existe (plantilla de capa + checklist de ids, luces y `INTEGRATION.md`).
- `src/cli.py` (`python -m src.cli …`): una puerta de entrada única, con salidas cortas y legibles por máquina, para que el agente no tenga que recordar diez módulos.

| # | Etapa | Qué hace el agente | Comando | Criterio para seguir |
| --- | --- | --- | --- | --- |
| 1 | Brief ★ | Comprueba las 3 siluetas (blanco y negro puro, aspecto, `t_s`), consulta el catálogo y convierte tu prompt en `brief.md`: lugar, tono, qué forma cada silueta, texto, duración, capas candidatas | `cli new <slug> --keys k1.png,k2.png,k3.png` | Las 3 siluetas pasan el contrato; confirmas el brief en una pregunta |
| 2 | Lugar | Geocodifica, descarga OSM y DEM, elige landmark | `cli fetch <slug>` | OSM con > 0 edificios en la cuña; DEM cacheado |
| 3 | Cámara | Prueba 3–6 encuadres en viewport (arcilla) que cumplan las poses de las 3 keys y elige | `cli frame <slug> --stage viewport --frames k1,k2,k3,0` | Landmark entero en cuadro todo el bucle; horizonte en tercio superior; la arcilla ya encaja con cada silueta; playblast aprobado (ritmo, bucle, zonas de interfaz) |
| 4 | Blocking ★ | Ciudad y landmark iluminados en plano | `cli frame --stage blocking` + contact sheet con las siluetas al lado | IoU de cada key ≥ 0,6; te enseña 2–3 encuadres y eliges |
| 5 | Capas | Activa capas y las coloca con el solver | `cli place <slug>` + `cli check <slug>` | Todas las capas `check` en verde (en cuadro, fuera del texto, sin solapes) |
| 6 | Timeline | Escribe eventos y kicks de cámara | `cli timeline <slug>` (tira de tiempos en PNG) | Ningún evento cruza la costura del bucle salvo los que la cruzan a propósito; cada evento se percibe (métrica temporal) |
| 7 | Look | Atmósfera, fuegos, grade, paleta | `cli frame` en 5 frames clave | IoU de las 3 keys ≥ 0,6 (y ≥ 0,5 en ±0,3 s); foco visible y sin hallazgos de severidad alta en las métricas temporales; proporción de oscuros ≥ 0,8; uso de paleta y clases como en `verify` |
| 8 | Texto | Frase, idiomas, traducciones | `cli frame` con texto | Dentro de zonas seguras; no tapa el héroe |
| 9 | Sonido | Comprueba fuentes de las capas, mezcla | `cli audio <slug>` + `audio.analyze` | −16 LUFS ±1, true peak ≤ −1 dBTP, costura limpia, mono sin huecos |
| 10 | Render | Los 450 frames en 4 workers | `cli render <slug>` | Ningún frame falla; bucle 449→0 sin salto |
| 11 | Entrega ★ | Encode IG, verify, créditos con atribución OSM | `cli deliver <slug>` | `verify` pasa y ffprobe valida el perfil de Instagram; te enseña la contact sheet, el preview y los hallazgos abiertos |

Dos ideas sostienen el procedimiento:

- **Barato primero.** Viewport y blocking tardan segundos. El render final de 450 frames (≈ 4 min en tu 5070 Ti) solo se lanza en la etapa 10.
- **Cada decisión queda escrita.** El agente anota en `brief.md` qué eligió y por qué (como hacen hoy los `INTEGRATION.md`), así que puedes retomar o corregir una escena en otra sesión.

### Inferencia delegada: Claude orquesta, los modelos locales ejecutan

Claude es siempre el orquestador: planifica, decide y coordina el pipeline. Los modelos locales no son agentes. Son una **capa de inferencia delegada** a la que Claude llama para operaciones acotadas, con contrato de entrada y salida, validación externa y presupuesto. No son los subagentes de Claude: son trabajadores externos con otro modelo.

Tres responsabilidades separadas:

- **Orquestación:** Claude Code y sus skills, con los MCPs del pipeline.
- **Inferencia delegada:** `src/infer/`, que abstrae modelos, proveedores y la forma de ejecutarlos.
- **Ejecución:** el pipeline (motor GL, generadores procedurales, solver, Optuna). Si un algoritmo determinista basta, no se usa un LLM.

**Componentes**

| Componente | Responsabilidad | Cuándo |
| --- | --- | --- |
| Contrato de capacidad (`capabilities/*.toml`) | Nombre, esquema de entrada y salida (pydantic), validador semántico, requisitos (visión, contexto) y modelos candidatos. Añadir una capacidad es añadir un archivo, sin tocar el router | Imprescindible |
| Adaptador de backend | Un solo cliente compatible con OpenAI (`/v1/chat/completions`) para Ollama, llama-server, vLLM o una API remota barata | Imprescindible (Ollama primero) |
| Router por política | Elige el modelo según las capacidades declaradas y `infer.toml`: reintentos (máx. 2), presupuesto por solicitud (tokens, euros, segundos) y fallback local → remoto solo si la política de esa capacidad lo permite. Nunca escala por su cuenta a un modelo más caro | Imprescindible |
| Validación | Primero el esquema (decodificación restringida con JSON Schema). Después un validador semántico fuera del LLM: un parche de escena se aplica en seco y pasa `scene_validate` y `check`. Una respuesta bien formada no es válida por eso | Imprescindible |
| Gestor de recursos | Concesión de GPU: render y LLM piden un *lease*. Concurrencia 1 en GPU para la inferencia, comprobación de VRAM, `keep_alive` y descarga del modelo antes de `render_all` | Imprescindible |
| Telemetría | Un registro JSONL por llamada: capacidad, modelo, backend, latencia, tokens, coste, válida sí/no, fallback, VRAM pico. `cli infer report` compara el coste con resolverlo directamente con Claude | Imprescindible |
| Arnés de evaluación | Conjuntos de prueba por capacidad sacados de trazas reales; matriz modelo × capacidad con validez, exactitud, latencia y memoria | Imprescindible antes de elegir modelo |
| vLLM, caché de respuestas, pasarela LiteLLM | Throughput, repetición, más proveedores | Futuro |
| Capacidades concretas (crítico visual, etiquetado del catálogo, resúmenes de logs…) | Las especializaciones | Futuro: después de validar la infraestructura |
| Orquestación totalmente local (Claude Code sobre Ollama) | Trabajar sin conexión | Aplazado; posible porque Ollama expone una [API compatible con Anthropic](https://docs.ollama.com/api/anthropic-compatibility) |

**Backends**

|  | Ollama | llama.cpp (`llama-server`) | vLLM |
| --- | --- | --- | --- |
| API compatible con OpenAI | Sí | Sí | Sí |
| Salida estructurada | JSON Schema (`format` o `response_format`) | Gramáticas / JSON Schema | Decodificación guiada |
| Carga y descarga | Automática; `keep_alive`, y `keep_alive: 0` descarga | Modo router: carga bajo demanda, expulsa por LRU y descarga manual | Un modelo por proceso; reserva por adelantado una fracción fija de la VRAM |
| Convivencia con el render en 16 GB | Buena | Buena, con más control (capas en GPU, expertos MoE en CPU) | Mala: la reserva compite con los workers EGL |
| Concurrencia | Baja | Slots paralelos | Alta (batching continuo) |
| Veredicto | **Empezar aquí** | Segunda opción, si hace falta control fino | Aplazado hasta que haya necesidad de throughput |

**Modelos a evaluar** (no se asume que el más grande sea el mejor; decide el arnés):

| Modelo | Tamaño (Q4) | Visión | Licencia | Nota |
| --- | --- | --- | --- | --- |
| Qwen3.5 4B | 2,7 GB (Q4\_K\_M) | Sí | Apache 2.0 | Puede convivir con el render completo |
| Qwen3.5 9B | 6,6 GB | Sí | Apache 2.0 | Mejor dato de herramientas de su tamaño (BFCL-V4 66,1) |
| gpt-oss 20B | 14 GB (MXFP4) | No | Apache 2.0 | Solo con el render parado |

**Integración con Claude:** un servidor MCP `infer` con tres herramientas: `infer_capabilities`, `infer_run(capability, input)` y `infer_report`. Si algún día la orquestación pasa a la API de Anthropic, las mismas funciones se exponen como herramientas nativas con un envoltorio fino. El núcleo no cambia.

**Recursos y costes:** el gestor de GPU es la única puerta de entrada. Durante `render_all` la inferencia local espera o va a remoto si la política lo permite. En preview, el modelo comparte la GPU con 1–2 workers. Cada llamada registra su coste y `infer_report` muestra si delegar sale más barato que hacerlo con Claude. Si no sale más barato, esa capacidad no se delega.

**Cómo se eligen los modelos.** Por evaluación propia, no por benchmarks generales:

1. Cada capacidad trae entre 30 y 100 casos sacados de trazas reales de sesiones de Claude (entrada y salida aceptada), más algunos casos límite escritos a mano.
2. `cli infer eval <capacidad>` pasa cada caso por cada modelo candidato en las mismas condiciones de VRAM que en producción (con 1–2 workers de preview cargados).
3. Se mide validez de esquema, validez semántica (el validador externo), acuerdo con la salida de Claude, latencia p50/p95, tokens, VRAM pico y coste.
4. Gana el modelo más pequeño que supere el umbral de validez semántica fijado en el archivo de la capacidad. Si ninguno lo supera, la capacidad no se delega y la resuelve Claude.
5. La evaluación se repite al cambiar de modelo, de cuantización o de backend, y el resultado queda en `infer/evals/`.

**Integración por pasos (fase 6), sin tocar lo que funciona:**

1. `src/infer/` con el adaptador de Ollama, el router y la telemetría, y una capacidad de prueba trivial (`echo_structured`). Nada del pipeline la usa todavía.
2. El gestor de GPU, integrado en `render_all` y `cli serve`, con una prueba: render completo y llamadas de inferencia a la vez sin errores de memoria.
3. El MCP `infer`, registrado en Claude Code, y el arnés de evaluación.
4. Evaluación de Qwen3.5 4B, Qwen3.5 9B y gpt-oss 20B con la capacidad de prueba y una capacidad real pequeña.
5. Solo entonces, las primeras capacidades reales (crítico visual, etiquetado del catálogo), cada una con su archivo de capacidad y sin cambios en el núcleo.

## Plan por fases

Ocho fases en este orden, todas en la rama generator. El refactor (0–5) va antes que el agente (6), porque un agente sobre el código actual solo sabría hacer París. Cada fase se cierra con sus commits en esa rama, no se avanza hasta que su puerta pasa, y al final un PR de generator a main. La fase 5 añade los generadores procedurales, la 6 el agente local y la 7 es el piloto en Barcelona.

&#91;embedded content: plan por fases · 8 fases en la rama generator, cada una con su puerta\]

La fase 0 es la que lo protege todo. Antes de mover una línea, guardamos frames de referencia y el hash del wav, y un test los compara después de cada cambio. Si el render en GPU no es bit a bit estable entre ejecuciones, la puerta pasa a ser «diferencia máxima ≤ 1 nivel en la rejilla de 540×960», y eso lo medimos el primer día.

## Riesgos y preguntas abiertas

El riesgo principal es que muchas capas de París dan por hecho su encuadre: distancias de 555–760 m, «franja inferior visible solo desde 505 m», calles con nombre. En otra ciudad funcionarán mal hasta que pasen por el solver. Por eso el piloto de la fase 3 usa pocas capas.

| Riesgo | Efecto | Mitigación |
| --- | --- | --- |
| Render GPU no determinista bit a bit | La puerta «París idéntico» da falsos fallos | Medirlo en la fase 0; si hace falta, tolerancia de 1 nivel en la rejilla de 540×960 |
| Shaders con materiales específicos (rave, prensa, dieselpunk) | Una capa nueva exige tocar GLSL, no solo Python | Las capas nuevas usan materiales genéricos; la skill `new-layer` cubre el caso GLSL con checklist de ids |
| OSM pobre o Overpass caído | Ciudades con pocos edificios o sin río | Caché por escena; `fetch` informa del número de edificios; relleno procedural de bloques si hace falta |
| Coste de iteración del agente | Muchos renders finales, sesiones largas | Viewport y blocking primero; render completo solo en la etapa 10 |
| Contenido sensible | Escenas de colapso en ciudades reales con referencias políticas | Créditos con descargo de ficción, como ahora; insignias inventadas; ninguna persona real |

Decisiones tomadas el 25 de octubre:

- Relieve: DEM real con repertorio de fuentes (sección *Generalizar entre ciudades*).
- Las capas narrativas y los assets son biblioteca reutilizable; el agente crea capas nuevas y las añade al catálogo.
- Piloto: Barcelona (sustituye a Madrid, Plaza de Cibeles). Los paquetes hechos para Madrid —el perfil regional `madrid.json` y la fuente de Cibeles— se quedan en la biblioteca.
- Trabajo en la rama `generator`.

Riesgos que trae Barcelona:
- Tiene mar en lugar de río. El relieve de hoy talla el agua a partir de los polígonos de agua de OSM. La costa en OSM es una línea (`natural=coastline`) que hay que cerrar en polígono para obtener el mar. Hay que añadirlo al módulo `place`.
- El relieve es real: la ciudad sube desde el mar hasta Collserola, con Montjuïc al lado. El ICGC publica un MET de 2 m (DTM, CC BY 4.0) y va primero en la cadena de prioridad, por delante del MDT05 del CNIG.
- La Sagrada Família no sale bien de `osm_extrude`. Hace falta un generador genérico de agrupaciones de torres o agujas (`spire_cluster`, SDF) y la basílica como preset de datos. No vale un generador solo para la Sagrada Família (ver *Regla contra el sobreajuste*).
- El Eixample necesita manzanas achaflanadas con patio. Las hará el generador genérico de manzanas de cuadrícula, con el chaflán y el patio como parámetros del perfil regional `barcelona`, no un estilo programado aparte.

Riesgos nuevos por estas decisiones: FABDEM no sirve para piezas comerciales (por eso va detrás del LiDAR nacional), y con un LLM local la VRAM de 16 GB se reparte con el render (políticas `unload`/`share`/`remote`).