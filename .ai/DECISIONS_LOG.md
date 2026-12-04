# DECISIONS LOG — doc_organize

Registro cronológico de decisiones arquitectónicas, técnicas y de proceso.
Formato: **Decisión → Alternativas descartadas → Razón → Impacto actual**.
Fuente: `.github/prompts/doclink_extractor_plan.md` (historial de revisiones 1–12).

> Este documento reemplaza una versión anterior que registraba decisiones de otra librería
> (motores de base de datos) — la encarnación previa de este mismo repositorio. Ver
> `.ai/architecture.md`.

---

## Revisión 1–3 — Identidad de proyecto, hashing, caché

**Decisión**: SHA-256 (no SHA-3) como único algoritmo de hashing, centralizado en
`utils/hash_utils.hash_file()`; caché en SQLite+WAL (no JSON) desde el principio.
**Alternativas descartadas**: SHA-3 (documentación previa fabricada lo mencionaba, nunca se
implementó); `cache.json` plano.
**Razón**: SQLite+WAL permite lecturas concurrentes durante escrituras, sin necesitar backup/rollback
manual; SHA-256 es el estándar de facto y ya soportado nativamente sin dependencias.
**Impacto actual**: precedente reutilizado para `auth.db` (revisión 8) — cuando hace falta
concurrencia real, SQLite, no JSON+lock salvo que la escritura sea genuinamente infrecuente
(`projects.json` sí se quedó en JSON: creación de proyecto es rara, no un hot path).

## Revisión 4 — OCR: spike empírico, no suposición

**Decisión**: `ocr_required` se detecta por `confidence.parse_score` siendo `NaN` (sin capa de
texto nativa), verificado con un spike real (3 documentos de prueba), no una suposición de diseño.
**Alternativas descartadas**: heurísticas basadas en extensión o tamaño de archivo.
**Razón**: la única forma fiable de saber si Docling extrajo texto real es preguntarle a Docling.
**Impacto actual**: reveló un hallazgo no previsto — `docling[rapidocr]` es necesario como
dependencia obligatoria para que el OCR funcione en absoluto (Docling no trae motor OCR por
defecto).

## Revisión 6 — REQ-008, gestión de proyectos

**Decisión**: cada proyecto es una carpeta con su propia `Conversión/`, `cache.db`, `duplicados/`;
registro central en `~/.doc_organize/projects.json` (JSON + `asyncio.Lock` + escritura atómica).
**Alternativas descartadas**: SQLite desde el principio (se descartó por baja frecuencia de
escritura — crear un proyecto es una acción rara y deliberada, no un hot path).
**Razón**: proporcionalidad — la complejidad de SQLite no se justifica para este patrón de acceso.
**Impacto actual**: si la concurrencia real desde `web/` lo exige en el futuro, migrar a SQLite
sigue siendo el camino documentado (mismo precedente que `cache.db`).

## Revisión 7 (❌ SUPERSEDIDA) — Autenticación por cookie de credencial única

**Decisión original**: cookie de sesión cuyo valor era el propio `DOC_ORGANIZE_API_TOKEN`
compartido, aditiva al bearer token existente.
**Por qué se descartó**: incompatible con el requisito posterior de multi-usuario/multi-tenant — no
hay forma de distinguir usuarios ni de cerrar una sesión sin invalidar todas.
**Impacto actual**: nunca se implementó; sustituida íntegramente por la revisión 8. Se conserva en
el PLAN como historial de decisión, no se borró.

## Revisión 8 — Autenticación multi-usuario y multi-tenant

**Decisión**: sesión por cookie (`HttpOnly`+`SameSite=Strict`) obtenida vía `/login`
(usuario+contraseña+tenant); tenants/usuarios/sesiones en SQLite+WAL (`auth.db`); contraseñas con
`hashlib.scrypt` (parámetros OWASP) + salt por usuario, sin dependencia nueva.
**Alternativas descartadas**: token en URL + `sessionStorage` (riesgo XSS); HTTP Basic Auth (el
navegador reenvía credenciales a cualquier origen, reabre CSRF); delegar en un reverse proxy externo.
**Razón**: el bearer token compartido no es utilizable por un navegador real sin JavaScript que lo
inyecte — hallazgo de Fase D-2a. La cookie con `SameSite=Strict` es la mitigación CSRF nativa
moderna.
**Impacto actual**: el bearer compartido (`DOC_ORGANIZE_API_TOKEN`) se retiró por completo.
`tenant_id` en `ProjectRegistry` nunca se lee de un parámetro que el cliente controle, siempre de la
sesión — invariante que cualquier ruta nueva debe respetar.

## Revisión 8, sub-paso 3 — Uniqueness de proyecto por tenant, no global

**Decisión**: el nombre de un proyecto es único **dentro de su tenant**, no globalmente — dos
tenants distintos pueden tener un proyecto con el mismo nombre.
**Razón**: consistente con el aislamiento entre tenants ya establecido para `AuthStore` (username
único por tenant, no global).
**Impacto actual**: `root_path` sigue siendo `<base_location>/<name>/` sin subcarpeta de tenant — si
dos tenants comparten literalmente la misma `base_location` con el mismo nombre, la colisión es
física (carpeta ya existe), no de registro. Limitación conocida, documentada en el docstring de
`ProjectRegistry.create_project`.

## Revisión 10 — WebSocket, no Server-Sent Events, para progreso

