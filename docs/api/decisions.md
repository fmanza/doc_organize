# Decisiones de personas (2.0.0)

Las reglas y la IA se equivocan; una persona que conoce los documentos puede corregirlas. Una
`ClassificationDecision` dice qué decidió alguien sobre un documento, y `ContextBuilder.build` la aplica en cada
construcción.

## 1. Arquitectura y Diseño

```mermaid
flowchart TD
    Store["ClassificationDecisionStore<br/>.doc_organize/decisions.json"] --> Apply
    Rules["Reglas"] --> Apply{"Decisiones de personas<br/>(con manifiesto)"}
    Apply -->|aplicada: classified_by=human| AI["IA: solo ejes no decididos"]
    Apply -->|no se puede aplicar| Stale["Context.stale_decisions"]
    Apply -->|documento ausente| Orphan["Context.orphan_decisions"]
    AI --> Ctx["Context"]
    Ctx --> Queue["review_queue → ReviewItem"]
    Store --> Gold["gold_from_decisions → evaluate_classification"]
```

### Cómo se aplican

- **Después de las reglas y antes de la IA**: lo decidido queda con `classified_by="human"` y confianza 1, el documento
  cambia de dominio si se decidió su carpeta, y la IA no pregunta por los ejes decididos. Lo no decidido sigue
  saliendo de las reglas y la IA.
- Solo con manifiesto de taxonomía; sin él, las decisiones quedan en `Context.stale_decisions` con `no_manifest`.
- `build(decisions=True)` (por defecto) usa las del proyecto, `decisions=False` ninguna, o se pasa una lista.
- Los documentos se identifican por su ruta relativa a la raíz de escaneo (`scan_roots`; por defecto, la carpeta común
  de todos los originales), como en la [evaluación](evaluation.md).
- **Una exclusión no caduca** (4.1.0): si el original excluido cambia, el documento **sigue fuera** y la decisión queda
  además en `Context.stale_decisions`, así que sale en la cola de revisión. Antes, el documento volvía al contexto y al
  sitio con solo editarlo. Para readmitirlo, revoca la decisión; para dar por buena la exclusión de la versión nueva,
  guarda otro `exclude` con su huella. Vale también para las que guarda `exclude_from_context`.

## 2. API Reference

### Autodoc

::: doc_organize.context.review_queue
    options:
      show_root_heading: false
      members:
        - review_queue
        - ReviewItem

::: doc_organize.context.decisions
    options:
      show_root_heading: false
      members:
        - ClassificationDecisionStore
        - gold_from_decisions

::: doc_organize.core.models
    options:
      show_root_heading: false
      members:
        - ClassificationDecision
        - DecisionIssue

### Contratos

| Acción | Qué hace | `axes` |
|---|---|---|
| `set_axis` | Fija los valores de un eje | Un eje: `{"domains": ["seguridad"]}` |
| `confirm` | Da por buena la clasificación del documento | Todos sus ejes, con los valores confirmados |
| `exclude` | Saca el documento del contexto (ni dominios, ni sitio, ni reorganización) | Ninguno |
| `set_current_version` | Marca el documento como la versión vigente de su grupo ([versiones](versions.md)); se aplica también sin manifiesto | Ninguno |

En un eje que organiza (carpeta o subcarpeta) va exactamente un valor. En un eje que solo etiqueta, una lista vacía
significa «ninguno» y la IA ya no lo rellena.

```python
from doc_organize import ClassificationDecision, ClassificationDecisionStore

store = ClassificationDecisionStore(project.root_path)
await store.add(ClassificationDecision(
    document_key="ENS/politica_seguridad.pdf",   # ruta relativa a la raíz de escaneo
    source_sha256=sha,                           # huella del original al decidir
    action="set_axis",
    axes={"domains": ["seguridad-informacion"]},
    author="ana",
    reason="Es la política del SGSI, no de calidad",
))
context = await ContextBuilder().build(project, documents, taxonomy_manifest=manifest, scan_roots=["/mnt/entrada"])
```

**Errores y casos especiales.** Una decisión que no se puede aplicar no rompe la construcción: queda en el contexto
para revisarla.

| Dónde | `reason` | Por qué |
|---|---|---|
| `stale_decisions` | `source_changed` | El original cambió desde la decisión (`source_sha256` distinto; sin huella, vale para cualquier versión). Un `exclude` se aplica igualmente (4.1.0) y `detail` lo dice |
| `stale_decisions` | `unknown_axis` / `unknown_value` | El eje o el valor ya no están en el catálogo, o un eje que organiza no tiene exactamente un valor |
| `stale_decisions` | `no_manifest` | Construcción sin manifiesto |
| `stale_decisions` | `not_versioned` | Un `set_current_version` sobre un documento que no está en ningún grupo de [versiones](versions.md) |
| `orphan_decisions` | `missing_document` | El documento no está en la construcción (o no tiene conversión y la decisión no es `exclude`) |

