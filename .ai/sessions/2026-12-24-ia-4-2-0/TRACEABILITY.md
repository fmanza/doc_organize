# TRACEABILITY: uso de IA (4.2.0)

## Sesión
- **Fecha**: 2026-12-24
- **Tipo**: `feature`
- **Rama**: `claude/feat-4-2-0-ia-7bee56`, sobre la 4.1.0
- **Estado**: ✅ COMPLETADA (sin publicar)

## Objetivo
No volver a pedir embeddings ya recibidos, clasificar por significado en segundos y sugerir un umbral para cada modelo.

## Medidas

Vectores sintéticos con semilla, 768 dimensiones, un equipo Windows. Solo el cálculo de similitudes, sin leer los documentos:

| Caso | 4.1.0 | 4.2.0 | Resultado |
|---|---|---|---|
| Clasificar 2000 documentos × 2000 valores | 353 s | 0,8 s | Idéntico (1504 asignados) |

Un eje admite 150 valores como mucho, así que 2000 × 2000 en clasificación es un caso de prueba. Entre documentos (ejemplos para la IA)
sí se dan matrices de ese tamaño. Lo que queda es sobre todo leer el `.json` de cada documento, uno tras otro.

## Decisiones

- **Una sola lectura del JSON: no implementada.** Su condición era una mejora de al menos un 10 % en red, y no había una carpeta de red
  donde medirla.
- **Umbral sugerido**: las similitudes salen de `dry_run_classify(semantic=True, semantic_threshold=0.0)`, que ya las deja como confianza.
  No hace falta otra función pública.

## Riesgos residuales

| Riesgo | Mitigación | Status |
|---|---|---|
| El umbral sugerido puede no mejorar a 0,75 en documentos que no se usaron para elegirlo | La documentación pide comprobarlo; el valor por defecto no cambia | PENDIENTE DE VERIFICAR con una referencia real y sus embeddings |

## Directrices para Futuras IAs

- **[semántica]**: lo que decide es `cosine`; `similarity_rows` (numpy) solo descarta lo que está a más de `SIMILARITY_ERROR` de un límite.
  Decidir directamente con numpy cambia empates: los tests de `test_semantic_similarity.py` fallan si se quita ese margen.
- **[embeddings]**: `vectors.bin` puede tener más filas que `index.json` (guardado cortado); valen las que dice `index.json`. Al rehacer
  el índice desde cero se borra antes `index.json`, para no unir filas antiguas con vectores nuevos.
- **[embeddings]**: cada guardado reescribe el índice entero; por eso se guarda por tiempo (`SAVE_INTERVAL_S`) y no por lotes.
- **[umbral]**: `suggest_semantic_threshold` necesita las mismas `roots` que `dry_run_classify`; sin ellas las claves pueden no coincidir y
  `examples` sale 0.
- **[redacción]**: `LlmClient._redact` es el único punto por el que pasan los mensajes; no cubre los argumentos de `tool_calls`.

## Veredicto

### 🟢 COMPLETADA

**Evidencia**: `CHANGELOG.md` (4.2.0) y los tests `test_embedding_index_saves.py`, `test_semantic_similarity.py` y
`test_semantic_threshold.py`.