**Decisión**: progreso de escaneo/conversión vía WebSocket (`WS /api/projects/{name}/scan`).
**Alternativas descartadas**: SSE (una versión previa del PLAN, ya corregida, lo daba por elegido).
**Razón**: registrada en `.github/adr/001-sse-vs-websocket.md` (ADR corregido tras encontrarse
desalineado con la decisión real).
**Impacto actual**: `BaseHTTPMiddleware` (usado por `AuthMiddleware`) no intercepta conexiones
WebSocket — cualquier ruta WS nueva debe autenticar la sesión a mano
(`web/auth.py::authenticate_session()`), no asumir que el middleware ya la protege.

## Revisión 10 — `ScanCommand` extraído a módulo propio (`scan/`)

**Decisión**: mover `ScanCommand`/`ScanSummary` de `main.py` a `scan/scan_command.py`.
**Razón**: pasó a ser orquestación compartida entre el CLI y la web (Fase D-2b); dejarlo en
`main.py` habría obligado a `web/` a importar del módulo del CLI, acoplando dos entry points de
orquestación que deben ser independientes.
**Impacto actual**: `main.py` reexporta `ScanCommand`/`ScanSummary` — `from doc_organize.main import
ScanCommand` sigue funcionando, sin romper imports existentes.

## Revisión 11 — Duplicates Resolver: nunca confiar en rutas de archivo del cliente

**Decisión**: `POST /api/projects/{name}/duplicates/resolve` recalcula los grupos de duplicados en
el servidor (re-escaneo vía `folders.json`) y solo acepta la elección del usuario si coincide con un
miembro real de un grupo recién detectado — nunca acepta una ruta de archivo directamente del
cliente.
**Alternativas descartadas**: que el cliente reenviara el `DuplicateGroup` completo (incluidas
rutas) tal como lo recibió — habría permitido mover un archivo arbitrario del servidor.
**Razón**: hallazgo de seguridad encontrado en el propio AUDIT_PLAN, antes de escribir código.
**Impacto actual**: `DuplicateGroup.group_id` (uuid4, nuevo en cada `find_duplicates()`) no sirve
para correlacionar el `GET` inicial con el `POST` de resolución — se usa una clave estable derivada
del contenido (`_group_key`, sha256 de las rutas ordenadas) en su lugar.

## Revisión 12 (`§15`, la parte de documentación la sustituye la Revisión 17) — CI real vs. documentación heredada

**Decisión**: la matriz de CI (`tests.yml`) se amplió a Python 3.10–3.14 para coincidir con
`requires-python >=3.10` (`pyproject.toml`); `docs.yml` se corrigió de `zensical build` (binario no
declarado como dependencia) a `mkdocs build --strict`.
**Razón**: verificación del repo real reveló que ninguno de los dos coincidía con lo que el propio
proyecto declaraba soportar/usar. La decisión de mantener MkDocs (no migrar a Zenical/Zensical) ya
estaba tomada explícitamente en el historial archivado (`.ai/doc_old/ZENICAL_MIGRATION_STATUS_UPDATE.md`,
"Opción B: mantener MkDocs ahora, Zenical después") — `docs.yml` apuntando a zensical contradecía
esa propia decisión.
**Impacto actual**: `mkdocs build --strict` es el comando de validación real (documentado en
`.github/instructions/sync.instructions.md`). No asumir que `zensical` es una herramienta disponible
en este proyecto.

## Revisión 9 (parcialmente reemplazada por la Revisión 16) — Roles, gestión de usuarios y usuario admin por defecto

> El modelo de `Role` **por tenant** y el bootstrap automático en `create_tenant()` descritos aquí
> dejaron de ser ciertos el 2026-09-11 (Revisión 16): `Role` es ahora global (`name` único en toda
> la instalación) y solo el tenant `DEFAULT_TENANT_ID` recibe bootstrap automático. Se conserva esta
> entrada íntegra como historial de la decisión original (por qué se introdujo `Role` en absoluto),
> no como descripción del comportamiento actual.

**Decisión**: `Role` (rol reutilizable por tenant, `is_admin` + lista de proyectos permitidos) en vez
de flags sueltos en `User`, o un motor RBAC granular por acción; `AuthStore.create_tenant()` crea
automáticamente, en una única transacción, un rol `admin` y un usuario `admin`/`admin` marcado
`must_change_password=True`; `require_project_access`/`require_admin` como dependencies de FastAPI
declaradas por firma en cada ruta `{name}`-scoped, no lógica repetida dentro de cada handler.
**Alternativas descartadas**: `is_admin`/`allowed_projects` directos en `User` (duplica configuración
usuario a usuario, sin rol reutilizable); permisos granulares leer/escribir por proyecto (nadie lo
pidió, sobre-ingeniería); contraseña `admin`/`admin` sin ninguna mitigación (credencial pública
conocida, expuesta indefinidamente si nadie la cambia).
**Razón**: sin un bootstrap automático no había forma de crear el primer usuario de un tenant nuevo
(gap real, no solo teórico — no existía ningún comando CLI ni ruta web para ello antes de esta
revisión). `must_change_password` cierra la ventana de exposición de la credencial por defecto sin
renunciar a la conveniencia de un admin/admin conocido para el primer login.
**Impacto actual**: `create_user()` acepta `role_id` opcional — si se omite, se resuelve al rol admin
del tenant (siempre existe), preservando el comportamiento previo a esta revisión (todo usuario
nuevo gestionaba todos los proyectos del tenant por igual) sin romper ningún llamador existente.
Migración idempotente en `AuthStore.__aenter__` (`ALTER TABLE` + backfill) para bases de datos
creadas antes de esta revisión: usuarios preexistentes sin rol se retro-asignan siempre al rol admin
del tenant, nunca a un rol restringido — nunca reduce accesos.

## Revisión 9, sub-paso 2 — Endurecimiento tras AUDIT_CODE

