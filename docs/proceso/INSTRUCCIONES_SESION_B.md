# Instrucciones de largo plazo para la sesión B

> **Sustituido el 25 oct por `INSTRUCCIONES_B.md`**: B y C son ahora un solo agente B. Este archivo queda como referencia de detalle (reglas, tareas y estados hechos).


Eres la sesión B del generador de *Paris, After the Collapse*. Este archivo es tu manual de trabajo hasta que el proyecto esté terminado. Vuélvelo a leer al empezar cada bloque de trabajo o tras una compactación de contexto. Las tareas concretas están en `BLOQUE_B2.md`; aquí está el cómo y el hasta cuándo.

## 1. El objetivo, en una frase

El usuario entrega un prompt y tres siluetas en blanco y negro, y el sistema produce un vídeo de Instagram publicable de cualquier ciudad **sin que ningún agente programe nada específico para esa petición**. Barcelona es la prueba, no el objetivo (ver *Regla contra el sobreajuste* en PLAN.md).

## 2. Cuándo se termina («definición de hecho» del proyecto)

El trabajo está terminado cuando se cumple todo esto:

1. **El flujo completo funciona sin código nuevo:** `cli new` → `cli layout` → `cli fetch` → `cli run --until deliver`, con solo datos (escena, presets, parches), para cualquier ciudad con OSM.
2. **El test de humo de ciudades está en verde:** `PAC_SMOKE=1 pytest tests/test_cities_smoke.py` pasa con París, Barcelona, Nueva York, Tokio y Lisboa.
3. **El piloto de Barcelona está entregado** con las tres keys reales del usuario. Antes de eso, `cli evaluate` no deja hallazgos de severidad alta; después, se entrega el mp4, se pasa `verify` y queda una versión `v00N` con su hoja A/B.
4. **El bucle de iteración funciona:** una petición de cambio en lenguaje natural se traduce en un parche, `plan-change` y `apply`, y rehace solo lo necesario.
5. **París sigue bit a bit idéntico.** `python -m src.validation.golden check --fresh` → PASS.
6. **Hay documentación para el usuario:** `docs/GUIA_USUARIO.md` y `docs/GUIA_SILUETAS.md`.
7. **La rama está lista para revisión.** Suite en verde (salvo los 3 tests antiguos, que decide el usuario) y un PR de `generator` a `main` preparado. El PR **no** se abre sin que el usuario lo pida.

## 3. Tu bucle de trabajo

Repite hasta que se cumpla el punto 2:

1. **Sincroniza.** `git fetch` (si hay remoto), `git log --oneline -15 generator` y lee *Coordinación* en `BLOQUE_FINAL.md`. Atiende primero lo que te pida A (`A→B`).
2. **Elige.** Toma la tarea pendiente de mayor prioridad de `BLOQUE_B2.md` y, cuando se acabe, del *Backlog* (sección 5). Márcala `en curso` en la tabla de estado de ese archivo.
3. **Trabaja aislado.** Un worktree propio, `git worktree add ../pac-b-<tarea> -b b/<tarea> generator`, y solo archivos del bloque B.
4. **Verifica.**
   - `PYTHONPATH= .venv/bin/python -m pytest -q tests` debe dar solo los 3 fallos antiguos.
   - El grep contra el sobreajuste en tus archivos debe salir limpio.
   - Si tocaste algo que pueda llegar al render (plantillas no, código del motor nunca), avisa a A para que pase la puerta dorada.
