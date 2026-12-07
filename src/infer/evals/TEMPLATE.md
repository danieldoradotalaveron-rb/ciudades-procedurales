# Plantilla de casos de evaluación (30 por capacidad)

Un fichero `src/infer/evals/<capacidad>/cases.jsonl`, un objeto JSON por línea. Lo escribe quien usa la capacidad
(B: `scene_patch`, `silhouette_read`; G: `intent_parse`; S: las de STUDIO); I solo da el arnés.

```json
{"name": "look-grain-up@a1b2c3", "input": {...}, "expected": {...}, "split": "dev", "tags": ["look", "edge:negation"]}
```

- `name`: único y estable (si no hay `split`, la partición sale de un hash del nombre: ~70 % `dev`, ~30 % `holdout`).
- `input`: exactamente lo que recibiría la capacidad (valida contra su esquema; `python -m src.infer eval <cap> --cases f --validate-only`).
- `expected`: la respuesta correcta (valida contra el esquema de salida y el validador semántico). Sin `expected` solo se mide validez.
- `split` (opcional): fíjalo a mano solo si quieres que un caso concreto sea de `holdout`.
- `tags`: áreas y casos límite (negaciones, ambigüedad, ids inexistentes, entrada larga, idioma).

Reglas: mínimo 30 casos, ideal 50–100; sacados de trazas reales cuando existan, más casos límite escritos a mano; **se congelan
antes de comparar modelos**. El `holdout` no se mira al ajustar prompts ni esquemas: se ejecuta solo con `--promote`.

```
python -m src.infer eval <cap> --cases <cases.jsonl> --split dev --out /tmp/dev.json    # iterar aquí
python -m src.infer eval <cap> --cases <cases.jsonl> --promote                           # una vez, con el conjunto congelado
```

`--promote` evalúa `dev` y `holdout` con todos los candidatos, aplica los filtros (esquema 100 %, semántica ≥ 97 % si la
capacidad cambia la escena [`affects_scene = true` en `[policy]`] o ≥ 95 % si solo informa, 0 OOM), puntúa
(0,55 calidad + 0,20 latencia + 0,15 VRAM + 0,10 estabilidad) y aprueba en `config/infer/models.lock.json` al **modelo más
pequeño que pasa las dos particiones**. Deja la evidencia en `src/infer/evals/promotions/<cap>.json`. El router pone primero
a los modelos aprobados para la capacidad. Usa la GPU: pide permiso al usuario antes.