**Decisión**: `create_tenant`/`create_role`/`create_user` capturan `aiosqlite.IntegrityError` en el
`INSERT` (no solo el `SELECT` previo) y lo traducen a la excepción de dominio correspondiente;
`update_role` exige `project_names` explícito al degradar `is_admin` de `True` a `False`; `role_id`
pasa a ser obligatorio en `POST /api/users`; el selector de proyectos de un rol en `/admin/users` pasa
de texto libre separado por comas a checkboxes de los proyectos reales del tenant.
**Alternativas descartadas**: dejar el pre-check (`SELECT` antes del `INSERT`) como única defensa
contra duplicados — funciona en el caso común pero deja una ventana de carrera real entre dos
peticiones concurrentes; dejar `update_role` vaciando `project_names` en silencio al degradar un rol
admin sin pedirlo explícitamente.
**Razón**: hallazgos de AUDIT_CODE sobre la implementación de roles/usuarios (revisión 9, sub-paso 1).
El pre-check de duplicados seguía el mismo patrón usado desde la revisión 8 para tenants/usuarios —
esta revisión lo corrige ahí también, no solo en el código nuevo de roles. `role_id` opcional en
`AuthStore.create_user()` seguía siendo el default correcto para llamadores internos (preserva
compatibilidad tras la revisión 9, sub-paso 1); el problema era exponer ese default hasta la API
pública de gestión de usuarios, no el default en sí.
**Impacto actual**: ningún cambio de firma pública salvo `CreateUserRequest.role_id` (ahora
obligatorio en la API HTTP, ver `docs/api/index.md`); `AuthStore.create_user()` mantiene `role_id`
opcional para no romper compatibilidad interna. `update_role` con `is_admin=False` y sin
`project_names` ahora lanza `AuthError` en vez de vaciar la lista en silencio — cualquier integración
existente que dependiera de ese vaciado implícito debe pasar `project_names=[]` explícitamente.

## Revisión 13 (hallazgo de `allowed_scan_roots` reemplazado por la Revisión 16) — Auditoría de seguridad post-revisión 9: `allowed_scan_roots`, cookie `Secure`, rate limiting de login

> `Role.allowed_scan_roots` (la allow-list explícita descrita aquí) se retiró el 2026-09-11
> (Revisión 16) en favor de un acceso de escaneo **implícito**: la única raíz permitida para un rol
> restringido es `project.root_path` de cada proyecto en `project_names`, sin ninguna lista
> configurable aparte. La cookie `Secure` y el `LoginRateLimiter` descritos en esta misma revisión
> siguen vigentes tal cual, sin cambios.

**Decisión**: `Role.allowed_scan_roots: list[str]` (default `[]`) como allow-list explícita de
raíces del sistema de archivos que un rol no-admin puede escanear vía `WS
/api/projects/{name}/scan`; cookie de sesión marcada `Secure` cuando `request.url.scheme ==
"https"`; `LoginRateLimiter` en memoria (`app.state.login_rate_limiter`) que bloquea `POST /login`
60s tras 5 fallos consecutivos del mismo `(tenant_id, username)`.
**Alternativas descartadas**: para el hallazgo de rutas de escaneo, (a) restringir la elección de
carpeta nueva a roles `is_admin=True` únicamente — más simple, pero le quita a los roles
restringidos la posibilidad de añadir carpetas de origen nuevas por su cuenta; (b) solo documentar
el riesgo sin tocar código. El usuario, consultado explícitamente, eligió la allow-list por rol
(opción (c)) por preservar la autonomía de los roles restringidos. Para la cookie, marcar `Secure`
incondicionalmente — descartado porque rompe el flujo sobre HTTP puro (loopback, tests con
`httpx.AsyncClient`/`http.cookiejar`, que no reenvía cookies `Secure` fuera de HTTPS).
**Razón**: auditoría de seguridad (`/security-review`) encontró que `FolderValidator` solo valida
existencia/redundancia de una ruta, nunca su procedencia — un rol restringido a `project_names`
concretos podía indicar cualquier ruta legible por el proceso servidor (incluidos proyectos de
otros tenants), evadiendo por completo esa restricción y exfiltrando sus documentos vía
`export.zip`. La cookie sin `Secure` permitía que el token de sesión viajara en claro sobre HTTP en
modo no-loopback. La ausencia de rate limiting en `/login`, combinada con el admin/admin de
bootstrap (slug de tenant determinista), permitía fuerza bruta sin fricción antes del primer login
legítimo.
**Impacto actual**: un rol no-admin sin `allowed_scan_roots` asignadas explícitamente **no puede
escanear ninguna ruta externa** (antes sí podía, de forma no intencionada) — cualquier tenant en
producción con roles restringidos debe recibir esa asignación de un admin tras desplegar esta
versión, o esos roles no podrán iniciar ningún escaneo nuevo. `Role.allowed_scan_roots` persiste en
tabla nueva `role_scan_roots` (mismo patrón que `role_projects`, sin migración manual). Detalle
completo, hallazgos y evidencia: `.ai/sessions/2026-08-29/TRACEABILITY.md`. Cierra v0.2.0
(`CHANGELOG.md`, primera versión con changelog formal del proyecto).

## Revisión 14 — Tailwind CSS (CDN) obligatorio para plantillas `web/`

