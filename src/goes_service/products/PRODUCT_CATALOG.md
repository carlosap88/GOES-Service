# Catálogo y estructura de productos

Esta estructura sigue la agrupación científica de la lista de referencia del proyecto.

## Productos implementados

- `ABI Level 1b / individual_bands`: `GOES_CH01` a `GOES_CH16`.
- `ABI Level 1b / individual_bands`: `GOES_CH09_ALT` corresponde exactamente a **Band 9: 6.9 µm (Alternate Color Table)**.
- `multispectral_imagery / truecolor`: `GOES_TRUECOLOR`.
- `multispectral_rgb_composites / simple_water_vapor`: `GOES_SIMPLE_WATER_VAPOR`.

- `bands`: vistas rápidas por canal en escala de grises.
- `manifest`: manifiesto técnico del escaneo.

## Productos planificados

Las demás carpetas contienen únicamente `.gitkeep`; reservan el lugar del producto sin implementar lógica, registro ni configuración operacional.

## Regla

Crear una carpeta no habilita un producto. Un producto solo se considera implementado cuando dispone de algoritmo, definición, pruebas, configuración y registro explícito.
