# Arquitectura de GOES Service

## 1. Información general

**Proyecto:** GOES Service  
**Versión actual:** 2.1.0  
**Arquitectura objetivo:** 3.0  
**Estado:** Evolución incremental  
**Lenguaje principal:** Python 3.12 o superior  

GOES Service es una plataforma modular para descubrir, descargar, procesar
y publicar productos meteorológicos obtenidos principalmente de satélites
GOES mediante los servicios públicos de NOAA.

La evolución hacia la arquitectura 3.0 se realizará de manera incremental,
manteniendo la compatibilidad funcional y la estabilidad de las pruebas.

---

## 2. Objetivos

La arquitectura debe permitir:

- descargar archivos satelitales desde diferentes proveedores;
- descubrir escaneos disponibles y completos;
- procesar productos meteorológicos mediante plugins;
- publicar resultados en distintos destinos;
- ejecutar procesos manuales o programados;
- mantener trazabilidad mediante logs y métricas;
- incorporar nuevos satélites, productos y destinos sin reescribir el sistema;
- probar los componentes de manera aislada.

---

## 3. Principios de diseño

### 3.1 Evolución incremental

No se realizarán reescrituras completas.

Cada cambio deberá:

1. mantener el comportamiento existente;
2. incluir o conservar pruebas automatizadas;
3. representar una sola responsabilidad;
4. dejar el repositorio en estado funcional;
5. quedar registrado mediante un commit independiente.

### 3.2 Modelo único del dominio

Cada concepto principal debe tener una única representación oficial.

Ejemplos:

- `Satellite`
- `Scan`
- `Product`
- `Channel`
- `ProcessingResult`
- `PublicationResult`

No deberán coexistir diferentes clases que representen el mismo concepto
sin una razón técnica documentada.

### 3.3 Dependencias hacia el dominio

Las dependencias deberán apuntar hacia las capas internas.

```text
CLI / Scheduler
       │
       ▼
Application
       │
       ▼
Domain
       ▲
       │
Adapters / Infrastructure