**Decisión**: Tailwind CSS vía `<script src="https://cdn.tailwindcss.com">` en `base.html` (play
CDN, sin toolchain de build) como único mecanismo de estilo para las plantillas Jinja2 de `web/`;
se retira el bloque `<style>` global de `base.html` y las 9 plantillas existentes se migran a
clases utilitarias inline.
**Alternativas descartadas**: mantener CSS propio en `<style>`/ficheros `.css` (obliga a alternar
contexto `.css`/`.html.j2` al generar UI con asistentes IA, motivo explícito de esta decisión);
Tailwind con build real (`@tailwindcss/cli`, PostCSS) — descartado por ahora al no existir pipeline
de frontend en el proyecto (app interna, sin bundler).
**Razón**: decisión explícita del usuario, no una elección técnica autónoma — se solicitó Tailwind
como obligatorio tras evaluar la alternativa de dejarlo como opción a futuro.
**Impacto actual**: toda plantilla nueva o modificada en `web/templates/` debe usar clases Tailwind
en vez de CSS a medida; `.error`/`.missing` (clases CSS ad-hoc previas) desaparecen, sustituidas por
utilidades equivalentes (`text-red-700`, etc.) directamente en cada plantilla. El CDN de Tailwind
requiere red disponible en el navegador del cliente en cada carga de página (no hay fallback
offline) — asumible para una interfaz de administración interna; revisar si se vuelve un problema
real antes de invertir en un build local. Ver `.github/SHARED_INSTRUCTIONS.md` §"Plantillas Jinja2
(módulo web/)".

## Revisión 15 — Extensión `.html.j2` para las plantillas de `web/`

**Decisión**: las 9 plantillas de `web/templates/` (incluida `base.html.j2`, referenciada como
`base.html` en la revisión 14) pasan de `.html` a `.html.j2`; actualizadas todas las referencias
`{% extends "..." %}` y los nombres pasados a `TemplateResponse(request, "...", ...)` en
`web/app.py` y `web/routes/*.py`.
**Alternativas descartadas**: mantener `.html` (la convención previa, elegida en su momento por ya
estar establecida en el árbol y evitar renombrar sin necesidad funcional).
**Razón**: decisión explícita del usuario — quiere que el editor distinga por extensión qué
ficheros llevan sintaxis Jinja2 de cuáles son HTML estático, consistente con la recomendación
original de `.github/SHARED_INSTRUCTIONS.md` §"Plantillas Jinja2 (módulo web/)".
**Impacto actual**: `Jinja2Templates(directory=...)` sigue apuntando a `web/templates/` sin cambios
(no depende de la extensión); toda plantilla nueva debe usar `.html.j2` desde el principio. Ningún
cambio de comportamiento en tiempo de ejecución — verificado con la suite de tests de `web/`
(85 tests) tras el renombrado.

## Revisión 16 — Rediseño Tenant/Role/User: bootstrap de fábrica, `Role` global, acceso de escaneo implícito, `is_instance_admin`

**Decisión**: (1) `AuthStore` aprovisiona de fábrica, en `__aenter__()` y solo para
`DEFAULT_TENANT_ID`, un rol `admin` + usuario `admin`/`admin` (`is_instance_admin=True`), sin
aprovisionamiento manual previo por CLI — `create_tenant()` para cualquier otro tenant ya no crea
ningún rol/usuario. (2) `Role` deja de tener `tenant_id`: `name` único **globalmente**, asignable a
usuarios de tenants distintos. (3) `Role.allowed_scan_roots` se retira; el acceso de escaneo de un
rol no-admin pasa a ser implícito (`project.root_path` de cada proyecto en `project_names`). (4)
Nuevo `User.is_instance_admin`, independiente del `is_admin` de un rol: gestiona cualquier tenant
(pantalla "Tenants y usuarios") y recursos de instancia (config de IA, plantillas de taxonomía).
(5) La cuenta de fábrica no puede completar `POST /login` en modo no-loopback mientras conserve su
contraseña — se rechaza el login en sí. (6) Nuevo `User.is_blocked`: invalida todas las sesiones
activas del usuario en la misma transacción que lo fija.
**Alternativas descartadas**: para (5), permitir el login y reforzar solo el bloqueo de rutas
posteriores (`must_change_password`) — descartado porque `/change-password` ya exige sesión creada,
así que un atacante que adivinara la contraseña de fábrica podría cambiarla él mismo (toma de
control) antes de que el admin real completara su primer login. Para (2)/(7 más abajo), un ACL
completo de "rol pertenece a tenant X" para impedir compartir un rol entre tenants — rechazado por
sobre-ingeniería no pedida; se optó por visibilidad (usuarios asignados, filtrados por tenant en
`/admin/roles`) en vez de un mecanismo de aislamiento nuevo.
**Razón**: petición explícita del usuario (`.github/prompts/tenant_role_user_redesign.prompt.md`),
con 3 decisiones de seguridad ya resueltas en el propio prompt de entrada (bootstrap de fábrica con
bloqueo de login, acceso de escaneo implícito, nivel de instancia separado) y 4 puntos (1 Alto + 3
Medio) cerrados en AUDIT_PLAN antes de IMPLEMENT — ver
`.ai/sessions/2026-09-11-tenant-role-user-redesign/00_PLAN.md` para el detalle completo de ambas
fases.
**Impacto actual**: **breaking change** en la API pública de `AuthStore` —
`create_role/get_role/update_role/delete_role/list_roles/can_access_project` pierden el parámetro
`tenant_id`; `Role.allowed_scan_roots` desaparece del modelo y de `/api/roles*`. `tenant create`
(CLI) ya no aprovisiona un usuario automático para tenants que no sean `DEFAULT_TENANT_ID` —
cambio de comportamiento deliberado, no regresión. Migración de esquema idempotente en
`AuthStore._migrate_schema()`: `roles` se reconstruye sin `tenant_id` (procedimiento oficial de
SQLite para tablas con FK/UNIQUE compuesto — `foreign_keys=OFF`/tabla nueva/copia/`DROP`/`RENAME`/
`foreign_keys=ON`), desambiguando por nombre si dos tenants tenían un rol homónimo; `is_instance_admin`
se retro-asigna a los admins del tenant `default`, o al usuario más antiguo de la instalación si no
había ninguno — nunca deja una instalación migrada sin ningún `is_instance_admin` (escape hatch de
CLI si aun así hiciera falta corregirlo: `user set-instance-admin`). (7) Riesgo residual aceptado,
no bloqueante: un rol global compartido entre tenants puede ser editado por el admin de cualquiera
de ellos sin que el otro se entere — mitigado con visibilidad, no con un ACL nuevo (ver
"Alternativas descartadas"). Detalle completo, hallazgos y evidencia:
`.ai/sessions/2026-09-11-tenant-role-user-redesign/{00_PLAN,TRACEABILITY}.md`. Sigue sin cerrar
version (`CHANGELOG.md` `[Unreleased]`, pendiente de bump de `pyproject.toml`).

