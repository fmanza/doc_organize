# PLAN y AUDIT_PLAN · «Todos los documentos» también rellena los ejes que solo etiquetan

Sesión `2026-11-29-ia-todo-con-etiquetas` · skill `new-feature` · versión objetivo **2.8.0** (menor: cambia lo que pide
un alcance opt-in, sin firmas nuevas).

Origen: adopción de 2.7.0 en doc_organize_web 3.2.0. En la construcción real de CALIDAD_VD (manifiesto SGI de 3
niveles, 213 documentos) con `ai_scope="all"`, el eje `accion` (`rules: false`, «Acción de migración») quedó vacío en
212 documentos. La construcción anterior con `missing_axes` lo tenía en todos. Hoy no hay alcance que dé a la vez el
dominio y el tipo de la IA y los ejes de etiqueta vacíos: reconstruir con `missing_axes` devuelve dominio y tipo a las
reglas (`context_builder.py:882-885`, `_apply_manifest_ai` sin `replace`).

## Inputs (`/new-feature`)

| Campo | Valor |
|---|---|
| **Objetivo** | Con `ai_scope="all"`, pedir a la IA en la misma llamada, además de los dos ejes organizadores, los ejes que solo etiquetan y estén vacíos tras las reglas (también los de `rules: false`), como ya hace `missing_axes`. Así los alcances quedan anidados: `unclassified` ⊂ `missing_axes` ⊂ `all` |
| **Módulos** | `src/doc_organize/context/context_builder.py` (`missing()` en `_classify_with_manifest`, docstrings de `build` y `_classify_with_manifest`), `src/doc_organize/core/models.py` (docstring de `AiScope`), `tests/unit/test_ai_scope_all.py`, `docs/functional/context.md`, `docs/guides/medir_clasificacion.md`, `CHANGELOG.md`, `COMPATIBILITY.md` |
| **API pública** | Ninguna firma ni tipo cambia. Cambia el comportamiento de `ai_scope="all"` (opt-in desde 2.7.0, un día publicado): pide también los ejes de etiqueta vacíos. `AiPhaseStats.replaced` no cambia de significado (solo cuenta ejes organizadores) |
| **Contrato de entrada** | El de 2.7.0: `ContextBuilder.build(..., llm=..., ai_scope="all", taxonomy_manifest=...)` o `dry_run_classify(..., ai_scope="all")`. Sin manifiesto, `ValueError` |
| **Contrato de salida** | Lo de 2.7.0, y además: un eje que solo etiqueta y estaba vacío tras las reglas recibe los valores de la IA que pasan su umbral (`classified_by="ai"`). Un eje de etiqueta que las reglas rellenaron **no** se pide ni se sustituye. Lo decidido por una persona no se pide. Sigue siendo una llamada por documento |
| **Reglas de negocio** | «Las personas mandan» intacta. En los ejes de etiqueta se mantiene «la IA solo rellena lo vacío» con cualquier alcance; la sustitución de `"all"` sigue limitada a los organizadores. La IA elige solo del catálogo y con el umbral del eje (E4); una cita no verificada deja la confianza por debajo del umbral (D10). Nada cambia con `off`, `unclassified` ni `missing_axes` |
| **Restricciones técnicas** | Sin dependencias nuevas. Mismo camino de IA (caché, presupuesto, concurrencia, redacción de credenciales, progreso, cancelación). Async. Sin campos nuevos en `context.json`. `test_library_architecture.py` sin cambios |
| **Motores / formatos** | Prompt de clasificación (más ejes en la petición de algunos documentos) y caché de IA (esas peticiones cambian de clave: la primera reconstrucción con 2.8.0 vuelve a llamar por ellos) |
| **Archivos relevantes** | Sí: `context_builder.py:880-887` (`missing()`), `:1122-1130` (los ejes de etiqueta ya nunca se sustituyen), `tests/unit/test_ai_scope_all.py` |

---

## PLAN

### Objetivo

2.7.0 dejó fuera los ejes de etiqueta con `"all"` por prudencia («lo medido»: F0 solo midió dominio y tipo). El coste
de dejarlos fuera es real: un proyecto que usa un eje `rules: false` (la acción de migración en CALIDAD_VD) tiene que
elegir entre la precisión de `"all"` en las carpetas y tener ese eje. Pedirlos en la misma llamada no añade llamadas;
añade opciones al prompt, y eso sí puede mover la precisión de dominio y tipo. Por eso el cambio va condicionado a una
medición F0 pareada (C1).

