# Planos de profundidad

Para quién: los agentes creadores, que componen una escena por planos en lugar de escribir coordenadas, y el dueño del proyecto, que quiere saber qué garantiza el sistema y qué no. Lo que sigue se ha comprobado ejecutando `src/planes_lib/` y `expand_planes`, y leyendo `src/core/placement.py` y `src/architecture/instancer.py`. La biblioteca de piezas está en `docs/BIBLIOTECA.md`.

## 1. El modelo

Una escena se diseña en cinco bandas de profundidad más la atmósfera. La profundidad se mide **en metros desde la cámara, sobre el suelo visible** (distancia horizontal al punto de cámara en t = 0). Las alturas en píxeles de la tabla son para una persona de 1,7 m con vfov de 30 grados y 960 px de arte de alto.

| Plano en `scene.json` | Id corto | Banda por defecto (m) | Qué vive ahí | Qué se lee a esa distancia |
| --- | --- | --- | --- | --- |
| `extreme_foreground` | xfg | 2 a 40 | escombro, cristales, objetos personales, cables, charcos | todo, incluso un charco; una persona mide más de 75 px |
| `foreground` | fg | 40 a 250 | calle: vehículos, barricadas, farolas, árboles, personas sueltas | una persona mide de 12 a 76 px: personas, coches, mobiliario |
| `midground` | mid | 250 a 900 | masas, colas, hogueras, bloques derrumbados | una persona mide de 3 a 12 px: la masa y los volúmenes, el individuo solo en el borde cercano |
| `background` | bg | 900 a 3000 | skyline roto, arboledas, humo de fondo | una persona mide menos de 3 px (un punto): solo volúmenes grandes y columnas de humo |
| `far` | far | 3000 a 14000 | brillo del horizonte, bandadas, sirenas, apagones | luz, color y eventos |
| `atmosphere` | atmósfera | sin banda (pila por profundidad pendiente) | niebla, polvo, ceniza, lluvia, bruma | el aire entre planos |

La banda de un plano se puede cambiar con `depth_m: [d0, d1]`. Los nombres de plano distintos de estos seis exigen `depth_m` (si no, `expand_planes` lanza `unknown plane`).

Cada plano admite:
- `recipe`: nombre de un archivo de `presets/planes/` **sin prefijo** (`fg_street_after`, no `planes/fg_street_after`; el borrador antiguo de `AGENTE_C.md` lo escribía con prefijo y no funciona). En el plano `atmosphere`, nombre de un archivo de `presets/atmospheres/`.
- `density` de 0 a 1: multiplica los recuentos tras el sorteo aleatorio. Con la misma semilla, más densidad nunca da menos de nada. Los eventos no se escalan.
- `seed`: variedad. La misma receta con otra semilla da otras formas, otros recuentos y otras posiciones.
- `depth_m`: la banda.
- `details`: grupos extra que se suman a los de la receta.

## 2. Qué es una receta

Un archivo de `presets/planes/` (formato completo en `presets/planes/README.md`) con: `details` (grupos de generadores con `count`, `on`, `scale`, `spacing_m`), `people` (tipo, preset, parches), `events` (receta de evento y `t_frac`), `layers` (por ejemplo `dust_motes`), y las sugerencias `pair_atmosphere` y `pair_look`. Cada hoja numérica puede ser un rango `{"range": [lo, hi]}` o una elección `{"choice": [...]}`, y `chance` hace opcional una entrada entera. Por eso dos semillas dan dos planos distintos con la misma receta.

Las 18 recetas (la línea de descripción de cada una está en su archivo y sale con `python -m src.planes_lib list`):

```names
planes: bg_broken_skyline, bg_dead_grove, bg_drifting_pall, far_birds_and_siren, far_blackout_horizon, far_horizon_glow, fg_barricade_line, fg_burnt_avenue, fg_exodus_road, fg_street_after, mid_collapsed_block, mid_crowd_and_fires, mid_relief_queue, mid_vigil_square, xfg_cables_and_ash, xfg_rubble_and_glass, xfg_scattered_belongings, xfg_wet_street_wreckage
```

| Plano | Recetas |
| --- | --- |
| xfg | `xfg_rubble_and_glass`, `xfg_scattered_belongings`, `xfg_cables_and_ash`, `xfg_wet_street_wreckage` |
| fg | `fg_street_after`, `fg_barricade_line`, `fg_exodus_road`, `fg_burnt_avenue` |
| mid | `mid_crowd_and_fires`, `mid_collapsed_block`, `mid_vigil_square`, `mid_relief_queue` |
| bg | `bg_broken_skyline`, `bg_dead_grove`, `bg_drifting_pall` |
| far | `far_horizon_glow`, `far_birds_and_siren`, `far_blackout_horizon` |

## 3. Cómo se expande una receta

