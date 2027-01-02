# Fase del tope nuboso NOAA (GOES-19 ABI Level 2)

**Producto de AppSheet:** `GOES_CLOUD_TOP_PHASE`  
**Plugin:** `cloud_top_phase`  
**Fuente primaria:** `s3://noaa-goes19/ABI-L2-ACTPF/`. No depende de RealEarth ni de la generación de RGB.

Se utiliza el producto categórico operacional NOAA ABI Cloud Top Phase (ACTP),
con resolución nominal de 2 km en el punto subsatelital, en iluminación diurna
y nocturna. En modo 6 el disco completo se adquiere cada 10 minutos,
sujeto a la disponibilidad del productor. En la periferia del disco la
resolución efectiva es inferior. ACTP clasifica la fase del **tope** nuboso
observado y no el interior o la base de las nubes; no es un diagnóstico
directo de engelamiento aeronáutico, tipo de precipitación en superficie ni
una determinación del agua líquida integrada.

## Categorías y control de calidad

Valores de la variable `Phase`, tabla 5.3.6.1-1 del PUG Vol. 5 v3.0:

| Valor | Significado | Color |
| --- | --- | --- |
| 0 | Cielo despejado | Negro #000000 |
| 1 | Agua líquida cálida | Cian #00FFFF |
| 2 | Agua líquida superenfriada | Verde brillante #00FF00 |
| 3 | Fase mixta | Verde oscuro #008000 |
| 4 | Hielo | Rojo #FF0000 |
| 5 | Fase indeterminada | Blanco #FFFFFF |
| S/D | Fuera del disco, relleno o calidad no aceptada | Magenta #FF00FF |

La paleta se inspira en la guía de NOAA/CIRA de fase nubosa; DIRMA incorpora
el magenta S/D para no confundir ausencia de datos con cielo despejado.
Las categorías no se calculan a partir de temperatura ni de colores RGB.

Se comprueban los atributos `flag_values` y `flag_meanings` de `Phase`, los
ejes `y,x` y la coincidencia dimensional de `DQF`. Las seis banderas de
calidad documentadas en el PUG son las máscaras 1, 2, 4, 8, 16 y 32
(calidad global, entradas L1b, beta ratio, señal de hielo débil, emisividad
superficial y ángulo cenital local). Política conservadora DIRMA:
las clases 0–4 requieren `DQF=0`; la clase 5 puede mostrarse con cualquier
combinación de los seis bits conocidos, porque solo expresa indeterminación.
El relleno, categorías no definidas y DQF desconocido/máscara generan S/D.
Si el dominio carece por completo de clases 0–4 no se reemplaza la imagen
vigente ni se publica una imagen sin clasificación.

Se utiliza la navegación ABI de cada NetCDF y **vecino más cercano** para
los dominios geográficos: no se interpolan las clases. Una resolución
configurada más fina que el dato original no aumenta el detalle físico.
Se agrega encabezado UTC, cartografía e INI existentes y leyenda en español.
La vista de ABI nativa conserva la grilla, admite etiquetas INI y no agrega
límites geográficos en este modo. Se amplía por vecino más cercano la
presentación de dominios pequeños cuando cabe la leyenda.

## Activar en AppSheet

1. En la pestaña `CATALOGO_PRODUCTOS` agregar el producto:
   - `PRODUCTO_ID`: `GOES_CLOUD_TOP_PHASE`
   - Nombre descriptivo: FASE DEL TOPE NUBOSO NOAA.
   - `FUENTE`: `GOES`.
   - `ACTIVO` (o `ESTADO`, según el esquema): `TRUE`.
2. En `PRODUCTOS_CONFIGURADOS`, crear una solicitud con ID único,
   `DOMINIO_ID` existente, `PRODUCTO_ID=GOES_CLOUD_TOP_PHASE` y
   `ESTADO=TRUE`. Si se utiliza el esquema padre/detalle, asociar el
   producto en `DETALLE_PRODUCTOS` y activar padre y detalle.
3. Usar `CANTIDAD_IMAGENES` para la animación (0 deshabilita el MP4) y
   el campo de etiquetas configurado (por ejemplo, `ARCHIVO_PUNTOS`)
   para un INI existente, si corresponde.

No se requiere cambiar el YAML local: el plugin está disponible por defecto
y se ejecuta únicamente ante solicitudes activas. Puede deshabilitarse o
ajustarse explícitamente:

```yaml
products:
  cloud_top_phase:
    enabled: true
    plugin: cloud_top_phase
    resolution: 2.0
    show_boundaries: true
```

