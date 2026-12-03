---
schema: 2
title: Calidad
description: Sistema de Gestión de la Calidad (ISO 9001) en dominios de trabajo y tipos de documento.
axes:
- key: domains
  name: Dominios
  description: Área del sistema de calidad a la que pertenece el documento. Decide la carpeta.
  organizes: folder
  entries:
  - slug: procesos
    name: Procesos
    description: Mapa de procesos, fichas de proceso y su seguimiento.
    keywords: [mapa de procesos, ficha de proceso, propietario del proceso]
  - slug: mejora-continua
    name: Mejora Continua
    description: No conformidades, acciones correctivas, auditorías internas y planes de mejora.
    keywords: [no conformidad, accion correctiva, plan de mejora]
  - slug: satisfaccion-cliente
    name: Satisfacción del Cliente
    description: Encuestas, quejas y reclamaciones y seguimiento de la satisfacción del cliente.
    keywords: [encuesta de satisfaccion, satisfaccion del cliente, quejas y reclamaciones]
  - slug: gestion-proveedores
    name: Gestión de Proveedores
    description: Selección, evaluación, homologación y seguimiento de proveedores.
    keywords: [evaluacion de proveedores, homologacion de proveedores, proveedores homologados]
- key: material_types
  name: Tipos de material
  description: Qué clase de documento es (su función, no su formato). Decide la subcarpeta.
  organizes: subfolder
  entries:
  - slug: procedimiento
    name: Procedimiento
    description: Describe cómo se realiza un proceso, quién interviene y qué registros deja.
    keywords: [este procedimiento, presente procedimiento, diagrama de flujo]
  - slug: instruccion-tecnica
    name: Instrucción Técnica
    description: Indica paso a paso cómo hacer una tarea concreta.
    keywords: [instruccion tecnica, esta instruccion, instrucciones de trabajo]
  - slug: registro
    name: Registro
    description: Formulario o acta cumplimentados que dejan constancia de una actividad.
    keywords: [este registro, acta de reunion, orden del dia]
  - slug: evidencia
    name: Evidencia
    description: Documentos que demuestran el cumplimiento ante una auditoría (informes, certificados, resultados).
    keywords: [informe de auditoria, este certificado, se certifica]
---

## Contexto del proyecto
Documentación de un sistema de gestión de la calidad conforme a ISO 9001.

## Reglas de desempate
- El dominio es el área que el documento gestiona, no las que menciona de pasada.
- Un procedimiento describe un proceso completo; una instrucción técnica, una tarea concreta.

## Ejemplos
- «Procedimiento de evaluación de proveedores» → gestion-proveedores, procedimiento
- «Informe de no conformidades 2025» → mejora-continua, evidencia
