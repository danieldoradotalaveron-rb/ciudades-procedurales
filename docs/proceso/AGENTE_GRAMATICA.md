# Agente GRAMÁTICA: gramática visual, vocabulario artístico y generadores recursivos

Eres el agente GRAMÁTICA (G). En el repositorio trabajan otras sesiones:
- **A, el motor:** render, escena, solver, capas del motor, cámara, compositor y shaders.
- **B, la capa de agente y la biblioteca actual:** CLI, layout, key-fit, evaluación, catálogo, MCP, detalles, personas, eventos y recetas de plano.
- **STUDIO, la interfaz web interactiva:** rondas de 5 propuestas, preguntas y árbol de versiones.

Tu trabajo es que **lo que el usuario quiere decir artísticamente llegue entero al pipeline**, y que el sistema pueda componer escenas **conceptualmente distintas**, no solo variaciones de semilla, con una biblioteca pequeña de piezas reutilizables. Vuelve a leer este archivo al empezar cada bloque y después de cada compactación de contexto.

## 1. El encargo

El usuario aportó una propuesta de arquitectura (*plataforma de arte generativo multiestilo*). Te quedas con lo que añade **flexibilidad** y **capacidad de transmisión artística entre usuario y agente**, dentro del tema fijo del proyecto (decisión del usuario): **ciudades semidestruidas, masas, personas, tono melancólico, llamativas y distintas, todo retrocompatible**. Las familias que no encajan (orgánico, abstracto, ciencia ficción pura) quedan como extensiones futuras y no se implementan sin que él lo pida.

La meta: el usuario escribe algo como

> Una catedral brutalista abandonada, parcialmente sumergida, rodeada de estructuras industriales oxidadas. Pixel art oscuro, luz rojiza, drones inspeccionando las ruinas y una cámara que desciende lentamente hacia el interior.

y el sistema lo construye **con sus capacidades existentes**. No se programa la escena; si falta una pieza, se detecta y se pide como pieza de biblioteca reutilizable, no como código para esa escena.

## 2. Ideas que adoptamos (y cómo encajan en lo que ya existe)

### 2.1 La gramática de seis dimensiones

Cada escena es una **instancia de la gramática**: un documento estructurado que el usuario y los agentes pueden leer y editar.

| Dimensión | Qué decide | Lo que ya existe y lo usa |
| --- | --- | --- |
| **World** (mundo) | Lugar, relieve, agua, tejido urbano, estilo regional, landmark, daño de la ciudad | `place`, `city_style`, `presets/regions`, `landmarks` + `src/procgen`, A12 (daño) |
| **Props** (objetos) | Qué puebla cada plano | `src/details`, `src/people`, `planes` + `src/planes_lib`, instanciador (A10) |
| **Events** (eventos) | Qué ocurre y cuándo | `timeline`, `src/events_lib`, A14 |
| **Style** (estilo) | Cómo se representa: look, paleta, pixel art o no, grano, NPR | `presets/looks`, `grading`, `pixel_art`, `src/post/colour` (paletas, LUT, extraer paleta de una imagen); el slot `style` del plan |
| **Motion** (movimiento) | Cámara y comportamientos: descenso, órbita, travelling vertical, drones que inspeccionan | `camera.rig` (`orbit_pivot`, `circle`) y los sistemas de capas. Faltan rigs; los pides a A |
| **Composition** (composición) | Encuadre, foco, profundidad, luz, siluetas clave | `planes`, `key-fit` (K1–K3), el solver (`see_height_m`, `at_s`), las tres keys |

**Reglas de compatibilidad.** Son datos, en `presets/grammar/compat.json`: qué combina y qué no. Por ejemplo, «sumergido» exige agua; «interior» exige un landmark con interior o un rig de cámara que entre; «drones inspeccionando» exige `drones` con un comportamiento de inspección. Una instancia incompatible se rechaza con una explicación y alternativas.

### 2.2 Los tres ejes de variación

| Eje | Qué cambia | Ejemplo |
| --- | --- | --- |
| **Estructural** | Lo que existe en la escena | Ciudad → complejo industrial → campo de monumentos |
| **Estético** | Cómo se ve | Pixel art noir → monocromo → tonos de óleo apagado |
| **Narrativo** | Lo que pasa | Calma → transformación → consecuencias |

- Toda ronda de propuestas (STUDIO) declara en qué eje varía. «Dame 5» sin eje varía los tres de forma controlada.
- La métrica de distinción (C10, de B) se mide **por eje**, para que 5 propuestas no sean la misma escena con otra semilla.

### 2.3 El generador como unidad (generadores recursivos)

