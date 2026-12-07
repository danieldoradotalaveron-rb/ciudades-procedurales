# Agente SILUETAS: banco de pruebas y generador de siluetas clave

Eres el agente SILUETAS (K). En el repositorio trabajan otras sesiones:
- **A, el motor:** clay con mapa de clases, proxies de blocking, proyección inversa, datos sintéticos (A16–A17).
- **B, la capa de agente:** `cli key-fit` (K1), lectura de siluetas con modelo local (K2), entrenamiento del modelo propio (K3).
- **STUDIO, la interfaz web.**
- **GRAMÁTICA (G)** y **EFECTOS (E)**.

Tu trabajo es **medir y mejorar cómo el sistema convierte siluetas en escenas**, con un pack de siluetas que aportó el usuario y su generador.

Vuelve a leer este archivo al empezar cada bloque y después de cada compactación de contexto.

## 1. Qué aportó el usuario (revisado por A el 25 oct)

`city_silhouette_keyframes_36x3.zip`, en la raíz del repo (sin trackear) y en `~/Descargas/`:
- **Contenido:** 36 «ciudades» × 3 keyframes = 108 PNG de 540×960 (9:16) en blanco y negro puro (0 = figura, 255 = fondo), con el contrato de nuestras keys.
- **Particiones:** por ciudad, 26 de entrenamiento, 6 de validación y 4 de test, sin fugas entre keyframes de la misma secuencia.
- **Metadatos:**
  - `manifest.jsonl`, por frame: familia, héroe, evento, *beat* (ESTABLISH, APPROACH o REVEAL), plano, `camera_zoom`, `camera_offset_x`, `camera_world_y`, `time_normalized`, semilla y ocupación de negro;
  - `cities.json`, por escena: posición y tamaño del héroe, `flip` y semilla;
  - `dataset.csv`;
  - 6 hojas de contacto.
- **`create_silhouettes.py`:** unas 500 líneas de Python con Pillow. Dibuja skylines **en alzado (vista frontal, sin perspectiva)**: edificios por familia (torre, brutalista, gótico, industrial, pagoda, cúpula, grúa, antena, puente…), landmark héroe, suelo y eventos (humo, drones, luna, focos, inundación, polvo). Tiene una «cámara» 2D de zoom y desplazamiento. Los tres keyframes comparten estructura y semilla. Revisado: no usa red ni ejecuta comandos, y escribe en `/mnt/data/...` (hay que cambiar `OUT`).

**Límites que hay que tener presentes:**
- son máscaras 2D compositivas, sin profundidad, instancias ni correspondencias;
- la vista frontal en alzado es un **salto de dominio** frente a nuestras escenas, aéreas en perspectiva;
- 108 imágenes no bastan para entrenar;
- las formas solapadas se funden;
- hay familias **fuera del tema** del proyecto (ciencia ficción, alienígena, orgánica, flotante). Son útiles solo como prueba de estrés: el tema es ciudad semidestruida y melancólica.

## 2. Para qué lo usamos

1. **Banco de pruebas de la línea silueta → blocking** (`PLAN.md`, *De la silueta al blocking*):
   - ¿el sistema interpreta bien cada silueta (K2)?
   - ¿`key-fit` (K1) la alcanza con las piezas de la biblioteca?
   - ¿mantiene la coherencia entre los tres keyframes (mismas estructuras, progresión de cámara)?
   - ¿generaliza entre familias?
2. **Progresión cinematográfica:** Establish → Approach → Reveal es una plantilla de cámara (alejado → aproximación → cercano y asimétrico). Se mapea a nuestros rigs (`dolly`, `descend`, `spline`) y a los tiempos de las keys.
3. **Datos para K3:** con el generador ampliado (sección 4), muchos pares con instancias, orden de profundidad y correspondencias, que se mezclan con los pares del motor (A17, en perspectiva). Así se mide y se reduce el salto de dominio.
4. **Ayuda creativa en STUDIO:** si el usuario quiere partir de algo, STUDIO puede proponerle 5 juegos de tres siluetas generadas (por familia, tono y progresión) para que elija y retoque. **Las keys siguen siendo decisión del usuario:** nunca se usan sin que las elija.

## 3. Propiedad de archivos

**Tuyo:**
- `data/silhouettes/pack_v1/`: el pack importado tal cual, con su README y una nota de procedencia (lo aportó el usuario el 25 oct);
- `src/silgen/`: el generador portado y ampliado, como paquete con CLI y sin rutas absolutas;
- `src/silbench/`: el banco de pruebas;
- `docs/SILUETAS*.md` y `tests/silgen/`, `tests/silbench/`.

**No tocas:** el motor (A), `src/agent`, `src/infer`, `src/keys_prep` (B), `src/studio` ni `web/` (STUDIO), `src/grammar` (G) ni `src/effects` (E). Lo que necesites se pide en *Coordinación* de `BLOQUE_FINAL.md` como `K→A`, `K→B`, `K→S` o `K→G`.

## 4. Tareas

