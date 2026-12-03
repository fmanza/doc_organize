# PLAN · Plantillas incluidas corregidas (G48) y medición de G49

Sesión `2026-12-03-plantillas-corregidas` · skill `new-feature` · rama `feat/plantillas-corregidas` desde `develop`
(`b92d5f7`). Versión objetivo: **2.10.0** (menor: cambio de contenido de las plantillas empaquetadas, sin cambios de
API).

Origen: doc_organize_web (huecos G48–G50 de su `docs/plan/DOC_ORGANIZE_GAPS.md`). Medido con `check_taxonomy_rules`
(umbral 0,5) en tres colecciones reales (2506, 739 y 213 documentos), las tres plantillas empaquetadas van en contra de
`score_catalog`: valores con 6 a 10 términos (hace falta la mitad), palabras que están en casi cualquier documento de
un sistema de gestión y tipos sin palabras clave. Su cobertura alta eran sobre todo empates: entre los documentos cuyo
nombre dice su tipo, 31–82 % recibían uno incoherente.

## Inputs

| Input | Valor |
|---|---|
| Objetivo | Plantillas empaquetadas que clasifican bien por reglas, sin romper decisiones ni contextos |
| Módulos | `src/doc_organize/context/taxonomy_templates_builtin/*.md`, tests de plantillas, `docs/functional/context.md` |
| API pública | Sin cambios |
| Contrato | Mismos nombres y mismos slugs de dominios y tipos (las decisiones guardadas siguen valiendo); `sgi-integrado` y `sgi-iso27001` añaden el eje de etiqueta `marcos`; perfil con reglas de desempate y ejemplos |
| Restricciones | Sin dependencias nuevas; sin datos reales en el repositorio (solo agregados) |

## Diseño

- Criterio de escritura (test): en los ejes que organizan, cada valor con palabras clave, como mucho 6 términos (slug
  y palabras clave), ninguno compartido entre valores del eje; front matter 2.0 sin claves de más; perfil presente.
- `sgi-integrado`: `manual` antes que `politica` (en un empate gana el primero; un manual cita su política).
- Puerta de la IA (C3): las descripciones y el perfil cambian lo que lee `classify`. Medición pareada (incluida
  frente a corregida, `ai_scope="all"`, 50 documentos por plantilla cuyo nombre dice su tipo). Si el tipo no es no
  inferior, se publican solo palabras clave y orden.
- G49 (puntuación de los ejes que organizan como `AxisRuleScorer`): primero se mide como ablación del benchmark
  (`terms`, `terms_title`) contra F0 con la puerta de 2.7.0; solo se implementa si la pasa.
- G50 (`improves_on` por cubiertos sin conflicto): descartado con datos (empeora en 4 de 6 ejes con las corregidas).

## Resultado

- C3: `calidad` completa (tipo con IA 0,78 → 0,92, IC [0,04, 0,26]); `sgi-integrado` (−0,04 [−0,14, 0,06]) y
  `sgi-iso27001` (0,00 [−0,08, 0,08]) no son no inferiores: solo palabras clave, orden y `marcos`; nombres,
  descripciones y cuerpo de 2.9.0.
- G49: `terms` y `terms_title` no pasan la puerta en F0 (Revisión 20); la librería no cambia de puntuación.

## Tests

- Slugs fijados por plantilla; criterio de escritura; orden de `sgi-integrado` en el registro.
- Suite completa, ruff, mypy, `zensical build --strict`.
