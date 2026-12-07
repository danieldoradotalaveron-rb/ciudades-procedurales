# Guía de siluetas clave

## Qué es una key
Una key es una imagen en blanco y negro puro que dice qué forma debe leerse en un momento del vídeo.
**Negro = la forma que debe reconocerse. Blanco = todo lo demás.** Entregas tres, una por momento clave.

```
 blanco (fondo)          negro = figura
 ..........              ..........
 ....##....              ....##....
 ...####...      ->      es lo que el espectador
 ..######..              debe leer
 ..######..
```

## Cómo dibujarla
- Forma grande, clara y cerrada; que se entienda de un vistazo, como un cartel.
- Trazo grueso y sin detalles finos: lo pequeño desaparece al reducir.
- Negro sobre blanco. Que la figura ocupe entre el 1 % y el 99 % de la imagen; en la práctica, entre un 10 % y un 60 %.
- Evita sombras, colores y degradados. Si dibujas en papel, usa rotulador negro y un folio blanco.

## Formato 9:16 (vertical)
La imagen final es 1080x1920. Si tu dibujo tiene otra proporción, la herramienta lo ajusta:
`pad` añade blanco a los lados o arriba y abajo (no pierdes nada); `crop` recorta del centro.

```
 horizontal (pad)         vertical 9:16
 +------------------+     +------+
 |      dibujo      | ->  |blanco|
 +------------------+     |dibujo|
                          |blanco|
                          +------+
```

## Dónde van en el tiempo
Las tres keys se reparten en el bucle con **al menos 2 s entre ellas** y **al menos 1 s lejos del principio y del final**
(el punto donde el bucle vuelve a empezar). Ejemplo con un bucle de 12 s:

```
 0s   1s            4s            8s            11s  12s
 |----|-------------|-------------|--------------|----|
      ^ k1          ^ k2          ^ k3
   (margen)                                    (margen)
```

## Cómo usar la herramienta
```
python -m src.keys_prep dibujo1.jpg dibujo2.png dibujo3.png --out keys/
```
Escribe `keys/k1.png`, `keys/k2.png` y `keys/k3.png`, en ese orden, e imprime un informe por imagen:
- `inverted=True`: la imagen salía mayormente negra y se invirtió (el negro debe ser la figura). Si no era lo que querías,
  repite con `--invert` para forzarlo o dibuja la figura en negro.
- `fit`: `pad` por defecto; usa `--fit crop` para recortar.
- `ERROR`: la key no cumple el contrato (por ejemplo, casi todo blanco o casi todo negro). Corrige el dibujo y repite.

Las fotos con sombras o papel arrugado pueden dar manchas: revisa siempre los PNG resultantes antes de entregarlos.

## Qué hace el sistema con tus siluetas (`key-fit`)

Tus tres siluetas **mandan sobre la cámara y sobre lo que aparece en cada momento**. Después de crear la escena, el
paso `python -m src.cli key-fit <slug>` (el agente lo lanza por ti; `cli run` lo hace solo) hace esto con cada key:

1. **La corta en manchas**: cada trozo negro separado es una mancha. Las torres que salen de una masa baja se cuentan
   aparte (solo se separan si asoman por encima de la masa).
2. **Pone nombre a cada mancha por su forma y su sitio**: torre o columna, masa baja y ancha, grupo de torres sobre una
   masa, columna de humo en el cielo, banda del horizonte, anillo o hueco, o puntos sueltos. También mira si toca el suelo,
   el horizonte y el bloque de texto.
3. **Decide qué la dibuja**: la torre más parecida al landmark de la escena es *el landmark*; el resto se asigna al
   elemento de la biblioteca cuya forma encaja (un grupo de personas, un escombro, una columna de humo, un avión o una
   bandada), mirando también las palabras de tu texto.
4. **Prueba cámaras y colocaciones en arcilla** (gris, sin luces) hasta que lo que se ve cubre tu negro, y devuelve un
   parche con la cámara y los elementos colocados en el segundo de esa key.

El resultado es un informe con el solape (IoU) de cada key y un parche que el agente te enseña antes de aplicarlo. Con
`--n 3` te ofrece tres encuadres distintos. Si la GPU está ocupada, el agente lo repite más tarde o usa `cli camera-fit`, la versión
solo de cámara.