Hay dos expansores. Importa saber cuál usas.

**a) `src.planes_lib` (completo, el que debes usar hoy).** `expand_recipe(nombre, seed, density, depth_m, duration_s)` resuelve todos los rangos y elecciones con la semilla, aplica `chance` y `min_density`, recorta el `depth_m` de cada grupo dentro de la banda del plano, añade a cada grupo una `seed` propia (dos escenas nunca comparten formas) y devuelve:

```
{"name", "plane", "depth_m", "seed", "density",
 "details": {"groups": [...]},      # lo que consume el instanciador
 "people": [...], "events": [...],  # con t_s si das duration_s
 "pair_atmosphere": "...", "pair_look": "...", "layers": {...}, "pending": [...]}
```

Línea de comandos: `python -m src.planes_lib list [--plane fg]`, `show NOMBRE`, `expand NOMBRE --seed N --density D --duration-s S`.

**b) `src/scene/resolve.py::expand_planes` (motor, A11).** Se ejecuta dentro de `resolve` y por tanto en `cli validate` y en el render. Desde el commit 79f94e3 expande cada receta con `src.planes_lib.expand_recipe` (comprobado leyendo el código y resolviendo una escena con `mid_collapsed_block`). Hace:
- banda de profundidad por plano, `density`, `seed` por plano (más 7919 veces la semilla de la escena), `plane` en cada grupo, y resuelve `{"range"}`, `{"choice"}`, `chance`, `min_density` y `count: [min, max]` con sorteo sembrado;
- fusiona `layers` de la receta y, como valores por defecto **por debajo** de `extends` y de los bloques de la escena, el `now` de la atmósfera emparejada y el look de `pair_look`. Una entrada `planes.atmosphere` con `recipe` gana sobre el emparejamiento de las recetas;
- deja `people` y `events` de las recetas en las claves `plane_people` y `plane_events` de la escena resuelta; ningún módulo del motor las consume todavía, así que los eventos hay que anclarlos con `src.events_lib.expand` (o con `cli mood`).

**No hace** (comprobado):
- cada entrada de `planes` debe ser un dict: `{"recipe": "mid_collapsed_block"}`. Un nombre suelto (`"midground": "mid_collapsed_block"`) falla con `AttributeError` en `resolve`;
- no lee `stack` de la atmósfera (A13), solo `now`;
- respeta el `depth_m` propio de un grupo en lugar de recortarlo a la banda.

Como ayuda, `python -m src.planes_lib expand NOMBRE --seed N --density D --duration-s S` muestra los grupos concretos de una receta y sirve de alternativa para pegarlos a mano en `details.groups`. Para elegir un mood completo con una receta por plano, `python -m src.cli mood --list` y `cli mood <slug> <nombre>` escriben las entradas de `planes` ya con la forma correcta.

## 4. Cómo un plano no tapa el foco ni las keys

Verificado en el código, con el resultado distinto de lo que prometía el diseño inicial.

**Lo que sí está garantizado** (`src/core/placement.py::scatter`, que usa el instanciador para cada grupo):
- *Franja de profundidad.* Solo se eligen puntos de suelo cuya distancia horizontal a la cámara cae en `[d0, d1]`.
- *Suelo visible.* Solo puntos que proyectan dentro de la ventana de pantalla `x` e `y` del grupo (por defecto todo el encuadre) y delante de la cámara.
- *Fuera de edificios y del agua.* Los puntos bajo la huella de un edificio, o en agua, se descartan.
- *Terreno.* El tipo `on` filtra (`road`, `open`, `lawn`, `any`).
- *Landmarks.* `clear_landmark_m` (25 m por defecto) deja libre un círculo alrededor de cada landmark con posición `x`/`y`.
- *Separación y determinismo.* `spacing_m` evita solapes entre instancias; todo sale de la semilla de la escena.
- *Presupuesto visual.* El instanciador descarta lo que mide menos de medio píxel de arte.

**Lo que NO está garantizado hoy:**
- El motor **no lee las keys ni el foco** al colocar un plano. Un plano `fg` puede poner un coche delante del landmark si el landmark queda fuera del círculo de 25 m o si no se declara en `landmarks` con posición.
- La cámara se evalúa solo en t = 0: si la cámara se mueve mucho (dolly, órbita), la banda de un plano se desplaza en pantalla.
- Con la cámara alta el suelo cercano no se ve y un grupo xfg puede no encontrar sitio (el instanciador avisa: `no visible ground in depth_m`).

