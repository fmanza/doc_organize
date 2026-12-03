---
schema: 2
title: IA Reglamento UE
description: Cumplimiento del Reglamento (UE) 2024/1689 de Inteligencia Artificial por bloques de obligaciones, con el tipo de documento, el nivel de riesgo, el rol y los marcos normativos que aplica.
axes:
- key: domains
  name: Dominios
  organizes: folder
  entries:
  - slug: practicas-prohibidas
    name: Prácticas Prohibidas
    description: Prácticas de IA prohibidas (artículo 5)
    keywords: [puntuacion ciudadana, manipulacion subliminal, reconocimiento de emociones]
  - slug: alfabetizacion
    name: Alfabetización en IA
    description: Medidas para que el personal tenga un nivel suficiente de conocimientos en IA (artículo 4)
    keywords: [conocimientos suficientes, formacion del personal]
  - slug: salvaguardas
    name: Requisitos de Alto Riesgo
    description: Requisitos de los sistemas de alto riesgo - gestión de riesgos, datos, documentación, registros, transparencia, supervisión humana, precisión y solidez (artículos 9 a 15)
    keywords: [supervision humana, solidez y ciberseguridad, gobernanza de datos, registro de eventos]
  - slug: despliegue
    name: Responsable del Despliegue
    description: Obligaciones de quien usa sistemas de alto riesgo, incluida la evaluación de impacto en derechos fundamentales (artículos 26 y 27)
    keywords: [derechos fundamentales, personas afectadas]
  - slug: conformidad
    name: Evaluación de la Conformidad
    description: Evaluación de la conformidad, organismos notificados, marcado CE y registro en la base de datos de la UE (artículos 40 a 49)
    keywords: [marcado ce, organismo notificado, base de datos de la ue]
  - slug: transparencia
    name: Transparencia
    description: Obligaciones de transparencia para sistemas que interactúan con personas o generan contenido (artículo 50)
    keywords: [ultrasuplantacion, contenido sintetico, interactuan con personas]
  - slug: uso-general
    name: Modelos de Uso General
    description: Obligaciones de los proveedores de modelos de IA de uso general y con riesgo sistémico (artículos 51 a 56)
    keywords: [riesgo sistemico, codigo de buenas practicas, oficina de ia]
  - slug: vigilancia
    name: Vigilancia Poscomercialización
    description: Seguimiento posterior a la comercialización y notificación de incidentes graves (artículos 72 y 73)
    keywords: [poscomercializacion, incidente grave]
  - slug: sanciones
    name: Autoridades y Sanciones
    description: Autoridades de vigilancia del mercado, AESIA, gobernanza y régimen sancionador (artículos 70 y 99 a 101)
    keywords: [vigilancia del mercado, aesia, multas administrativas]
  - slug: proveedor
    name: Obligaciones del Proveedor
    description: Obligaciones de los proveedores de sistemas de alto riesgo - sistema de gestión de la calidad, documentación y medidas correctoras (artículos 16 a 22)
    keywords: [sistema de gestion de la calidad, medidas correctoras]
- key: material_types
  name: Tipos de material
  organizes: subfolder
  entries:
  - slug: normativa-legal
    name: Normativa Legal
    description: Reglamentos, directivas, leyes y actos delegados o de ejecución
    keywords: [entrada en vigor, disposicion final, diario oficial]
  - slug: guia
    name: Guía
    description: Guías y directrices de la Comisión, la Oficina de IA, la AESIA u otras autoridades
    keywords: [guia practica, directrices, buenas practicas]
  - slug: politica
    name: Política
    description: Políticas internas de uso de la IA aprobadas por la dirección
    keywords: [presente politica, esta politica, compromiso de la direccion]
  - slug: procedimiento
    name: Procedimiento
    description: Procedimientos e instrucciones de trabajo
    keywords: [este procedimiento, presente procedimiento, diagrama de flujo]
  - slug: acuerdo
    name: Acuerdo
    description: Contratos y cláusulas con proveedores, importadores, distribuidores o clientes
    keywords: [reunidos, exponen]
  - slug: evaluacion-impacto
    name: Evaluación de Impacto
    description: Evaluaciones de impacto en derechos fundamentales o de protección de datos
    keywords: [evaluacion de impacto, impacto en los derechos]
  - slug: documentacion-tecnica
    name: Documentación Técnica
    description: Documentación técnica del anexo IV, instrucciones de uso y fichas de modelo
    keywords: [instrucciones de uso, anexo iv, model card]
  - slug: declaracion-conformidad
    name: Declaración de Conformidad
    description: Declaraciones UE de conformidad y certificados de organismos notificados
    keywords: [declaracion ue de conformidad, certificado de examen]
  - slug: registro
    name: Registro
    description: Actas, registros de eventos e inventarios de sistemas de IA
    keywords: [acta de reunion, orden del dia, inventario de sistemas]
  - slug: informe-auditoria
    name: Informe de Auditoría
    description: Informes de auditoría, revisión o evaluación del cumplimiento
    keywords: [informe de auditoria, auditoria interna, hallazgos]
