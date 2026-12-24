# ADR: copia incremental y cancelable de la carpeta reorganizada

**Estado**: APROBADO el 2026-12-23.
**Fecha**: 2026-12-23
**Alcance previsto**: 4.1.0, `context/reorganizer.py`

## Problema

`Reorganizer.reorganize` borra la carpeta de cada dominio y vuelve a copiar todos los documentos (original, `.md`, `.json` e
imágenes), aunque haya cambiado uno. Consecuencias:

- El coste depende del tamaño del proyecto y no de lo que cambió.
- Mientras copia, la carpeta está incompleta. Si falla o se corta el proceso, se queda así.
- No se puede cancelar: el método no acepta `cancel_token`.

Hay una dificultad añadida. `SiteGenerator.generate` **modifica las páginas dentro de esa misma carpeta** (redacta credenciales,
neutraliza contenido activo con `offline=True` y marca páginas para sacarlas del buscador). Después de generar el sitio, una
página puede no ser igual a la de `Conversión/`.

## Datos medidos

2000 documentos sintéticos (original de 200 KB, `.md`, `.json` y una imagen), disco local, Windows, una sola medida, con el código
actual y un prototipo de la comparación fuera del repositorio:

| Operación | Tiempo |
|---|---|
| Copia completa (primera / repetida) | 24,3 s / 27,7 s |
| Comparar tamaño y fecha de todos los ficheros con su origen | 0,46 s |

- Recién copiados, ningún documento sale distinto: la copia conserva la fecha de modificación (`shutil.copy2` en Windows,
  `os.utime` en nanosegundos en POSIX).
- Tras `SiteGenerator.generate` sale distinto **solo** el documento cuya página se redactó: al reescribirla cambia su fecha.

PENDIENTE DE VERIFICAR: carpetas de red (SMB, NFS) y sistemas que redondean la fecha.

## Decisión propuesta

`Reorganizer.reorganize(..., incremental: bool = False, cancel_token: CancelToken | None = None)`. Por defecto, todo igual que hoy.

Con `incremental=True`:

1. **Mismas comprobaciones previas que hoy**, antes de tocar nada: nombres válidos, carpeta de salida sin enlaces y artefactos de
   todos los documentos presentes.
2. **Qué se conserva**: un documento cuya carpeta de destino tiene exactamente los ficheros esperados, sin enlaces, y cada uno con el
   mismo tamaño y la misma fecha (nanosegundos) que su origen. **Ante cualquier diferencia o error al mirar, se recopia entero.**
   No se guarda ningún índice: se compara con el propio origen.
3. **Cómo se recopia**: el documento se prepara en una carpeta temporal dentro de la de salida. Después se aparta la anterior, se
   renombra la nueva y se borra la apartada. Si el cambio falla, se devuelve la anterior a su sitio.
4. **Lo que sobra se borra al final**: dominios, tipos y documentos que ya no están, y restos temporales de una ejecución cortada.
5. **Un documento que falla** (enlace, permiso, fichero abierto en Windows) queda en `reorganize_failed_documents`, como hoy. Se borra
   también su copia anterior, para que el resultado sea el de la copia completa. Si no se puede borrar, queda en el registro.
6. **Cancelar**: `cancel_token` se mira entre documentos y lanza `OperationCancelledError`. Cada documento queda entero, el nuevo o el
   anterior; no se borra lo que sobra. La siguiente ejecución continúa desde ahí, porque compara con lo que hay.

`cancel_token` sirve también sin `incremental`, pero ahí la carpeta queda a medias, porque lo primero es borrar. Se documentará.

**Garantía que se prueba**: tras cualquier secuencia de cambios, el árbol que deja `incremental=True` al terminar es idéntico byte a
byte al de la copia completa.

### Por qué no afecta a la redacción de credenciales

`SiteGenerator` revisa **todas** las páginas en cada generación, no solo las nuevas. Una página conservada pasa otra vez por la
redacción, así que la copia incremental no puede publicar una credencial que la completa ocultaría. Si en el futuro el sitio
también fuera incremental, este punto habría que revisarlo.

