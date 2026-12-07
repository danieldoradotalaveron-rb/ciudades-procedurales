# Guía de usuario: de una idea a un vídeo en Instagram

Esta guía es para quien encarga los vídeos, no para quien programa. Tú describes lo que quieres y dibujas tres siluetas;
el agente (Claude Code, en tu PC) hace el trabajo y solo te interrumpe en tres momentos, las **puertas ★**.
Los ejemplos son de *Paris, After the Collapse*, la escena que ya existe en `scenes/paris-after-collapse/`.

```
 tu petición            el agente trabaja            tú decides
 (texto + 3 siluetas)   (11 etapas, barato primero)  (3 puertas ★)
        |                        |                        |
        v                        v                        v
   1 Brief ★ --> 2 Lugar --> 3 Cámara --> 4 Blocking ★ --> ... --> 11 Entrega ★
```

Dos palabras que verás mucho. **Escena**: la carpeta `scenes/<slug>/` donde vive todo un vídeo (`<slug>` es su nombre
corto, por ejemplo `paris-after-collapse`). **Parche**: un cambio pequeño y concreto a la escena («exposición de 0,85 a 0,7»).

---

## 1. Cómo pedir un vídeo

Necesitas dos cosas.

**a) Un texto** que diga qué pasa, dónde y con qué tono. Ejemplo:

> «Un bucle de 15 s de París justo después del colapso: la torre Eiffel contra el humo, un apagón que cierra sobre
> ella, una explosión a la derecha y un bombardero que cruza delante. Tono: noche, noir, pixel art.»

**b) Tres siluetas**: tres imágenes en blanco y negro puro, una por cada momento clave del vídeo. Negro = la forma que
debe reconocerse; blanco = todo lo demás. Sin las tres, el agente no crea la escena y te las pide.

```
 silueta 1 (2,5 s)     silueta 2 (8,6 s)     silueta 3 (12,4 s)
 la torre entera       la explosión abre     el bombardero cruza
 contra el humo        un hueco a la derecha delante de la torre
```

- Cómo dibujarlas, el formato 9:16 y dónde caen en el tiempo (al menos 2 s entre ellas, y entre 1 s y 14 s del bucle):
  [`docs/GUIA_SILUETAS.md`](GUIA_SILUETAS.md). No se repite aquí.
- Si tus dibujos son fotos o JPG, la herramienta `python -m src.keys_prep dibujo1.jpg dibujo2.png dibujo3.png --out keys/`
  los prepara (está descrita en esa guía).
- Si no das los tiempos, el agente propone unos y los justifica.

Qué hace el agente con eso (comando `new`, existe hoy):

```
python -m src.cli new mi-escena --keys k1.png,k2.png,k3.png --times 2.5,8.6,12.4 --place "Lugar" --brief "tu texto" --mood grey_vigil
```

Crea la carpeta `scenes/<slug>/` (aquí `mi-escena`) con `scene.json` (la escena como datos) y `brief.md` (el cuaderno de decisiones,
con las que quedan pendientes). Antes de elegir región, look o landmark consulta el catálogo
(`python -m src.cli catalog --for "tu texto"`), que lista lo que ya existe en `presets/`.

**El tono (mood).** Un *mood* es un paquete ya preparado que fija de golpe el color, la atmósfera, cuánta ruina tiene
la ciudad, el movimiento de cámara, las capas de detalle por planos y unos sucesos. Hay nueve, y `python -m src.cli mood --list`
los describe:

| Mood | Cómo suena |
| --- | --- |
| `amber_exodus` | atardecer ámbar entre polvo pálido; una fachada cede |
| `ash_requiem` | mediodía gris bajo ceniza que cae; bloques quemados y un descenso lento hacia los fuegos |
| `blue_blackout` | noche azul en una ciudad de cascarones; un distrito pierde la luz |
| `fever_haze` | bruma de fiebre sobre un centro arrasado; de una vista alta a la calle |
| `grey_vigil` | amanecer gris con niebla fría; la ciudad casi entera, gente en una plaza, una sirena lejos |
| `oil_pall_sky` | techo de petróleo negro sobre torres esqueléticas; la cámara sube y muestra hasta dónde llegan los fuegos |
| `rain_wake` | lluvia sobre escombros mojados, reflejos largos, una cola esperando |
| `salt_silence` | bruma de sal sobre una llanura arrasada; un paseo lejos y un giro lento |
| `snow_ash_still` | nieve sucia sobre una calle bombardeada; un retroceso hasta que toda la calle queda pequeña |

