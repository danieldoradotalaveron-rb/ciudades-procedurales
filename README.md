# Ciudades procedurales

Un generador de animaciones 3D en bucle de ciudades reales, hecho entero con código: le das un lugar, un texto y
tres siluetas, y saca un vídeo vertical de 15 segundos (1080×1920, 30 fps) con su banda sonora.

No usa ninguna IA generativa de imagen, vídeo ni audio. La ciudad sale de OpenStreetMap, el relieve de modelos de
elevación públicos, y todo lo demás (edificios, humo, fuego, multitudes, luces, lluvia, sonido) son geometría
procedural, shaders y síntesis. La misma escena da siempre el mismo resultado, bit a bit.

Nació de una pieza concreta, *Paris, After the Collapse* (París durante un colapso político y social ficticio), y
después se generalizó para otras ciudades. Está pensado para manejarlo hablando con
[Claude Code](https://claude.com/claude-code): tú pides, Claude orquesta y el motor renderiza en tu GPU.

![París](scenes/paris-after-collapse/output/paris_after_collapse_cover.jpg)

## Qué hay dentro

- **Un motor de render propio** (`src/`): OpenGL 4.3 con render diferido, oclusión ambiental, perspectiva aérea y
  humo volumétrico, que termina en una rejilla de pixel art de 540×960 con paleta reducida, mostrada al doble.
- **Geografía real**: descarga y cachea el extracto de OpenStreetMap del lugar y su relieve.
- **Una biblioteca de piezas** (`presets/`): 9 tonos (*moods*), 16 capas (fuego, humo, multitudes, blindados, drones,
  lluvia, prensa…), recetas de cámara, de planos y de sucesos, monumentos procedurales y 7 recetas de producción.
- **Una escena es un fichero de datos** (`scenes/<nombre>/scene.json`). Los cambios se piden como parches, con su
  coste calculado antes de aplicarlos, y quedan versionados.
- **Sonido sintetizado** por código, a nivel de emisión.
- **Comprobaciones automáticas**: que el bucle cierre, que el texto no pise la silueta, que la interfaz de Instagram
  no tape nada, que el fichero cumpla el perfil de entrega.
- **Un estudio web** opcional (`python -m src.studio`) para iterar por rondas.
- **Todo lo necesario para Claude Code**: `CLAUDE.md`, ocho *skills* en `.claude/skills/` y dos servidores MCP
  (`.mcp.json`).

## En qué estado está

Sé realista antes de empezar:

- **París está terminado.** Es la película de referencia y se reproduce tal cual (ver más abajo).
- **Otras ciudades funcionan, pero salen más toscas.** Se han probado más de una docena (Barcelona, Oporto, Florencia,
  Río, El Cairo, Venecia, Katmandú, Lagos…). El proceso completo corre sin tocar código y la ciudad se reconoce por
  su trama y su relieve, pero los edificios son bloques y el monumento principal a veces no es el que esperas.
  Mira `docs/prueba_ciega2_contact.png` y `docs/variedad_otras_ciudades.png` para ver resultados sin retocar.
- **Lo que falla hoy** está escrito sin adornos en [`docs/ESTADO.md`](docs/ESTADO.md).

![Diez ciudades, sin retocar](docs/prueba_ciega2_contact.png)

## Requisitos

- Linux con una GPU que soporte OpenGL 4.3 y EGL (funciona sin pantalla). Desarrollado en una RTX 5070 Ti.
- Python 3.12, [uv](https://docs.astral.sh/uv/) (o `pip`) y FFmpeg.
- Conexión a internet la primera vez que pides una ciudad nueva (OpenStreetMap y relieve).

## Instalación

```bash
uv venv .venv && . .venv/bin/activate
uv pip install -r requirements.txt
```

## Primer render: París

Un fotograma, para comprobar que todo funciona (medio minuto):

```bash
python -m src.render_frame --frame 240 --out previews/f240.png
```

La película entera (450 fotogramas, unos 4 minutos con 4 procesos en la GPU indicada), el sonido y la entrega:

```bash
python -m src.render_all --workers 4
python -m src.validation.encode
python -m src.validation.verify
```

El resultado queda en `scenes/paris-after-collapse/output/`. El detalle técnico de esta pieza (capas, materiales,
cadena de render, banda sonora) está en [`docs/PARIS.md`](docs/PARIS.md).

## Otra ciudad

Hacen falta dos cosas: un texto que diga qué pasa y con qué tono, y **tres siluetas** en blanco y negro puro, una
por cada momento clave del vídeo (negro = la forma que tiene que reconocerse). Cómo dibujarlas:
[`docs/GUIA_SILUETAS.md`](docs/GUIA_SILUETAS.md).

Puedes dibujarlas tú o generarlas: en [`docs/PROMPT_SILUETAS.md`](docs/PROMPT_SILUETAS.md) hay un prompt para pedírselas a ChatGPT
o a cualquier otro generador de imágenes. Las siluetas solo le dicen al programa qué formas tienen que verse; el
vídeo lo sigue calculando el motor.

```bash
python -m src.cli mood --list                       # los nueve tonos
python -m src.cli new mi-ciudad \
  --keys k1.png,k2.png,k3.png --times 2.5,8.6,12.4 \
  --place "Porto, Portugal" --brief "tu texto" --mood grey_vigil
python -m src.cli fetch  mi-ciudad                  # OpenStreetMap y relieve
python -m src.cli layout mi-ciudad --write          # reparte las capas por el lugar
python -m src.cli run    mi-ciudad                  # de la arcilla al vídeo, con sus puertas de calidad
```

Cuenta con 2–5 minutos hasta ver el primer boceto en arcilla y 10–25 para un render completo. La guía paso a paso,
con las tres puertas de revisión y cómo pedir cambios, es [`docs/GUIA_USUARIO.md`](docs/GUIA_USUARIO.md).

## Usarlo con Claude Code

Es la forma prevista de usarlo. Abre esta carpeta con Claude Code y pide las cosas en lenguaje normal; Claude lee
`CLAUDE.md`, usa las *skills* del proyecto y llama al motor por ti.

```bash
cd ciudades-procedurales
claude
```

Ejemplos de lo que puedes pedir:

- «Renderiza el fotograma 240 de París y enséñamelo.»
- «Quiero un bucle de Oporto de noche, con el puente de hierro contra la niebla y gente en la ribera. Aquí tienes
  las tres siluetas: k1.png, k2.png, k3.png.»
- «Hazlo más oscuro y menos saturado, y dime antes cuánto tarda el cambio.»
- «Cambia la primera frase del texto y acerca la cámara al puente.»
- «Enséñame las dos últimas versiones lado a lado.»

Qué tiene Claude a mano:

| Pieza | Dónde | Para qué |
| --- | --- | --- |
| Instrucciones del proyecto | `CLAUDE.md` | las reglas fijas (determinismo, bucle perfecto, nada de IA generativa) y el mapa del código |
| Skills | `.claude/skills/` | escena nueva, lugar y cámara, reparto de capas, color, línea de tiempo y texto, sonido, capa nueva, entrega |
| Servidores MCP | `.mcp.json` | `pipeline` (lanzar etapas y ver su estado) y `catalog` (buscar piezas en la biblioteca) |
| Qué se puede pedir | `docs/PRODUCTO.md` | la lista de lo que el generador sabe hacer hoy |

Los servidores MCP arrancan con el Python de `.venv`, así que instala antes las dependencias.

## Cómo está organizado

```
src/        el motor y las herramientas (render, capas, audio, agente, estudio, validación)
presets/    la biblioteca: tonos, looks, atmósferas, cámaras, monumentos, sucesos, recetas
scenes/     una carpeta por escena: scene.json, brief.md, siluetas, datos del lugar y resultados
assets/     tipografías y texturas
docs/       guías, estado, pruebas con sus hojas de contacto
docs/proceso/  los cuadernos de trabajo con los que se construyó (varios agentes en paralelo)
tests/      pruebas, incluida la que comprueba que París sigue saliendo idéntico
web/        la interfaz del estudio
```

## Licencia

El código es de Daniel Dorado y se publica bajo licencia MIT (fichero `LICENSE`): puedes usarlo, cambiarlo y
redistribuirlo, también con fines comerciales, manteniendo el aviso de autoría.

## Créditos y licencias de terceros

- Datos de mapa: © colaboradores de [OpenStreetMap](https://www.openstreetmap.org/copyright), licencia ODbL. Si
  publicas un vídeo hecho con esto, hay que atribuirlo; el generador escribe el fichero de créditos por ti.
- Relieve: fuentes públicas de elevación listadas en `presets/dem_sources.json`, cada una con su atribución.
- Tipografías (`assets/fonts/`): Archivo Narrow, IBM Plex Sans Condensed y Noto Sans, bajo SIL Open Font License;
  los textos de licencia están junto a los ficheros.

Las frases que aparecen en la película de París son ficción y forman parte de esa pieza; hay una versión sin texto
en `scenes/paris-after-collapse/output/`.
