# Banco de pruebas silueta → blocking

Generado por `python -m src.silbench run --split test` el 2026-10-25 (commit `1e55dba`). Ajustador: **camera-fit**, presupuesto 300 evaluaciones. Bases con OSM local: smoke-barcelona, smoke-lisbon, smoke-new-york, smoke-tokyo. Detalle en `docs/silbench/test-camera-fit/results.json`.

Qué mide: la cámara se ajusta a las tres siluetas con el landmark que dicta `presets/silbench/mapping.json` sobre una ciudad con OSM. IoU por key (objetivo ≥ 0.6); coherencia = el héroe cae donde está dibujado (centroide a menos de 12% de la diagonal) y crece de Establish a Reveal como en la silueta (|ln razón| < 0.35). El IoU es el del propio ajustador (proxy sin render): no está validado contra arcilla. Las siluetas son alzados frontales y las escenas son aéreas: parte de la brecha es de dominio.

## Resumen

| Grupo | Sec. | Keys ≥ 0,6 | IoU medio | Secuencias alcanzadas | Coherentes | s/seq |
| --- | --- | --- | --- | --- | --- | --- |
| all | 4 | 0/12 | 0.14 | 0/4 | 0/4 | 75.4 |
| on_theme | 4 | 0/12 | 0.14 | 0/4 | 0/4 | 75.4 |

## Por secuencia

| Secuencia | Familia / héroe / evento | Base | Proxy del héroe | IoU antes → después (k1, k2, k3) | Coherente | s |
| --- | --- | --- | --- | --- | --- | --- |
| city_007_cliff_tenements | cliff / terrace / dust_storm | smoke-lisbon | proxy tower box 47.3 m (no procgen mesh for type | 0.11→0.11, 0.09→0.25, 0.06→0.27 | False | 46.3 |
| city_009_terminal_harbor | port / crane / smoke_rise | smoke-tokyo | proxy tower box 43.9 m (no procgen mesh for type | 0.08→0.08, 0.08→0.08, 0.21→0.21 | False | 117.8 |
| city_024_floodwall_nine | coastal / viaduct / flood_rise | smoke-lisbon | procgen bridge/stone_arch_twelve_two_arms | 0.07→0.07, 0.12→0.12, 0.12→0.12 | False | 50.6 |
| city_036_ice_frontier | ice / dome / dust_storm | smoke-barcelona | procgen dome/rotunda_hemisphere_oculus | 0.05→0.25, 0.07→0.06, 0.07→0.06 | False | 86.8 |

## No alcanzable

- `city_007_cliff_tenements` k1: best IoU 0.11: the landmark's silhouette covers 0.02x the key's black area; a viewpoint cannot reproduce this shape (layers, or a different landmark/view, must make it)
- `city_007_cliff_tenements` k2: best IoU 0.25: the landmark's silhouette covers 0.03x the key's black area; a viewpoint cannot reproduce this shape (layers, or a different landmark/view, must make it)
- `city_007_cliff_tenements` k3: best IoU 0.27: the landmark's silhouette covers 0.04x the key's black area; a viewpoint cannot reproduce this shape (layers, or a different landmark/view, must make it)
- `city_009_terminal_harbor` k1: best IoU 0.08: the landmark's silhouette covers 0.05x the key's black area; a viewpoint cannot reproduce this shape (layers, or a different landmark/view, must make it)
- `city_009_terminal_harbor` k2: best IoU 0.08: the landmark's silhouette covers 0.07x the key's black area; a viewpoint cannot reproduce this shape (layers, or a different landmark/view, must make it)
- `city_009_terminal_harbor` k3: best IoU 0.21: the landmark's silhouette covers 0.09x the key's black area; a viewpoint cannot reproduce this shape (layers, or a different landmark/view, must make it)
- `city_024_floodwall_nine` k1: best IoU 0.07: the landmark's silhouette covers 0.18x the key's black area; a viewpoint cannot reproduce this shape (layers, or a different landmark/view, must make it)
- `city_024_floodwall_nine` k2: best IoU 0.12: the landmark's silhouette covers 0.24x the key's black area; a viewpoint cannot reproduce this shape (layers, or a different landmark/view, must make it)
- `city_024_floodwall_nine` k3: best IoU 0.12: the landmark's silhouette covers 0.37x the key's black area; a viewpoint cannot reproduce this shape (layers, or a different landmark/view, must make it)
- `city_036_ice_frontier` k1: best IoU 0.25: the landmark's silhouette covers 0.20x the key's black area; a viewpoint cannot reproduce this shape (layers, or a different landmark/view, must make it)
- `city_036_ice_frontier` k2: best IoU 0.06: the landmark's silhouette covers 0.36x the key's black area; a viewpoint cannot reproduce this shape (layers, or a different landmark/view, must make it)
- `city_036_ice_frontier` k3: best IoU 0.06: the landmark's silhouette covers 0.68x the key's black area; a viewpoint cannot reproduce this shape (layers, or a different landmark/view, must make it)

## Huecos de la biblioteca que salen

- [B] family cliff
- [B] family ice
- [E] event flood_rise

## Hoja de contacto

![hoja de contacto](silbench/test-camera-fit/contact_sheet.png)

Por fila, tres keys; en cada una, a la izquierda la silueta (gris) con el héroe ajustado encima (azul, contorno negro) y a la derecha el mapa de clases del generador. La arcilla renderizada no se dibuja en esta hoja: necesita la GPU.

## Curva de progreso

| Ejecución | Fecha | Commit | Ajustador | Partición | Keys ≥ 0,6 | IoU medio |
| --- | --- | --- | --- | --- | --- | --- |
| test-camera-fit | 2026-10-25 | `1e55dba` | camera-fit | test | 0/12 | 0.14 |

Repetir cuando B mejore K1, K2 o K3: `python -m src.silbench run --split test --fitter auto --name <etiqueta>`. El banco mide la generalización: no se ajustan parámetros mirando la partición de test.
