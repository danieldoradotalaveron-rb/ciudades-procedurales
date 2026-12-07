# Repertorio DEM

Paquete independiente para leer MDT locales de CNIG y FABDEM, descargar los
COG públicos de Copernicus GLO-30/GLO-90, reproyectarlos a una cuadrícula local
y limpiar alturas de edificios en un DSM. No importa el motor ni utiliza GPU.

## Contrato

`Heightfield` expone `array: float32[H,W]`, `res_m`, `origin_lat`,
`origin_lon`, `source` y `license`. La fila 0 queda al norte y las columnas
crecen hacia el este. Los nodata son `NaN`.

```python
from pathlib import Path
from src.geo.dem import fetch_dtm, flatten_under_footprints, to_local_grid

hf = fetch_dtm(
    (-3.71, 40.40, -3.67, 40.43),
    ["cnig:/mnt/mdt02", "copernicus-glo-30", "copernicus-glo-90"],
    Path.home() / ".cache/pac/dem",
)
local = to_local_grid(hf, 40.4189, -3.6922, (2000, 1600), 2.0)
terrain = flatten_under_footprints(local, footprints_xy, margin_m=4.0)
```

Fuentes aceptadas, en orden de prioridad de la lista:

- `icgc_met1` (Cataluña, 1 m, LiDAR 2021-2023). Igual que `icgc_met2` pero
  con el GeoTIFF de 1 m; caché en `<cache_dir>/icgc-met1/`; `icgc_met1:/ruta`
  abre un GeoTIFF local. Ponlo delante de `icgc_met2` en la lista de fuentes.
  Ver *ICGC MET1*.
- `icgc_met2` (Cataluña, 2 m). Recorta el bbox por lectura HTTP parcial del
  GeoTIFF del ICGC y guarda el recorte en `<cache_dir>/icgc-met2/`; si falla
  la red, pasa a la fuente siguiente. `icgc_met2:/ruta` abre un GeoTIFF local.
  Va por delante de `cnig_mdt05` en las cadenas de prioridad. Ver
  *ICGC MET2: fuente y licencia*.
- `cnig:/ruta/al.tif` o a una carpeta de GeoTIFF de MDT05/MDT02. `cnig` busca
  en `<cache_dir>/cnig`. No se automatiza el Centro de Descargas porque no
  ofrece una API estable.
- `copernicus-glo-30` y `copernicus-glo-90`. Descarga anónima de los buckets
  públicos AWS Open Data y guarda teselas COG en `cache_dir`.
- `fabdem:/ruta` abre un GeoTIFF o carpeta local. `fabdem` busca en
  `<cache_dir>/fabdem`. Se mantiene local para que la aceptación y el control
  de la licencia no comercial sean explícitos.

`extent_m` puede ser un lado cuadrado o `(ancho, alto)`. La cuadrícula local usa
una proyección azimutal equidistante centrada en el origen: X este, Y norte y
origen geométrico `(0, 0)`. `flatten_under_footprints` no muta la entrada;
interpola suelo libre alrededor de las huellas y funde el resultado a lo largo
del margen indicado.

## Dependencias y datos

Instalar las dependencias opcionales de `REQUIREMENTS.txt`. Los tests crean un
GeoTIFF 64×64 temporal y no usan red.

- CNIG MDT05/MDT02: licencia compatible con CC BY 4.0; exige atribución al
  IGN/CNIG conforme a la Orden FOM/2807/2015.
- Copernicus GLO-30/GLO-90: licencia gratuita Copernicus DEM, con el aviso de
  atribución indicado por el proveedor. Registro y buckets públicos:
  <https://registry.opendata.aws/copernicus-dem/>.
- FABDEM V1-2: CC BY-NC-SA 4.0, solo uso no comercial, con atribución y
  compartir-igual; comprueba las condiciones antes de distribuir derivados. DOI:
  <https://doi.org/10.5523/bris.s5hqmjcdj8yo2ibzi9b4ew3sn>.

