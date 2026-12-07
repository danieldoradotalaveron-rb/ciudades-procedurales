# Huecos de la biblioteca (prueba a ciegas, 25 oct)

La prueba a ciegas (`docs/PRUEBA_CIEGA.md`) mostró formas que **ningún generador actual puede expresar**. Aquí se listan,
sin crear código: cada hueco dice qué falta, qué necesitaría el generador, un conjunto de parámetros propuesto y tres
presets que debería poder servir (regla de los 3 presets: un generador nuevo no se escribe para un solo lugar).
Mientras no existan, `cli catalog --for` cae a la familia más cercana por sinónimos (`presets/catalog_synonyms.json`) y lo
dice en la salida; es una aproximación, no una solución.

Los generadores actuales de landmark (`presets/landmarks/<familia>/`): `bridge`, `dome`, `fountain`, `lattice_tower`,
`spire_cluster`.

## 1. Pagoda (cubiertas escalonadas)

- **Forma que falta:** torre de N pisos con cubiertas voladas (aleros) que se estrechan hacia arriba, remate en mástil.
  `spire_cluster` solo hace torres escalonadas de muro recto; `dome` no tiene pisos.
- **Qué necesitaría:** una primitiva `tiered_roof` (pirámide truncada con alero y borde curvado opcional) y un generador
  `tiered_tower` que apile `tiers` (cuerpo + `tiered_roof`) con una ley de reducción por piso.
- **Parámetros propuestos:** `tiers` (3–13), `base_width_m`, `taper` (factor por piso, 0,75–0,92), `eave_overhang_m`,
  `eave_curve` (0 recto – 1 curvado), `storey_height_m`, `finial_height_m`, `roof_material`, `plan` (`square`|`octagon`).
- **Tres presets que debe servir:** pagoda de cinco pisos de planta cuadrada y aleros rectos; pagoda de nueve pisos de planta
  octogonal con aleros curvos; torre de templo de tres cubiertas con remate alto.

## 2. Estupa

- **Forma que falta:** cúpula maciza hemisférica sobre terrazas, con un `harmika` (caja) y una aguja de discos o un mástil.
  `dome` hace cúpulas sobre tambor o cubo, pero no terrazas ni agujas de discos.
- **Qué necesitaría:** reutilizar la cúpula de `dome` más una primitiva `stacked_discs` (discos decrecientes) y un
  `terrace_base` (1–3 plintos escalonados, opcionalmente con 4 ojos o nichos como textura).
- **Parámetros propuestos:** `dome_radius_m`, `dome_flatness` (0,6–1), `terraces` (1–3), `terrace_step_m`, `harmika_size_m`,
  `spire_discs` (0–13), `spire_height_m`, `plan` (`circle`|`square_mandala`), `finish` (`whitewash`|`gilded`|`brick`).
- **Tres presets que debe servir:** estupa blanca de cúpula baja con ojos y aguja dorada; estupa de ladrillo con tres
  terrazas y pináculo corto; stupa-relicario dorada de aguja alta y plinto cuadrado.

## 3. Mezquita con minaretes (cuerpo + torres)

- **Forma que falta:** un **landmark compuesto**: cuerpo principal (sala de oración con cúpula central y semicúpulas) más
  1–6 torres delgadas en las esquinas o en el eje. Hoy solo se puede elegir `dome` **o** torres, no ambos acoplados.
- **Qué necesitaría:** un generador `composite` que acepte una lista de partes (`body` = preset de `dome`; `towers[]` =
  preset de torre delgada) con reglas de colocación relativas al cuerpo (`corner`, `axis_front`, `flank`) y alturas
  como proporción de la cúpula. Más una torre delgada con balcón (`minaret_shaft`: fuste cilíndrico u octogonal, 1–3
  balcones, remate cónico o de bulbo).
- **Parámetros propuestos:** `body` (preset), `towers` (número 1–6), `tower_layout` (`corners`|`axis`|`flanks`),
  `tower_height_ratio` (1,2–3,0 de la altura del cuerpo), `shaft_radius_m`, `balconies` (0–3), `cap` (`cone`|`bulb`|`flat`),
  `courtyard` (bool: patio con arcadas).
- **Tres presets que debe servir:** mezquita de cúpula central y cuatro minaretes de esquina; mezquita de un solo minarete
  en el eje de la fachada; complejo con seis minaretes, cúpula principal y semicúpulas.

## 4. Estatua sobre pedestal

- **Forma que falta:** figura de proporciones humanas (brazos abiertos, de pie, sentada o a caballo) sobre un pedestal alto,
  a veces sobre una colina. Hoy solo hay `fountain` con obelisco o surtidores; ninguna figura.
- **Qué necesitaría:** un kit `statue_on_plinth`: pedestal escalonado (reusa la base de `fountain`), figura a partir de un
  perfil de silueta (lista de radios por altura, sin malla escultórica) y una opción `hilltop` que eleva la base con el
  terreno. La silueta importa más que el detalle: se lee a 3 px por mancha.
- **Parámetros propuestos:** `plinth_height_m`, `plinth_steps`, `figure_height_m`, `pose` (`standing`|`arms_wide`|`seated`|
  `equestrian`), `figure_profile` (lista de [altura, semiancho]), `arm_span_m`, `material`, `hilltop` (bool).
- **Tres presets que debe servir:** figura de brazos abiertos sobre pedestal alto en una cima; estatua ecuestre sobre
  pedestal bajo en una plaza; figura de pie con antorcha sobre pedestal escalonado en un puerto.

## 5. Otros huecos que apareció en la prueba

- **Rascacielos agrupados** de silueta distinta (hoy `supertall_*` en `spire_cluster`): un `tower_cluster` con `count` y
  alturas dispersas, servido por presets de grupo de 3, 5 y 8 torres.
- **Teleférico/funicular:** necesita una capa de cables más que un landmark; hueco de capa, no de generador.
- **Monumento sobre colina:** lo cubre `hilltop` del hueco 4 y de `composite` (hueco 3).

## 6. Hueco de perfiles de región

Las 10 ciudades de la prueba salieron **sin preset de región** (fachadas, alturas y farolas genéricas): `presets/regions/`
solo tiene 6. Cada ciudad nueva con perfil propio exige citar fuentes (`region.schema.json`), así que no se puede generar
en masa. Solución genérica entregada como dato: `presets/regions/generic.json` (valida contra el esquema; todos los
valores son `production_convention`, neutros). `cli new` lo aplica **solo cuando no se pasa `--region`** y el archivo
existe; si se borra el archivo, `cli new` se comporta como antes. Un perfil regional real sigue ganando: se pasa con
`--region`.