## Revisión 17 — Documentación con Zensical (L-13b, 0.10.0)

**Decisión**: `zensical.toml` sustituye a `mkdocs.yml`; el extra `docs` declara `zensical` y `mkdocstrings-python`
y `docs.yml` ejecuta `zensical build --strict`. `scripts/build_docs_zip.py` solo admite `--builder zensical`.
**Razón**: la Revisión 12 descartó Zensical porque no era una dependencia declarada y no estaba claro que soportara
mkdocstrings. En 2026-10-31 se verificó empíricamente (zensical 0.0.74 + mkdocstrings-python 2.0.10, configuración en
`[project.plugins.mkdocstrings.handlers.python]`): 35 páginas y la referencia de API se construyen con `--strict`.
doc_organize_web ya publica con Zensical y el usuario pidió alinear ambos repos en la 0.10.0.
**Impacto actual**: `zensical build --strict` es el comando de validación. El sitio de **contexto** de los proyectos
(`context/mkdocs_generator.py`, `MkDocsGenerator`) sigue generando un sitio mkdocs y no se toca en esta versión.

## Revisión 18 — Sin fine-tuning por proyecto; medir antes de cambiar la clasificación (2.6.0)

**Decisión**: (1) No se reentrena ni se ajusta (fine-tuning, LoRA) el modelo de lenguaje por proyecto. La adaptación por
proyecto se hace con contexto (catálogo, perfil), ejemplos recuperados de decisiones de personas y, cuando haya
suficientes decisiones, un clasificador ligero sobre los embeddings ya guardados. (2) Ningún cambio que altere la
clasificación por defecto entra sin pasar el protocolo de `docs/guides/medir_clasificacion.md` (comparación pareada,
no inferioridad de −3 puntos, tramo bloqueado y, para cambiar valores por defecto, un segundo corpus).
**Razón**: con decenas de documentos por proyecto, la literatura revisada no muestra ventaja del ajuste fino sobre
ejemplos en el prompt o un clasificador ligero, y el coste (servir un adaptador por proyecto, reentrenar al cambiar el
catálogo, datos personales dentro de los pesos) es alto. Sobre la medición: la referencia de CALIDAD_VD tiene 150
documentos (±7 puntos) y las mejoras de la 2.0 (+0,7 a +2 puntos) no se distinguían del ruido.
**Reabrir si**: un proyecto acumula cientos de decisiones por valor y el clasificador ligero se estanca por debajo del
LLM, o el modelo de `classify` deja de ser intercambiable por proyecto.
**Impacto actual**: 2.6.0 añade la medición (`compare_classifications`, métricas por valor, `scripts/benchmark/`) sin
cambiar ninguna clasificación. Detalle: `.ai/sessions/2026-11-27-precision-contexto/{ANALISIS_MEJORAS,PLAN}.md`
(§8.2 y §9 del análisis).


## Revisión 19 — Modelo de `classify` en el despliegue local: qwen2.5:14b, sin cambiar la recomendación (2026-11-28)

**Decisión**: (1) En el despliegue local de LiteLLM (`deploy/litellm/config.yaml`, no versionado), el alias
`doc-organize-classify` pasa de `qwen2.5-coder:14b` a `qwen2.5:14b`, con `num_ctx` 12288 y `temperature` 0, los mismos
parámetros que en la medición. (2) La librería no cambia de modelo recomendado ni ningún valor por defecto: el cambio
no pasa la puerta en el tramo bloqueado.
**Medición** (F0, `scripts/benchmark/run.py`, IA sobre toda la referencia, 2 repeticiones sin caché, ruido ≤ 0,02):

| Tramo | Eje | coder-14b | qwen2.5:14b | Diferencia, IC 95 % | Mayoría | Puerta |
|---|---|---|---|---|---|---|
| calibración (100) | dominio | 0,46 | 0,53 | +0,07 [0,01, 0,14] | 0,35 | pasa |
| calibración (100) | tipo | 0,67 | 0,79 | +0,12 [0,04, 0,19] | 0,55 | pasa |
| bloqueado (50) | dominio | 0,46 | 0,60 | +0,14 [0,00, 0,28] | 0,34 | no inferior, sin mejora |
| bloqueado (50) | tipo | 0,68 | 0,72 | +0,04 [−0,10, 0,18] | 0,48 | no pasa |

