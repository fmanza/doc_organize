# Hacia 3.0: lo obsoleto

Lo que una versión 2.x marcó como obsoleto funcionó hasta la última 2.x emitiendo `DeprecationWarning` al usarse, y se
retira en 3.0.0. Para encontrar en tu código lo que aún usa algo obsoleto, ejecuta tus tests con la última 2.x y
`python -W error::DeprecationWarning -m pytest` antes de actualizar.

## GitHub Copilot (obsoleto desde 2.1.0, retirado en 3.0.0)

doc_organize consulta el uso y el coste de IA en el LiteLLM Proxy, que enruta todas las tareas desde la 2.0. El
consumo de GitHub Copilot Pro dejó de tener sentido y se retiró en 3.0.0: importar cualquiera de estos nombres da
`ImportError` (o `AttributeError` en `UsageSourceName.GITHUB_COPILOT`).

| Retirado | Módulo | Qué usar |
|---|---|---|
| `GitHubCopilotUsageClient` | `doc_organize.ai` | `LiteLLMUsageClient` |
| `github_copilot_usage_config_from_env()` | `doc_organize.ai` | `litellm_usage_config_from_env()` |
| `GitHubCopilotUsageConfig` | `doc_organize.core.models` | `LiteLLMUsageConfig` |
| `UsageSourceName.GITHUB_COPILOT` | `doc_organize.core.models` | `UsageSourceName.LITELLM` (en 2.x el valor de la enumeración no avisaba al usarse) |

Las variables `DOC_ORGANIZE_GITHUB_USERNAME` y `DOC_ORGANIZE_GITHUB_PAT` ya no se leen desde 3.0.0: puedes quitarlas
de tu `.env`. Un `UsageSnapshot` guardado con `source="github_copilot"` ya no se valida (`ValidationError`).

```python
from doc_organize.ai import LiteLLMUsageClient, litellm_usage_config_from_env

async with LiteLLMUsageClient(litellm_usage_config_from_env()) as client:
    snapshot = await client.get_usage()
```