Se pide al crear la escena (`cli new … --mood <nombre>`) o después (`python -m src.cli mood <slug> <nombre>`, que da un
parche como cualquier otro cambio, ver sección 3). Si no dices ninguno, el agente propone el que más se acerca a tu
texto. Ojo con una limitación conocida: el color de algunos moods (por ejemplo el azul de `blue_blackout`) todavía puede
salir más cálido de lo que promete.

**Qué esperar al final de la petición:** una pregunta corta del agente sobre el brief (puerta 1, abajo).

---

## 2. Las 11 etapas y las 3 puertas ★

Regla general: lo barato va primero. El agente enseña bocetos en arcilla (gris, sin luces) antes de renderizar de
verdad, y el render completo solo ocurre en la etapa 10. Si algo falla, corrige con un número máximo de intentos; no
se queda dando vueltas sin fin.

| # | Etapa | Qué hace | Lo ves tú |
| --- | --- | --- | --- |
| 1 | Brief ★ | Valida las siluetas, geocodifica el lugar, escribe `scene.json` y `brief.md` | Sí (puerta) |
| 2 | Lugar | Descarga los edificios de OpenStreetMap y el relieve; elige landmark | No |
| 3 | Cámara | **Ajusta la cámara a tus siluetas** (`key-fit`), prueba encuadres en arcilla y un playblast (el vídeo entero en gris y pequeño) | Un playblast |
| 4 | Blocking ★ | Comprueba que cada silueta se lee en su momento | Sí (puerta) |
| 5 | Capas | Pone humo, fuego, multitudes, aviones, lluvia... y los detalles por planos, sin solapes y en cuadro | No |
| 6 | Timeline | Coloca los eventos en el tiempo (apagón, explosión, pasada) | No |
| 7 | Look | Ajusta luz, color y pixel art | No |
| 8 | Texto | Coloca la frase y sus traducciones en las zonas seguras | No |
| 9 | Sonido | Mide volumen y empalme del audio sintético | No |
| 10 | Render | Genera todos los frames (450 por bucle de 15 s) | No |
| 11 | Entrega ★ | Codifica para Instagram, verifica el archivo y guarda una versión | Sí (puerta) |

Las etapas 6 a 9 se pueden repasar en el orden que convenga; las puertas, no se saltan.

### Puerta 1 (etapa 1): el brief

El agente te enseña el `brief.md` y te hace **una sola pregunta**.

- **Qué mirar:** que el lugar sea el que querías, que el tono y el texto previsto sean los tuyos, y los `t_s` (segundo)
  de cada silueta.
- **Qué responder:** «vale», o lo que cambiarías («pon la explosión antes», «quiero Lisboa y no Madrid»).

### Puerta 2 (etapa 4): el blocking

Aquí se comprueba lo que más importa: que **en los tres instantes el espectador lea tu silueta**. La medida se llama
IoU (cuánto se solapa lo que se ve con tu dibujo, de 0 a 1); hace falta **0,6 o más** en el frame de cada key.

```
 tu silueta     lo que se ve (arcilla)    máscara medida     IoU
   [##]              [#.]                    [##]          0,71  -> pasa
```

- **Qué mirar:** la hoja de siluetas (tu dibujo, la máscara medida y el IoU, lado a lado) y 2 o 3 encuadres
  propuestos.
- **Qué responder:** cuál de los encuadres prefieres. Si una silueta no sale ni tras 3 intentos, el agente te explica
  qué pide tu dibujo que la escena no puede dar, y decides si cambiarlo.

### Qué es `key-fit`: tus siluetas mandan sobre la cámara

Entre el lugar y el blocking, el agente lanza `python -m src.cli key-fit` (en `cli run` es el paso de ajuste por
defecto). No se limita a girar la cámara: **corta cada una de tus tres siluetas en manchas, decide qué elemento de la
biblioteca dibuja cada mancha** (el landmark, una multitud, una columna de humo, un avión...) y **busca la cámara y la
colocación** de esos elementos en el segundo exacto de cada key para que lo que se ve cubra tu negro. Lo que ves tú:

- un **informe** con el IoU de cada key antes y después (por ejemplo, en el piloto con siluetas provisionales el IoU medio
  subió de 0,503 a 0,647 con `key-fit`; con el ajuste solo de cámara llegó a 0,572);
- **hasta tres encuadres distintos** para elegir en la puerta 2;
- un **parche** que se aplica con `apply` como cualquier otro cambio, con su coste antes (sección 3).

Si la GPU está ocupada, `key-fit` no corre y el agente lo repite luego o recurre a `camera-fit` (solo cámara, más
tosco). La medida de `key-fit` es sobre arcilla y es la más optimista; la que vale es la de `evaluate` sobre el vídeo
final.

**«No alcanzable».** Si una key no llega a 0,6, el informe no dice solo «mal»: marca esa key como **no alcanzable** y
explica por qué (qué manchas de tu dibujo no cubre la escena, cuánto dibuja la escena fuera de tu negro) y cuál es la
alternativa más cercana: otro landmark, añadir un elemento en ese punto o **otra silueta**. Significa «con estos
elementos no se puede dibujar eso», no «el sistema falló». Qué formas se alcanzan y cuáles no, y cómo leer el informe,
en [`docs/GUIA_SILUETAS.md`](GUIA_SILUETAS.md). Tú decides: simplificar el dibujo, cambiar el landmark o seguir con ese
aviso.

**Aviso de siluetas provisionales.** Si aún no tienes tus siluetas definitivas, el agente puede crear la escena con
unas provisionales y lo escribe como `PROVISIONAL` en `brief.md`. Entonces `cli run` pasa solo a `--key-gate warn`: en
vez de parar en la puerta de las siluetas, **sigue y deja el IoU bajo como aviso**. Sirve para ver cómo sale el resto del
vídeo (luz, capas, planos); **no es una entrega válida**. Con tus siluetas reales, la puerta vuelve a parar si no
llegan a 0,6 (`--key-gate error`, el valor por defecto; `off` la ignora del todo y solo lo usa el agente si se lo pides).

### Planos: el detalle que no pides cuadro a cuadro

El agente no coloca a mano cada escombro. La escena se compone **por planos de profundidad**: primerísimo plano
(escombros, cristales, objetos personales), primer plano (la calle: vehículos, barricadas, farolas, personas sueltas),
plano medio (masas, colas, hogueras), fondo (el skyline roto, humo), horizonte (brillo, bandadas, sirenas) y atmósfera
(niebla, ceniza, lluvia). Cada plano lleva una receta; el mood ya puso una por plano. Lo que ves tú: más detalle en cada
capa de profundidad sin pedirlo, y dos escenas distintas no se parecen (`evaluate` mide la distancia con tus escenas
anteriores y avisa si dos son demasiado parecidas). Cuántas piezas hay y qué hace cada plano: `docs/BIBLIOTECA.md` y
`docs/PLANOS.md`. Para cambiar la densidad, pídelo en lenguaje natural («más escombros en primer plano»): es un parche.

### Puerta 3 (etapa 11): la entrega

- **Qué mirar:** la hoja de contacto (16 miniaturas a lo largo del vídeo, con tus tres siluetas al lado), el preview
  y la lista de **hallazgos abiertos** (cosas que el agente midió y no pudo resolver, con su gravedad).
- **Qué responder:** «publícalo», o un cambio en lenguaje natural (sección 3). Ningún hallazgo de gravedad alta debe
  quedar sin explicar.

**Etapas que no ves pero conviene conocer:**

- *Capas* (5): una capa es una pieza reutilizable de la escena (fuego, humo, multitud...). El agente mira qué hay
  en el catálogo antes de crear nada.
- *Sonido* (9): todo el audio se sintetiza (sin música ni sonidos generados por IA). Objetivo: -16 LUFS (volumen medio
  estándar de las plataformas), sin clics al volver a empezar el bucle.
- *Render* (10): es lo caro (GPU, unos minutos). El agente avisa antes de lanzarlo.

---

## 3. Cómo pedir cambios

Escribe el cambio como se lo dirías a una persona. El agente hace tres pasos:

