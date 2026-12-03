---
schema: 2
title: ENS
description: Esquema Nacional de Seguridad (Real Decreto 311/2022) por grupos de medidas del Anexo II, con el tipo de documento, la categoría del sistema y los marcos normativos que aplica.
axes:
- key: domains
  name: Dominios
  organizes: folder
  entries:
  - slug: marco-organizativo
    name: Marco Organizativo
    description: Política de seguridad, normativa de seguridad, procedimientos de seguridad y proceso de autorización (org)
    keywords: [org.1, org.2, org.3, proceso de autorizacion]
  - slug: planificacion
    name: Planificación
    description: Análisis de riesgos, arquitectura de seguridad, adquisición de componentes y dimensionamiento (op.pl)
    keywords: [op.pl, arquitectura de seguridad, componentes certificados]
  - slug: control-acceso
    name: Control de Acceso
    description: Identificación, requisitos de acceso, segregación de funciones y mecanismos de autenticación (op.acc)
    keywords: [op.acc, mecanismo de autenticacion, requisitos de acceso]
  - slug: explotacion
    name: Explotación
    description: Inventario de activos, configuración, mantenimiento, cambios, código dañino, registro de actividad y claves (op.exp)
    keywords: [op.exp, gestion de la configuracion, codigo danino, registro de la actividad]
  - slug: incidentes
    name: Incidentes
    description: Gestión, notificación y respuesta a ciberincidentes (op.exp.7)
    keywords: [op.exp.7, ciberincidente, ccn-cert]
  - slug: recursos-externos
    name: Recursos Externos
    description: Contratación de servicios, acuerdos de nivel de servicio y servicios en la nube (op.ext, op.nub)
    keywords: [op.ext, op.nub, servicios en la nube]
  - slug: continuidad
    name: Continuidad del Servicio
    description: Análisis de impacto, plan de continuidad, pruebas periódicas y medios alternativos (op.cont)
    keywords: [op.cont, analisis de impacto, pruebas periodicas, medios alternativos]
  - slug: monitorizacion
    name: Monitorización
    description: Detección de intrusión, sistema de métricas y vigilancia del sistema (op.mon)
    keywords: [op.mon, deteccion de intrusion, sistema de metricas]
  - slug: instalaciones
    name: Instalaciones
    description: Áreas separadas, acondicionamiento de locales, energía y protección frente a incendios (mp.if)
    keywords: [mp.if, areas separadas, acondicionamiento de los locales]
  - slug: personas
    name: Personas
    description: Caracterización del puesto, deberes y obligaciones, concienciación y formación (mp.per)
    keywords: [mp.per, caracterizacion del puesto, deberes y obligaciones, concienciacion]
  - slug: equipos-soportes
    name: Equipos y Soportes
    description: Puesto de trabajo, dispositivos portátiles y soportes de información (mp.eq, mp.si)
    keywords: [mp.eq, mp.si, puesto de trabajo despejado, etiquetado]
  - slug: comunicaciones
    name: Comunicaciones
    description: Perímetro seguro, protección de la información en tránsito y segregación de redes (mp.com)
    keywords: [mp.com, perimetro seguro, segregacion de redes]
  - slug: aplicaciones
    name: Aplicaciones, Información y Servicios
    description: Desarrollo de aplicaciones, calificación y protección de la información y de los servicios (mp.sw, mp.info, mp.s)
    keywords: [mp.sw, mp.info, calificacion de la informacion, firma electronica]