Un dato de transparencia: el IoU que dice `key-fit` se mide sobre la arcilla y es más optimista que el que mide
`evaluate` sobre los frames finales (en un ensayo, 0,73 frente a 0,38). Manda el segundo; el agente comprueba los tres
frames de las keys antes de darte nada por bueno.

## Qué hace alcanzable una silueta

**Alcanzable** quiere decir que existe una cámara y una colocación de elementos de la biblioteca cuyo dibujo en arcilla
cubre tu negro al menos en un 60 % (IoU 0,6). Funcionan bien:

- **Formas sólidas y claras que coinciden con un landmark o con un elemento de la biblioteca.** Una torre, una cúpula, un
  puente o un grupo de agujas, de proporción parecida a alguno de los 43 landmarks (`docs/BIBLIOTECA.md`). Una masa baja y
  ancha al pie (la ciudad, una multitud, un campo de escombros). Una columna de humo que sube. Una forma plana y sólida en
  el cielo (un avión, una bandada).
- **Pocas formas por key**: el esquema que mejor funciona es héroe + masa baja + humo o cielo. Cada mancha extra necesita
  su propio elemento.
- **Tamaño grande**: lo que a un móvil le queda por debajo de unos 3 píxeles de arte desaparece. Un trazo de un par de
  píxeles no se dibuja ni se mide.

No se alcanzan, y conviene no pedirlas:

- **Formas finas que los edificios no pueden reproducir**: un skyline de decenas de edificios delgados dibujado en alzado
  (como los del pack de prueba) o un encaje de líneas. La ciudad que renderiza el motor
  son manzanas vistas desde una cámara elevada, no un contorno dibujado a mano; la cámara puede acercarse o girar, pero no
  copiar ese contorno. En el banco de pruebas con el pack de siluetas (`docs/SILUETAS_BENCH.md`, ajuste solo de cámara)
  ninguna de las 12 keys llegó a 0,6.
- **Una forma que ningún elemento de la biblioteca dibuja** (una estatua, una pagoda, una estupa, una mezquita con
  minaretes, un teleférico): es un hueco conocido, está en `docs/HUECOS_BIBLIOTECA.md`.

## Cómo leer el informe «no alcanzable»

Cuando una key se queda por debajo de 0,6, `key-fit` no se rinde en silencio: añade a esa key un bloque **no alcanzable**.
En la salida de texto sale así (los valores entre `< >` los pone el sistema):

```
[key-fit]   k3 t=<s>s IoU <antes> -> <después> (real <sin proxys>)  NO ALCANZABLE (best <mejor>); <sugerencia 1>; <sugerencia 2>
[key-fit]     weak blob: <forma> (<elemento>) matches only IoU <v>
```

y en `--json` trae, para esa key:

| Campo | Qué te dice |
| --- | --- |
| `best_iou` | lo mejor que se ha conseguido |
| `uncovered_blobs` | qué manchas de tu dibujo no quedan cubiertas (su forma, dónde están y qué elemento les tocaba) |
| `scene_draws_outside_key` | qué parte de lo que dibuja la escena cae en blanco de tu silueta, y en qué zona (arriba izquierda, centro...) |
| `key_not_covered` | qué parte de tu negro no se dibuja, y dónde |
| `nearest_alternative` | la cámara más cercana a lo que pides, con su IoU |
| `suggestions` | qué cambiar: otro landmark que encaja mejor, añadir un elemento donde está la mancha, o pedir otra silueta |

Qué hacer, por orden:

1. Si dice *«change the hero landmark»*, prueba con otro de los que nombra (el agente lo hace con `--landmark` o un parche).
2. Si dice *«add <elemento> where the <forma> is»*, el elemento existe en la biblioteca: el agente lo coloca en ese
   segundo y repite.
3. Si dice *«no library element explains the <forma>»* o que la escena dibuja fuera de tu negro una zona grande, **la
   silueta pide algo que la escena no puede dar**: simplifica el dibujo (menos formas, más gruesas, sin contornos finos) o
   pide otra. El agente te lo explicará con esa frase antes de gastar más intentos (máximo 3 vueltas por key).
4. Si quieres ver el resto del vídeo mientras decides, el agente puede marcar las keys como `PROVISIONAL` en `brief.md` y
   lanzar `cli run --key-gate warn`: la cadena sigue y el IoU bajo queda como aviso. Es para mirar, no para publicar.