```
 tu frase  -->  parche (un JSON pequeño)  -->  plan-change  -->  tú ves el coste  -->  apply
                                              (no toca nada)                        (escribe el cambio)
```

1. Traduce tu frase a un **parche** (un cambio mínimo sobre `scene.json`).
2. `python -m src.cli plan-change <slug> parche.json`: dice qué etapas hay que rehacer, cuántos frames y cuánto tarda,
   **sin tocar la escena**.
3. Si te parece bien, `python -m src.cli apply <slug> parche.json`: lo escribe, comprueba que la escena sigue siendo
   válida y lo anota en `brief.md`. Si no valida, lo rechaza y la escena queda intacta.
4. Rehace solo lo necesario y te enseña el resultado.

Regla práctica de coste, de más barato a más caro: **texto < look < cámara o eventos**. Los tiempos de abajo son los
que calculó `plan-change` sobre París en el PC de desarrollo; son orientativos, y mejoran con la práctica porque el
sistema recuerda cuánto tardó la última vez.

### Ejemplo A: cambio de look («más oscuro y menos saturado»)

El agente propone `{"grading": {"exposure": 0.7, "saturation": 0.95}}` (en París están en 0,85 y 1,15).

```
 plan-change:  post 450 frames (~200 s) + loops 1350 (~200 s) + encode (~60 s)
               = rehace 1800 frames, ~8 min. NO vuelve a la GPU: reutiliza los datos ya renderizados.
```

### Ejemplo B: cambio de texto («cambia la primera frase»)

`{"text": {"line1": {"text": "EL ORDEN SE DERRUMBA."}}}` sustituye «SOCIETY IS COLLAPSING.» en la línea 1.

```
 plan-change:  loops 1350 frames (~200 s) + encode (~60 s) = ~4,5 min. Ni render ni look.
```

En París el texto sale en tres bucles de 15 s (inglés, español, francés), una lengua por bucle con la imagen
idéntica; por eso son 1350 frames y no 450. Las traducciones viven en `scenes/paris-after-collapse/translations.json`.

### Ejemplo C: cambio de cámara («acerca la cámara»)

`{"camera": {"vfov_deg": 26}}`: el ángulo de visión baja de 30 a 26 grados, así que la torre se ve más grande.

```
 plan-change:  render 450 (~110 s) + post 450 (~200 s) + loops 1350 (~200 s) + audio + encode
               = 2250 frames, ~10 min. Hay que volver a la GPU.
```

La cámara es una restricción de las siluetas: tras cambiarla, el agente vuelve a medir el IoU (`evaluate`) y te avisa
si alguna silueta deja de leerse.

### Ejemplo D: cambio de timeline («que la bengala salga antes»)

La bengala (`flare`) está en 3,0 s. El agente cambia su `t_s` a 2,0. Ojo, la lista de eventos se sustituye entera
(es una regla del formato de parche), así que el agente reescribe toda la lista `timeline` con ese único cambio.

```
 plan-change:  render, post, loops, audio, encode = 2250 frames, ~10 min
```

Un evento mueve luz, humo y sonido a la vez, de ahí el coste. Si el evento forma parte de una silueta, está anclado
a ella (`{"event": "k2"}`) y mover la silueta lo mueve a él.

### Ejemplo E: cambio de tono («más como una vigilia gris»)

El agente propone el mood `grey_vigil` (`python -m src.cli mood <slug> grey_vigil`, que escribe el parche sin aplicarlo).
Cambia look, atmósfera, ruina, cámara, planos y sucesos a la vez, así que `plan-change` lo trata como un cambio de
cámara: render, post, loops, audio y encode. Si tus siluetas ya estaban ajustadas, el agente vuelve a lanzar `key-fit`
porque la cámara cambió.

### Pedirlo todo junto

Puedes encadenar: «más oscuro, acerca la cámara y que la bengala salga antes». El agente junta los parches y
`plan-change` calcula el coste del conjunto (cada etapa se rehace una sola vez, no una por cambio).

---

## 4. Dónde están las versiones y las hojas A/B