## Adquisición, procesamiento y publicación

El proveedor NOAA obtiene ACTP cuando existe una solicitud activa aunque
`provider.level2_enabled: false` deshabilite las descargas adicionales en
segundo plano. El flujo L2 es independiente de los marcadores READY y de
las bandas L1b. Si solo existen solicitudes ACTP, no descarga las bandas
L1b. Los NetCDF se descargan atómicamente y se almacenan en:

```text
/data/Input/GOES/G19/ABI-L2-ACTPF/<año>/<día juliano>/<hora UTC>/
```

La ventana operativa es de dos horas y la búsqueda histórica se realiza
dentro de ±10 minutos de la hora solicitada. El descubrimiento identifica
cada observación como `G19_ACTPF_<hora de inicio NOAA>`, eligiendo la
reemisión más reciente entre archivos disponibles para un mismo inicio.
Se mantienen colas separadas por flujo: ACTP no espera el mismo tiempo
L1b ni comparte su ID de ejecución. Cada flujo tiene su propio límite de
escaneos por ciclo. Se reutilizan los controles de reintentos, idempotencia,
antigüedad máxima para publicación, retención de imágenes y conciliación
de solicitudes de AppSheet. La retención NetCDF L2 se rige por la
configuración de descarga (máximo 24 h si está habilitada).

Con `service.output_layout: dirma` y un dominio PERU sin capa de
etiquetas separada, los nombres esperados son:

```text
/data/Output/GOES/G19/PERU/Cloud_Top_Phase/G19_CLOUD_TOP_PHASE_<YYYYMMDD>T<HHMM>Z.png
data/published/G19_CLOUD_TOP_PHASE_PERU_latest.png
/Dirma_Products/GOES Service/PERU/G19_CLOUD_TOP_PHASE_latest.webp
/Dirma_Products/GOES Service/PERU/ANIMACIONES/G19_CLOUD_TOP_PHASE_PERU.mp4
```

Si se configura publicación WebP, ACTP fuerza el modo **sin pérdida**
sin modificar las opciones de otros productos. El MP4 es una ayuda
visual (compresión de vídeo convencional, no conserva necesariamente
los valores exactos del color). No utilizar imágenes renderizadas o vídeos
como sustituto de las clases del NetCDF para análisis cuantitativo.

## Verificación operativa

Con el ciclo automático detenido y el bloqueo libre:

```bash
goes-service --config config/settings.site.yaml products
goes-service --config config/settings.site.yaml doctor
goes-service --config config/settings.site.yaml run --dry-run --skip-download
```

El dry-run solo descubre archivos locales ya descargados, no adquiere
datos. Tras reactivar el ciclo, consultar el registro por `ABI-L2-ACTPF`,
`GOES_CLOUD_TOP_PHASE` y `ACTP`. La línea de ACTP muestra el número de
píxeles clasificados, indeterminados y rechazados. Validar al menos una
observación diurna y otra nocturna contra las clases del mismo NetCDF
y una visualización externa, considerando que GOES-18 y GOES-19 no
observan desde la misma posición ni necesariamente a la misma hora.

## Referencias oficiales

- NOAA NCEI, [GOES-R Series ABI Level 2 Cloud Top Phase](https://www.ncei.noaa.gov/access/metadata/landing-page/bin/iso?id=gov.noaa.ncdc:C01504), DOI: [10.7289/V5NP22QW](https://doi.org/10.7289/V5NP22QW).
- NOAA OSPO, [GOES-R Series PUG Level 2+, Vol. 5 v3.0, 2025](https://www.ospo.noaa.gov/resources/documents/PUG/GS%20Series%20416-R-PUG-L2%20Plus-0349%20Vol%205%20v3.0%20final.pdf), sección 5.3 y tablas 5.3.6.1-1 y 5.3.6.1-2.
- NOAA STAR, [Enterprise Cloud Type ATBD v3, 2020](https://www.star.nesdis.noaa.gov/goesr/documents/ATBDs/Enterprise/ATBD_Enterprise_Cloud_Type_v3_2020-06-01.pdf).
- CIRA/NOAA, [Quick Guides](https://rammb.cira.colostate.edu/training/rmtc/QuickGuides.html): ABI Cloud Top Phase.
- University of Wisconsin–Madison SSEC, [RealEarth GOES-18 ACTPF](https://realearth.ssec.wisc.edu/products/G18-ACTPF), referencia de visualización, no fuente de datos del servicio.