## ICGC MET2: fuente y licencia

Comprobado el 2026-10-25 (páginas del ICGC; no se pudo hacer ninguna petición
real al servidor desde esta sesión):

- Producto: MDT de Cataluña de 2 m, LiDAR 2008-2011, ETRS89 / UTM 31N
  (EPSG:25831), GeoTIFF, nodata -9999. Descarga completa (un único TIFF de
  unos 30 GB):
  `https://datacloud.icgc.cat/datacloud/model-elevacions-terreny/tif_unzip/model-elevacions-terreny-lidar-catalunya-2m-2008-2011.tif`.
  Descarga por área: <https://visors.icgc.cat/appdownloads/?c=fmevtmet>.
- Licencia: CC BY 4.0, confirmada en la ficha del producto
  (<https://www.icgc.cat/en/Data-and-products/Bessons-digitals-Elevacions/2x2-m-Terrain-elevation-model>
  y <https://www.icgc.cat/en/Geoinformation-and-Maps/Data-and-products/Elevations/Territorial-elevations/Elevation-models>).
  Atribución: Institut Cartogràfic i Geològic de Catalunya.
- No hay WCS para 2 m. El WCS del ICGC solo cubre los MDT de 15 y 5 m. El WMS
  `icgc_mdt2m` (capa `MET2m`) es solo imagen y el ICGC lo retira el
  2026-10-31; el producto `met2_ETRS89` se declara obsoleto en esa fecha
  (<https://www.icgc.cat/en/Geoinformation-and-Maps/Obsolescence-applications-products-and-services>).
  El sustituto es «Elevacions territorials» (0,5 / 1 / 5 m, WMS en
  `geoserveis.icgc.cat/servei/catalunya/elevacions-territorial/wms`).
- Incertidumbre: no se verificó que el TIFF de datacloud sea un COG con
  teselado interno. Si no lo es, la lectura parcial será lenta; en ese caso
  descarga el área con el visor y usa `icgc_met2:/ruta`. Los datos de 1 m
  (2021-2023, `...catalunya-1m-2021-2023.tif`) están en el mismo directorio
  y podrían ser un `icgc_met1` futuro.

## ICGC MET1: fuente y licencia

Comprobado el 2026-10-25:

- Producto: MDT de Cataluña de 1 m, LiDAR 2021-2023 (tercera cobertura, mínimo
  8 puntos/m²), EPSG:25831, GeoTIFF, nodata -9999. URL:
  `https://datacloud.icgc.cat/datacloud/model-elevacions-terreny/tif_unzip/model-elevacions-terreny-lidar-catalunya-1m-2021-2023.tif`.
  Una petición HEAD dio 200, `Accept-Ranges: bytes`, 91 958 304 458 bytes y
  `Last-Modified` 2026-05-06. Con rasterio (`/vsicurl/`): float32, 262000x269000,
  bloques 512x512, compresión deflate y 10 niveles de overview, por lo que la
  lectura parcial es viable (no se descargó ningún dato).
- Licencia: CC BY 4.0 (ICGC), según la página «Elevation models»
  (<https://www.icgc.cat/en/Geoinformation-and-Maps/Data-and-products/Elevations/Territorial-elevations/Elevation-models>,
  consultada el 2026-10-25) y la noticia de la tercera cobertura LiDAR
  (<https://www.icgc.cat/en/ICGC/News/We-have-completed-third-LiDAR-coverage-Catalonia>).
  Atribución: Institut Cartogràfic i Geològic de Catalunya. La ficha antigua
  «1x1 m Terrain elevation model» (2008-2011) devolvió 403 a la herramienta de
  descarga y no se leyó; la licencia de ese producto antiguo no se verificó.
- Incertidumbre: el nombre de archivo sale de la URL probada, pero el ICGC no
  documenta una convención estable; si cambia, usa `icgc_met1:/ruta`.
