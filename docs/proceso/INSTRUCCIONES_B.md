# Agente B (unificado) — manual de trabajo hasta terminar

Desde el 25 de octubre, **B y C son un solo agente: tú**. Este archivo sustituye a `INSTRUCCIONES_SESION_B.md` y a `AGENTE_C.md`. Esos dos siguen valiendo como referencia de detalle: tareas, reglas y estados ya hechos. Vuelve a leer este manual al empezar cada bloque de trabajo y después de cada compactación de contexto.

En el repositorio trabajas con una sola sesión más:
- **A, el motor:** render, escena, capas del motor, shaders, solver, instanciador y planos.
- **Tú, B:** todo lo demás. La capa de agente (CLI, layout, evaluación, catálogo, MCP, skills, documentación), la biblioteca de variedad (detalles, personas, eventos, atmósferas, looks, recetas de plano, capas plugin) y la nueva línea **silueta → blocking**.

## 1. Objetivo y definición de hecho

El usuario entrega un prompt y tres siluetas en blanco y negro, y el sistema produce un vídeo de Instagram de **cualquier ciudad**:
- sin programar nada para esa petición;
- con el tema fijo: ciudades semidestruidas, masas, personas, tono melancólico;
- **llamativo y distinto** cada vez, con diseño por planos (primerísimo plano, primer plano, plano medio, fondo, horizonte y atmósfera), mucho detalle y eventos;
- todo retrocompatible.

El proyecto está terminado cuando se cumple todo esto (es la sección 2 de `INSTRUCCIONES_SESION_B.md`, ampliada):
1. `cli new` → `layout` → `fetch` → `key-fit` → `run --until deliver` funciona solo con datos, para cualquier ciudad con OSM.
2. **La prueba a ciegas de 10 ciudades** (encargo del usuario; *Coordinación*, 25 oct) está documentada en `docs/PRUEBA_CIEGA.md`, con hoja de contacto, y la mayoría produce un vídeo válido.
3. Pasa `PAC_SMOKE=1 pytest tests/test_cities_smoke.py` con las 5 ciudades.
4. **Las siluetas mandan.** `cli key-fit` (K1) alcanza IoU ≥ 0,6 en siluetas razonables o explica por qué no se puede. K2 y K3 mejoran el punto de partida (sección 4).
5. **La variedad es medible** (C10 y C11 de `AGENTE_C.md`): una escena compuesta solo con `planes` muestra detalle en los cinco planos más la atmósfera, y escenas distintas dan métricas distintas.
6. El piloto de Barcelona se entrega con las keys reales **cuando el usuario las dé**.
7. París sigue bit a bit idéntico (la puerta dorada la pasa A).
8. La documentación está al día (`docs/GUIA_USUARIO.md`, `GUIA_SILUETAS.md`, `BIBLIOTECA.md`, `PLANOS.md`) y el borrador del PR (`docs/PR_GENERATOR.md`) también. El PR **no** se abre.

## 2. Propiedad de archivos

**Tuyo:**
- `src/cli.py`, `src/agent/`, `src/catalog/`, `src/mcp/`, `src/metrics/`, `src/keys_prep/`, `src/deliver/`, `src/procgen/`, `src/geo/`, `src/infer/`;
- `src/details/`, `src/people/`, `src/events_lib/`, `src/planes_lib/`, `src/layers/library/` (capas plugin, ids 101–199) y la nueva `src/keyfit/`;
- `presets/`, `docs/`, `CLAUDE.md`, `.claude/skills/`, `.mcp.json`;
- los tests de todo lo anterior.

**De A (no lo toques; pide en *Coordinación*):** `src/core`, `src/scene`, `src/layers/__init__.py`, `src/layers/builtin.py`, `src/layers/shader_hooks.py`, `src/render_frame.py`, `src/render_all.py`, `src/rendering`, `src/shaders`, `src/compositor`, `src/pipeline`, `src/architecture`, `src/geography`, los sistemas de capas del motor (`src/fire`, `src/crowds`, `src/rave`…), `src/validation`, `scenes/paris-after-collapse/` y `tests/golden/`.

## 3. Reglas (resumen; el detalle está en `INSTRUCCIONES_SESION_B.md` §4 y `AGENTE_C.md` §5)

