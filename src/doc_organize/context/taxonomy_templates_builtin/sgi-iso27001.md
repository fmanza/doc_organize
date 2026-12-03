---
schema: 2
title: SGI ISO 27001
description: Sistema de Gestión de Seguridad de la Información (ISO/IEC 27001 y 27002, ENS y protección de datos) por dominios de controles, con el tipo de documento y los marcos normativos que aplica.
axes:
- key: domains
  name: Dominios
  organizes: folder
  entries:
  - slug: gobierno-seguridad
    name: Gobierno de la Seguridad
    description: Roles, responsabilidades, comité, objetivos y contexto del SGSI
    keywords: [comite de seguridad, roles y responsabilidades, partes interesadas]
  - slug: gestion-riesgos
    name: Gestión de Riesgos
    description: Identificación, análisis y tratamiento de riesgos de seguridad de la información
    keywords: [declaracion de aplicabilidad, tratamiento de riesgos, mapa de riesgos, riesgo residual]
  - slug: control-acceso
    name: Control de Acceso
    description: Gestión de identidades, permisos y accesos a sistemas e información
    keywords: [gestion de identidades, politica de contrasenas, privilegios de acceso]
  - slug: continuidad-negocio
    name: Continuidad de Negocio
    description: Planes de continuidad y recuperación ante incidentes
    keywords: [plan de continuidad, continuidad de negocio, recuperacion ante desastres]
  - slug: incidentes
    name: Gestión de Incidentes
    description: Notificación, gestión y respuesta a incidentes de seguridad
    keywords: [gestion de incidentes, respuesta a incidentes, notificacion de incidentes, brecha de seguridad]
  - slug: proveedores
    name: Proveedores
    description: Seguridad en la relación con proveedores y en la cadena de suministro
    keywords: [cadena de suministro, evaluacion de proveedores, homologacion de proveedores]
  - slug: operaciones-tecnologia
    name: Operaciones y Tecnología
    description: Inventario de activos, red, copias de seguridad y controles técnicos
    keywords: [inventario de activos, arquitectura de red, copias de seguridad]
  - slug: personas
    name: Personas
    description: Seguridad ligada al personal - confidencialidad, funciones y obligaciones, teletrabajo y entrega de equipos
    keywords: [teletrabajo, entrega de equipos, acuerdo de confidencialidad]
  - slug: proteccion-datos
    name: Protección de Datos
    description: Tratamiento de datos personales, derechos de los interesados y delegado de protección de datos
    keywords: [delegado de proteccion, actividades de tratamiento, evaluacion de impacto]
  - slug: cumplimiento
    name: Cumplimiento Normativo
    description: Requisitos legales, contractuales y de cumplimiento aplicables al SGSI
    keywords: [requisitos legales, cumplimiento normativo, evaluacion del cumplimiento, legislacion aplicable]
- key: material_types
  name: Tipos de material
  organizes: subfolder
  entries:
  - slug: normativa-legal
    name: Normativa Legal
    description: Leyes, reglamentos y normas de referencia
    keywords: [entrada en vigor, disposicion final, boletin oficial]
  - slug: guia
    name: Guía
    description: Guías y material de referencia de terceros (CCN-STIC, INCIBE)
    keywords: [centro criptologico, guia de seguridad, ccn stic]
  - slug: manual
    name: Manual
    description: Manuales del SGSI que describen su alcance y funcionamiento
    keywords: [este manual, presente manual, manual del sistema]
  - slug: politica
    name: Política
    description: Políticas que fijan principios y compromisos de la dirección
    keywords: [presente politica, esta politica, compromiso de la direccion]
  - slug: procedimiento
    name: Procedimiento
    description: Procedimientos e instrucciones técnicas
    keywords: [este procedimiento, presente procedimiento, diagrama de flujo]
  - slug: acuerdo
    name: Acuerdo
    description: Acuerdos, contratos, cláusulas y consentimientos firmados entre partes
    keywords: [reunidos, exponen]
  - slug: plan
    name: Plan
    description: Planes, hojas de ruta y planes de tratamiento o de acción
    keywords: [hoja de ruta, plan director, plan de accion]
  - slug: registro
    name: Registro
    description: Actas, registros e inventarios que evidencian la operación del SGSI
    keywords: [acta de reunion, orden del dia, asistentes]
  - slug: informe-auditoria
    name: Informe de Auditoría
    description: Informes de auditoría interna o externa y autoevaluaciones
    keywords: [informe de auditoria, auditoria interna, hallazgos]
  - slug: evidencia
    name: Evidencia
    description: Certificados y acreditaciones emitidos por terceros
    keywords: [certifica que, se certifica, entidad de certificacion]
- key: marcos
  name: Marcos normativos
  description: Normas y leyes que el documento aplica o cita. Solo etiqueta, no crea carpetas.
  multiple: true
  entries:
  - slug: iso-27001
    name: ISO/IEC 27001
    keywords: [SGSI]
  - slug: iso-27002
    name: ISO/IEC 27002
    keywords: ["27002"]
  - slug: ens
    name: ENS - Esquema Nacional de Seguridad
    keywords: [311/2022]
  - slug: rgpd
    name: RGPD - Reglamento General de Protección de Datos
    keywords: [2016/679]
  - slug: lopdgdd
    name: LOPDGDD - Ley Orgánica 3/2018
    keywords: [LOPDGDD, 3/2018]
  - slug: iso-22301
    name: ISO 22301
    keywords: [SGCN]
  - slug: nist-csf
    name: NIST Cybersecurity Framework
    keywords: [NIST, CSF]
---

# Plantilla de taxonomía — SGI ISO 27001

Sistema de Gestión de Seguridad de la Información alineado con ISO/IEC 27001, por dominios de controles. Úsala tal
cual y añade lo propio en el perfil del proyecto, o copia su contenido a un `taxonomy_manifest.md` para adaptarla sin
tocar la compartida.

| Eje | Valores |
|---|---|
| Dominio | Gobierno de la Seguridad, Gestión de Riesgos, Control de Acceso, Continuidad de Negocio, Gestión de Incidentes, Proveedores, Operaciones y Tecnología, Personas, Protección de Datos, Cumplimiento Normativo |
| Tipo de material | Normativa Legal, Guía, Manual, Política, Procedimiento, Acuerdo, Plan, Registro, Informe de Auditoría, Evidencia |
| Marcos normativos | ISO/IEC 27001, ISO/IEC 27002, ENS, RGPD, LOPDGDD, ISO 22301, NIST CSF |