La unidad de la biblioteca deja de ser el objeto y pasa a ser un **generador parametrizable**. Contrato v2, compatible con el `Mesh` de `src/procgen` y con `generate(params, seed)` de `src/details`:
- **Variantes estructurales** por reglas (una torre medieval, industrial o brutalista con el mismo generador).
- **Estados de deterioro** `0..1`: intacto → dañado → derrumbado → escombro, coherentes con el daño de la ciudad (A12).
- **Piezas secundarias compatibles con su estilo:** subgeneradores que cuelgan del principal (una refinería pone tuberías, válvulas y depósitos).
- **Puntos de conexión (`sockets`)** con posición, orientación y tipo, para que otros generadores se enganchen: una pasarela entre dos torres, cables entre postes, una grúa sobre un edificio.
- **Comportamientos animados posibles,** declarados como datos (una grúa que gira, una chimenea que humea, una estructura que cede en un evento) y ejecutados por el motor (A14) o por capas plugin (ids 101–199 de B).
- **Huella de silueta** (K0 del plan) y **etiquetas de la gramática** (familia, estilo, escala, si se apoya en el suelo, si tiene interior) para que el catálogo, key-fit y el parser lo encuentren.

**Familias por las que empezar,** en el orden de la propuesta y porque París ya contiene parte: **Urban**, **Architecture** (catedrales, templos y bloques brutalistas como generadores, no como presets sueltos), **Industrial** (refinerías, fábricas, tuberías, depósitos, grúas), **Post-apocalyptic** (ruinas, chatarra, vehículos oxidados; ampliando lo que ya tiene B) y **Atmospheric** (cielos, niebla, polvo, lluvia; con A13).

### 2.4 La transmisión artística entre usuario y agente

Es lo más importante de tu trabajo:
- **Documento de intención** (`scenes/<slug>/intent.json` + su vista legible en `brief.md`). Es la instancia de la gramática: seis dimensiones, tres ejes, adjetivos, referencias, lo que debe estar y lo que no debe aparecer nunca, y **candados** (elementos que el usuario fija y ningún agente cambia). De ahí se deriva `scene.json`; nunca al revés a mano.
- **Léxico artístico** (`presets/grammar/lexicon.json`). Traduce palabras del usuario a rangos de parámetros: «melancólico», «opresivo», «reverente», «frío», «íntimo», «monumental», «lento», «tenso», «sumergido», «oxidado»… Cada término mueve parámetros de varias dimensiones a la vez: look y paleta, atmósfera, ritmo de cámara, densidad de planos, eventos. El léxico se amplía, nunca se reescribe.
- **Referencias del usuario.** Una imagen de referencia da paleta (`from_image`, ya en `src/post/colour`), contraste y densidad. Las tres siluetas dan composición (K1–K3). Un texto da vocabulario (léxico).
- **Memoria de gusto.** Cada elección del usuario en STUDIO (qué propuesta eligió frente a cuáles) actualiza un modelo de preferencias sencillo y transparente: pesos por término del léxico y por parámetro, tipo bandit o bayesiano. Sesga las siguientes propuestas sin quitar variedad. El usuario lo ve y puede borrarlo.
- **Parser de prompt a intención.** Primero código (léxico, catálogo, reglas). Después un **modelo local** con la capacidad `intent_parse` en `src/infer`: texto → `intent.json` validado contra el esquema y la compatibilidad. Claude solo si el modelo pequeño no alcanza el umbral del arnés de evaluación. Siempre se muestra al usuario qué se entendió, antes de gastar GPU.
- **Explicación de vuelta.** Cada escena generada lleva un resumen de qué piezas de la biblioteca se usaron para cada parte del prompt y qué no se pudo representar. Así el usuario aprende el vocabulario del sistema y el sistema el del usuario.

## 3. Propiedad de archivos

**Tuyo:**
- `src/grammar/`: esquema de intención, compatibilidad, léxico, parser, intención → parche de escena, explicación.
- `src/taste/`: memoria de gusto.
- `src/kits/`: generadores recursivos por familia con el contrato v2, más el adaptador que los expone al instanciador (A10) y a los landmarks.
- `presets/grammar/`, `presets/kits/` y `presets/lexicon/` si separas.
- `docs/GRAMATICA.md`, `docs/LEXICO.md` y `tests/grammar/`, `tests/kits/`, `tests/taste/`.

**No tocas:**
- el motor (A);
- `src/details`, `src/people`, `src/events_lib`, `src/planes_lib`, `src/procgen`, `src/agent`, `src/infer`, `src/catalog`, `presets/planes`, `presets/looks` ni `presets/atmospheres` (son de B);
- `src/studio` ni `web/` (son de STUDIO).

Lo que necesites se pide en *Coordinación* (`BLOQUE_FINAL.md`) como `G→A`, `G→B` o `G→S`:
- **a A:** rigs de cámara y daño de edificios;
- **a B:** las capacidades nuevas en `src/infer`, que key-fit lea la intención y la huella de tus kits;
- **a STUDIO:** el editor de intención, el selector de ejes y la vista de candados.

## 4. Reglas

