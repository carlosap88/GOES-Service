# Catálogo de productos GOES Service

## Estado del inventario en la línea 2.1.0

El registro nativo de `ProductRegistry` expone los siguientes productos ejecutables. La configuración de colores, etiquetas INI y compresión de publicación se describe en la [guía de presentación](../../../docs/PRODUCT_PRESENTATION.md):

| Familia | Identificadores registrados |
| --- | --- |
| Control técnico | `GOES_MANIFEST` |
| Canales ABI individuales | `GOES_CH01` a `GOES_CH16`, más `GOES_CH09_ALT` |
| Imágenes y realces | `GOES_TRUECOLOR`, `GOES_GEOCOLOR_CIRA`, `GOES_RGB_DIA_NOCHE_DIRMA`, `GOES_SIMPLE_WATER_VAPOR`, `GOES_BANDS` |
| RGB ABI | `GOES_AIRMASS`, `GOES_DUST_EUMETSAT`, `GOES_ASH_EUMETSAT`, `GOES_NIGHTTIME_MICROPHYSICS`, `GOES_DAY_CLOUD_PHASE_DISTINCTION`, `GOES_DAY_CLOUD_TYPE_RGB`, `GOES_BLOWING_SNOW_RGB`, `GOES_DAY_LAND_CLOUD`, `GOES_DAY_SNOW_FOG`, `GOES_FIRE_TEMPERATURE_CIRA`, `GOES_DAY_LAND_CLOUD_FIRE`, `GOES_VOLCANIC_EMISSIONS_SO2_RGB`, `GOES_SEVERE_STORMS_RGB`, `GOES_DAY_CLOUD_CONVECTION` y `GOES_OVERSHOOTING_TOPS_RGB` |

**Alcance real:** que un identificador esté registrado no sustituye la aceptación científica con escenas reales de GOES-19. Los productos con restricción diurna/nocturna pueden omitirse cuando la iluminación no corresponde. Los resultados deben validarse por dominio, hora, paleta y receta.

### Familias reservadas, aún no integradas como productos ejecutables

Las carpetas con `.gitkeep` son puntos de extensión, no procesadores terminados. Se mantienen en el inventario para no perder los productos discutidos, pero no deben activarse en `CATALOGO_PRODUCTOS` hasta que exista descarga, lectura de variables, control de calidad, algoritmo, salida y pruebas:

- **GLM:** densidad de grupos y densidad/conteo de destellos a partir de `GLM-L2-LCFA`.
- **ABI Level 2:** RRQPEF, DMWF/DMWVF, ACMF/ACTPF, ACHAF/ACHTF/CTPF, CODF/CPSF, SSTF y TPWF. ACSPO SST y GREMLIN requieren integración específica.
- **CLAVR-x:** máscara, fase, altura, espesor geométrico, capas, espesor óptico y tamaño efectivo de partícula.
- **Microondas y multisensor:** TPW combinado, ALPW por capas, transporte de vapor y bandas ABI simuladas sin nubes.
- **Variantes CIRA/ABI:** GeoDEBRA, DEBRA polvo, GeoDust, GeoFire, GeoProxy, GeoSST, ProxyVis, albedo de onda corta, nieve/nubes, diferencias de ventana dividida y variantes asociadas.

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

## Entradas NOAA para GLM y ABI Level 2

El proveedor NOAA nativo de GOES-19 consulta estas fuentes en cada ciclo. Descarga los archivos disponibles en las últimas dos horas bajo `paths.input/G19/<producto>/<año>/<día juliano>/<hora UTC>/`. La retención operativa de estos archivos es de hasta 24 horas si está habilitada la limpieza NetCDF. `provider.level2_enabled: false` desactiva la descarga adicional.

| Entrada NetCDF | Datos |
| --- | --- |
| `GLM-L2-LCFA` | Eventos, grupos y destellos de rayos, incluida su energía óptica. |
| `ABI-L2-RRQPEF` | Tasa de precipitación estimada. |
| `ABI-L2-DMWF`, `ABI-L2-DMWVF` | Vectores de movimiento de nubes y vapor de agua. |
| `ABI-L2-ACMF`, `ABI-L2-ACTPF` | Máscara y fase del tope nuboso. |
| `ABI-L2-ACHAF`, `ABI-L2-ACHTF`, `ABI-L2-CTPF` | Altura, temperatura y presión del tope nuboso. |
| `ABI-L2-CODF`, `ABI-L2-CPSF` | Espesor óptico y tamaño de partícula de nube. |
| `ABI-L2-SSTF`, `ABI-L2-TPWF` | Temperatura de superficie del mar y agua precipitable ABI. |

Consulte el [inventario de NOAA](https://github.com/NOAA-Big-Data-Program/nodd-data-docs/blob/main/GOES/README.md). Los registros `NOAA L2` permiten identificar las fuentes con archivos disponibles. La fase del tope nuboso y la tasa de lluvia aportan datos distintos para el catálogo. La clasificación del tipo de precipitación en superficie requiere una fuente o un algoritmo específico. ACSPO SST, GREMLIN, CLAVR-x y los productos multisensor conservan sus propias dependencias.

## Pendientes

| Familia | Trabajo pendiente |
| --- | --- |
| GLM | Definir ventanas de acumulación y procesar la densidad de grupos y la energía óptica a partir de los archivos LCFA. |
| Productos Level 2 | Integrar las fuentes separadas para ACSPO SST y GREMLIN, con sus variables y controles de calidad. |
| Nubes CLAVR-x | Integrar los archivos de recuperación y validar cada variable, unidades y banderas de calidad. |
| Microondas | Integrar las fuentes multisensor de TPW y ALPW y los productos de transporte de vapor e imágenes simuladas. |
| Variantes adicionales ABI | Completar las variantes Geo/DEBRA, ProxyVis, realces de ventana dividida y los demás RGB reservados según su receta o fuente oficial. |

La validación en producción requiere comparar escenas reales de GOES-19 con referencias del mismo escaneo y dominio.
