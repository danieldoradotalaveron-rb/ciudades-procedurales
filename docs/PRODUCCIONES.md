# Recetas de producción (P5)

Para quién: el orquestador y el usuario, para arrancar un vídeo con un punto de partida completo y distinto en vez de
componerlo pieza a pieza. Siete recetas en `presets/productions/` (formato en su `README.md`), aplicadas con
`python scripts/producto/produccion.py apply <slug> <receta> --write` y probadas cada una en dos ciudades del ensayo
(`docs/ENSAYO_2026-10-25.md`), por la regla contra el sobreajuste. Agente PRODUCTOR (P), 25 oct 2026.

Una receta es **mood + capas + efectos + estilo de render + notas de sonido y siluetas**. El mood (B) ya ata look,
atmósfera, daño, cámara, planos y eventos; la receta añade lo que el mood no decide: qué capas se dibujan, qué
efectos sobre edificios ocurren y en qué key, y el estilo (`pixel`, `mono`, `halftone`) y la paleta (nuevos de A).

| Receta | Mood | Capas | Efectos | Estilo | Para qué siluetas |
| --- | --- | --- | --- | --- | --- |
| `vigilia_gris` | grey_vigil | horizon, weather, details, people, bird_flock, paper_drift (sin fuegos) | ninguno | mono | mar de tejados en gris, árboles muertos al fondo; el «héroe» es una losa blanca de 30 m (la catedral extruida sin altura OSM: dato pendiente de B) | héroe + masa baja + cielo vacío |
| `derrumbe_ambar` | amber_exodus | fires, horizon, weather, details, people, dust_motes, drones | `tremor` en el héroe y `collapse` de 2 edificios a 150 m, en k2 | pixel | polvo pálido del amanecer sobre los tejados, misma losa blanca; el derrumbe no se distingue a esta distancia | héroe + masa + columna de polvo en k2 |
| `apagon_azul` | blue_blackout | fires, horizon, dieselpunk, hero_pass, weather, details, people, cable_sparks | `tremor` a tartamudeo (parpadeo) en k2 | pixel + tinte azul | no probada | héroe claro sobre masa negra |
| `lluvia_gris` | rain_wake | fires, horizon, weather, armour, details, people, paper_drift | ninguno | pixel | calle oscura entre fachadas bajo la lluvia (cámara `near_ground_crawl`): sin héroe en cuadro | héroe arriba, banda oscura de primer plano |
| `ceniza` | ash_requiem | fires, horizon, weather, crowds, drones, details, people, dust_motes | ninguno | halftone | la cámara `slow_descent` acaba pegada a un bloque; a la izquierda una mancha ámbar y azul del humo: fallo de cámara, como en Barcelona | héroe + masa de gente + columnas de humo |
| `niebla_salada` | salt_silence | horizon, weather, details, people, bird_flock (sin fuegos) | ninguno | mono | no probada | un héroe vertical y casi nada más |
| `techo_de_aceite` | oil_pall_sky | fires, horizon, weather, dieselpunk, hero_pass, details, cable_sparks, dust_motes | `collapse` de 3 edificios a 200 m y `tremor` de región en k3 | pixel | no probada | masa pesada de cielo sobre skyline fino |

## Prueba

`python scripts/producto/produccion.py test scripts/producto/produccion_plan.json --out docs/producciones/2026-10-25`:
para cada receta y ciudad aplica el parche sobre una copia de `scene.json`, renderiza los frames de las tres keys en
la etapa final (GPU, sin texto), restaura la escena y compone una hoja de contacto por receta
(`docs/producciones/2026-10-25/contact_<receta>.png`; detalle en `report.json`).

Cuatro pasadas (25 oct, 21:50–22:35, máquina con load average 40–145): la primera con las tres ciudades del ensayo,
las siguientes repitiendo lo que falló o cambió. Florencia no entró en las cuatro primeras: su escena dejó de validar esta
noche (F20, arreglado por A en 07128a3) y después `apply` seguía fallando porque `validate`/`resolve` resolvían contra la
escena activa, París (F22, arreglado por A en 8bf157a; `patch.validate_raw` sigue sin activar la escena, pedido a B).
Las parejas pasaron a Barcelona y Porto, y una quinta pasada probó cuatro recetas sobre Florencia activando la escena. Un frame final (k2, frame 258, sin texto) por receta y ciudad, de 9 a 228 s cada uno según la carga. 18 frames en total.

## Resultados