Referencia con kappa 0,63 (dominio) y 0,60 (tipo) frente a un etiquetado a ciegas de 50 documentos. Reglas sin IA: 0,20
en los dos ejes, por debajo de la mayoría.
**Alternativas descartadas**: qwen3.5:9b, el mejor en dominio en calibración (0,64; +0,18 [0,09, 0,27]) y el más rápido
(11 s/documento), pero no inferior en tipo (−0,01 [−0,11, 0,10]; asigna `politica` 23 veces frente a 5). Mantener
coder-14b: peor en las dos particiones y los dos ejes, y el más lento (36 s/documento frente a 20).
**Razón**: el cambio local es reversible y todos los datos van a su favor; el tramo bloqueado de 50 documentos solo
detecta efectos muy grandes, y la Revisión 18 exige un segundo corpus para cambiar valores por defecto.
**Reabrir si**: un segundo corpus o una referencia ampliada (≥ 150 documentos en el tramo bloqueado) confirma o
contradice la mejora; o se corrige `politica` en qwen3.5:9b. Ningún modelo asigna nunca `mejora-medicion` (9
documentos en la referencia): revisar la plantilla o el prompt antes de comparar más modelos.
**Impacto actual**: solo el despliegue local. Los informes (con nombres de documentos) están fuera del repositorio.
En el mismo despliegue, `doc-organize-taxonomy-design` y `doc-organize-agent` pasan a `qwen3.8:27b` (32k): coder-14b
entra en bucle como agente (MEDICION_M8) y qwen3.8:27b es el único con ediciones medidas (MEDICION_M10). Antes,
LiteLLM repartía cada alias entre una entrada de `config.yaml` y otra de su base de datos con modelos distintos; se
borraron las de la base de datos.

## Revisión 20 — Plantillas incluidas corregidas (2.10.0); sin puntuador nuevo de los ejes que organizan (2026-12-03)

**Decisión**: (1) Las palabras clave de las tres plantillas empaquetadas se reescriben para cómo puntúa
`score_catalog` (pocas, frases propias del tema o del tipo, ningún término compartido entre valores) con los mismos
slugs; las SGI añaden el eje de etiqueta `marcos`. `calidad` trae además descripciones y perfil nuevos; en las SGI, lo
que lee la IA no cambia. (2) No se añade un modo de puntuación de los ejes que
organizan como `AxisRuleScorer` (G49 de doc_organize_web): no pasa la puerta. (3) `TaxonomyRulesReport.improves_on`
no cambia (G50 de doc_organize_web, descartado).
**Medición de (1)** (`check_taxonomy_rules`, umbral 0,5, colección real de 2506 documentos; acierto aproximado del tipo
con los documentos cuyo nombre dice qué son): tipos incoherentes 82 → 3 % (`calidad`), 42 → 6 % (`sgi-integrado`) y
31 → 1 % (`sgi-iso27001`); la cobertura baja (lo que se asignaba eran sobre todo empates). Mismo patrón en otras dos
colecciones (739 y 213 documentos). Con la IA (`ai_scope="all"`, qwen2.5:14b, 50 documentos por plantilla cuyo nombre
dice su tipo, pareado, versión completa con descripciones y perfil nuevos): `calidad` 0,78 → 0,92 (+0,14 [0,04, 0,26],
mejora); `sgi-integrado` 0,86 → 0,82 (−0,04 [−0,14, 0,06]) y `sgi-iso27001` 0,96 → 0,96 (0,00 [−0,08, 0,08]): no son no
inferiores (margen −0,03), así que en ellas solo cambian palabras clave, orden y el eje `marcos`.
**Medición de (2)** (F0, calibración, 100 documentos, solo reglas, frente a las reglas v1; ablaciones `terms` y
`terms_title` de `scripts/benchmark/run.py`):

| Variante | Dominio | Tipo | Puerta |
|---|---|---|---|
| `terms` | 0,20 → 0,24 [−0,07, 0,14]; F1 macro 0,25 → 0,23 | 0,20 → 0,47 [0,12, 0,41] | no (dominio inferior en F1 macro) |
| `terms_title` | 0,20 → 0,29 [−0,02, 0,20]; F1 macro 0,25 → 0,31 | 0,20 → 0,54 [0,19, 0,47]; F1 macro 0,14 → 0,39 | no (tipo por debajo de la mayoría, 0,55; dominio sin mejora) |

**Razón de (3)**: «documentos cubiertos sin conflicto» empeora en 4 de los 6 ejes con las plantillas de (1), cuya mejora
es de precisión, y una palabra clave genérica la infla: sin referencia, ninguna métrica de reglas ve si aciertan.
**Reabrir (2) si**: una segunda referencia etiquetada, o el tramo bloqueado, confirma `terms_title` por encima de la
mayoría; es la variante que más mejora el tipo (el tipo suele estar en el nombre del documento).
**Impacto actual**: (1) cambia los contextos construidos con una plantilla incluida al reconstruirlos; las decisiones
siguen valiendo. Los informes (con nombres de documentos) están fuera del repositorio.

## Revisión 21 — `sgi-integrado` con dominios y tipos nuevos, sin perfil (2.11.0) (2026-12-03)

