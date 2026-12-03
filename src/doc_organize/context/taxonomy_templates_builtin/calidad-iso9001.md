---
schema: 2
title: Calidad ISO 9001
description: Sistema de Gestión de la Calidad (ISO 9001) en dominios de trabajo, tipos de documento y normas de referencia.
axes:
- key: domains
  name: Dominios
  description: Área del sistema de calidad a la que pertenece el documento. Decide la carpeta.
  organizes: folder
  entries:
  - slug: liderazgo
    name: Contexto y Liderazgo
    description: Contexto de la organización, partes interesadas, alcance, política de calidad, roles y revisión por la dirección.
    keywords: [revision por la direccion, contexto de la organizacion, politica de calidad]
  - slug: riesgos-oportunidades
    name: Riesgos y Oportunidades
    description: Análisis DAFO, riesgos y oportunidades del sistema, objetivos de calidad y su planificación.
    keywords: [analisis dafo, objetivos de calidad, acciones para abordar]
  - slug: competencia
    name: Recursos y Competencia
    description: Formación, competencia y toma de conciencia del personal, infraestructura y conocimiento de la organización.
    keywords: [plan de formacion, perfil del puesto, necesidades de formacion]
  - slug: procesos
    name: Procesos
    description: Mapa de procesos, fichas de proceso y su seguimiento.
    keywords: [mapa de procesos, ficha de proceso, propietario del proceso]
  - slug: produccion
    name: Operación y Prestación del Servicio
    description: Planificación y control operacional, diseño, prestación del servicio, liberación y salidas no conformes.
    keywords: [prestacion del servicio, control operacional, salidas no conformes]
  - slug: satisfaccion-cliente
    name: Satisfacción del Cliente
    description: Encuestas, quejas y reclamaciones y seguimiento de la satisfacción del cliente.
    keywords: [encuesta de satisfaccion, percepcion del cliente, quejas y reclamaciones]
  - slug: gestion-proveedores
    name: Gestión de Proveedores
    description: Selección, evaluación, homologación y seguimiento de proveedores.
    keywords: [evaluacion de proveedores, homologacion de proveedores, proveedores homologados]
  - slug: mejora-continua
    name: Mejora Continua
    description: No conformidades, acciones correctivas, análisis de causas, auditorías internas y planes de mejora.
    keywords: [no conformidad, accion correctiva, analisis de causas]
- key: material_types
  name: Tipos de material
  description: Qué clase de documento es (su función, no su formato). Decide la subcarpeta.
  organizes: subfolder
  entries:
  - slug: normativa-legal
    name: Normativa Legal
    description: Leyes, reglamentos y normas de referencia.
    keywords: [entrada en vigor, disposicion final, boletin oficial]
  - slug: guia
    name: Guía
    description: Guías y material de referencia publicados por terceros.
    keywords: [guia practica, guia tecnica]
  - slug: manual
    name: Manual
    description: Manual del sistema de gestión de la calidad, con su alcance y funcionamiento.
    keywords: [este manual, presente manual, manual del sistema]
  - slug: politica
    name: Política
    description: Política de calidad y otros compromisos de la dirección.
    keywords: [presente politica, esta politica, compromiso de la direccion]
  - slug: procedimiento
    name: Procedimiento
    description: Describe cómo se realiza un proceso, quién interviene y qué registros deja.
    keywords: [este procedimiento, presente procedimiento, diagrama de flujo]
  - slug: instruccion-tecnica
    name: Instrucción Técnica
    description: Indica paso a paso cómo hacer una tarea concreta.
    keywords: [esta instruccion, instrucciones de trabajo, paso a paso]
  - slug: acuerdo
    name: Acuerdo
    description: Contratos, acuerdos y cláusulas firmados entre partes.
    keywords: [reunidos, exponen]
  - slug: plan
    name: Plan
    description: Planes de calidad, de acción, de formación o de auditoría.
    keywords: [hoja de ruta, plan de accion, cronograma]
  - slug: registro
    name: Registro
    description: Formulario o acta cumplimentados que dejan constancia de una actividad.
    keywords: [acta de reunion, orden del dia, asistentes]
  - slug: informe-auditoria
    name: Informe de Auditoría
    description: Informes de auditoría interna o externa y sus hallazgos.
    keywords: [informe de auditoria, auditoria interna, hallazgos]
  - slug: evidencia
    name: Evidencia
    description: Certificados y acreditaciones emitidos por organismos de certificación.
    keywords: [certifica que, se certifica, entidad de certificacion]
- key: marcos
  name: Marcos normativos
  description: Normas que el documento aplica o cita. Solo etiqueta, no crea carpetas.
  multiple: true
  entries:
  - slug: iso-9001
    name: ISO 9001
    keywords: ["9001"]
  - slug: iso-14001
    name: ISO 14001
    keywords: ["14001"]
  - slug: iso-45001
    name: ISO 45001
    keywords: ["45001"]
  - slug: iso-33000
    name: ISO/IEC 33000
    keywords: ["33000"]
---

## Contexto del proyecto
Documentación de un sistema de gestión de la calidad conforme a ISO 9001.

## Reglas de desempate
- El dominio es el área que el documento gestiona, no las que menciona de pasada.
- Un procedimiento describe un proceso completo; una instrucción técnica, una tarea concreta.
- Un informe de auditoría es informe-auditoria aunque cite no conformidades; el certificado que la acredita es evidencia.

## Ejemplos
- «Procedimiento de evaluación de proveedores» → gestion-proveedores, procedimiento
- «Informe de no conformidades 2025» → mejora-continua, registro
- «Informe de auditoría interna 2025» → mejora-continua, informe-auditoria
- «Plan de formación anual» → competencia, plan