`Context.decisions_applied` cuenta las aplicadas y `Context.excluded_documents` lista los originales excluidos.

**Fichero dañado (4.1.0).** Si `decisions.json` existe y no se puede interpretar (JSON cortado, codificación, una lista que
falta) o es un enlace simbólico, `build` se detiene con `DecisionsUnreadableError` (es un `ContextError` y un `ValueError`)
**antes** de tocar el contexto. Antes se avisaba en el registro y se construía sin decisiones, con lo que volvía lo
excluido. El almacén lanza el mismo error al leer y al guardar, y nunca escribe encima de un fichero dañado. Restaura el
fichero desde una copia, o construye con `decisions=False` si aceptas hacerlo sin decisiones.

## 3. Componentes y Clases

### El almacén

`ClassificationDecisionStore(project_root)` guarda las decisiones en `<raíz>/.doc_organize/decisions.json`, con
escritura atómica y bloqueo entre procesos. Una decisión nueva sustituye a las que decidían lo mismo, que pasan al
historial (`revoked()`, con `revoke_reason="replaced"`). Un `confirm` o un `exclude` sustituyen todo lo del documento;
un `set_axis`, lo del mismo eje y un `exclude`. Un `confirm` anterior se conserva y el `set_axis` gana en su eje.
`revoke(decision_id, *, author=None, reason=None) -> bool` retira una decisión.

`add_many(decisions) -> list[ClassificationDecision]` (4.1.0) guarda varias con una sola lectura y una sola escritura: el
resultado es el de llamar a `add` con cada una en el mismo orden, y se guardan todas o ninguna.

### Referencia a partir de decisiones

`gold_from_decisions(decisions)` convierte los `confirm` y `set_axis` en una referencia para
[`evaluate_classification`](evaluation.md): lo que decidieron las personas es la clasificación correcta.

### Cola de revisión

`review_queue(context, *, roots=None, proposals=()) -> list[ReviewItem]` dice qué documentos debería mirar una persona y por qué, sin cambiar nada. Cada
`ReviewItem` trae la clave del documento (la de las decisiones), la huella del original (`source_sha256`, para atar la
decisión a esa versión), el eje y el valor afectados, su confianza y una explicación, ordenado por prioridad:

| Prioridad | `reason` | Cuándo |
|---|---|---|
| 0 | `stale_decision` | Una decisión por revisar: original o catálogo cambiados (`stale_decisions`; una exclusión sigue aplicada y el elemento trae el `source_path` del original, sin `source_sha256`) o, desde 2.4.2, el documento ya no está (`orphan_decisions`, detalle `missing_document`, sin `source_path`) |
| 1 | `unclassified` | Sin conversión, o con el eje que organiza en carpeta vacío |
| 2 | `rules_ai_disagreement` | La IA propuso otro dominio que el que quedó |
| 3 | `unverified_evidence` | La cita de la IA no aparece en el documento (su confianza quedó bajo el umbral) |
| 4 | `low_confidence` | Un valor por debajo del umbral de su eje |
| 5 | `unconfirmed_version` | Un grupo de versiones cuya vigente no ha confirmado nadie |
| 6 | `reviewer_proposal` | Una propuesta del revisor (`review_queue(context, proposals=review.proposals)`; ver [Agentes](agents.md#revisor-de-la-clasificacion)) |

Lo que decidió una persona (`classified_by="human"`) no vuelve a la cola. Al resolver un elemento con una decisión
(`ClassificationDecisionStore.add`), desaparece en la siguiente construcción.

## 4. Dependencias y Requisitos

| Dependencia | Propósito | Requerida | Comportamiento sin ella |
|---|---|---|---|
| Manifiesto de taxonomía | Ejes y valores sobre los que se aplican las decisiones | Sí (salvo `set_current_version`) | Las decisiones quedan en `Context.stale_decisions` con `no_manifest` |

## 5. Ejemplos Relacionados

- [Ejemplo: Decisiones de personas y cola de revisión](../examples/decisions-review.md): registra decisiones, las aplica en la siguiente construcción, muestra una decisión obsoleta (`source_changed`) y una huérfana, y la cola de revisión antes y después
