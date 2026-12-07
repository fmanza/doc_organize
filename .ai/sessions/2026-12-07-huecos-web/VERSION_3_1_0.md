# VERSION · 3.1.0 (G66, G71 y H1)

## Commit (PR de la funcionalidad, squash a `develop`)

```
feat(ai): streaming de texto, salida estructurada ignorada y modelo del despliegue (G66, G71, H1)

API de la librería para el chat documental de doc_organize_web. MINOR aditiva: ninguna firma cambia.

- G66: LlmClient.stream_text(task, messages, *, max_tokens=None, temperature=0.0, chunk_timeout_s=None,
  on_redacted=None) -> AsyncGenerator[LlmStreamEvent, None], con LlmTextDelta y LlmStreamEnd (uso, finish_reason,
  served_model, deployment_model, redacted). SSE de LiteLLM 1.110.1, mismo transporte, mismas esperas y errores al
  abrir, 400 con stream_options repetido sin él, errores del stream sin el texto del proveedor, timeout entre
  fragmentos y cierre al cancelar.
- G71: complete_json repite una vez con el esquema en un mensaje del sistema si el modelo responde con algo que no es
  JSON, y lo recuerda; si sigue igual, AiStructuredOutputUnsupportedError (subclase de AiResponseError).
  LlmResult.schema_in_prompt. AiResponseError entra en __all__.
- H1: deployment_model (cabecera x-litellm-model-name) en LlmResult, EmbeddingResult y LlmStreamEnd.
```

La release (`pyproject.toml`, fila de `COMPATIBILITY.md`, `[3.1.0]` en el CHANGELOG, README y `docs/index.md`) va en
un PR aparte, como en 2.16.0 y 3.0.0.

## Impacto en la API pública

| Nombre | Tipo | Cambio |
|---|---|---|
| `LlmClient.stream_text` | Método nuevo | G66 |
| `LlmTextDelta`, `LlmStreamEnd`, `LlmStreamEvent`, `LlmUsage` | Nuevos en `__all__` | G66 (`LlmUsage` ya existía en `doc_organize.ai`) |
| `AiResponseError` | Nuevo en `__all__` | Ya existía en `doc_organize.core.exceptions` |
| `AiStructuredOutputUnsupportedError` | Nuevo en `__all__` | G71 |
| `LlmResult.schema_in_prompt`, `LlmResult.deployment_model` | Campos nuevos con valor por defecto | G71, H1 |
| `EmbeddingResult.deployment_model` | Campo nuevo con valor por defecto | H1 |
| `doc_organize.ai.llm_client.DEPLOYMENT_MODEL_HEADER` | Constante nueva del módulo | H1 |
| `complete_json` | Comportamiento | Una petición más antes del error si la respuesta no es JSON |

`WEB_NAMES` (`tests/unit/test_public_api.py`) incluye los seis nombres nuevos: quitarlos rompe el test.

## Rollback

1. Revertir el commit squash del PR (`git revert <sha>`) en `develop`. Ningún dato persistido cambia de formato: la
   caché de IA guarda lo mismo (`response_format` `json_object` también para el esquema en `system`).
2. Si ya se publicó 3.1.0: publicar 3.1.1 con el revert. doc_organize_web debe volver a fijar `<3.1` si usa
   `stream_text` o los nombres nuevos.

## Pruebas sugeridas

- Contra el proxy local (pendiente, ver AUDIT_CODE): `stream_text` con `doc-organize-classify` (Ollama), dónde llega el
  uso y el valor de `x-litellm-model-name`, con y sin streaming.
- En doc_organize_web: la fase 15 del chat con `stream_text` y `aclosing`, cancelando a mitad desde el navegador.
