# AUDIT_CODE · Plantillas incluidas corregidas (2.10.0)

## Compatibilidad

- Mismos nombres y slugs de dominios y tipos en las tres plantillas (test que los fija): las decisiones guardadas y los
  contextos ya construidos se leen igual. Lo único que se añade es el eje de etiqueta `marcos` en las SGI, que aparece
  al reconstruir.
- `sgi-integrado`: `manual` antes que `politica` cambia el desempate por reglas; test del registro actualizado con su
  motivo.
- Front matter 2.0 sin claves de más ni ejes implícitos (`inspect_taxonomy_front_matter`), comprobado en un test.

## Comportamiento

- Las reglas clasifican menos documentos (antes, sobre todo empates). Medido en tres colecciones reales; cifras solo
  agregadas en CHANGELOG y DECISIONS_LOG.
- La IA: `calidad` cambia descripciones y perfil (mejora medida); en las SGI, nombres, descripciones y cuerpo son los de
  2.9.0 (mezcla línea a línea, revisada en el diff: solo palabras clave, orden y `marcos`).

## Benchmark

- `terms` y `terms_title` parchean `_best_from_catalog`, `score_candidates` y `classify_text` dentro del proceso del
  script y los restauran en `finally`; no se combinan con las demás ablaciones (`sys.exit`). No se empaqueta.

## Seguridad y datos

- Sin datos reales en el repositorio: nombres de documentos e informes, fuera (`C:\Desarrollo\benchmark_f0`).

## Veredicto

APROBADO.
