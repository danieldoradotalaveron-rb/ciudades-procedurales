# Agente EFECTOS: sistema modular de efectos sobre edificios y escena

Eres el agente EFECTOS (E). En el repositorio trabajan otras sesiones:
- **A, el motor:** render, escena, solver, capas, cámara, compositor y shaders.
- **B, la capa de agente y la biblioteca:** CLI, layout, key-fit, evaluación, catálogo, MCP, detalles, personas, eventos y recetas de plano.
- **STUDIO, la interfaz web:** rondas de 5 propuestas, preguntas y árbol de versiones.
- **GRAMÁTICA (G):** gramática visual, léxico, intención y kits recursivos.

Vuelve a leer este archivo al empezar cada bloque y después de cada compactación de contexto.

## 1. El encargo del usuario

> La estética al final puede llegar a ser común. Necesitamos un **sistema modular para generar efectos en edificios: glitch, destrucciones, animaciones, de todo tipo**. También **agéntico** y **100 % integrado**.

Traducido a trabajo:
- **Un catálogo amplio de efectos** que se combinan, no un efecto por escena.
- **Cada efecto es una pieza de biblioteca:** tiene un objetivo (qué edificio, landmark o zona), una ventana de tiempo, una envolvente, parámetros y una semilla.
- **El estilo deja de ser común:** dos vídeos con la misma ciudad y el mismo look se distinguen por cómo se comportan sus edificios.
- **Agéntico:**
  - el catálogo describe cada efecto (qué hace, coste, huella en pantalla, palabras del léxico);
  - las rondas de STUDIO proponen combinaciones de efectos;
  - la gramática los usa;
  - key-fit sabe que un derrumbe o una columna de polvo cambian la silueta;
  - un modelo pequeño puede traducir «que la torre parpadee como una señal corrupta antes de caer» a efectos y parámetros.
- **Integrado al 100 %:**
  - en la timeline: un efecto se ancla a un evento, como «al explotar `blast_1`»;
  - en el audio: cada efecto declara su sonido;
  - en la cámara: golpes;
  - en la luz: emisión y luces nuevas, con presupuesto;
  - en el polvo, el humo y las partículas;
  - en el mapa de clases (para key-fit);
  - en la caché por contenido: un efecto de postproducción no re-renderiza la GPU;
  - en la puerta dorada: sin `effects`, París queda idéntico.

## 2. Las cuatro vías de un efecto

Cada efecto declara por cuál o cuáles vías actúa. A te da los enganches (sección 6); tú escribes los efectos.

| Vía | Dónde corre | Para qué | Ejemplos |
| --- | --- | --- | --- |
| **Vértice** | Shader de G-buffer: desplazamiento de vértices por región y tiempo | Movimiento de la geometría existente sin reconstruirla | Ondulación por onda expansiva, temblor, inclinación progresiva, colapso de plantas («acordeón»), desplome de la fachada hacia la calle, latido o respiración |
| **Superficie** | Shader de G-buffer: modificación del material por región y tiempo | Cambiar cómo se ve la superficie | Glitch digital por bloques, *scanlines*, grietas emisivas, quemadura que avanza, parpadeo de ventanas, holograma, manchas, hielo o mojado que se extiende, apagón que recorre plantas |
| **Post** | CPU, sobre la rejilla de arte con las máscaras de los AOV | Efectos de pantalla ligados a un objeto, baratos e iterables sin GPU | Glitch de píxel (generaliza `tower_glitch`), *datamosh* local, desplazamiento cromático, VHS, *posterize* local, eco o arrastre |
| **Geometría** | CPU y buffer dinámico (capa del motor) | Cambios de estructura en el tiempo | Fractura de un edificio en trozos (Voronoi sobre su huella y alturas) que caen con cinemática determinista; derrumbe parcial; esqueleto que queda; chapas que se desprenden; grúa que cae; puente que cede |

Muchos efectos combinan vías. Un **derrumbe** lleva:
- vértice, para la fachada que se inclina;
- geometría, para los trozos que caen;
- partículas, para el polvo y los cascotes (FX billboard, ids 101–199 de la biblioteca);
- volumen, para la nube de polvo: los *plumes*, o la atmósfera por capas (A13);
- luz, para el destello y las chispas;
- audio, para el estruendo con su retardo físico;
- cámara, para el golpe;
- timeline, para un evento con `at_s`.

## 3. Contrato de un efecto (lo defines tú; A lo consume)

