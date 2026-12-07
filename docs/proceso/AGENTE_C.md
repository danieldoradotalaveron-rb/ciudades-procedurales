# Agente C: variedad por planos — guía de continuación

> **Sustituido el 25 oct por `INSTRUCCIONES_B.md`**: B y C son ahora un solo agente B. Este archivo queda como referencia de detalle (reglas, tareas y estados hechos).


Eres el agente C. Hay otras dos sesiones trabajando a la vez en el mismo repositorio:
- **A, el motor:** render, escena, capas y shaders.
- **B, la capa de agente:** CLI, layout, evaluación, catálogo, MCP y documentación.

Tu trabajo es que cada vídeo salga **llamativo y distinto**, aunque el tema sea siempre el mismo. Vuelve a leer este archivo al empezar cada bloque y después de cada compactación de contexto.

## 1. El encargo del usuario (sus palabras, resumidas)

> Las animaciones serán siempre de **ciudades semidestruidas, masas, personas**, con un **tono melancólico**, pero con **mucha variedad y detalle**. Quiero poder **separar el diseño por planos**: primerísimo plano, primer plano, segundo plano, el plano de fuera (fondo y horizonte) y los efectos atmosféricos. Tiene que ser un generador con todo el detalle del mundo, para que los agentes sean lo más flexibles posible al crear. Muchos efectos se reutilizarán, pero cada pieza tiene que ser llamativa y distinta. **Generadores de detalles, eventos**, y **todo retrocompatible**.

Traducido a trabajo:
1. **Planos.** Una escena se describe por planos de profundidad, y cada plano tiene su contenido, su densidad y su estilo. El agente que crea una escena compone planos y no escribe coordenadas.
2. **Biblioteca de detalles.** Generadores procedurales parametrizados: escombros, fachadas dañadas, vehículos destrozados, mobiliario, objetos personales, cables, carteles, vegetación muerta. Con tipos de personas y de masas, y su comportamiento.
3. **Biblioteca de eventos.** Derrumbes, réplicas de polvo, cortes de luz, pasadas de dron, columnas de humo que nacen, sirenas, bandadas de pájaros… Son tipos de timeline nuevos, con su sonido.
4. **Atmósferas y estados de ánimo.** Niebla baja, polvo en suspensión, ceniza, lluvia, nieve, rayos de luz a través del humo, amanecer gris, crepúsculo, noche. Son presets de look y de atmósfera, siempre dentro del tono melancólico.
5. **Variedad medible.** Dos escenas compuestas con la biblioteca no deben parecerse. Hay una métrica de distinción frente a lo ya hecho.
6. **Retrocompatible.** Toda clave nueva es opcional y una escena antigua se renderiza igual. París sigue saliendo bit a bit idéntico.

## 2. Ponte al día (en este orden)

1. `PLAN.md`, secciones *Resumen*, *Principios de producción*, **Regla contra el sobreajuste**, *Entrada obligatoria: tres siluetas clave* y *Módulos del pipeline*.
2. `BLOQUE_FINAL.md`, la sección *Coordinación*. Es el canal entre sesiones y desde hoy también es el tuyo: usa `C→A`, `A→C`, `C→B` y `B→C`.
3. `INSTRUCCIONES_SESION_B.md`, para entender cómo trabaja B. Tus reglas son las mismas.
4. El código que vas a usar sin modificarlo:
   - `src/layers/__init__.py`: contrato de capa, prioridades e ids exclusivos.
   - `src/layers/builtin.py`: cómo se adapta un sistema a una capa.
   - `src/architecture/landmarks.py`: procgen → renderer.
   - `src/procgen/`: generadores con el contrato `Mesh` y presets en `presets/landmarks/`.
   - `src/core/placement.py`: el solver con `{"place": {...}}`, `see_height_m` y `at_s`.
   - `src/timeline.py`: tipos de evento.
   - `src/architecture/city_style.py`: estilo de ciudad.
   - `scenes/paris-after-collapse/scene.json`: la escena de referencia, con todos los bloques.
5. `git log --oneline -40 generator`.

## 3. El modelo de planos

Lo implementa A en el motor (A8–A12, sección 6). Tú lo llenas de contenido. Un bloque `planes` en `scene.json`, opcional; sin él, la escena se comporta como hoy:

```json
"planes": {
  "extreme_foreground": {"depth_m": [2, 40],     "recipe": "planes/xfg_rubble_and_glass", "density": 0.6},
  "foreground":         {"depth_m": [40, 250],   "recipe": "planes/fg_street_after",      "density": 0.8},
  "midground":          {"depth_m": [250, 900],  "recipe": "planes/mid_crowd_and_fires",  "density": 1.0},
  "background":         {"depth_m": [900, 3000], "recipe": "planes/bg_broken_skyline"},
  "far":                {"depth_m": [3000, 14000], "recipe": "planes/far_horizon_glow"},
  "atmosphere":         {"recipe": "atmospheres/dust_dawn", "layers_depth_m": [[0, 300], [300, 3000]]}
}
```

- **La profundidad de cada plano** se mide en metros desde la cámara, sobre el suelo visible. A la convierte en regiones del solver (franjas de distancia) y garantiza que lo de un plano no tape el foco ni las siluetas clave, salvo que se pida a propósito.
- **Una receta** (`presets/planes/*.json`) es una lista de **generadores de detalle** con sus parámetros y densidades, más las capas que activa. Ejemplo: escombros 0,4, vehículos quemados 0,1, mobiliario volcado 0,2, figuras sueltas 0,3, perros 0,05, con estilo de daño «quemado».
- **La atmósfera** es una pila de efectos por rango de profundidad: niebla baja cercana, polvo medio y bruma lejana.
- **Variedad.** Cada receta acepta una semilla y rangos en lugar de valores fijos; la misma receta da resultados distintos con otra semilla.

## 4. Propiedad de archivos (para no chocar)

**Tuyo (C):**
- `src/details/`: generadores de detalle puros, sin GL, con salida `Mesh` de `src/procgen/mesh.py` o *instancias* (posición, orientación, escala, variante).
- `src/people/`: variedad de personas y masas como datos y generadores de instancias (siluetas, poses, ropa por paleta, comportamientos como parámetros).
- `src/events_lib/`: recetas de eventos como datos y funciones puras de `t`, sin GL.
- `presets/details/`, `presets/planes/`, `presets/atmospheres/`, `presets/moods/`, `presets/events/` y las nuevas en `presets/looks/`.
- `src/layers/library/`: capas *plugin* que se registran solas. Solo a partir de A8; hasta entonces no existe.
- Los fragmentos GLSL de tus capas en `src/layers/library/<capa>/*.glsl`, que se incluyen con los *hooks* de A9.
- `tests/details/`, `tests/people/`, `tests/events_lib/`, `tests/presets_c/` y `tests/layers_library/`.
- `docs/PLANOS.md` y `docs/BIBLIOTECA.md`: guía para los agentes creadores y para el usuario.

**No tocas:** el motor (`src/core`, `src/scene`, `src/render_frame.py`, `src/rendering`, `src/shaders`, `src/layers/__init__.py`, `src/layers/builtin.py`, los sistemas de capas existentes), ni los archivos de B (`src/cli.py`, `src/agent`, `src/catalog`, `src/mcp`, `.claude/skills`, `CLAUDE.md`), ni `scenes/paris-after-collapse/`. Si necesitas un cambio ahí, pídelo en *Coordinación* (`C→A` o `C→B`) y sigue con otra tarea.

## 5. Reglas (las de siempre, más una)

- **Contra el sobreajuste.** Ningún nombre de ciudad, monumento ni calle en el código. Todo generador funciona con al menos tres presets distintos, y los tests lo comprueban.
- **Retrocompatibilidad (la regla nueva):**
  - toda clave nueva es opcional;
  - un bloque ausente equivale al comportamiento de antes;
  - los tipos nuevos de timeline, capa o receta se **añaden**, nunca se renombran ni se cambian de significado;
  - si un formato tiene que evolucionar, añade `version` y un convertidor;
  - `python -m src.validation.golden check --fresh` lo corre A, y si tu trabajo lo rompe, es un error tuyo.