**Versiones.** `python -m src.cli run <slug> --until deliver` crea solo una versión inmutable cuando la entrega sale bien
(con `--no-version` no la crea; si ya existe una versión con exactamente las mismas claves de caché, tampoco duplica).
Las notas se escriben solas: qué etapas cambiaron de clave respecto a la versión anterior, cuántos hallazgos hay por
gravedad y, si se conoce, el último cambio aplicado (`apply`). También se puede crear a mano con
`python -m src.cli version <slug> --notes "qué cambió y por qué"`. La carpeta no se vuelve a modificar y `run`
nunca borra ni sobrescribe otras versiones:

```
scenes/<slug>/versions/v001/
    resolved.json     la escena completa tal como se renderizó
    version.json      claves de caché y el commit del código usado
    notes.md          notas: qué cambió y por qué
    evaluation.json   copia de la evaluación de esa entrega (la añade `run`)
    <nombre>_contact_sheet.png   <nombre>_preview.mp4   (copias de lo entregado)
```

Los números suben solos: v001, v002... Las versiones además protegen su caché: `python -m src.cli clean <slug> --dry-run`
enseña qué se podría borrar sin tocar lo que usa una versión (y es de donde salen los frames de la «A» de las hojas A/B).

**Listar y comparar.** `python -m src.cli versions <slug>` lista cada versión con fecha, notas, clave de postproceso y
resumen de hallazgos. `python -m src.cli versions <slug> --compare v001 v002` compara dos cualesquiera (recuentos, IoU de
cada key, movimiento y la hoja A/B; `--no-sheets` la omite y `--json` da la salida en JSON).

**Comparación y hojas A/B.** `python -m src.cli evaluate <slug>` compara el resultado actual con la versión anterior (la
última cuya clave de postproceso es distinta). Escribe `scenes/<slug>/evaluations/compare_v001_v002.json` e imprime un
resumen de 12 líneas como máximo: hallazgos por gravedad y por tipo, IoU de cada key, movimiento medio y del arranque,
qué mejoró y qué empeoró. La hoja A/B (`compare_v001_v002.png`, misma carpeta) enseña, lado a lado y con su diferencia,
los frames de las keys más tres repartidos por igual: la «A» es la versión anterior, la «B» la actual. Si la versión
anterior ya no tiene frames en disco (solo su manifiesto), lo dice y no genera la hoja; si falta su evaluación, compara
solo lo que haya. Un `evaluate --keys-only` no compara.

```
 +----------+----------+------+
 | v001     | actual   | dif. |   frame de la key 2 (8,6 s)
 +----------+----------+------+
```

Junto a ella, en la misma carpeta, está la **hoja de siluetas** (`<clave>_silhouettes.png`): tu dibujo, la máscara
medida y el IoU de cada key. El informe completo de hallazgos es el `.json` de ese mismo nombre.

Para ver qué cambió entre versiones sin abrir nada: `notes.md` de cada versión y la lista de cambios al final de
`brief.md` (cada `apply` añade una línea con el parche y las etapas rehechas).

---

## 5. Cómo entregar en Instagram

La etapa 11 la lanza el agente con `python -m src.cli deliver <slug>`. Genera, en `scenes/<slug>/output/`
(ejemplo real: `scenes/paris-after-collapse/output/paris_after_collapse.mp4`):

| Archivo | Para qué |
| --- | --- |
| `<nombre>.mp4` | El vídeo para subir: 1080x1920 (9:16), 30 fps, H.264 con audio AAC, 45 s (3 bucles de 15 s, uno por idioma) |
| `<nombre>_reel.mp4` | El mismo vídeo con un poco más de nitidez y bitrate; úsalo si subes un Reel |
| `<nombre>_cover.jpg` | La portada del Reel |
| `<nombre>_preview.mp4` | Versión ligera para revisar rápido (540x960) |
| `<nombre>_contact_sheet.png` | La hoja de contacto de la puerta 3 |
| `<nombre>_audio.wav` | El audio solo |
| `<nombre>_notext.mp4` | El vídeo sin texto, para quien quiera poner el suyo |
| `CREDITS.md` | Créditos obligatorios (ver abajo) |

Después de codificar, `verify` comprueba el archivo con ffprobe (una herramienta que lee las propiedades del vídeo)
contra el perfil `presets/deliver/ig_story_reel.json`: tamaño, fotogramas por segundo, códec, duración y audio. Si no
pasa, no se entrega. Los perfiles de otras plataformas están en `presets/deliver/` (TikTok, YouTube 16:9, GIF).

