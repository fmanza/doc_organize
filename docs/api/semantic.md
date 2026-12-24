# Clasificación semántica (2.0.0)

Entre las reglas (que buscan palabras) y la IA (que lee el documento y cuesta una llamada por documento), la
**sub-fase semántica** compara significados con embeddings: un vector por documento y uno por valor del catálogo. Es
opcional (D13) y barata: con el índice guardado, reconstruir no vuelve a pedir nada.

## 1. Arquitectura y Diseño

```mermaid
flowchart TD
    A[Reglas y decisiones] --> B{¿Quedan ejes vacíos?}
    B -->|sí| C[Sub-fase semántica]
    C --> D["LlmClient.embed (tarea embed)"]
    D <--> E[EmbeddingIndex en .doc_organize/embeddings/]
    C -->|similitud ≥ umbral| F["classified_by=semantic"]
    B -->|no| G[Fase de IA]
    C --> G
    E -->|ejemplos y preselección| G
```

```python
context = await ContextBuilder().build(
    project, documents, taxonomy_manifest=manifest, llm=llm,
    semantic=True,                # tras reglas y decisiones, antes de la IA
    semantic_threshold=0.75,      # similitud mínima (coseno)
    ai_scope="unclassified",      # la IA solo ve lo que siga vacío
)
print(context.ai_stats.semantic_classification)  # textos embebidos, sacados del índice, documentos asignados
```

### Qué hace

- Solo rellena **ejes vacíos**: los que organizan que las reglas dejaron sin clasificar y los que etiquetan sin valor.
  Nunca cambia lo que decidieron las reglas o una persona.
- Compara el extracto del documento (hasta 4000 caracteres) con el texto de cada valor del catálogo:
  `«Eje: Nombre. Descripción. palabras clave»`. Cuanto mejor sea la descripción, mejor funciona.
- En un eje de **un valor**, asigna el más parecido si llega al umbral **y** le saca al segundo al menos
  `SEMANTIC_MARGIN` (0,03): ante un empate no decide.
- En un eje de **varios valores**, todos los que llegan al umbral, hasta 5.
- Lo asignado queda con `classified_by="semantic"` y la similitud como confianza.
- Un fallo del modelo de embeddings no para la construcción: queda en `semantic_classification.failed`.
- Desde 4.2.0 las similitudes se calculan con numpy, por bloques y en un hilo; los valores muy próximos al umbral, al margen
  o a un empate se recalculan uno a uno, así que las asignaciones son las mismas que antes. `cancel_token` se mira al leer
  los documentos, entre lotes de embeddings y durante el cálculo.

## 2. API Reference

### Autodoc

::: doc_organize.ai.embeddings
    options:
      show_root_heading: false
      members:
        - EmbeddingIndexInfo
        - embedding_index_info
        - clear_embedding_index

::: doc_organize.context.semantic_threshold
    options:
      show_root_heading: false
      members:
        - suggest_semantic_threshold
        - SemanticThresholdSuggestion

La fase semántica (`doc_organize.context.semantic`) y el índice (`EmbeddingIndex`) son internos: se usan a través
de `ContextBuilder.build(semantic=True)` y de los duplicados por contenido, y pueden cambiar sin aviso.

### Contratos

`ContextBuilder.build(semantic=True, semantic_threshold=..., ai_examples=...)` activa la sub-fase; su resultado queda
en `context.ai_stats.semantic_classification` (ver el ejemplo de la sección 1).

`embedding_index_info(project_root)` dice qué índices hay (uno por modelo), cuántos vectores guarda cada uno, su
dimensión y cuánto ocupa; `clear_embedding_index(project_root, model=None)` borra el de un modelo o todos (la siguiente
construcción con `semantic=True` vuelve a pedir los vectores; no lo llames mientras se construye).

### Umbral sugerido (4.2.0)

