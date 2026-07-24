# Simple Water Vapor RGB legend

Coloque en esta carpeta la imagen PNG de interpretación con el nombre:

```text
interpretation_rgb.png
```

El producto `simple_water_vapor` la superpone en la esquina superior derecha.
La configuración predeterminada usa el 15 % del ancho de la imagen final y
conserva automáticamente la relación de aspecto.

Configuración relacionada:

```yaml
products:
  simple_water_vapor:
    interpretation_legend:
      enabled: true
      image: assets/legends/simple_water_vapor/interpretation_rgb.png
      position: top_right
      width_percent: 15
      padding_fraction: 0.012
      opacity: 1.0
```