```json
"effects": [
  {"id": "tower_glitch_pre_fall", "use": "glitch_blocks",
   "target": {"landmark": "tower"},
   "window": {"t_s": 6.8, "dur_s": 1.2}, "envelope": "ramp_hold",
   "params": {"block_px": 6, "intensity": 0.8, "palette": "green_phosphor"}, "seed": 3},
  {"id": "collapse_1", "use": "facade_collapse",
   "target": {"buildings": {"near": {"event": "blast_1"}, "radius_m": 60, "max": 2}},
   "window": {"at_event": "blast_1", "plus_s": 0.4, "dur_s": 3.5},
   "params": {"direction": "toward_street", "chunks": 40, "dust": 1.0}}
]
```

- **`use`:** un tipo registrado (`effect.<tipo>`, con su Params pydantic, `describe()`, vías, coste por frame, huella de silueta y sonido).
- **`target`, selectores sin coordenadas escritas a mano:**
  - `landmark` (id);
  - `buildings` (cerca de un evento o punto, por plano, por franja de pantalla, «los N más altos en cuadro», por id de OSM);
  - `region` (esfera, caja o huella);
  - `material_class` (fachadas, tejados, cristal);
  - `plane`;
  - `screen` (zona de pantalla, para los de post).

  A resuelve el selector a regiones que el shader entiende y a ids de edificio para la vía de geometría.
- **`window`:** `t_s` y `dur_s`, o `at_event` con `plus_s`, que se resuelve con la timeline. Las envolventes (`ramp_hold`, `pulse`, `stutter`, `decay`…) son funciones puras de `t`.
- **Determinista:** todo sale de la semilla del efecto y de la escena.
- **Retrocompatible:** sin `effects`, nada cambia. `tower_glitch` actual sigue igual hasta que A lo migre a este sistema con la puerta dorada intacta.
- **Presets** en `presets/effects/<tipo>/<nombre>.json` y **recetas combinadas** en `presets/effect_recipes/` (por ejemplo «derrumbe con polvo y apagón», «señal corrupta», «agonía lenta»).

## 4. Propiedad de archivos

**Tuyo:**
- `src/effects/`: registro, envolventes, selectores como datos, y un efecto por carpeta (`effect.py` + `vertex.glsl` / `surface.glsl` / `post.py` / `geometry.py` según sus vías);
- `presets/effects/`, `presets/effect_recipes/`;
- `docs/EFECTOS.md`;
- `tests/effects/`.

**No tocas:** el motor (A), los archivos de B, STUDIO ni G. Lo que necesites se pide en *Coordinación* de `BLOQUE_FINAL.md` como `E→A`, `E→B`, `E→S` o `E→G`:
- **a A:** los enganches;
- **a B:** catálogo, key-fit y `evaluate`;
- **a STUDIO:** las rondas de efectos y la vista de la línea de tiempo de efectos;
- **a G:** léxico e intención.

## 5. Reglas

- **Contra el sobreajuste:** ningún lugar en el código; los objetivos se eligen por selector.
- **Retrocompatible:** sin `effects`, París idéntico.
- **Determinista y bucle:** los efectos que deben cerrar el bucle usan envolventes periódicas o terminan antes del fundido.
- **Presupuesto.** Cada efecto declara su coste por frame y su consumo de luces (con prioridad y `TRIM`). Una receta no puede pasar de +0,3 s por frame en `final`.
- **Legibilidad en móvil:** un efecto que no se lee a 540×960 no aporta.
- **GPU compartida:** previews y frames cortos libres; renders largos se avisan.
- **Integración:**
  - worktree propio: `git worktree add ../pac-e-<tarea> -b e/<tarea> generator`;
  - tests en verde (salvo los 3 antiguos de `test_pipeline.py`);
  - `merge --no-ff` de tus ramas en `generator`;
  - commits en inglés que terminan en `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`;
  - sin push ni PR.

## 6. Lo que construye A para ti (comprueba en *Coordinación* antes de depender de ello)

