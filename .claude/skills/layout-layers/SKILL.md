---
name: layout-layers
description: Etapa 5 (capas). Decide qué capas, planos, detalles, personas y kits lleva la escena y dónde, con layout, recetas de plano y peticiones al solver; sin solapes, en cuadro y fuera del texto. Úsala al elegir qué lleva una escena y dónde.
---

# layout-layers: capas y planos (etapa 5)

## Qué hay
- **Capas del motor** (`src/layers/builtin.py`, `cli catalogue`): `fires`, `armour`, `crowds`, `drones`,
  `dieselpunk`, `hero_pass`, `weather`, `horizon`, `dressing`, `press`, `rave`, y las de biblioteca `details`,
  `people` y los plugin de `src/layers/library/` (`dust_motes` FX 100, `paper_drift` FX 101 hojas de papel al viento,
  `bird_flock` FX 102 bandada que gira o levanta el vuelo, `cable_sparks` FX 103–104 chispas de un cable caído: se
  emparejan con las recetas de evento `birds_takeoff` y `cable_spark`). Se activan en `scene.json::layers`
  (`["fires", {"use": "details"}, …]`) y solo se construyen con su bloque `scene.json::<nombre>`; si hay lista
  explícita, añade también el nombre. `people.groups` activa `people` aunque haya lista.
- **Planos** (`docs/PLANOS.md`): `scene.json::planes` con una receta por banda (`presets/planes`, 18) que el motor
  expande en detalles (41 presets), personas (36) y atmósfera. El mood ya puso una receta por plano. El catálogo los
  indexa: `cli catalog --for "<brief>" --kind detail|people|event|atmosphere|plane`. Todo el inventario con cifras
  comprobadas: `docs/BIBLIOTECA.md`; lo que falta: `docs/HUECOS_BIBLIOTECA.md`.
- **Kits** (`presets/kits`, 10): un grupo de `details` con `"generator": "kit:<kit>"` y su `preset`.
- **Daño** de la ciudad: `city_style.damage` (`presets/damage`, 8 niveles; el mood ya puso uno).
- **Tras `key-fit`:** su parche añade grupos `details.groups` con `at_s` para cubrir manchas de las keys; `layout` no
  escribe `details`. Si repites `layout --write` después, relee la escena y comprueba con `render --frames` que las keys siguen ≥ 0,6.
- Presupuesto: 192 luces puntuales y 4 spots en total (tabla «Light budget» de cada `INTEGRATION.md`).

## Procedimiento
**Nunca escribas coordenadas a mano.** Las posiciones salen del lugar, la cámara y el landmark, o de una petición
`{"place": {...}}` al solver.

1. `python -m src.cli catalog --for "<brief>"` para ver qué piezas encajan (capas, detalles, personas, planos).
   Si falta algo: skill `new-layer` (primero kits, efectos y tipos de evento; una capa nueva es el último recurso).
2. `python -m src.cli layout <slug> --write` ya corrió en `new-scene`. Repítelo tras cambiar la cámara. Rellena
   **todos** los bloques (también los de capas inactivas: ignóralos); lee los `skipped` y los «fuera de cuadro».
   `--refine --render` comprueba con arcilla (GPU) y corrige hasta 3 rondas.
3. Activa o quita capas con un parche sobre `layers`; empieza con pocas (cada una cuesta luces). Para situar algo,
   `{"place": {"band": "low", "on": "open", "dark": true, "far_from": {"fires": 80}}}`, nunca un `xy` copiado.
   Siempre `python -m src.cli plan-change <slug> patch.json` y después `apply`.
4. Planos: cambia recetas o `density` en `planes`; `python -m src.cli planes <slug> --out f.json` enseña en qué se
   expanden sin escribir nada (el motor ya expande las recetas solo; `--write` es el respaldo). Para cambiar el conjunto
   (daño, cámara, atmósfera y planos a la vez) `python -m src.cli mood <slug> <nombre> --out f.json`.
5. `python -m src.cli validate <slug>` y `python -m src.cli frame <slug> --stage blocking --frames F1,F2,F3,0,225`.
   Mira los PNG. Si algo queda mal, vuelve al paso 3 con otro criterio, no con coordenadas.

## Qué comprobar
- **En cuadro todo el bucle**: la cámara deriva; coloca con el extremo de la deriva, no con t = 0.
- **Fuera del texto** (`text.block_top`, `safe_*`) y de las zonas de interfaz de Instagram (`presets/deliver/*_mask.json`).
- **Nada tapa el héroe ni la silueta de una key**: un plano se evalúa solo en t = 0 (límite conocido), mira F1–F3.
- **Jerarquía de luz**: fuegos pequeños no compiten con el foco; proporción de oscuros ≥ 0,8.
- **Ids sin colisión** y **presupuesto** de luces si añades capas; **nada flotando** (el suelo es el renderizado).
- **Dos escenas no deben parecerse**: `cli evaluate --distinction` mide la distancia con las escenas anteriores.

## Cuándo pasar a la etapa 6 (`timeline-and-text`)
`validate` en verde, capas y planos en cuadro, fuera del texto y sin solapes en los frames de blocking, y el IoU de
las keys sigue ≥ 0,6 sobre frames finales (las capas no deben comerse la silueta). Decisiones en `brief.md`.
