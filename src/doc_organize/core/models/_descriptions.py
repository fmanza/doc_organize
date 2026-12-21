"""Descripciones de campos compartidas entre modelos de configuración HTTP."""

_HTTP_TIMEOUT_DESC = "Timeout de las peticiones HTTP, en segundos"
_HTTP_RETRIES_DESC = (
    "Reintentos ante timeout o error de red/transporte; 0 (por defecto) no reintenta. Las respuestas HTTP no se "
    "reintentan, salvo 429/503 (`rate_limit_retries`). Ojo: reintentar un POST que hizo timeout puede cobrarse dos veces "
    "si el proxy sí lo recibió (L-3b)"
)
_HTTP_RATE_LIMIT_RETRIES_DESC = (
    "Reintentos ante una respuesta 429 o 503 (D5, 2.0.0), esperando lo que pida `Retry-After` o, si no lo trae, "
    "`retry_backoff_s` doblado en cada intento; la espera es compartida por todas las llamadas del cliente. 0 no reintenta"
)
_HTTP_MAX_RETRY_WAIT_DESC = "Tope de cada espera ante 429/503, en segundos (aunque `Retry-After` pida más)"
_HTTP_RETRY_BACKOFF_DESC = "Espera base entre reintentos, en segundos: se duplica en cada intento (0.5, 1, 2...) (L-3b)"