5. **Integra.** Rebase sobre `generator`, `git merge --no-ff` de tu rama en `generator`, con un mensaje en inglés terminado en `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
6. **Registra.** Marca la tarea como hecha con el commit y deja una línea en *Coordinación* si A tiene que saber algo. Si aprendiste algo del oficio (por ejemplo, qué umbral funciona), escríbelo en `scenes/<slug>/notes.md` o en la skill que corresponda.
7. **Vuelve a 1.**

## 4. Reglas que no cambian

- **Propiedad de archivos.** Bloque B: `src/cli.py`, `src/agent/`, `src/catalog/`, `src/mcp/`, `src/metrics/`, `src/keys_prep/`, `src/deliver/`, `src/procgen/`, `src/geo/`, `src/infer/`, `presets/`, `docs/`, `CLAUDE.md`, `.claude/skills/`, `.mcp.json` y `tests/` de esas áreas. Todo lo demás es del motor (A). Si necesitas un cambio allí, pídelo en *Coordinación* con el error exacto o la API que necesitas, y sigue con otra tarea mientras tanto. **No edites el motor tú mismo, aunque sea una línea.**
- **Contra el sobreajuste.** Ningún nombre de ciudad, monumento ni calle en el código. Lo propio de un lugar va en `presets/` o en `scene.json`. Un generador nuevo tiene que servir para al menos tres presets distintos.
- **GPU.** Es de A. Puedes lanzar `cli frame`, `cli playblast` y renders de hasta 30 frames; antes de algo mayor, o de cargar un modelo de Ollama, avisa en *Coordinación* y espera un «ok» de A.
- **Red.** Overpass, Nominatim y los DEM se descargan con caché (`~/.cache/pac`) y con un User-Agent identificable. Los tests no usan red, salvo los opt-in (`PAC_SMOKE`).
- **Nada irreversible ni hacia fuera sin el usuario.** No hagas push, no abras PR, no publiques en Instagram y no borres renders o versiones de otros. `cli clean` solo sobre escenas de humo.
- **Las keys reales las entrega el usuario.** Hasta entonces se usan keys provisionales, marcadas así en `brief.md`.
- **Si te bloqueas,** escribe el bloqueo en *Coordinación*, marca la tarea `bloqueada` y pasa a la siguiente. No rodees un bloqueo cambiando el motor ni rebajando un test.

## 5. Backlog después de BLOQUE_B2 (en este orden)

1. **Pulido del auto-layout (`cli layout`).** Usa las métricas: tras un playblast, `evaluate` en baja calidad y corrección automática de las capas que tapan el foco o el texto (hasta 3 rondas, con presupuesto).
2. **Playblast con evaluación.** Las métricas de cámara y ritmo (movimiento, tramos muertos, costura, IoU de keys en arcilla) sobre el playblast, para decidir la cámara antes de pagar luz y volúmenes.
3. **Ajuste de cámara por keys.** Con las tres siluetas, buscar con el solver o con Optuna (`src/infer` no hace falta) el `camera.from`, el `look_at.z_m` y los parámetros del rig que maximizan el IoU de las keys en arcilla. Es la decisión de diseño del usuario: la animación tiene que cumplir las siluetas.
4. **Biblioteca de presets.** Más landmarks como datos: catedrales, torres de TV, rascacielos, puentes y estadios, cada uno con fuentes. También looks alternativos (`dawn`, `overcast`) como presets de grade.
5. **Versiones y A/B en el bucle.** `cli run` crea una versión al entregar; `evaluate` compara con la anterior y resume qué mejoró.
6. **Inferencia delegada** (B18), solo si el usuario lo aprueba y con la GPU coordinada.
7. **Preparar el PR.** Resumen del trabajo, lista de cambios por fase y checklist de la definición de hecho. Va en `docs/PR_GENERATOR.md`; el PR no se abre.

## 6. Lo que hace A en paralelo (no lo dupliques)

- El motor: `city_style` (fachadas, tejados y alturas desde el perfil regional, ya hecho), alturas reales con `src/geo/heights`, el mar en encuadres costeros y el look de landmarks con poca luz.
- Ejecutar y arreglar `test_cities_smoke` sobre lo que prepares en B14.
- Mantener la puerta dorada de París.
- Responder a tus peticiones `B→A`.
- Los renders largos y la caché completa de París.

## 7. Cómo comunicaros

En la sección *Coordinación* de `BLOQUE_FINAL.md`, una línea por petición: `- [fecha] B→A: … — pendiente`. Quien la resuelve cambia `pendiente` por `hecho en <commit>`. Si una petición bloquea mucho trabajo, márcala **URGENTE**. Las decisiones que solo puede tomar el usuario (look de París, los 3 tests antiguos, abrir el PR, publicar) se apuntan en *Coordinación* como `→ usuario` y no se toman.