## Riesgos

| Riesgo | Tratamiento |
|---|---|
| Un origen cambia sin cambiar tamaño ni fecha | No se detecta, como en `rsync` sin `--checksum`. Si el escaneo detecta el cambio, reescribe el `.md` con otra fecha y el documento se recopia. Queda la copia completa (`incremental=False`) |
| Un sistema de ficheros redondea las fechas | Todo sale distinto y se recopia: se pierde la mejora, no la corrección. Se medirá en red antes de decidir si se admite tolerancia |
| El sitio reescribe una página y conserva tamaño y fecha | No ocurre con el código actual: la escritura atómica crea un fichero con la fecha del momento. Lo fija un test |
| Nombre de carpeta que cambia al aparecer una colisión (`Acta` → `Acta-1a2b3c4d`) | La carpeta nueva no existe y se copia; la antigua sobra y se borra al final |
| `rename` falla en SMB o Windows con un fichero abierto | Solo falla ese documento |
| Corte entre apartar y renombrar | Falta ese documento hasta la siguiente ejecución, que lo copia. Hoy falta el dominio entero |
| Más espacio en disco | Lo sobrante se borra al final: hasta el tamaño de lo que cambia, de más, mientras dura |

## Alternativas

- **Índice en el estado del proyecto** (huella del origen, tamaño y fecha de la copia, opciones de transformación). Detecta lo mismo, pero
  añade un fichero que puede desincronizarse, y `reorganize` no recibe la carpeta de estado cuando va aparte. La comparación directa lo
  hace innecesario. Sería el plan B si las fechas no resultan fiables en red.
- **Que el sitio trabaje siempre sobre una copia propia** (ya se puede con `work_dir`). La carpeta reorganizada quedaría intacta, a cambio
  de duplicar el espacio y copiar todo en cada generación.
- **Comparar contenidos con un hash**. Más seguro, pero lee entero el original y la copia: en red cuesta tanto como copiar.
- **No hacerlo**. La versión sale antes; cada reconstrucción sigue costando lo que todo el proyecto y no se puede cancelar.

## Si se aprueba

1. Tests en rojo: árbol idéntico al de la copia completa tras secuencias al azar (altas, bajas, reclasificaciones, colisiones,
   generación del sitio con distintas opciones), cancelación en cada punto, cortes, enlaces y fallos de `rename`.
2. Implementación y documentación.
3. Medida con 1, 100 y todos los documentos cambiados de 2000, en local y en red.

## Resultado (2026-12-23)

Programado como se propone, en la 4.1.0. Una medida en disco local, Windows, con los 2000 documentos sintéticos:

| Copia | Tiempo |
|---|---|
| Completa (primera / repetida) | 36,4 s / 46,2 s |
| Incremental, 0 / 1 / 100 / 2000 cambiados | 4,1 s / 1,9 s / 4,3 s / 53,1 s |

- Más lenta que el prototipo (0,46 s) porque comprueba también enlaces y ficheros que sobran. Con todo cambiado no ahorra.
- La medida en red del punto 3 **no se ha hecho**: sigue PENDIENTE DE VERIFICAR.
- Si falla el cambio de carpeta, la copia anterior no se devuelve a su sitio: el punto 5 la borraría a continuación.
- En Windows, un `rename` denegado se repite tres veces (0,75 s en total) antes de dar el documento por fallido.

## Nota (2026-12-24): fechas truncadas

Medido en una carpeta de Windows montada en Docker Desktop: `utime` guarda la fecha truncada al segundo, pero un fichero escrito en
el momento conserva las fracciones. Se acepta la fecha truncada (al segundo o a 100 ns), no un margen: la página que reescribe el sitio
sigue saliendo distinta. SMB y NFS siguen PENDIENTE DE VERIFICAR.

## Aprobación

2026-12-23, persona usuaria: «Apruebo el ADR de la copia incremental».