**Decisión**: `sgi-integrado` añade los dominios `personas`, `proteccion-datos` y `cumplimiento-legal`, los tipos
`acuerdo` y `guia`, y los marcos `lopdgdd`, `lssi`, `iso-14001` y `nist-csf` (antes LOPDGDD era palabra clave de
`rgpd`). No se quita ni se renombra ningún slug. `riesgos`, `incidencia`, `cadena-suministro`, `tecnologia`,
`registro-evidencia` y `certificado` cambian de palabras clave; en el orden, `guia` va antes que `manual`, `politica`
y `procedimiento`, y `cumplimiento-legal` (el más genérico) al final de los dominios. Sigue sin perfil.
**Por qué**: en la colección real de 2506 documentos había familias enteras sin valor (acuerdos y consentimientos
firmados, guías CCN-STIC, documentos de personal y de protección de datos), `registro-evidencia` no llegaba nunca al
umbral (5 términos con su slug, hacían falta 3) y `riesgos` se quedaba con casi todo (387 documentos).
**Medición** (reglas, `check_taxonomy_rules`, umbral 0,5; acierto aproximado con lo que dice el nombre del documento):
tipos, cobertura 35 → 47 %, coherentes 34 → 56 %, incoherentes 9,6 → 6,3 %; en las colecciones de 739 y 213
documentos, incoherentes 23 → 19 % y 36 → 25 %. Dominios: cobertura 30 → 37 % con los mismos incoherentes y reparto
más equilibrado (`riesgos` 387 → 77); en la de 739, cobertura 56 → 53 %. Con la IA (`ai_scope="all"`, qwen2.5:14b,
60 documentos estratificados por tipo y dominio según su nombre, pareado): tipo 0,70 → 0,79 (+0,09 [−0,09, 0,27]),
dominio 0,56 → 0,92 (+0,36 [0,19, 0,53]). La misma versión con perfil (contexto, desempates, glosario y ejemplos)
quedó por debajo de la sin perfil (−0,09 en tipo y en dominio): no se incluye.
**Sesgo conocido**: la referencia de dominio incluye documentos de los dominios nuevos, que la versión anterior no
podía acertar; la mejora del dominio en los dominios que ya existían es menor.
**Impacto actual**: un contexto construido con `sgi-integrado` tal cual tiene carpetas nuevas al reconstruirlo; las
decisiones siguen valiendo. Los informes (con nombres de documentos) están fuera del repositorio.

## Revisión 22 — `sgi-iso27001` con dominios y tipos nuevos, sin perfil (2.12.0) (2026-12-03)

**Decisión**: `sgi-iso27001` añade los dominios `incidentes`, `proveedores`, `operaciones-tecnologia`, `personas` y
`proteccion-datos`, los tipos `normativa-legal`, `guia`, `manual`, `acuerdo`, `plan` e `informe-auditoria`, y los
marcos `lopdgdd`, `iso-22301` y `nist-csf` (`iso-27002` gana la palabra clave «27002»). No se quita ni se renombra
ningún slug; `evidencia` queda para certificados y acreditaciones. `gobierno-seguridad` deja «presente politica»
(palabra clave del tipo `politica`), `control-acceso` y `cumplimiento` dejan frases que salen en cualquier documento
de un SGSI («control de acceso», «auditoria interna») y `gestion-riesgos` cambia «analisis de riesgos» por «riesgo
residual». Sin perfil.
**Por qué**: con 5 dominios y 4 tipos, la plantilla dejaba sin valor familias enteras (acuerdos, guías CCN-STIC,
documentos de personal y de protección de datos) y 312 de los unos 730 documentos con dominio estaban en conflicto.
**Lecciones** (para las plantillas que vengan): la palabra del slug cuenta como término, así que una frase clave que
la contiene (`gestion-incidentes` con «gestion de incidentes») acierta casi gratis; dos slugs con una palabra común
(«gestion») la comparten como término, y por eso el valor nuevo es `incidentes`; un valor con una palabra que sale en
cualquier texto («seguridad», «fisica» por «persona física») no llega a cobertura fiable y se descarta
(`seguridad-fisica`), y una frase que arrastra documentos ajenos se sustituye por otra más específica.
**Medición** (reglas, umbral 0,5; acierto aproximado con lo que dice el nombre del documento), colección de 2506
documentos: dominios incoherentes 17,2 → 7,5 %, coherentes 3,0 → 19,9 %, conflictos 312 → 196, cobertura 29,2 →
29,6 %; tipos coherentes 30,6 → 55,8 %, incoherentes 9,8 → 6,2 %, cobertura 29,5 → 45,5 %. En las colecciones de 739
y 213 documentos, dominios incoherentes 34,3 → 20,0 % y 61,9 → 38,1 %, pero los conflictos suben (126 → 138 y 57 →
66). Con la IA (`ai_scope="all"`, qwen2.5:14b, 60 documentos estratificados, pareado): tipo 0,43 → 0,96 (+0,54
[0,32, 0,71]), dominio 0,33 → 0,78 (+0,45 [0,30, 0,60]).
**Puerta**: el PLAN pedía bajar los conflictos de dominio a menos de la mitad (156) en la colección grande sin subirlos
en las otras; no se cumplió (más valores, más empates posibles). El mantenedor decidió publicar por la mejora con la
IA y la coherencia por reglas. El perfil no se midió: en `sgi-integrado` (Revisión 21) empeoraba.
**Sesgo conocido**: como en la Revisión 21, la referencia incluye documentos de los valores nuevos.

## Revisión 23 — Plantillas `ens`, `ia-iso42001` e `ia-reglamento-ue` (2.13.0) (2026-12-03)

