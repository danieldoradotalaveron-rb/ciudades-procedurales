# Las tres siluetas con un generador de imágenes

El sistema necesita tres imágenes en blanco y negro puro, una por cada momento clave del vídeo (qué son y por qué,
en [`GUIA_SILUETAS.md`](GUIA_SILUETAS.md)). Son la parte de autor: tú decides qué se ve y cuándo. Puedes dibujarlas a mano, o pedírselas a ChatGPT o a
cualquier otro generador de imágenes con este texto. Cambia lo que va entre corchetes.

```
Dibuja tres imágenes verticales, proporción 9:16, en blanco y negro puro: sin grises, sin sombras, sin
degradados, sin texto y sin marco. Fondo completamente blanco. En negro macizo, la silueta de
[MONUMENTO] de [CIUDAD], vista de frente, grande y centrada, con una franja negra de tejados en la parte
de abajo. Estilo de cartel: formas simples, gruesas y cerradas, sin detalles finos.

Las tres imágenes tienen exactamente el mismo encuadre y el mismo tamaño del monumento. Solo cambia esto:
- Imagen 1: el monumento entero.
- Imagen 2: [QUÉ CAMBIA A MITAD DEL VÍDEO; por ejemplo: «una columna de humo ancha tapa el lado derecho»].
- Imagen 3: [QUÉ PASA AL FINAL; por ejemplo: «un avión grande cruza por encima del monumento»].

Dame las tres imágenes por separado.
```

Después, pásalas por la herramienta que las deja en el formato exacto (1080×1920, negro y blanco puros) y te avisa
si alguna no sirve:

```bash
python -m src.keys_prep imagen1.png imagen2.png imagen3.png --out keys/
```

Y con eso ya puedes crear la escena:

```bash
python -m src.cli new mi-ciudad --keys keys/k1.png,keys/k2.png,keys/k3.png \
  --place "[CIUDAD], [PAÍS]" --brief "lo que quieres ver, con tus palabras" --mood grey_vigil
```

Consejos: cuanto más simple y grande sea la forma, mejor la sigue la cámara. Si el generador mete grises o detalle
fino, `keys_prep` lo limpia; revisa siempre los tres PNG que escribe antes de seguir. Ejemplo de tres siluetas que
funcionan: `scenes/barcelona-sagrada/keys/`.
