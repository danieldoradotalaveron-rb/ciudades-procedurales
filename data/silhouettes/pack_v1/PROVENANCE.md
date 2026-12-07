# Procedencia de pack_v1

- **Aportado por el usuario** el 25 oct 2026 como `city_silhouette_keyframes_36x3.zip`
  (sha256 `3bb74185d215e3374115a61fd9153812c831f00abffad3305c97f0c338e9daab`).
- Importado por el agente SILUETAS (K1d) **tal cual**: ningún archivo se ha modificado. El zip no contenía rutas
  absolutas, `..` ni enlaces; se descomprimió en una carpeta nueva y vacía.
- `create_silhouettes.py` es el generador original del usuario, sin tocar (escribe en `/mnt/data/...`). Su versión
  portada y ampliada vive en `src/silgen`.
- Las versiones nuevas del pack serán `pack_v2…`, generadas por `src/silgen`; este directorio no se edita.
- Varias familias (ciencia ficción, alienígena, orgánica, flotante…) están fuera del tema del proyecto
  (ciudad semidestruida y melancólica): solo sirven como prueba de estrés. Ver `src/silbench/pack.py::OFF_THEME`.