| Receta | Barcelona | Porto | Florencia (quinta pasada, tras los arreglos de A) | Veredicto |
| --- | --- | --- | --- | --- |
| `vigilia_gris` | **el mejor frame de la noche**: grabado gris de seis tonos, agujas en la niebla, árboles muertos, fachadas; sin fuego y se lee entero | igual de legible: viaducto y ladera en gris, gente en la calle | mar de tejados en gris, árboles muertos al fondo; el «héroe» es una losa blanca de 30 m (la catedral extruida sin altura OSM: dato pendiente de B) | **Lista.** Necesitó el arreglo de A para escenas sin `fires` (F21) |
| `derrumbe_ambar` | basílica temblando entre polvo ámbar, dramática; con `amp_m` 0,6 las agujas se deshilachaban (bajado a 0,3) | destello del derrumbe junto al puente que quema el centro del cuadro; el polvo ámbar sobre el agua funciona | polvo pálido del amanecer sobre los tejados, misma losa blanca; el derrumbe no se distingue a esta distancia | **Lista con reserva**: bajar `flash` del derrumbe o alejarlo del héroe |
| `apagon_azul` | con solo `tint` salía sepia; con rampas azules (cielo, neutros, piedra, humo) la basílica es índigo contra un cielo de incendio naranja | ciudad azul-gris bajo cielo naranja, agua con reflejo: distinta, aunque el naranja de las rampas de fuego domina | no probada | **Lista.** Una «noche azul» de verdad exige rampas, no tinte; chispas + motas dan un confeti excesivo (bajar `cable_sparks`) |
| `lluvia_gris` | lluvia gris sobre fachadas y la basílica al fondo | el mejor Porto: viaducto iluminado desde abajo, lluvia, casas en la ladera | calle oscura entre fachadas bajo la lluvia (cámara `near_ground_crawl`): sin héroe en cuadro | **Lista** |
| `ceniza` | **fallo**: la cámara `slow_descent` del mood acaba dentro de una manzana y el frame es una pared oscura con ceniza | viaducto entre columnas de humo y fuego, ceniza cayendo: muy bueno | la cámara `slow_descent` acaba pegada a un bloque; a la izquierda una mancha ámbar y azul del humo: fallo de cámara, como en Barcelona | **Lista en Porto, no en Barcelona**: la cámara del mood sobre una escena ya ajustada por `key-fit` (12° de campo) choca con los edificios. `halftone` con los umbrales por defecto dio un campo de puntos sobre negro; la receta usa `pixel` |
| `niebla_salada` | silueta pálida de la basílica en la bruma gris, ventanas encendidas abajo: la más «melancólica» | grabado gris con viaducto, lluvia y brasas sobre el agua oscura | no probada | **Lista.** Con los umbrales de `mono` por defecto (0,015–0,30) el frame salía papel en blanco; con `black` 0,004 y `white` 0,65 se lee |
| `techo_de_aceite` | techo negro, basílica entre humo y fuego, aviones: fuerte | puente iluminado desde abajo bajo el techo de aceite, columnas de humo, dirigible: fuerte | no probada | **Lista** |

Hojas de contacto: `docs/producciones/2026-10-25/contact_<receta>.png` (una por receta, una columna por ciudad).

## Lo que enseña la prueba

1. **Siete recetas dan siete vídeos que no se parecen** con la misma ciudad y las mismas keys: el mood decide el
   tono, las capas la vida, los efectos el suceso y el estilo la mano. Es la variedad que pedía el encargo.
2. **La cámara del mood no sabe nada de la escena**: `slow_descent` y `near_ground_crawl` acaban dentro de edificios
   o detrás de laderas en una escena ya encuadrada por `key-fit`. Una receta debería aplicarse **antes** de `key-fit`
   (en `cli new --mood`) y, en cualquier caso, pasar el filtro que A añadió esta noche (b9dbf61):
   `src.core.placement.camera_check(cfg, feats)` (distancia mínima a tejados y relieve, instantes a menos de 4 m,
   fracción del bucle con el héroe tapado o fuera de cuadro); `cli validate` lo da ya como avisos `camera: ...`.
   Ninguna cámara de mood debería proponerse sin pasarlo.
3. **Los estilos nuevos piden sus umbrales**: `mono` y `halftone` leen el brillo entre 0,015 y 0,30 (noches medias); una
   escena brumosa o clara sale papel, una noche cerrada sale tinta. Respuesta de A: no normalizar por frame (parpadea);
   medir una vez con `src.compositor.styles.suggest_levels(frames de las keys)` y escribir `black`/`white` en la receta. Los parámetros van **dentro** de `pixel_art.style`
   (`{"kind": …}`), no al lado (error de las primeras recetas, corregido).
4. **La paleta por look funciona** y es la única manera de salir del ámbar: `tint` solo no basta.
5. **Sin héroe no hay receta que valga**: en Florencia las cuatro recetas dan una ciudad creíble y una losa blanca
   donde debería estar la cúpula (la huella OSM sin altura); la elección del héroe en `new` (F7, F16) es lo primero.
6. **Dos recetas sin fuego** son las más melancólicas y las que más se distinguen de París; hasta esta noche no se
   podían renderizar (F21).
