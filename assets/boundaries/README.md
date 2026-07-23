# Límites administrativos

El servicio busca shapefiles locales en esta estructura:

```text
assets/boundaries/
├── coastline/
├── country/
├── state/       # departamentos del Perú
├── province/    # provincias del Perú
└── district/    # distritos del Perú
```

Cada carpeta puede contener uno o varios archivos `.shp` junto con sus archivos
obligatorios `.dbf`, `.shx` y `.prj`.

Ejemplo para Perú:

```text
assets/boundaries/state/peru_departamentos.shp
assets/boundaries/province/peru_provincias.shp
assets/boundaries/district/peru_distritos.shp
```

La selección automática usa la extensión máxima del dominio:

- Más de 15°: costa, países y estados/departamentos.
- Entre 5° y 15°: países, estados/departamentos y provincias.
- Menos de 5°: estados/departamentos, provincias y distritos.

Configuración opcional:

```yaml
boundaries:
  enabled: true
  level: automatic
  root: assets/boundaries
  styles:
    country:
      edgecolor: white
      linewidth: 0.9
    state:
      edgecolor: white
      linewidth: 0.65
    province:
      edgecolor: white
      linewidth: 0.4
    district:
      edgecolor: white
      linewidth: 0.25
      linestyle: dotted
```

También se pueden declarar rutas explícitas:

```yaml
boundaries:
  enabled: true
  level: automatic
  paths:
    state: /ruta/shapes/peru_departamentos.shp
    province: /ruta/shapes/peru_provincias.shp
    district: /ruta/shapes/peru_distritos.shp
```