- key: material_types
  name: Tipos de material
  organizes: subfolder
  entries:
  - slug: normativa-legal
    name: Normativa Legal
    description: Leyes, reales decretos y normas de referencia
    keywords: [entrada en vigor, disposicion final, boletin oficial]
  - slug: guia
    name: Guía
    description: Guías CCN-STIC y material de referencia de terceros
    keywords: [centro criptologico, guia de seguridad, ccn stic]
  - slug: manual
    name: Manual
    description: Manuales que describen el sistema y su funcionamiento
    keywords: [este manual, presente manual, manual del sistema]
  - slug: politica
    name: Política
    description: Política de seguridad de la información aprobada por la dirección (org.1)
    keywords: [presente politica, esta politica, compromiso de la direccion]
  - slug: normas-internas
    name: Normas Internas
    description: Normativa de seguridad y normas de uso aceptable de los recursos (org.2)
    keywords: [normativa de seguridad, uso aceptable, presente norma]
  - slug: procedimiento
    name: Procedimiento
    description: Procedimientos e instrucciones técnicas de seguridad (org.3)
    keywords: [este procedimiento, presente procedimiento, diagrama de flujo]
  - slug: acuerdo
    name: Acuerdo
    description: Contratos, acuerdos de nivel de servicio, cláusulas y compromisos firmados entre partes
    keywords: [reunidos, exponen]
  - slug: plan
    name: Plan
    description: Planes de adecuación, de tratamiento o de acción
    keywords: [hoja de ruta, plan de adecuacion, plan de accion]
  - slug: declaracion-aplicabilidad
    name: Declaración de Aplicabilidad
    description: Relación de medidas del Anexo II que aplican al sistema y su justificación
    keywords: [declaracion de aplicabilidad, medidas de seguridad aplicables]
  - slug: registro
    name: Registro
    description: Actas, registros e inventarios que evidencian la operación del sistema
    keywords: [acta de reunion, orden del dia, asistentes]
  - slug: informe-auditoria
    name: Informe de Auditoría
    description: Informes de auditoría de conformidad y autoevaluaciones
    keywords: [informe de auditoria, auditoria interna, hallazgos]
  - slug: certificado
    name: Certificado
    description: Certificaciones y declaraciones de conformidad con el ENS
    keywords: [certifica que, se certifica, entidad de certificacion]
- key: categoria
  name: Categoría del sistema
  description: Categoría del sistema según el Anexo I. Solo etiqueta, no crea carpetas.
  entries:
  - slug: basica
    name: Básica
    keywords: [categoria basica]
  - slug: media
    name: Media
    keywords: [categoria media]
  - slug: alta
    name: Alta
    keywords: [categoria alta]
- key: marcos
  name: Marcos normativos
  description: Normas y leyes que el documento aplica o cita. Solo etiqueta, no crea carpetas.
  multiple: true
  entries:
  - slug: ens
    name: ENS - Real Decreto 311/2022
    keywords: [311/2022, 3/2010]
  - slug: ccn-stic
    name: Guías CCN-STIC
    keywords: [CCN-STIC]
  - slug: rgpd
    name: RGPD - Reglamento General de Protección de Datos
    keywords: [2016/679]
  - slug: iso-27001
    name: ISO/IEC 27001
    keywords: [SGSI]
  - slug: nis2
    name: Directiva NIS2
    keywords: [NIS2, 2022/2555]
---

# Plantilla de taxonomía — ENS

Esquema Nacional de Seguridad (Real Decreto 311/2022) con dominios que siguen los grupos de medidas del Anexo II
(marco organizativo, marco operacional y medidas de protección). Úsala tal cual y añade lo propio en el perfil del
proyecto, o copia su contenido a un `taxonomy_manifest.md` para adaptarla sin tocar la compartida. Los códigos de las
medidas («op.exp», «mp.per»…) son palabras clave: cuentan cuando el documento los cita en el título o en el texto.

| Eje | Valores |
|---|---|
| Dominio | Marco Organizativo, Planificación, Control de Acceso, Explotación, Incidentes, Recursos Externos, Continuidad del Servicio, Monitorización, Instalaciones, Personas, Equipos y Soportes, Comunicaciones, Aplicaciones, Información y Servicios |
| Tipo de material | Normativa Legal, Guía, Manual, Política, Normas Internas, Procedimiento, Acuerdo, Plan, Declaración de Aplicabilidad, Registro, Informe de Auditoría, Certificado |
| Categoría del sistema | Básica, Media, Alta |
| Marcos normativos | ENS, Guías CCN-STIC, RGPD, ISO/IEC 27001, NIS2 |