**Fuera de alcance**:

- Sustituir ejes de etiqueta que las reglas rellenaron (sería otra excepción a «solo rellena lo vacío», sin medir).
- Un valor nuevo de `AiScope` o un parámetro aparte: ver «Simplificaciones» (se elige solo si C1 falla).
- La web: su adopción (texto de ayuda de «Todos los documentos», guía `ia.md` y reconstrucción de CALIDAD_VD) es una
  sesión de doc_organize_web tras publicar 2.8.0.

### Rutas afectadas

| Ruta | Cambio |
|---|---|
| `src/doc_organize/context/context_builder.py` | `missing()`: `if scope in ("missing_axes", "all")` para añadir los ejes de etiqueta vacíos. Docstrings de `build()` (`ai_scope`, `:418`) y `_classify_with_manifest` (`:861-866`) |
| `src/doc_organize/core/models.py` | Docstring de `AiScope` (`:1167-1170`) |
| `tests/unit/test_ai_scope_all.py` | Tests nuevos (ver «Pruebas») |
| `docs/functional/context.md` | §2 (regla «IA es fallback», excepción de `"all"`) y el párrafo de `missing_axes` (`:190`) |
| `docs/guides/medir_clasificacion.md` | Qué pide `ai_all` en 2.8.0; las mediciones de 2.7.0 no son comparables 1:1 si la plantilla tiene ejes de etiqueta vacíos |
| `CHANGELOG.md`, `COMPATIBILITY.md` | 2.8.0, «Changed» con la medición de C1 |

### Componentes implicados

- `ContextBuilder._classify_with_manifest.missing()`: único cambio de lógica.
- `ContextBuilder._apply_manifest_ai`: sin cambios; ya aplica los ejes de etiqueta solo si están vacíos
  (`:1124`, «nunca se sustituyen») y con el umbral del eje.
- `review_queue`: sin cambios. Los valores nuevos de la IA con cita no verificada aparecerán como
  `unverified_evidence`, como con `missing_axes`.
- `scripts/benchmark/run.py`: sin cambios (`ai_all` ya usa `ai_scope="all"`).

### Tipos necesarios

Ninguno.

### Pruebas

1. Con `"all"`, un eje `rules: false` vacío se pide y se rellena con lo que pasa su umbral.
2. Con `"all"`, un eje de etiqueta que las reglas rellenaron no se pide ni se sustituye.
3. Con `"all"`, un eje de etiqueta decidido por una persona no se pide.
4. `replaced` no cuenta los ejes de etiqueta.
5. Un documento sin ejes de etiqueta vacíos manda la misma petición que en 2.7.0 (la caché se reutiliza).
6. Los de 2.7.0 siguen en verde (`test_other_scopes_still_never_replace`, presupuesto, personas, cola).

### Riesgos

| Riesgo | Mitigación |
|---|---|
| Más ejes en el prompt bajan la precisión de dominio o tipo | C1: medición F0 pareada con `compare`, puerta de no inferioridad |
| Cambio de comportamiento de un alcance publicado | 2.7.0 lleva un día; único consumidor conocido, la web, que lo adopta en su sesión. CHANGELOG «Changed» |
| Más tokens por llamada (respuestas más largas) | Se cuenta en `prompt_tokens`/`completion_tokens`; C1 registra la diferencia |
| La primera reconstrucción con 2.8.0 no reutiliza la caché de los documentos con ejes de etiqueta vacíos | Esperado y documentado; las siguientes sí |

---

## AUDIT_PLAN

**Riesgos funcionales**

- **F-1, precisión de los organizadores**: el modelo responde a más ejes en la misma llamada. Si eso empeora dominio o
  tipo, el cambio quita lo que justificaba `"all"`. Sin medir no se sabe: es la condición C1.
- **F-2, ejes `multiple`**: con «Marcos normativos» (`multiple`, hasta 5 valores) la respuesta crece. El umbral del eje
  filtra; no cambia nada en la aplicación.
- **F-3, cola de revisión**: más valores de la IA con cita implica más `unverified_evidence`. Es lo mismo que pasa con
  `missing_axes`; no se suprime (sí se suprimió `rules_ai_disagreement` en 2.7.0, por otra razón).
