# Catálogo de productos GOES Service

## Productos existentes

- `GOES_CH01` a `GOES_CH16` y `GOES_CH09_ALT` para el realce alternativo de B09.
- `GOES_TRUECOLOR`, `GOES_RGB_DIA_NOCHE_DIRMA` y `GOES_SIMPLE_WATER_VAPOR`, calculados con datos ABI.
- `GOES_GEOCOLOR_CIRA`, imagen oficial reproyectada desde las teselas de CIRA SLIDER.
- `GOES_BANDS` y `GOES_MANIFEST`, vistas rápidas y manifiesto técnico.

## RGB generados a partir de NetCDF ABI

| PRODUCTO_ID | Producto | Bandas ABI | Iluminación |
| --- | --- | --- | --- |
| GOES_AIRMASS | Masas de aire | 08, 10, 12, 13 | Día y noche |
| GOES_DUST_EUMETSAT | Polvo | 11, 13, 14, 15 | Día y noche |
| GOES_ASH_EUMETSAT | Ceniza volcánica | 11, 13, 14, 15 | Día y noche |
| GOES_NIGHTTIME_MICROPHYSICS | Microfísica nocturna | 07, 13, 15 | Noche |
| GOES_DAY_CLOUD_PHASE_DISTINCTION | Fase de nubes | 02, 05, 13 | Día |
| GOES_DAY_CLOUD_TYPE_RGB | Tipos de nube | 02, 04, 05 | Día |
| GOES_DAY_LAND_CLOUD | Superficie y nubes | 02, 03, 05 | Día |
| GOES_DAY_LAND_CLOUD_FIRE | Superficie, nubes e incendios | 02, 03, 06 | Día |
| GOES_DAY_SNOW_FOG | Nieve y niebla | 03, 05, 07, 13 | Día |
| GOES_BLOWING_SNOW_RGB | Nieve levantada por el viento | 02, 05, 07, 13 | Día |
| GOES_FIRE_TEMPERATURE_CIRA | Temperatura de incendios | 05, 06, 07 | Día y noche |
| GOES_VOLCANIC_EMISSIONS_SO2_RGB | Emisiones volcánicas SO₂ | 09, 10, 11, 13 | Día y noche |
| GOES_SEVERE_STORMS_RGB | Convección diurna | 02, 05, 07, 08, 10, 13 | Día |
| GOES_DAY_CLOUD_CONVECTION | Nubes convectivas | 02, 13 | Día |
| GOES_OVERSHOOTING_TOPS_RGB | Topes convectivos tropicales | 08, 12, 13 | Día y noche |

Agregue el `PRODUCTO_ID` exacto a `CATALOGO_PRODUCTOS` bajo la fuente GOES y asígnelo al dominio geográfico en AppSheet. Los RGB se ejecutan por asignación y utilizan el flujo existente de PNG, etiquetas, publicación y animación. Los PNG incluyen una leyenda horizontal con muestras de color sobre una franja negra debajo del mapa. Cada descripción ocupa una sola línea. Los elementos se ordenan en un máximo de dos filas, con hasta cuatro columnas y una quinta para productos con más de ocho elementos. El recorte de referencia de nieve levantada por el viento procede de la guía VIIRS y los tonos pueden diferir de los de ABI. Los dominios en proyección nativa ABI quedan pendientes para estos RGB. Los productos exclusivos de día o de noche omiten la escena cuando todo el dominio queda fuera de la iluminación aplicable.

Las recetas adaptan las [guías CIRA/NOAA](https://rammb.cira.colostate.edu/training/rmtc/QuickGuides.html) y las [tablas de RAMSDIS](https://ramsdis.cira.colostate.edu/ramsdis/about.html). Tipos de nube y nieve levantada usan los rangos ABI de [Satpy/AWIPS](https://github.com/pytroll/satpy/blob/main/satpy/etc/enhancements/abi.yaml). La apariencia final también depende del remuestreo, la navegación, la iluminación y las capas cartográficas.

Topes convectivos tropicales sigue la [receta GOES-ABI de CIRA/RAMSDIS](https://ramsdis.cira.colostate.edu/ramsdis/about.html#:~:text=Tropical%20Overshooting%20Tops%20RGB-,RGB%20Interpretation), con gamma 2,5 en el canal verde y escalado lineal en rojo y azul. La salida visual atenúa el verde intermedio con un exponente efectivo de 2,5 sobre el verde normalizado y oscurece las sombras para aproximarse a la captura de referencia. Un ajuste final recupera el verde oscuro en las sombras y reduce el exceso de azul en las nubes rosadas. Este realce visual es propio de GOES Service.

## Pendientes

| Familia | Trabajo pendiente |
| --- | --- |
| GLM | Integrar el catálogo y la adquisición GLM, definir ventanas de acumulación y procesar la densidad de grupos y la energía óptica. |
| Productos Level 2 | Integrar las fuentes separadas para ACSPO SST y GREMLIN, con sus variables y controles de calidad. |
| Nubes CLAVR-x | Integrar los archivos de recuperación y validar cada variable, unidades y banderas de calidad. |
| Microondas | Integrar las fuentes multisensor de TPW y ALPW y los productos de transporte de vapor e imágenes simuladas. |
| Variantes adicionales ABI | Completar las variantes Geo/DEBRA, ProxyVis, realces de ventana dividida y los demás RGB reservados según su receta o fuente oficial. |

La validación en producción requiere comparar escenas reales de GOES-19 con referencias del mismo escaneo y dominio.