**Para subirlo tú:**

1. Pasa `<nombre>_reel.mp4` (o `<nombre>.mp4`) al móvil.
2. Instagram -> Nuevo -> Reel (o Historia) -> elige el archivo -> Portada: `<nombre>_cover.jpg`.
3. Si es una Historia, cada tramo de 15 s es un idioma: Instagram corta las Historias en esas costuras.
4. Pega el texto de `CREDITS.md` en la descripción: la atribución a OpenStreetMap (licencia ODbL) es **obligatoria**.
   El agente también incluye la fuente del relieve y las tipografías.
5. Si prefieres poner tu propia música, pídele al agente la variante sin música (solo efectos); está prevista en la etapa 9,
   pero no he podido comprobar que `deliver` la exporte hoy como archivo aparte.

**Zonas de interfaz.** Instagram tapa con botones la parte de abajo y la esquina derecha. Las máscaras
`presets/deliver/instagram_reels_mask.json` y `presets/deliver/instagram_stories_mask.json` dicen dónde, y
`evaluate` avisa si el texto o el foco caen debajo. El texto de París queda entre `safe_top` 250 y `safe_bottom` 1600 px.

---

## 6. Comandos: qué existe hoy

Todos se lanzan con `python -m src.cli ...`; el agente los usa por ti. Si omites `<slug>`, usa la variable `$SCENE`
y, si no existe, `paris-after-collapse`. La lista sale de la ayuda del propio programa (`--help`, 25 de octubre de 2026); cada
comando tiene la suya.

| Comando | Para qué | GPU |
| --- | --- | --- |
| `new` | Crear una escena desde un texto, un lugar y tres siluetas (`--mood`, `--landmark`, `--look`, `--region`, `--no-layout`) | No (red) |
| `fetch` | Descargar OSM y precargar el relieve del lugar (se salta lo que ya está; `--force` lo repite) | No (red) |
| `layout` | Rellenar los bloques de las capas desde el lugar, la cámara y el landmark; devuelve un parche (`--write` lo aplica, `--refine` corrige capas que tapan foco o texto) | No (`--refine --render` sí) |
| `key-fit` | Ajustar cámara y elementos a las tres siluetas; informe con «no alcanzable» (`--n 3`, `--dry`, `--write`) | Sí (no con `--dry`) |
| `camera-fit` | Ajuste solo de cámara, el método anterior (`--n`, `--render`); se conserva por compatibilidad y para cuando la GPU está ocupada | No (`--render` sí) |
| `mood` | Aplicar un tono (look, atmósfera, ruina, cámara, planos, sucesos) como un parche; `--list` los muestra | No |
| `planes` | Enseñar cómo se expanden los planos en detalles (el motor ya lo hace solo); `--write` lo aplica | No |
| `catalog` | Consultar lo que hay en la biblioteca (`--for "texto"`, `--kind`) | No |
| `status`, `validate`, `catalogue` | Qué está caducado; comprobar escena y siluetas; módulos y capas del motor | No |
| `frame`, `playblast` | Un frame suelto o el vídeo en arcilla (baratos) | Sí |
| `playblast-eval` | Medir el playblast antes de renderizar (movimiento, tramos muertos, costura, IoU de las keys) | No |
| `plan-change`, `apply` | Estimar y aplicar un cambio | No |
| `evaluate` | Hallazgos, hoja de siluetas y, si hay versión anterior, comparación y hoja A/B; mide también la distancia con otras escenas | No |
| `run` | Encadenar las etapas (`--until <etapa>`), parando en la primera puerta que falla. `--fit key\|camera\|none` elige el ajuste, `--key-gate error\|warn\|off` la puerta de siluetas; un render de más de 30 frames exige `--allow-full`; al entregar crea una versión (`--no-version` lo evita) | Sí |
| `render`, `post`, `deliver` | Render, postproceso, entrega | `render` sí |
| `version`, `versions`, `clean` | Versión manual; listar versiones o `--compare vA vB`; limpieza de cachés | No |

Detalle técnico de cada uno: el docstring de `src/cli.py` y `CLAUDE.md`.
