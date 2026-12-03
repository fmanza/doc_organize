---
schema: 2
title: SGI ISO 27001
description: Catálogo de dominios y tipos de material de un Sistema de Gestión de Seguridad de la Información (ISO/IEC 27001).
axes:
- key: domains
  name: Dominios
  organizes: folder
  entries:
  - slug: gobierno-seguridad
    name: Gobierno de la Seguridad
    description: Política, roles, responsabilidades y objetivos del SGSI
    keywords: [comite de seguridad, roles y responsabilidades, presente politica]
  - slug: gestion-riesgos
    name: Gestión de Riesgos
    description: Identificación, análisis y tratamiento de riesgos de seguridad de la información
    keywords: [analisis de riesgos, declaracion de aplicabilidad, tratamiento de riesgos]
  - slug: control-acceso
    name: Control de Acceso
    description: Gestión de identidades, permisos y accesos a sistemas e información
    keywords: [control de acceso, gestion de identidades, alta de usuarios]
  - slug: continuidad-negocio
    name: Continuidad de Negocio
    description: Planes de continuidad y recuperación ante incidentes
    keywords: [plan de continuidad, recuperacion ante desastres]
  - slug: cumplimiento
    name: Cumplimiento Normativo
    description: Requisitos legales, contractuales y de cumplimiento aplicables al SGSI
    keywords: [requisitos legales, auditoria interna, revision por la direccion]
- key: material_types
  name: Tipos de material
  organizes: subfolder
  entries:
  - slug: politica
    name: Política
    keywords: [presente politica, esta politica, compromiso de la direccion]
  - slug: procedimiento
    name: Procedimiento
    keywords: [este procedimiento, presente procedimiento, diagrama de flujo]
  - slug: registro
    name: Registro
    keywords: [este registro, acta de reunion, orden del dia]
  - slug: evidencia
    name: Evidencia
    keywords: [informe de auditoria, este certificado, se certifica]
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
  - slug: ens
    name: ENS - Esquema Nacional de Seguridad
    keywords: [311/2022]
  - slug: rgpd
    name: RGPD - Reglamento General de Protección de Datos
    keywords: [2016/679, LOPDGDD]
---

# Plantilla de taxonomía — SGI ISO 27001

Catálogo de ejemplo para un Sistema de Gestión de Seguridad de la Información
alineado con ISO/IEC 27001. Un proyecto puede usar esta plantilla tal cual (ver
`TaxonomyTemplateRegistry`) o copiar su contenido a su propio `taxonomy_manifest.md`
y adaptarlo sin afectar a otros proyectos que sigan usando la plantilla compartida.

| Eje | Ejemplos |
|---|---|
| Dominio | Gobierno de la Seguridad, Gestión de Riesgos, Control de Acceso, Continuidad de Negocio, Cumplimiento Normativo |
| Tipo de material | Política, Procedimiento, Registro, Evidencia |
