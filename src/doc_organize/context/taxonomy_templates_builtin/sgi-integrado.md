---
schema: 2
title: SGI Integrado
description: Catálogo de dominios y tipos de material de un Sistema de Gestión Integrada (gobernanza, riesgos, incidencias, continuidad, cadena de suministro, tecnología y mejora continua) — ISO 27001, ISO 22301, ISO 20000, ISO 9001 y normas relacionadas.
axes:
- key: domains
  name: Dominios
  organizes: folder
  entries:
  - slug: gobernanza
    name: Gobernanza
    description: Política, gobierno TI, roles y responsabilidades, estrategia y formación/concienciación del personal del SGI
    keywords: [presente politica, comite de seguridad, partes interesadas]
  - slug: riesgos
    name: Riesgos
    description: Identificación, análisis, evaluación y tratamiento de riesgos, declaración de aplicabilidad y vigilancia continuada de amenazas
    keywords: [analisis de riesgos, declaracion de aplicabilidad, tratamiento de riesgos]
  - slug: incidencia
    name: Incidencia
    description: Registro, gestión y resolución de incidentes de seguridad o servicio, e indicadores asociados
    keywords: [incidente, gestion de incidentes, respuesta a incidentes]
  - slug: continuidad
    name: Continuidad
    description: Continuidad de negocio, planes de contingencia y recuperación ante desastres, disponibilidad del servicio
    keywords: [plan de continuidad, continuidad de negocio, recuperacion ante desastres]
  - slug: cadena-suministro
    name: Cadena de Suministro
    description: Evaluación, homologación y seguimiento de proveedores, subcontratistas y terceros, incluida su seguridad
    keywords: [evaluacion de proveedores, homologacion de proveedores]
  - slug: tecnologia
    name: Tecnología
    description: Infraestructura, arquitectura de red, inventario de activos y controles técnicos de los sistemas
    keywords: [inventario de activos, arquitectura de red, centro de datos]
  - slug: compromiso-mejora-continua
    name: Compromiso y Mejora Continua
    description: Indicadores, mediciones, autoevaluación, no conformidades, acciones correctivas y sostenibilidad
    keywords: [no conformidad, accion correctiva, revision por la direccion]
- key: material_types
  name: Tipos de material
  organizes: subfolder
  entries:
  - slug: normativa-legal
    name: Normativa Legal
    description: Textos legales y normas de referencia (leyes, directivas, normas ISO/UNE) aplicables al SGI
    keywords: [entrada en vigor, disposicion final, boletin oficial]
  - slug: manual
    name: Manual
    description: Manuales del sistema de gestión que describen su alcance y funcionamiento global
    keywords: [este manual, presente manual, manual del sistema]
  - slug: politica
    name: Política
    description: Documentos de política corporativa que fijan principios y compromisos de la dirección
    keywords: [presente politica, esta politica, compromiso de la direccion]
  - slug: procedimiento
    name: Procedimiento
    description: Procedimientos e instrucciones técnicas que detallan cómo se ejecuta un proceso
    keywords: [este procedimiento, presente procedimiento, instruccion tecnica]
  - slug: plan-estrategia
    name: Plan y Estrategia
    description: Planes, hojas de ruta y documentos de estrategia y planificación
    keywords: [hoja de ruta, plan estrategico, plan director]
  - slug: declaracion
    name: Declaración
    description: Declaraciones formales del sistema, como la declaración de aplicabilidad o la declaración inicial de gobierno
    keywords: [declaracion de aplicabilidad, declaracion responsable]
  - slug: registro-evidencia
    name: Registro y Evidencia
    description: Registros, indicadores, mediciones e inventarios que evidencian la ejecución del sistema
    keywords: [este registro, acta de reunion, orden del dia]
  - slug: informe-auditoria
    name: Informe de Auditoría
    description: Informes, cuestionarios y autoevaluaciones de auditoría interna o externa
    keywords: [informe de auditoria, auditoria interna, hallazgos]
  - slug: certificado
    name: Certificado
    description: Certificados y acreditaciones emitidos por organismos de certificación
    keywords: [este certificado, se certifica, entidad de certificacion]
- key: marcos
  name: Marcos normativos
  description: Normas y leyes que el documento aplica o cita. Solo etiqueta, no crea carpetas.
  multiple: true
  entries:
  - slug: iso-27001
    name: ISO/IEC 27001
    keywords: [SGSI]
  - slug: iso-22301
    name: ISO 22301
    keywords: [SGCN]
  - slug: iso-20000
    name: ISO/IEC 20000-1
    keywords: [SGSTI, 20000-1]
  - slug: iso-9001
    name: ISO 9001
  - slug: ens
    name: ENS - Esquema Nacional de Seguridad
    keywords: [311/2022]
  - slug: rgpd
    name: RGPD - Reglamento General de Protección de Datos
    keywords: [2016/679, LOPDGDD]
---

# Plantilla de taxonomía — SGI Integrado

Catálogo de ejemplo para un Sistema de Gestión Integrada que combina varios
referenciales (ISO 27001, ISO 22301, ISO 20000, ISO 9001, ENS...) en 7 dominios
de trabajo transversales, en vez de un único eje de cumplimiento normativo. Mismo
criterio que `calidad`/`sgi-iso27001`: úsala tal cual o copia su contenido a un
`taxonomy_manifest.md` de proyecto para adaptarla sin tocar la compartida.

| Eje | Ejemplos |
|---|---|
| Dominio | Gobernanza, Riesgos, Incidencia, Continuidad, Cadena de Suministro, Tecnología, Compromiso y Mejora Continua |
| Tipo de material | Normativa Legal, Política, Manual, Procedimiento, Plan y Estrategia, Declaración, Registro y Evidencia, Informe de Auditoría, Certificado |