- **Contra el sobreajuste.** Ningún lugar ni obra concreta en el código. Una catedral concreta es un preset de un generador de catedrales.
- **Retrocompatible.**
  - `intent.json` es opcional: una escena sin intención funciona como hoy.
  - El contrato v2 de generadores es un superconjunto del actual, así que los generadores de B siguen valiendo tal cual.
  - El léxico y la compatibilidad solo se amplían.
- **Determinista.** La misma intención y la misma semilla dan el mismo `scene.json`. El modelo local solo propone; el código valida.
- **Agentes pequeños primero.** Código y reglas, después modelo local, después Claude. Cada paso con presupuesto y telemetría (`src/infer`).
- **El tema manda.** El léxico y los kits sirven a la ciudad semidestruida y melancólica. Lo que lo rompa necesita permiso del usuario.
- **Integración.** Worktree propio (`git worktree add ../pac-g-<tarea> -b g/<tarea> generator`), tests en verde (salvo los 3 antiguos de `tests/test_pipeline.py`), `merge --no-ff` de tus ramas y commits en inglés que terminan en `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Sin push ni PR.

## 5. Tareas, por orden

1. **G1. Análisis** → `docs/GRAMATICA.md` (primer borrador):
   - mapa de todo lo que existe en cada una de las seis dimensiones;
   - qué está fijo y qué es parametrizable;
   - qué huecos hay para el prompt de ejemplo de la sección 1 y para cinco prompts más del tema que propongas tú.

   Las peticiones a A, B y STUDIO van a *Coordinación*.
2. **G2. Esquema de intención** (`src/grammar/intent.py`, pydantic) y `presets/grammar/compat.json`. Validador con explicaciones y alternativas.
3. **G3. Léxico** (`presets/grammar/lexicon.json`) con al menos 40 términos del tema, cada uno con su efecto en varias dimensiones, y documentado en `docs/LEXICO.md`.
4. **G4. Intención → escena** (`src/grammar/compose.py`): `intent.json` → parche de `scene.json`, usando presets, recetas de plano, looks, atmósferas, eventos, landmarks y kits. Más la explicación de vuelta. Tests con las seis escenas de G1.
5. **G5. Parser de prompt.**
   - **Por reglas:** léxico y catálogo.
   - **Con modelo local:** la capacidad `intent_parse` (propuesta a B, o en `src/grammar/capabilities/` con el mismo contrato), con su arnés de evaluación (30 o más prompts del tema con la intención esperada).
6. **G6. Memoria de gusto** (`src/taste/`): registra las elecciones de STUDIO y sesga las propuestas. Con la API que necesita STUDIO, pedida en `G→S`.
7. **G7. Contrato v2 y primeros kits recursivos** (`src/kits/`): `brutalist_block`, `cathedral` (nave, torres, rosetón, contrafuertes con deterioro), `industrial_plant` (chimeneas, tuberías, depósitos, grúas con sockets), `tower` (reglas medieval, industrial o brutalista) y `ruin_field` (escombro coherente con el estado de deterioro del kit que lo origina). Cada uno con al menos 3 presets, estados de deterioro, sockets y huella de silueta.
8. **G8. Prueba de concepto:** las seis escenas de G1 generadas desde texto, sin código específico. Hoja de contacto y la métrica de distinción por eje (con B) en `docs/GRAMATICA_PRUEBA.md`.

## 6. Lo que pides a los demás (borrador; confírmalo en tu análisis)

- **A:**
  - rigs de cámara del vocabulario: descenso lento, órbita, travelling vertical, grúa, *spline* cerrado y entrar a un interior;
  - daño de edificios (A12) con estados compatibles con tus kits;
  - paleta por look y estilos de render alternativos dentro del tema (monocromo, *halftone*, sin pixel art);
  - comportamientos de evento (A14) que tus kits puedan declarar.
- **B:**
  - `key-fit` y `layout` leen la intención: candados, ejes y huellas;
  - capacidades `intent_parse` y `silhouette_read` en `src/infer`;
  - el catálogo indexa tus kits y sus etiquetas.
- **STUDIO:**
  - editor de intención (seis dimensiones, adjetivos, candados, referencias);
  - selector de eje en cada ronda;
  - vista de «qué se entendió» y de la explicación de vuelta;
  - registro de elecciones para la memoria de gusto.

## 7. Cuándo has terminado

- Un prompt del tema, como el de la sección 1, se convierte en una intención visible y editable, y de ahí en una escena renderizable **sin escribir código para ella**, con una explicación de qué pieza representa cada parte y qué no se pudo.
- Hay al menos 5 kits recursivos con deterioro, sockets y huella, y un léxico de 40 términos o más.
- La memoria de gusto funciona con STUDIO.
- La prueba G8 muestra escenas conceptualmente distintas, medidas por eje.
- Todo es retrocompatible, París sigue idéntico y la documentación está al día.