**Decisión**: tres plantillas incluidas nuevas, sin perfil, escritas con las lecciones de la Revisión 22: palabras de
slug poco frecuentes y sin compartir, frases clave que no repiten la palabra del slug, como mucho 6 términos.
**`ens`**: dominios por grupos de medidas del Anexo II del RD 311/2022, con los códigos de las medidas como palabras
clave. Se probaron tres versiones. Con valores de 3 términos (slug, código y código con punto, o slug, código y una
frase), `control-acceso` se quedaba con casi todo porque «control» y «acceso» salen en cualquier texto; con códigos
solos tampoco subía la cobertura, porque los códigos aparecen en los nombres de fichero más que en el texto. Se
publica la versión con frases específicas: por reglas cubre poco (dominio en el 11 % de una colección real de 2506
documentos) pero se equivoca poco (1,4 % de dominios incoherentes con el código del nombre; tipos 59,8 % coherentes,
9,6 % incoherentes), y con la IA (60 documentos, referencia el código de la medida o el tipo que dice el nombre)
acierta el dominio en 35 de 36 (0,97) y el tipo en 23 de 26 (0,88). `normativa-interna` pasó a `normas-internas`
(compartía «normativa» con `normativa-legal`) y `aplicaciones-informacion` a `aplicaciones` («informacion» sale en
todo) tras la medición con la IA.
**`ia-iso42001` e `ia-reglamento-ue`**: dominios por cláusulas y controles del Anexo A de ISO/IEC 42001 y por bloques
de obligaciones del Reglamento (UE) 2024/1689. Medidas en una colección real de 91 documentos (implantación de ISO/IEC
42001 y plan de cumplimiento del RIA), con la referencia que da el nombre del documento: con la IA, tipo 38/38 y 25/25,
dominio 27/44 (0,61) y 12/20 (0,60); por reglas, dominio en el 29 % y el 13 %, tipo en el 26 % y el 43 %. Por reglas,
`competencias` e `impacto` no reciben ningún documento y `ficha-modelo` solo 3 de 21 fichas: sus palabras clave no
coinciden con cómo se escriben estos documentos. Queda para una revisión; la referencia de dominio por nombre es
discutible (fichas como ciclo de vida, cursos como competencias).
**Impacto actual**: ninguno sobre los contextos existentes; son plantillas nuevas.

## Revisión 24 — `calidad` pasa a `calidad-iso9001`; marcos nuevos en `sgi-integrado` (2.14.0) (2026-12-03)

**Decisión**: `calidad` y `sgi-integrado` se solapaban (las dos cubrían ISO 9001). Se mantienen las dos con papeles
distintos: `calidad-iso9001` para un sistema solo de calidad y `sgi-integrado` para varios referenciales a la vez.
**`calidad-iso9001`**: sustituye a `calidad`, con los dominios por bloques de ISO 9001 (contexto y liderazgo, riesgos y
oportunidades, recursos y competencia, operación) además de los cuatro de antes, y los tipos de las SGI; conserva
todos los slugs de `calidad` y su perfil (reglas de desempate y ejemplos ampliados). En una colección real de 2595
documentos, con la IA (60 documentos, referencia el tipo o el tema que dice el nombre) el tipo pasa de 0,31 a 0,85 y
el dominio de 0,45 a 0,91; por reglas, los tipos coherentes con el nombre pasan del 4,2 al 61,8 % y los incoherentes
del 5,4 al 5,9 %. El nombre `calidad` queda como alias obsoleto (`DEPRECATED_BUILTIN_ALIASES`): carga la nueva con un
aviso, no se lista y se retira en 3.0.
**`sgi-integrado`**: se probó añadirle lo que aportan las otras plantillas, como dominios nuevos (`procesos`,
`satisfaccion-cliente`) y, aparte, en las descripciones de los dominios existentes (procesos, clientes, control de
acceso, seguridad física, IA). Con la IA (60 documentos, pareado) las dos versiones bajan el dominio de 31/34 a 29/34
(−0,06, IC95 [−0,15, 0,00]) sin cambiar el tipo: ampliar su alcance confunde a la IA en lo que ya clasificaba. Solo se
adoptan los marcos `iso-27002`, `iso-45001`, `iso-42001` y `ria` (eje de etiqueta), que no cambian la clasificación
(dominio 31/34 y tipo 26/33, iguales).
**Impacto actual**: un proyecto que use `calidad` sigue funcionando y clasifica distinto al reconstruirlo (dominios y
tipos nuevos); `sgi-integrado` solo añade marcos.

## Revisión 25 — `ia-iso42001`: `impacto` y `ficha-modelo`; Excel de la caché con metadatos (2.15.0) (2026-12-04)

**Decisión**: en `ia-iso42001` se cambian las palabras clave de `impacto` y `ficha-modelo`, que por reglas no recibían
casi ningún documento (Revisión 23). Diagnóstico en la colección real de 91 documentos de IA, solo con agregados:
frases de 2-3 palabras presentes en los documentos que el nombre asocia a cada valor y ausentes en el resto. Para
`impacto`, «impacto algoritmico», «impacto etico», «implicaciones eticas» y «personas y colectivos» salen en los 4
documentos de evaluación de impacto y en ninguno de los otros 87; las frases anteriores no salían en ninguno. Para
`ficha-modelo`, «ficha tecnica» (23 de 23 fichas, 4 del resto) y «version y entorno» (22 y 1); «documentacion tecnica»
se quita porque no salía en ninguna ficha y sí en 15 documentos que no lo eran. Se descartó el vocabulario propio de
la organización (nombres de productos, repositorios). Por reglas, `impacto` 0 → 4 documentos, `ficha-modelo` 3 → 26,
cobertura de tipos 26,4 → 51,6 %, conflictos de dominio 8 → 7 y de tipo 9 → 7. Con la IA (60 documentos, pareado),
tipo 37/37 en las dos y dominio 26/44 → 28/44 (+0,05, IC95 [0,00, 0,11]); un documento de la plantilla anterior falló
por tiempo de espera del proxy, y aun contándolo como acierto la nueva no es peor.
`competencias` no cambia: ninguna frase de formación aparece en los documentos que su nombre asocia a formación o
cursos, así que no hay base para elegir otras. `ia-reglamento-ue` tampoco: no se diagnosticó en esta revisión.
**Excel de la caché**: añade al final tamaño, tipo MIME, fecha de creación, permisos y propietario de `CacheEntry`
(1.5.0). El propietario es un dato personal: doc_organize lo escribe si viene en la entrada y quien exporta para otros
lo quita (la web lo hace salvo para owners del proyecto y administradores).
**Impacto actual**: un contexto construido con `ia-iso42001` clasifica distinto al reconstruirlo; el Excel de la caché
tiene cinco columnas más al final.
