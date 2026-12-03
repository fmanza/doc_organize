---
schema: 2
title: SGI Integrado
description: Sistema de Gestión Integrado (ISO/IEC 27001, ISO 22301, ISO/IEC 20000-1, ISO 9001, ENS y protección de datos) en dominios de trabajo transversales, con el tipo de documento y los marcos normativos que aplica.
axes:
- key: domains
  name: Dominios
  organizes: folder
  entries:
  - slug: gobernanza
    name: Gobernanza
    description: Política, gobierno TI, roles y responsabilidades, estrategia y formación/concienciación del personal del SGI
    keywords: [comite de seguridad, roles y responsabilidades, partes interesadas]
  - slug: riesgos
    name: Riesgos
    description: Identificación, análisis, evaluación y tratamiento de riesgos, declaración de aplicabilidad y vigilancia continuada de amenazas
    keywords: [analisis de riesgos, tratamiento de riesgos, declaracion de aplicabilidad, mapa de riesgos]
  - slug: incidencia
    name: Incidencia
    description: Registro, gestión y resolución de incidentes de seguridad o servicio, e indicadores asociados
    keywords: [gestion de incidentes, respuesta a incidentes]
  - slug: continuidad
    name: Continuidad
    description: Continuidad de negocio, planes de contingencia y recuperación ante desastres, disponibilidad del servicio
    keywords: [plan de continuidad, continuidad de negocio, recuperacion ante desastres]
  - slug: cadena-suministro
    name: Cadena de Suministro
    description: Evaluación, homologación y seguimiento de proveedores, subcontratistas y terceros, incluida su seguridad
    keywords: [cadena de suministro, evaluacion de proveedores, homologacion de proveedores]
  - slug: tecnologia
    name: Tecnología
    description: Infraestructura, arquitectura de red, inventario de activos y controles técnicos de los sistemas
    keywords: [inventario de activos, arquitectura de red, copias de seguridad]
  - slug: personas
    name: Personas
    description: Seguridad ligada al personal - confidencialidad, funciones y obligaciones, teletrabajo y entrega de equipos
    keywords: [teletrabajo, entrega de equipos, acuerdo de confidencialidad]
  - slug: proteccion-datos
    name: Protección de Datos
    description: Tratamiento de datos personales, consentimientos, derechos de los interesados y delegado de protección de datos
    keywords: [delegado de proteccion, ejercicio de derechos, derechos de los interesados]
  - slug: compromiso-mejora-continua
    name: Compromiso y Mejora Continua
    description: Indicadores, mediciones, autoevaluación, no conformidades, acciones correctivas y sostenibilidad
    keywords: [mejora continua, no conformidad, accion correctiva]
  - slug: cumplimiento-legal
    name: Cumplimiento Legal
    description: Requisitos legales, regulatorios y contractuales, y su seguimiento
    keywords: [requisitos legales, cumplimiento normativo, evaluacion del cumplimiento, legislacion aplicable]
- key: material_types
  name: Tipos de material
  organizes: subfolder
  entries:
  - slug: normativa-legal
    name: Normativa Legal
    description: Textos legales y normas de referencia (leyes, directivas, normas ISO/UNE) aplicables al SGI
    keywords: [entrada en vigor, disposicion final, boletin oficial]
  - slug: guia
    name: Guía
    description: Guías y material de referencia publicados por terceros (CCN-STIC, INCIBE, organismos de normalización)
    keywords: [centro criptologico, guia de seguridad, ccn stic]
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
  - slug: acuerdo
    name: Acuerdo
    description: Acuerdos, contratos, cláusulas y consentimientos firmados entre partes
    keywords: [reunidos, exponen]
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
    keywords: [acta de reunion, orden del dia, asistentes]
  - slug: informe-auditoria
    name: Informe de Auditoría
    description: Informes, cuestionarios y autoevaluaciones de auditoría interna o externa
    keywords: [informe de auditoria, auditoria interna, hallazgos]
  - slug: certificado
    name: Certificado
    description: Certificados y acreditaciones emitidos por organismos de certificación
    keywords: [certifica que, se certifica, entidad de certificacion]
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
    keywords: [2016/679]
  - slug: lopdgdd
    name: LOPDGDD - Ley Orgánica 3/2018
    keywords: [LOPDGDD, 3/2018]
  - slug: lssi
    name: LSSI-CE - Ley de Servicios de la Sociedad de la Información
    keywords: [LSSI, 34/2002]
  - slug: iso-14001
    name: ISO 14001
  - slug: nist-csf
    name: NIST Cybersecurity Framework
    keywords: [NIST, CSF]
  - slug: iso-27002
    name: ISO/IEC 27002
    keywords: ["27002"]
  - slug: iso-45001
    name: ISO 45001
    keywords: ["45001"]
  - slug: iso-42001
    name: ISO/IEC 42001
    keywords: ["42001"]
  - slug: ria
    name: RIA - Reglamento (UE) 2024/1689 de Inteligencia Artificial
    keywords: [2024/1689]
---

# Plantilla de taxonomía — SGI Integrado

Sistema de Gestión Integrado que combina varios referenciales (ISO 27001, ISO 22301, ISO 20000, ISO 9001, ENS y
protección de datos) en dominios de trabajo transversales. Úsala tal cual y añade lo propio en el perfil del proyecto,
o copia su contenido a un `taxonomy_manifest.md` para adaptarla sin tocar la compartida.

| Eje | Valores |
|---|---|
| Dominio | Gobernanza, Riesgos, Incidencia, Continuidad, Cadena de Suministro, Tecnología, Personas, Protección de Datos, Compromiso y Mejora Continua, Cumplimiento Legal |
| Tipo de material | Normativa Legal, Guía, Manual, Política, Procedimiento, Acuerdo, Plan y Estrategia, Declaración, Registro y Evidencia, Informe de Auditoría, Certificado |
| Marcos normativos | ISO/IEC 27001, ISO 22301, ISO/IEC 20000-1, ISO 9001, ENS, RGPD, LOPDGDD, LSSI-CE, ISO 14001, NIST CSF, ISO/IEC 27002, ISO 45001, ISO/IEC 42001, RIA |
