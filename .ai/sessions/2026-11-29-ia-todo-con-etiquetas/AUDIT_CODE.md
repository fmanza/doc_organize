# AUDIT_CODE · `ai_scope="all_axes"` (2.8.0)

Revisión del cambio tras el rediseño (ver «Resultado de C1» en [PLAN.md](PLAN.md)). Veredicto: **sin bloqueantes**.

## Bugs

| Id | Dónde | Qué | Estado |
|---|---|---|---|
| B1 | `context_builder.py`, `_classify_with_manifest` | La bandera local se llamó primero `replace`, que tapaba `dataclasses.replace` usada en `axis_request` dentro de la misma función (con pistas `preselected` habría fallado) | Corregido antes de probar: `replaces` |

## Edge cases

- **Sin ejes de etiqueta vacíos**: la petición es la misma que con `"all"` (mismo orden de ejes): la caché se comparte
  (test `test_all_axes_without_tag_axes_asks_the_same_as_all`).
- **Eje de etiqueta decidido por una persona**: no se pide (`locked`), como el resto.
- **Valores de la IA bajo el umbral del eje**: el eje queda vacío; en la siguiente construcción se vuelve a pedir con la
  misma petición (caché).
- **Tope de documentos**: los que no llegan a la IA conservan las reglas en los organizadores y el eje de etiqueta
  vacío, como con `"all"`.
- **Cola de revisión**: sin código propio de alcance; con la IA aplicada no hay `rules_ai_disagreement` (el dominio
  final es el de la IA) y los valores nuevos con cita no verificada salen como `unverified_evidence`.

## Performance

- Las mismas llamadas que `"all"`; respuestas más largas (F0: +36 % de tiempo, +32 % de tokens de salida).
- Riesgo de corte en `max_tokens` (1024 en `classify`): 1 de 100 en F0, que cuenta como fallo y deja ese documento con
  las reglas. No se sube el tope por defecto (el caso visto parece una respuesta degenerada: el resto no pasa de 443);
  se puede subir por tarea en `AiSettings.tasks`.

## Seguridad

- No sale nada nuevo del equipo respecto a `"all"`: el mismo documento, más ejes en la petición. Redacción de
  credenciales igual.

## Tipado y compatibilidad

- `AiScope` gana `"all_axes"`; ninguna firma cambia. Un `context.json` con `ai_stats.scope="all_axes"` necesita 2.8.0
  para leerse (como `"all"` con 2.7.0): va en `COMPATIBILITY.md`.
- La web declara su propio `Literal` de `ai_scope`: adoptarlo exige ampliarlo (sesión de la web).
- mypy y ruff en verde; 1520 tests.

## Deuda

- El benchmark solo detecta el efecto si la plantilla tiene ejes de etiqueta vacíos tras las reglas (anotado en la
  guía).
- Con 100 documentos los intervalos son demasiado anchos para separar efectos de ±0,03 (segunda vez: regla del perfil
  y este cambio). Una referencia mayor o repeticiones es trabajo de F0, no de esta sesión.
