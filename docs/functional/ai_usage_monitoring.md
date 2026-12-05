# Monitorización de Uso/Coste de IA — Fase 2

!!! note "GitHub Copilot retirado en 3.0.0"
    El soporte de GitHub Copilot (obsoleto desde 2.1.0) se retiró en 3.0.0. El uso y el coste de IA se consultan en
    LiteLLM (`LiteLLMUsageClient`), que desde 2.0 enruta todas las tareas de IA. Ver
    [Hacia 3.0](../guides/migracion_3_0.md).

## 1. Descripción General

Visibilidad del consumo de IA: el gasto acumulado de una virtual key del **LiteLLM Proxy** por el que pasan todas las
tareas de IA de la librería.

Centralizar la lectura de uso/coste de IA en un único paquete (`doc_organize.ai`), sin mezclar el control de acceso
o la inferencia de cada proveedor. Nace de la fase 2 del proyecto: antes de decidir cómo limitar/facturar el uso de
IA, primero hay que poder verlo.

Desde 2.0.0 todas las tareas de IA (clasificar, describir, diseñar la taxonomía, agentes, embeddings y, desde 2.2.0,
duplicados por contenido) pasan por el mismo LiteLLM Proxy, así que su gasto se consulta ahí. Cada tarea puede tener
su propia virtual key (`DOC_ORGANIZE_LITELLM_VIRTUAL_KEY_<TAREA>`) y consultarse por separado con
`get_usage(key=...)`.

### Alcance

✅ Consultar spend acumulado de una virtual key de LiteLLM Proxy  
❌ `LiteLLMUsageClient` (este documento) no enruta ni
intercepta llamadas de inferencia — es solo lectura de uso/coste. Las llamadas de IA las hace
`LlmClient` (desde 2.0.0, todas las tareas de IA de la organización documental
— ver [Organización documental](context.md)), un cliente
aparte con su propia config (`AiSettings`), no una ampliación
del cliente de este documento  
❌ No calcula presupuestos ni bloquea acceso — solo lectura

### Precondiciones

- Un LiteLLM Proxy ya desplegado y accesible por red, con al menos una
  virtual key creada — ver [Desplegar un LiteLLM Proxy](../guides/litellm_proxy_setup.md).

## 2. Reglas de Negocio

| Regla | Descripción | Impacto si se viola |
|---|---|---|
| **Un cliente por fuente** | Cada fuente de uso tiene su propio cliente, config y credenciales (ISP); desde 3.0.0 la única incluida es LiteLLM (`LiteLLMUsageClient`) | Cada cliente dependería de configuración y credenciales de otra fuente |
| **Contrato común** | Todo cliente expone `get_usage()` invocable sin argumentos y devuelve `UsageSnapshot` (`UsageSource`) | Un agregador tendría que conocer cada fuente concreta para consultarla |
| **La clave propia no va en la URL** | Sin `key` (o con la misma clave de la cabecera), LiteLLM consulta la clave de la cabecera y no se envía `?key=`; con otra `key`, esa sí va en la URL (y en los logs): se recomienda pasar su hash SHA-256 | La clave quedaría escrita en los logs y en los proxies intermedios |
| **Una línea por consulta** | LiteLLM `/key/info` no desglosa por fecha ni modelo: el snapshot trae el spend acumulado de la clave, en USD | Se mostraría un desglose por fecha o modelo que LiteLLM no devuelve |
| **Coste puede ser `None`** | Una fuente que no reporte coste en USD deja `UsageLineItem.cost_usd` en `None` | Un coste inventado (0 USD) se confundiría con uso gratuito |
| **Sin lectura implícita de entorno** | Las configs no leen variables de entorno por sí solas; usa `litellm_usage_config_from_env()` (`DOC_ORGANIZE_LITELLM_BASE_URL`, `DOC_ORGANIZE_LITELLM_VIRTUAL_KEY`) explícitamente | La librería usaría credenciales del entorno sin que el consumidor lo decida |

### Límites y Restricciones

❌ No pagina ni acumula histórico entre snapshots

## 3. Casos de Uso

### Flujo principal

```mermaid
sequenceDiagram
    participant App as Consumidor
    participant LiteLLM as LiteLLMUsageClient
    participant Proxy as LiteLLM Proxy

    App->>LiteLLM: get_usage(key=None)
    LiteLLM->>Proxy: GET /key/info (clave en la cabecera, no en la URL)
    Proxy-->>LiteLLM: {"info": {"spend": ...}}
    LiteLLM-->>App: UsageSnapshot(source=litellm)
```

Cualquier cliente de uso devuelve la misma forma (`UsageSnapshot`), sea cual sea el
origen de los datos — ver `UsageSource` en la referencia técnica.

### Flujos alternativos y de error

- **Credencial inválida/expirada** (401/403): `UsageSourceAuthError`.
- **Red caída o timeout**: `UsageSourceConnectionError`.
- **Cualquier otro error de la API**: `UsageSourceError`.

## 4. Criterios de Aceptación

*Pendiente de QA: esta sección se completará cuando el equipo QA valide los criterios.*

## 5. Glosario y Términos

*No aplica para este módulo.*