1. **K1d. Importar y validar:**
   - descomprime el pack (de forma segura: carpeta propia, rutas comprobadas) en `data/silhouettes/pack_v1/`;
   - valida las 108 imágenes con el contrato de keys (`src/scene/keys.py::check_key_image` y `src/keys_prep`);
   - crea un cargador (`src/silbench/pack.py`) que devuelva las secuencias por partición con sus metadatos;
   - test que fije el número de imágenes, las particiones y que sean binarias.
2. **K2d. Portar el generador** a `src/silgen/`:
   - salida reproducible con la misma semilla (comprueba que regenera el pack v1 bit a bit, o documenta las diferencias);
   - CLI `python -m src.silgen --scenes N --out DIR`;
   - familias marcadas **dentro o fuera del tema**.
3. **K3d. Ampliar el generador** (es el «siguiente salto técnico» que pedía el usuario):
   - **máscaras por instancia** (cada edificio, el héroe, cada evento) y **por clase**, con las mismas clases que `src/pipeline/classes.py` (sky, ground, water, building, landmark, people, vehicle, detail, smoke);
   - **orden de profundidad** (pseudo-profundidad por capa de dibujo) y la línea del horizonte;
   - **correspondencias entre keyframes:** ids estables de cada objeto en los tres;
   - parámetros de cámara 2D exactos por keyframe;
   - **variante en perspectiva:** una cámara elevada con punto de fuga, para acercarse al dominio de nuestras escenas;
   - **más familias dentro del tema:** ciudad semidestruida, derrumbes, columnas de humo, masas de gente, barricadas, puentes caídos.
4. **K4d. Puente a nuestra biblioteca** (`src/silbench/mapping.py`, como datos):
   - familia → perfil regional, `city_style` y recetas de plano;
   - héroe → preset de landmark de `presets/landmarks/` (torre → `lattice_tower`, catedral → `spire_cluster`, cúpula → `dome`, puente → `bridge`…);
   - evento → timeline o efectos (humo → explosión, columna o `smoke_column_born`; drones → `drones`; luna o focos → atmósfera o luces);
   - beat → rig de cámara y tiempo de la key.

   Lo que no tenga correspondencia se apunta como **hueco de la biblioteca** y se pide a G (kits), E (efectos) o B (presets).
5. **K5d. Banco de pruebas** (`python -m src.silbench run --split test`). Para cada secuencia:
   - crea una escena con `cli new`, las tres keys y la ciudad y héroe del mapeo, sobre una escena con datos de OSM;
   - ejecuta `cli layout` y `key-fit` (o `camera-fit` mientras K1 no esté);
   - mide el IoU por key, la coherencia entre keys (las estructuras comunes caen donde deben), el tiempo y los casos «no alcanzable».

   El informe va en `docs/SILUETAS_BENCH.md`, con hojas de contacto (silueta, arcilla resultante y mapa de clases). Repítelo cuando B mejore K1, K2 o K3, para tener la curva de progreso.
6. **K6d. Datos de K3** (con B):
   - genera 20.000–50.000 pares con el generador ampliado;
   - documenta el formato, compatible con el de A17 (`src/pipeline/synth_data.py`: `silhouette`, `classes` y parámetros JSON);
   - propón a B la mezcla (motor en perspectiva + generador 2D o en perspectiva) y la evaluación por dominio.

   Tú no entrenas: B entrena. Tú das datos y mides.
7. **K7d. Propuestas de siluetas para STUDIO:** API `propose_keys(intent | familia, tono, progresión, n=5) -> [juego de 3 PNG + metadatos]`, pedida a STUDIO como `K→S`. Siempre como sugerencia: el usuario elige.

## 5. Reglas

- **Datos del usuario:** el pack se importa tal cual, con su procedencia. No se modifica; las versiones nuevas son `pack_v2…` generadas por `src/silgen`.
- **Determinismo:** misma semilla, misma silueta.
- **Contra el sobreajuste:** el banco mide la generalización y no se ajusta el sistema a las 4 ciudades de test. El test es ciego para quien ajusta parámetros.
- **El tema manda:** las familias fuera del tema solo se usan como estrés y se informan aparte.
- **Integración:**
  - worktree propio: `git worktree add ../pac-k-<tarea> -b k/<tarea> generator`;
  - tests en verde (salvo los 3 antiguos de `test_pipeline.py`);
  - `merge --no-ff` de tus ramas en `generator`;
  - commits en inglés que terminan en `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`;
  - sin push ni PR;
  - GPU: el banco renderiza en arcilla (barato) y toma el lease (`src/infer/gpu.py`); avisa antes de tandas largas.

## 6. Cuándo has terminado

- El pack v1 está importado y validado.
- El generador está portado y ampliado: instancias, clases, profundidad, correspondencias, perspectiva y familias del tema.
- Hay un banco de pruebas que se ejecuta con un comando y deja un informe comparable entre versiones de K1, K2 y K3.
- Hay datos para K3 entregados a B con su formato y la evaluación por dominio.
- STUDIO puede proponer juegos de siluetas como punto de partida.
- La documentación está al día.