**Qué hace el agente creador para proteger el foco:**
1. Sube `clear_landmark_m` en los grupos que caen cerca del hero (por ejemplo 60 a 120 m en fg).
2. Usa la ventana `x` e `y` (fracciones de pantalla, `[0.0, 1.0]`) para dejar libre la banda de pantalla donde están el hero y el bloque de texto; si hace falta, parte un grupo en dos ventanas.
3. Deja el xfg con densidad baja (0,3 a 0,6): es lo que más tapa.
4. Comprueba el resultado con `python -m src.cli playblast` y `python -m src.cli evaluate` (IoU de las tres siluetas, hallazgos de texto y foco). Si un plano tapa una key, baja su `density` o mueve su ventana, y vuelve a evaluar.
5. La futura `cli key-fit` usará las franjas de pantalla de las manchas de cada key para excluirlas; está en la línea de trabajo de silueta a blocking y no existe todavía.

## 5. Cómo se pide una escena por planos (para un agente)

1. Crea la escena: `python -m src.cli new "<prompt>" ...` y deja que `layout` y `fetch` llenen el lugar.
2. Elige el look y la atmósfera como pareja (tabla de `docs/BIBLIOTECA.md`, sección 1.4) y una receta por plano. Descubre: `python -m src.planes_lib list --plane fg`, `python -m src.planes_lib show fg_exodus_road`.
3. Previsualiza qué sale: `python -m src.planes_lib expand fg_exodus_road --seed 5 --density 0.8 --duration-s 10`.
4. Escribe el parche con el bloque `planes` y la pareja look/atmósfera, y aplícalo: `python -m src.cli apply <slug> parche.json` (se rechaza si no valida).
5. Para renderizar hoy, sustituye cada plano por los grupos expandidos (sección 6) en el mismo parche.
6. Comprueba: `python -m src.cli validate`, `playblast`, `evaluate`.

Reparto sugerido: xfg con 1 o 2 recetas de densidad 0,5 a 0,7; fg con la receta principal de la escena; mid con la masa o el hecho central; bg y far a densidad 1 (casi no cuestan y dan profundidad); atmósfera acorde al look.

## 6. Ejemplo trabajado y validado

Dos planos (xfg y fg) de la escena de éxodo, expandidos con `planes_lib` con semilla 5 y densidad 0,8:

```
python -m src.planes_lib expand xfg_scattered_belongings --seed 5 --density 0.8 --duration-s 10
python -m src.planes_lib expand fg_exodus_road          --seed 5 --density 0.8 --duration-s 10
```

La salida lleva `details.groups`; se pegan en la escena (aquí redondeado el `spacing_m` a una cifra y concatenados los 4 grupos). El resultado es el parche siguiente, que el test mezcla con la base de `docs/BIBLIOTECA.md` y valida:

```json validate-scene
{
 "extends": [
  "looks/grey-dawn"
 ],
 "seed": 5,
 "details": {
  "groups": [
   {
    "generator": "personal_objects",
    "preset": "mattress_camp",
    "on": "open",
    "scale": [
     0.9,
     1.2
    ],
    "spacing_m": 3.4,
    "seed": 1824002757,
    "count": 6,
    "depth_m": [
     2.0,
     40.0
    ],
    "plane": "extreme_foreground"
   },
   {
    "generator": "torn_banner",
    "preset": "street_banner",
    "on": "any",
    "scale": [
     0.8,
     1.1
    ],
    "spacing_m": 14.3,
    "seed": 1562673239,
    "count": 1,
    "depth_m": [
     2.0,
     40.0
    ],
    "plane": "extreme_foreground"
   },
   {
    "generator": "personal_objects",
    "preset": "scattered_carts",
    "on": "road",
    "scale": [
     0.9,
     1.2
    ],
    "spacing_m": 3.8,
    "seed": 2127064757,
    "count": 18,
    "depth_m": [
     40.0,
     250.0
    ],
    "plane": "foreground"
   },
   {
    "generator": "wrecked_vehicle",
    "preset": "bus_overturned",
    "on": "road",
    "scale": [
     1.0,
     1.0
    ],
    "spacing_m": 26.0,
    "seed": 1251898576,
    "count": 3,
    "depth_m": [
     40.0,
     250.0
    ],
    "plane": "foreground"
   }
  ]
 }
}
```

El motor lo entiende tal cual: cada grupo tiene `generator`, un `preset` concreto que existe en `presets/details/`, `count`, `depth_m` dentro de su banda y `seed`. El test además comprueba que cada grupo apunta a un generador y a un preset reales. Los bloques `people`, `events` y `layers` que devuelve la expansión no están en el parche: las personas esperan a un consumidor del motor (A15), los eventos se expanden aparte con `src.events_lib.expand` y las capas (`dust_motes`) se copian si la receta las trae. Estado de cada parte: `docs/BIBLIOTECA.md`, sección 5.

El bloque `planes` con el mismo resultado se ve en los cinco ejemplos de `docs/BIBLIOTECA.md`, sección 4; esos validan y, con el `expand_planes` de hoy (sección 3), también se resuelven sin errores.