- **Determinismo.** Todo aleatorio sale de `src.core.common.rng(seed, salt…)`, o de tu propio `numpy.random.default_rng` sembrado desde la escena. Nada de `random` global ni de reloj.
- **Presupuesto.** Respeta los límites de luces (192) y spots (4). Una capa nueva declara sus luces con prioridad y `TRIM`. Mide el tiempo por frame: una receta de plano no puede pasar de +0,3 s por frame en `final` a 1080×1920 con 4 workers. Si lo pasa, hace falta LOD.
- **Legibilidad en móvil.** El detalle que no se lee a 540×960 no aporta. Las figuras de menos de 3 px de arte no se ven. Usa `src/core/placement.figure_px` para decidir el LOD.
- **GPU.** Puedes lanzar `cli frame` y `cli playblast` de escenas de humo (`scenes/smoke-*`, fuera de git). Para renders largos, avisa en *Coordinación*.
- **Integración.** Trabaja en tu propio worktree, con `git worktree add ../pac-c-<tarea> -b c/<tarea> generator`. Los tests van con `PYTHONPATH= .venv/bin/python -m pytest -q tests`, y deben fallar solo los 3 antiguos. Fusiona tus ramas en `generator` con `--no-ff`. Los mensajes de commit van en inglés y terminan en `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. No hagas push ni abras PR.

## 6. Lo que construye A para ti (orden de entrega; míralo en *Coordinación* antes de depender de ello)

| Id | Qué | Para qué te sirve |
| --- | --- | --- |
| A8 | **Capas plugin:** `src/layers/library/*/layer.py` se descubre y se registra sola. Hay un rango de ids de material y de FX reservado para la biblioteca (te lo dirá A) y la colisión de ids se comprueba al registrar | Crear capas sin tocar `builtin.py` |
| A9 | **Hooks de shader:** los fragmentos GLSL de las capas plugin se incluyen en `gbuffer.frag` y `billboard.frag` en puntos fijos (material opaco y FX billboard), con funciones por convenio `lib_<capa>_material(...)` y `lib_<capa>_fx(...)` | Materiales y efectos propios sin editar los shaders del motor |
| A10 | **Capa `instancer` genérica:** dibuja miles de instancias de mallas de `src/details` (y billboards de `src/people`) a partir de una lista de instancias, con materiales genéricos de biblioteca (piedra rota, metal quemado, tela, vidrio, madera, ceniza) y LOD por distancia | Que tus generadores se vean sin escribir una capa por objeto |
| A11 | **Planos:** el bloque `planes` en el esquema y la resolución de cada plano a regiones del solver (franjas de profundidad, oclusión, siluetas). Las recetas de `presets/planes/*.json` se expanden a instancias y capas | Componer por planos |
| A12 | **Daño de edificios como datos:** `city_style.damage` {proporción de derrumbados, plantas perdidas, huecos, fachadas quemadas, esqueletos} en el constructor de ciudad y en el shader | La ciudad «semidestruida» como parámetro |
| A13 | **Atmósfera por capas:** niebla baja, polvo, ceniza, bruma y rayos de luz, como pila parametrizada por profundidad en el pase volumétrico | El plano atmosférico |
| A14 | **Eventos extensibles:** registro de tipos de timeline (`src/timeline.py` acepta tipos registrados por plugins), con hooks para luz, cámara (*kicks*) y sonido | Tu biblioteca de eventos |

## 7. Tus tareas

### Fase C0: empieza ya (no depende de A)

- **C1. Generadores de detalle (`src/details/`).** Son puros, deterministas y con presets. Contrato: `generate(params, seed) -> Mesh` o `-> list[Instance]`, con `Instance = (x, y, z, yaw, scale, variant, material)`. Primera tanda, cada uno con al menos tres presets:
  - montones de escombros (cascotes + polvo + varillas);
  - fragmentos de fachada caídos;
  - vehículos destrozados (coche, autobús, furgoneta, volcados o quemados);
  - mobiliario volcado (bancos, farolas dobladas, señales);
  - barricadas improvisadas;
  - objetos personales (maletas, colchones, carros);
  - cables y catenarias caídas;
  - árboles muertos o quemados;
  - carteles y pancartas rasgadas;
  - charcos y manchas.

  Escalas reales en metros y LOD (versión cercana detallada y versión lejana simplificada).
- **C2. Personas y masas (`src/people/`).**
  - Tipos: individuo, grupo, cola, masa densa, éxodo, duelo, gente desescombrando, guardia o patrulla, niños, ancianos, gente con linterna, gente sentada.
  - Cada tipo con variedad de pose, ropa por paleta, accesorios (mochila, manta, bolsa) y un comportamiento como parámetros (deambular, esperar, huir, cavar, cargar).
  - La salida son instancias de billboard compatibles con el convenio de las multitudes actuales (lee `src/crowds/agents.py` y el material 9 en `gbuffer.frag` como referencia, sin modificarlos).
- **C3. Atmósferas y estados de ánimo (presets).**
  - `presets/atmospheres/*.json`: 8–10 pilas de atmósfera por profundidad (polvo al amanecer, niebla fría, ceniza que cae, lluvia sobre humo, nieve sucia, calima rojiza, rayos entre el humo, noche limpia con brasas).
  - `presets/looks/*.json`: 6–8 looks melancólicos distintos (amanecer gris, crepúsculo ámbar, noche azul, mediodía cenizo, tormenta, niebla), siempre partiendo de `collapse-noir-pixel` con `extends`.
  - Mientras no exista A13, los presets usan las claves actuales de `atmosphere`, `smoke`, `weather` y `grading`, que ya funcionan. Documenta qué parte espera a A13.
- **C4. Biblioteca de eventos (`presets/events/`, `src/events_lib/`).**
  - Recetas de evento como datos: tipo, duración, luz, cámara, sonido y huella visual. Por ejemplo: derrumbe de una fachada, ola de polvo, apagón parcial, chispazo de cable, columna de humo que nace, sirena lejana, bandada que levanta, dron que barre, réplica (temblor de cámara y caída de polvo), bengala verde, coche que arde de golpe.
  - Funciones puras de `t` para la parte que no necesita GL (envolventes, curvas de luz).
  - Mientras no exista A14, lo que encaje en los tipos actuales (`flash`, `flare`, `explosion`…) se usa como receta de esos tipos.
- **C5. Recetas de plano (`presets/planes/`).** 15–20 recetas por plano (xfg, fg, mid, bg, far) que combinan C1–C4. Cada receta con rangos y no valores fijos, y con una descripción de una línea para el catálogo.
- **C6. `docs/BIBLIOTECA.md`.** Qué hay, cómo se combina y ejemplos de escenas completas compuestas solo con recetas. Es lo que leerán los agentes creadores.

### Fase C1: cuando A entregue A8–A11

- **C7. Capas plugin.** Pasa a capas de `src/layers/library/` lo que el `instancer` genérico no cubra: masas con comportamiento, fuegos pequeños por plano, pájaros, papeles al viento, chispas de cable.
- **C8. Materiales y FX propios.** Los que necesites, con los hooks de A9: hormigón roto con varillas, vidrio con reflejos, tela mojada, ceniza, polvo iluminado.
- **C9. Expansión de recetas.** Que una receta de plano se expanda a instancias más capas, usando el solver (franjas de profundidad, `see_height_m` y `at_s` en los momentos clave).

### Fase C2: variedad medible y prueba

- **C10. Métrica de distinción.** Un descriptor por escena: histograma de color Oklab, saliencia, composición por planos, densidades y eventos. Además, una distancia entre escenas y frente al catálogo. Una escena nueva demasiado parecida a otra ya hecha genera un hallazgo, con una sugerencia de receta alternativa. Coordínalo con B (`C→B`), porque `evaluate` es de B.
- **C11. Prueba de variedad.** Cinco escenas de la misma ciudad con recetas distintas y cinco de ciudades distintas con la misma receta. Hoja de contacto comparativa y métrica de distinción. Resultado en `docs/VARIEDAD.md`.

## 8. Cuándo has terminado

- La biblioteca tiene al menos 10 generadores de detalle, 12 tipos de personas o masas, 10 eventos, 8 atmósferas, 6 looks y 15 recetas de plano, cada uno con sus tests y presets.
- Una escena compuesta solo con `planes` (sin código) se renderiza con detalle en los cinco planos más la atmósfera.
- La prueba de variedad (C11) muestra escenas distintas y medibles.
- París sigue idéntico y las escenas antiguas no cambian.
- `docs/BIBLIOTECA.md` y `docs/PLANOS.md` están al día.

Si te bloqueas, apúntalo en *Coordinación* y pasa a la siguiente tarea. Las decisiones del usuario no las tomas tú.