Cada modelo de embeddings reparte las similitudes de forma distinta: con uno, 0,75 separa bien, y con otro no se asigna casi
nada. `suggest_semantic_threshold` busca el umbral con mejor F1 sobre una [referencia](evaluation.md#la-referencia):

```python
from doc_organize import dry_run_classify, load_gold_xlsx, suggest_semantic_threshold

gold = load_gold_xlsx("referencia.xlsx")
roots = ["/ruta/a/documentos"]  # las carpetas escaneadas: las mismas en las dos llamadas
trial = await dry_run_classify(
    project, documents, gold=gold, roots=roots, taxonomy_manifest=manifest, llm=llm, decisions=False,
    semantic=True, semantic_threshold=0.0,  # con 0, todas las propuestas quedan en el contexto de prueba
)
suggestion = suggest_semantic_threshold(trial.context, gold, roots=roots)
if suggestion.threshold is None:
    print(f"Faltan ejemplos: hay {suggestion.examples} de {suggestion.min_examples}")
else:
    print(suggestion.threshold, suggestion.f1, "frente a", suggestion.default_f1, "con 0,75")
```

- **No cambia nada por sí sola**: pasa el valor como `semantic_threshold` a `build`. El umbral por defecto sigue en 0,75.
- Un **ejemplo** es un eje etiquetado de un documento para el que la semántica propone algo. Lo que resuelven las reglas no
  cuenta, porque no depende del umbral. Con menos de `min_examples` (30 por defecto), o si ninguna propuesta acierta,
  `threshold` es `None`. Los 30 son una cautela, no un tamaño de muestra calculado.
- El F1 se mide sobre los **mismos documentos** con los que se elige el umbral, así que es optimista. Antes de adoptarlo,
  compáralo con 0,75 en documentos que no hayas usado para elegirlo
  ([Medir la clasificación](../guides/medir_clasificacion.md)).
- Vale para el modelo con el que se hizo la prueba: si cambias de modelo de embeddings, repítela.

## 3. Componentes y Clases

### Ayudas para la IA: ejemplos y preselección

Con `semantic=True`, la fase de IA también se apoya en los embeddings:

- **Ejemplos** (`ai_examples`, 3 por defecto): cada documento que va a la IA recibe, en el mensaje `user` y antes del
  documento, los documentos más parecidos ya clasificados **con fiabilidad** (un valor decidido por una persona, o
  confianza de al menos 0,9 en un eje que organiza), con sus valores en los ejes que se piden. Son orientativos.
- **Preselección**: en un eje de más de 25 valores, al modelo solo van los 15 más parecidos al documento (un prompt
  más corto y un `enum` más pequeño).

Un ejemplo **nunca** es el propio documento, ni un duplicado suyo (mismo `source_sha256`), ni un documento de
`example_exclusions`: al evaluar, la referencia (`dry_run_classify` la excluye sola). Si no, el modelo vería la
respuesta y la evaluación saldría inflada (B16). El prefijo `system` no cambia entre documentos: los ejemplos van en
`user`.

### El índice

`EmbeddingIndex(project_root, *, model, redacted)` guarda los vectores en
`<raíz>/.doc_organize/embeddings/<huella del modelo>/` (los 16 primeros caracteres del SHA-256 del nombre; `vectors.bin`, números `float32` que desde 2.2.0 se leen con numpy como una matriz, con el mismo formato en disco, e `index.json`). La clave de cada texto es la huella
del modelo, de si se redactó y del texto: cambiar de modelo o de texto da vectores nuevos. Los textos se redactan antes
de enviarlos (`LlmClient.embed`); aun así, el índice deriva del contenido de los documentos: trátalo como `Conversión/`.

Desde 4.2.0 el índice se guarda cada minuto mientras se piden vectores y siempre que la petición termina por un error o una
cancelación: al repetir la construcción solo se pide lo que falta. Si el proceso muere de golpe, se pierde como mucho lo
recibido desde el último guardado.

Las claves son huellas de texto: el índice no dice a qué documento pertenece cada vector. Los duplicados por contenido
(tarea `dedup`, 2.2.0) guardan sus vectores en el mismo sitio, en el índice de su propio modelo.

## 4. Dependencias y Requisitos

| Dependencia | Propósito | Requerida | Comportamiento sin ella |
|---|---|---|---|
| Cliente de IA (`llm`) | Pedir los vectores (`LlmClient.embed`) | Sí, con `semantic=True` | `ContextBuilder.build` lanza `ValueError` |
| Tarea `embed` en `AiSettings` (un modelo de embeddings en el proxy) | Vectores de documentos y valores del catálogo | Sí | Un fallo del modelo de embeddings queda en `semantic_classification.failed`; la construcción sigue |
| Manifiesto de taxonomía | Catálogo con el que se compara cada documento | Sí | La sub-fase solo corre con `taxonomy_manifest` |

Necesita la tarea `embed` en `AiSettings` (un modelo de embeddings en el proxy) y un manifiesto de taxonomía.

## 5. Ejemplos Relacionados

- [Ejemplo: Clasificación semántica con embeddings](../examples/semantic.md): rellena ejes vacíos con embeddings de un proxy falso, muestra los ejemplos y la preselección que recibe la IA y reconstruye con el índice guardado sin pedir vectores