- key: nivel_riesgo
  name: Nivel de riesgo
  description: Nivel de riesgo del sistema según el Reglamento. Solo etiqueta, no crea carpetas.
  entries:
  - slug: inaceptable
    name: Riesgo inaceptable (prohibido)
    keywords: [practica prohibida]
  - slug: alto
    name: Alto riesgo
    keywords: [sistema de alto riesgo, sistemas de ia de alto riesgo]
  - slug: transparencia-limitada
    name: Riesgo limitado (transparencia)
    keywords: [obligaciones de transparencia]
  - slug: minimo
    name: Riesgo mínimo
    keywords: [riesgo minimo]
- key: rol
  name: Rol
  description: Papel de la organización respecto al sistema de IA. Solo etiqueta, no crea carpetas.
  multiple: true
  entries:
  - slug: proveedor
    name: Proveedor
    keywords: [el proveedor]
  - slug: responsable-despliegue
    name: Responsable del despliegue
    keywords: [responsable del despliegue]
  - slug: importador
    name: Importador
    keywords: [el importador]
  - slug: distribuidor
    name: Distribuidor
    keywords: [el distribuidor]
- key: marcos
  name: Marcos normativos
  description: Normas y leyes que el documento aplica o cita. Solo etiqueta, no crea carpetas.
  multiple: true
  entries:
  - slug: ria
    name: RIA - Reglamento (UE) 2024/1689 de Inteligencia Artificial
    keywords: [2024/1689]
  - slug: rgpd
    name: RGPD - Reglamento General de Protección de Datos
    keywords: [2016/679]
  - slug: ley-datos
    name: Reglamento de Datos - (UE) 2023/2854
    keywords: [2023/2854]
  - slug: nis2
    name: Directiva NIS2 - (UE) 2022/2555
    keywords: [NIS2, 2022/2555]
  - slug: ciberresiliencia
    name: Reglamento de Ciberresiliencia - (UE) 2024/2847
    keywords: [2024/2847]
  - slug: dsa
    name: Reglamento de Servicios Digitales - (UE) 2022/2065
    keywords: [2022/2065]
  - slug: responsabilidad-productos
    name: Directiva de responsabilidad por productos defectuosos - (UE) 2024/2853
    keywords: [2024/2853]
  - slug: iso-42001
    name: ISO/IEC 42001
    keywords: ["42001"]
---

# Plantilla de taxonomía — IA Reglamento UE

Cumplimiento del Reglamento (UE) 2024/1689 de Inteligencia Artificial (RIA), con dominios que siguen sus bloques de
obligaciones. Úsala tal cual y añade lo propio en el perfil del proyecto, o copia su contenido a un
`taxonomy_manifest.md` para adaptarla sin tocar la compartida. Sus palabras clave no se han medido con una colección
real de documentos.

| Eje | Valores |
|---|---|
| Dominio | Prácticas Prohibidas, Alfabetización en IA, Requisitos de Alto Riesgo, Responsable del Despliegue, Evaluación de la Conformidad, Transparencia, Modelos de Uso General, Vigilancia Poscomercialización, Autoridades y Sanciones, Obligaciones del Proveedor |
| Tipo de material | Normativa Legal, Guía, Política, Procedimiento, Acuerdo, Evaluación de Impacto, Documentación Técnica, Declaración de Conformidad, Registro, Informe de Auditoría |
| Nivel de riesgo | Inaceptable, Alto, Limitado (transparencia), Mínimo |
| Rol | Proveedor, Responsable del despliegue, Importador, Distribuidor |
| Marcos normativos | RIA, RGPD, Reglamento de Datos, NIS2, Ciberresiliencia, DSA, Responsabilidad por productos, ISO/IEC 42001 |