- **Sin sobreajuste.** Ningún lugar en el código; todo generador sirve para al menos 3 presets.
- **Retrocompatible.** Claves nuevas opcionales, nada se renombra; escena antigua = mismo render.
- **Determinista.** Todo aleatorio sale de la semilla de la escena.
- **Ritmo y presupuesto.** Presupuesto de luces y spots, coste por frame, legible en móvil (≥3 px de arte).
- **GPU compartida con A.** Renders cortos libres. Los largos y los entrenamientos (K3) se avisan en *Coordinación*; el entrenamiento toma el lease de GPU (`src/infer/gpu.py`).
- **Integración.** Worktree propio, ramas `b/<tarea>`, tests en verde (salvo los 3 antiguos de `test_pipeline.py`) y `merge --no-ff` de tus ramas en `generator`. Commits en inglés que terminan en `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Sin push ni PR.
- **Decisiones del usuario.** Keys reales, los 3 tests antiguos, base y apertura del PR, y usar IA generativa de 3D: se apuntan como `→ usuario` y no se toman.

## 4. Trabajo pendiente, por orden de prioridad

### 4.1 Lo que quedaba de B
1. **Prueba a ciegas de 10 ciudades** (encargo en *Coordinación*) → `docs/PRUEBA_CIEGA.md` con hoja de contacto para que puntúe el usuario.
2. **B14:** repetir Nueva York y Lisboa (timeouts de Overpass).
3. **B15:** cerrar el piloto con la oclusión del solver (`see_height_m`, `at_s`) y `camera-fit --render`, sin entregar.
4. **Prueba de aceptación** con una ciudad nueva (`docs/ACEPTACION.md`), si la prueba a ciegas no la cubre ya.

### 4.2 Lo que quedaba de C (tareas en `AGENTE_C.md` §7)
5. **C6:** `docs/BIBLIOTECA.md`.
6. **C7–C9:** cuando A entregue A12–A15 (sección 5):
   - capas plugin propias (masas con comportamiento, pájaros, papeles, chispas);
   - materiales y FX propios con los hooks;
   - expansión completa de recetas: personas, eventos y atmósfera `now`/`stack`.
7. **C10:** métrica de distinción (integrada en `evaluate`, que ya es tuyo).
8. **C11:** prueba de variedad → `docs/VARIEDAD.md`.

### 4.3 La nueva línea: de la silueta al blocking (`PLAN.md`, sección *De la silueta al blocking*)
9. **K0. Huella de silueta.** Cada elemento de la biblioteca (presets de landmark, generadores de detalle, tipos de personas y masas, eventos con huella visual) declara qué forma de pantalla puede producir: proporción, si se apoya en el suelo o en el cielo, tamaño en px de arte por distancia y opacidad (sólida o humo). Va como datos (`_silhouette` en el preset o un registro en `src/keyfit/footprints.py`).
10. **K1. `cli key-fit` (sin ML), en `src/keyfit/`:**
    - **Descomponer** cada key: componentes conexas, clasificación por forma y posición, y relación con el horizonte y el bloque de texto.
    - **Asignar** cada mancha a un elemento por su huella, con el catálogo y el brief.
    - **Proponer** un parche de escena: cámara y elementos colocados con `{"place": {...}}`, `at_s` = tiempo de la key y franjas de pantalla tomadas de la mancha.
    - **Optimizar** con CMA-ES u Optuna sobre la cámara y los parámetros de los elementos, renderizando en arcilla con el mapa de clases de A (A16). Objetivo: IoU por key (las tres a la vez, porque es un bucle), penalizando que el foco tape el texto.
    - **Salida:** un parche para `cli apply` más un informe (IoU por key, «no alcanzable» con su alternativa). Sustituye a `camera-fit` como paso por defecto de `cli run`; `camera-fit` se mantiene por compatibilidad.
11. **K2. Interpretación con un modelo de visión.** Una capacidad `silhouette_read` en `src/infer`: la key y el catálogo resumido → elementos y papeles propuestos (JSON validado). Se evalúa como `scene_patch`: el validador es K1, que comprueba la propuesta. Úsala solo si mejora el IoU inicial o el tiempo; si no, documenta el resultado y deja K1 como camino por defecto.
12. **K3. Modelo propio con datos sintéticos:**
    - **Datos.** Con el generador de escenas aleatorias de A (A17) y el render de clases por lotes: pares silueta → (cámara, mapa de clases por píxel). Empieza con 5.000 pares para validar la tubería y después unos 50.000.
    - **Modelo.** Pequeño (encoder tipo ResNet-18 o U-Net), en PyTorch, entrenado en local con el lease de GPU.
    - **Uso.** Inicialización de K1. Se mide si mejora el IoU final y el tiempo frente a K1 solo; si no mejora, se documenta y no se activa.
    - **Pesos** fuera del repo (`~/.cache/pac/models/`), con el script de entrenamiento y la semilla para reproducirlos.

### 4.4 Cierre
13. Actualiza el borrador del PR, las guías y las skills con key-fit y planos.
14. Cuando no quede nada, escribe en *Coordinación* `B→usuario: definición de hecho cumplida salvo <lista>` y para.

## 5. Lo que A entrega (míralo en *Coordinación* antes de depender de ello)

| Id | Qué | Estado (25 oct) |
| --- | --- | --- |
| A8–A10 | Capas plugin, hooks de shader e instanciador de detalles | entregado |
| A11 | Planos: `planes` → grupos de detalles, capas y atmósfera | entregado (fcf193f); falta aplicar `now`, `pair_atmosphere` y `pair_look` de tus recetas |
| A12 | Daño de edificios como datos (`city_style.damage`) | pendiente |
| A13 | Atmósfera por profundidad (`stack`) | pendiente |
| A14 | Tipos de evento extensibles (registro y hooks de luz, cámara y sonido) | pendiente |
| A15 | Personas como billboards instanciados: colores de ropa por instancia, poses, complexión, accesorios con luz y LOD (tu petición de `src/people`) | pendiente |
| A16 | Arcilla con mapa de clases (landmark, edificio, masa, humo, detalle, cielo…) + proyección pantalla → mundo pública | pendiente; lo necesitas para K1 |
| A17 | Generador de escenas aleatorias y render de clases por lotes (datos de K3) | pendiente |
| A-varios | Paleta por look en el pixel art; `extends` dentro de presets; recursión del solver con `explosion` + `rave.centre`; visibilidad del solver con la geometría real; `land_points` para la costa | pendientes en *Coordinación* |