- **F-4, comparabilidad**: las mediciones `ai_all` de 2.7.0 y 2.8.0 no son la misma configuración si hay ejes de
  etiqueta vacíos. El benchmark guarda `built_with_version` y el contexto de cada medición (#126): se dice en la guía.

**Riesgos técnicos**

- Cambio de una línea en `missing()`; `_apply_manifest_ai` ya cubre el caso (lo usa `missing_axes`).
- LSP/ISP: sin firmas ni interfaces nuevas; `AiScope` no cambia. Contrato sync/async igual.
- Caché: la clave depende de la petición; los documentos sin ejes vacíos conservan su entrada (prueba 5).
- `dry_run_classify` pasa `ai_scope` tal cual: hereda el cambio sin tocarlo.

**Riesgos de seguridad**

- No sale nada nuevo del equipo: el documento ya se envía entero con `"all"`; solo cambian los ejes pedidos. La
  redacción de credenciales se aplica igual.

**Simplificaciones posibles**

- **Valor nuevo de `AiScope` (`"all_axes"`) o parámetro `ai_tag_axes`**: deja intacto el `"all"` medido en 2.7.0, pero
  añade una opción que casi nadie querría desactivar y obliga a la web a otro selector. Recomendación: **no**, salvo que
  C1 falle; entonces se reabre el PLAN con esa alternativa.
- **No medir y documentar**: descartada. «Lo medido» fue el motivo de dejar fuera los ejes en 2.7.0; cambiarlo sin
  medir contradice F0.

**Veredicto: GO_CONDICIONAL**

- **C1**: antes de VERSION, medición F0 pareada en el benchmark. Línea base: `ai_all` con 2.7.0 (`develop` antes del
  cambio, config `ia_qwen25_14b_perfil_v2.toml`) medida con `run` (guarda el contexto). Candidata: la misma config con
  el cambio. `compare` con margen −0,03: dominio y tipo **no inferiores** en exactitud y F1 macro. Si falla, no se
  publica así y se reabre el PLAN (simplificación 1). Solo cifras agregadas en el repo; `--out` fuera del repo.
- **C2**: los tests de 2.7.0 siguen en verde y los 6 de «Pruebas» también. *Corrección al implementar*: dos aserciones
  de 2.7.0 fijaban justo lo que cambia (la petición sin `topics`, `rules: false`, en
  `test_all_replaces_the_rules_and_keeps_their_proposal_per_axis` y `test_all_never_asks_or_replaces_what_a_person_decided`);
  se actualizan a la petición con `topics`. El resto, sin tocar.
- **C3**: CHANGELOG «Changed» explica el cambio de `"all"` y que la primera reconstrucción no reutiliza la caché en los
  documentos con ejes de etiqueta vacíos.
- **C4**: `zensical build --strict` sin avisos.

---

## Resultado de C1 y cambio de diseño (2026-11-29)

**La medición prevista no servía.** En la referencia F0 las reglas rellenan «Marcos normativos» en los 100 documentos:
con o sin el cambio las peticiones son idénticas. Se midió con una plantilla de prueba (la de `perfil_v2` en manifiesto
v2 más el eje `accion` de CALIDAD_VD, `rules: false`; los otros tres ejes, idénticos), fuera del repositorio. Línea
base: 2.7.0 en un worktree (`4e25e7b`), que manda exactamente los mismos tokens que sin el eje (comprobación de que no
lo pedía). Candidata: con el cambio. `compare` con margen −0,03:

| Eje | 2.7.0 | Con el eje en la llamada | Diferencia, IC 95 % | F1 macro | No inferior |
|---|---|---|---|---|---|
| Dominio | 0,57 | 0,58 | +0,01 [−0,04, 0,06] | 0,60 → 0,61 | no |
| Tipo | 0,78 | 0,83 | +0,05 [0,00, 0,11] | 0,65 → 0,68 | sí |

Además: +36 % de tiempo, +32 % de tokens de salida, `accion` relleno en 97 de 100, y 1 llamada de 100 cortada en el
tope de `max_tokens` de `classify` (1024; el resto, 443 como mucho y 200 de media), que acaba como «no es el JSON
esperado».

**C1 no pasa** (por la anchura del intervalo con 100 documentos, no porque las estimaciones bajen). Decisión del
usuario: la alternativa del AUDIT_PLAN. `"all"` queda como en 2.7.0 y el cambio va en un valor nuevo,
**`ai_scope="all_axes"`**: los organizadores como `"all"` (sustituye) y los ejes de etiqueta vacíos como
`"missing_axes"` (solo rellena), en la misma llamada. Las dos aserciones de 2.7.0 que se habían cambiado vuelven a su
estado original; los tests nuevos usan `"all_axes"`.