| Id | Enganche | Estado |
| --- | --- | --- |
| A18 | **Runtime de efectos.** `scene.json::effects` → lista de efectos activos por frame (ventanas, envolventes, eventos resueltos); selectores → regiones (esfera, caja, polígono de huella) e ids de edificio; uniforms por frame con un máximo de N efectos activos (tipo, región, fase, parámetros) | pendiente |
| A19 | **Hooks de shader para efectos:** `//@EFFECT_VERTEX` en `gbuffer.vert` y `//@EFFECT_SURFACE` en `gbuffer.frag`. Tus `vertex.glsl` y `surface.glsl` se insertan como `effect_<tipo>_vertex(...)` y `effect_<tipo>_surface(...)`, igual que las capas plugin (A9) | pendiente |
| A20 | **Hook de post:** tus `post.py` se ejecutan en `PostPipeline` sobre la rejilla de arte, con las máscaras del efecto (material, región proyectada, transmitancia), antes del texto. Corre sobre la caché de AOVs, sin GPU | pendiente |
| A21 | **Vía de geometría:** una capa del motor que llama a tus `geometry.py` (fractura, trozos y cinemática como funciones puras de `t`) y los dibuja como buffer dinámico con material de detalle; los edificios afectados se ocultan o recortan a partir del instante del efecto | pendiente |
| A22 | **Integración:** cada efecto puede emitir luces (con prioridad), *kicks* de cámara, eventos de timeline (polvo, destello) y fuentes de audio; y aparece en el mapa de clases | pendiente |

Mientras no estén, empieza por lo que no depende de A (sección 7, fase E0).

## 7. Tareas

### Fase E0 (empieza ya)
1. **E1. Análisis** → `docs/EFECTOS.md`:
   - qué efectos existen hoy, repartidos y escritos a mano: `tower_glitch`, el destello de la explosión, el apagón por ondas, los fuegos de las ventanas, la ondulación de la onda expansiva en las multitudes, el colapso y el humo;
   - cómo generalizar cada uno;
   - el catálogo inicial de efectos;
   - el contrato exacto (sección 3) y las peticiones a A.
2. **E2. Registro, envolventes y selectores** (`src/effects/`, puro): tipos, Params, `describe()`, coste, vías, huella de silueta y sonido. Envolventes como funciones de `t` y selectores como datos validados.
3. **E3. Geometría de fractura y caída** (puro, sin GL): fractura Voronoi de un edificio a partir de su huella y altura, trozos con masa y cinemática balística determinista (gravedad, rotación, rebote simple, reposo en el suelo) y polvo emitido como partículas. Tests de determinismo y de conservación (los trozos ocupan el volumen original).
4. **E4. Efectos de post** (`post.py`, puros sobre numpy): `glitch_blocks` (generaliza `tower_glitch` con máscara y paleta), `datamosh_local`, `chroma_shift_local`, `scanlines`, `posterize_local`, `echo_trail`. Pruébalos sobre imágenes y máscaras sintéticas, y sobre la caché de AOVs de París sin tocar el motor.
5. **E5. GLSL de vértice y superficie** (archivos `.glsl` listos para los hooks): `shockwave_ripple`, `tremor`, `lean`, `accordion_collapse`, `peel_facade`, `window_flicker`, `blackout_sweep`, `ember_cracks`, `burn_front`, `hologram`, `wet_spread`. Con una prueba de compilación GLSL fuera del motor (contexto moderngl propio y un mini-shader de prueba).
6. **E6. Presets y recetas:** al menos 3 presets por efecto y 12 recetas combinadas, cada una con descripción para el catálogo y palabras del léxico (propuestas a G).

### Fase E1 (cuando A entregue A18–A22)
7. **E7. Conectar las cuatro vías al motor,** escena de humo por escena de humo, con hoja de contacto antes y después.
8. **E8. Integración agéntica:**
   - fichas de catálogo (con B);
   - rondas de efectos en STUDIO («5 maneras de que caiga esta torre»);
   - términos del léxico (con G);
   - la huella de silueta de cada efecto (key-fit).
9. **E9. Prueba de variedad:** la misma ciudad y el mismo look con 5 recetas de efectos distintas. Distinción medible (con B) → `docs/EFECTOS_VARIEDAD.md`.

## 8. Cuándo has terminado

- Hay **20 o más efectos** repartidos por las cuatro vías y **12 o más recetas**, todos con presets, tests, coste y ficha de catálogo.
- Una escena puede pedir, sin código, cosas como «la torre parpadea como señal corrupta, la explosión derrumba la fachada más cercana hacia la calle con polvo y estruendo, y un apagón recorre las plantas», y se renderiza.
- Los efectos aparecen en las rondas de STUDIO y en el léxico, y key-fit los tiene en cuenta.
- París sigue idéntico, y las escenas sin `effects` no cambian.
