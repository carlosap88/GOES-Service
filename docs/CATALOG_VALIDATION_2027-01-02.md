# Validación del catálogo GOES-19 — 2027-01-02

## Alcance y resultado

Validación independiente de la estación DIRMA, sin activar solicitudes, tocar configuración local,
publicar en Dropbox, ejecutar retención ni mutar las hojas operativas. Base de código:
`c083c6400f5132eeea3ab7f0a247139fbacb8199`; se corrigieron TPW y DCOMP en esta revisión.

- 60/60 identificadores GOES de CATALOGO_TECNICO resueltos por `ProcessingService._product_definition` y construidos por ProductRegistry.
- 56/60 presentes en CATALOGO_PRODUCTOS; los cuatro faltantes son DMW, LWP, FLS y GLM FED. No se editaron las hojas.
- 258 pruebas automatizadas superadas tras las correcciones (255 antes).
- 55/60 productos (91,7 %) generaron PNG con datos observados reales: 39 NOAA/ABI y 16 CIRA.
- 5/60 no superaron la validación con datos reales: dos índices CIRA sin observaciones, FLS sin objetos en el origen comprobado, FED sin el ejecutable CSPP y LWP sin estimaciones que cumplan los criterios de calidad.
- 57 imágenes de comprobación: 55 identificadores únicos, más escenas nocturnas de RGB Día/Noche DIRMA y ACTP. Se inspeccionaron las imágenes renderizadas en un mosaico (ACTP nocturna se verificó por histograma y salida).
- 41 archivos NetCDF auténticos descargados y contrastados con el tamaño de los objetos del listado S3, 1.413 GB en total. Las imágenes, NetCDF e inventarios de usuario no se incorporan al repositorio.

Dominio PERU ([-86, -20,7, -66, 2] en longitud/latitud; decimal -20.7), EPSG:4326,
5 km de resolución de prueba y cartografía Natural Earth 50m. Procesamiento con los plugins del
proyecto, encabezado, logo DIRMA, límites y leyendas cuando corresponden. Los resultados de CIRA
son visualizaciones remotas reproyectadas, no recuperación independiente de magnitudes físicas.
Esta prueba verifica el procesamiento local y la legibilidad de los PNG, **no** certificación
meteorológica ni validación de algoritmos frente a instrumentos in situ, todos los dominios,
resoluciones o ejecución systemd/AppSheet/Dropbox en producción.

## Datos y referencias oficiales

- NOAA NODD: [GOES-19 S3](https://noaa-goes19.s3.amazonaws.com/), prefijos ABI-L1b-RadF,
  ABI-L2-ACTPF, ABI-L2-ACHAF, ABI-L2-TPWF, ABI-L2-DMWF, ABI-L2-CODF,
  ABI-L2-CPSF y GLM-L2-LCFA. Directorios `2027/002/17/` y `2027/002/05/`;
  DCOMP adicional `2027/002/14/`, `15/`, `16/`.
- CIRA [SLIDER GOES-19 Full Disk](https://slider.cira.colostate.edu/data/json/goes-19/full_disk/),
  índices por producto/fecha; GeoColor tiene su propio slug; ACSPO SST y GREMLIN conservan su hora propia.
- NOAA [PUG L2+ v2.5](https://www.ospo.noaa.gov/resources/documents/PUG/GS%20Series%20416-R-PUG-L2%20Plus-0349%20Vol%205%20v2.5.pdf),
  estructura, navegación y calidad de los productos ABI; [FLS NCEI](https://www.ncei.noaa.gov/access/metadata/landing-page/bin/iso?id=gov.noaa.ncdc:C01572),
  distribución por archivo/solicitud.
- NOAA [DCOMP ATBD](https://www.star.nesdis.noaa.gov/goesr/documents/ATBDs/Baseline/ATBD_GOES-R_Cloud_DCOMP_v3.0_Jun2013.pdf),
  estimación a partir de profundidad óptica y radio efectivo; LWP DIRMA no es un producto NOAA
  distribuido directamente ni una medición de agua líquida superenfriada para uso aeronáutico.

## Matriz de resultados (60 identificadores)

La hora es UTC del inicio de observación; para los productos sin imagen se explicita el bloqueo.
"Sí" en catálogo operativo solo significa que existe su fila, no que está activo en cada dominio.

| Identificador | Fuente | Catálogo operativo | Estado de prueba | Hora UTC | PNG (px) |
|---|---|---|---|---|---|
| `GOES_CH01` | NOAA | Sí | PNG real OK | 17:50:21 | 445 × 575 |
| `GOES_CH02` | NOAA | Sí | PNG real OK | 17:50:21 | 445 × 575 |
| `GOES_CH03` | NOAA | Sí | PNG real OK | 17:50:21 | 445 × 575 |
| `GOES_CH04` | NOAA | Sí | PNG real OK | 17:50:21 | 445 × 575 |
| `GOES_CH05` | NOAA | Sí | PNG real OK | 17:50:21 | 445 × 575 |
| `GOES_CH06` | NOAA | Sí | PNG real OK | 17:50:21 | 445 × 575 |
| `GOES_CH07` | NOAA | Sí | PNG real OK | 17:50:21 | 445 × 575 |
| `GOES_CH08` | NOAA | Sí | PNG real OK | 17:50:21 | 445 × 575 |
| `GOES_CH09` | NOAA | Sí | PNG real OK | 17:50:21 | 445 × 575 |
| `GOES_CH09_ALT` | NOAA | Sí | PNG real OK | 17:50:21 | 445 × 575 |
| `GOES_CH10` | NOAA | Sí | PNG real OK | 17:50:21 | 445 × 575 |
| `GOES_CH11` | NOAA | Sí | PNG real OK | 17:50:21 | 445 × 575 |
| `GOES_CH12` | NOAA | Sí | PNG real OK | 17:50:21 | 445 × 575 |
| `GOES_CH13` | NOAA | Sí | PNG real OK | 17:50:21 | 445 × 575 |
| `GOES_CH14` | NOAA | Sí | PNG real OK | 17:50:21 | 445 × 575 |
| `GOES_CH15` | NOAA | Sí | PNG real OK | 17:50:21 | 445 × 575 |
| `GOES_CH16` | NOAA | Sí | PNG real OK | 17:50:21 | 445 × 575 |
| `GOES_AIRMASS` | NOAA | Sí | PNG real OK | 17:50:21 | 445 × 575 |
| `GOES_ASH_EUMETSAT` | NOAA | Sí | PNG real OK | 17:50:21 | 445 × 576 |
| `GOES_BLOWING_SNOW_RGB` | NOAA | Sí | PNG real OK | 17:50:21 | 445 × 574 |
| `GOES_DAY_CLOUD_CONVECTION` | NOAA | Sí | PNG real OK | 17:50:21 | 445 × 574 |
| `GOES_DAY_CLOUD_PHASE_DISTINCTION` | NOAA | Sí | PNG real OK | 17:50:21 | 445 × 574 |
| `GOES_DAY_CLOUD_PHASE_MICROPHYSICS` | CIRA SLIDER | Sí | PNG real OK | 17:50:21 | 445 × 543 |
| `GOES_DAY_CLOUD_TYPE_RGB` | NOAA | Sí | PNG real OK | 17:50:21 | 445 × 574 |
| `GOES_DAY_LAND_CLOUD` | NOAA | Sí | PNG real OK | 17:50:21 | 445 × 574 |
| `GOES_DAY_LAND_CLOUD_FIRE` | NOAA | Sí | PNG real OK | 17:50:21 | 445 × 574 |
| `GOES_DAY_SNOW_FOG` | NOAA | Sí | PNG real OK | 17:50:21 | 445 × 574 |
| `GOES_DUST_EUMETSAT` | NOAA | Sí | PNG real OK | 17:50:21 | 445 × 575 |
| `GOES_FIRE_TEMPERATURE_CIRA` | NOAA | Sí | PNG real OK | 17:50:21 | 445 × 574 |
| `GOES_NIGHTTIME_MICROPHYSICS` | NOAA | Sí | PNG real OK | 05:50:21 | 445 × 576 |
| `GOES_OVERSHOOTING_TOPS_RGB` | NOAA | Sí | PNG real OK | 17:50:21 | 445 × 574 |
| `GOES_RGB_DIA_NOCHE_DIRMA` | NOAA | Sí | PNG real OK | 17:50:21 | 445 × 543 |
| `GOES_SEVERE_STORMS_RGB` | NOAA | Sí | PNG real OK | 17:50:21 | 445 × 576 |
| `GOES_SIMPLE_WATER_VAPOR` | NOAA | Sí | PNG real OK | 17:50:21 | 445 × 542 |
| `GOES_TRUECOLOR` | NOAA | Sí | PNG real OK | 17:50:21 | 445 × 543 |
| `GOES_VOLCANIC_EMISSIONS_SO2_RGB` | NOAA | Sí | PNG real OK | 17:50:21 | 445 × 576 |
| `GOES_GEOCOLOR_CIRA` | CIRA SLIDER | Sí | PNG real OK | 17:50:21 | 445 × 543 |
| `GOES_GEODEBRA_CIRA` | CIRA SLIDER | Sí | PNG real OK | 17:50:21 | 445 × 543 |
| `GOES_GEODUST_CIRA` | CIRA SLIDER | Sí | PNG real OK | 17:50:21 | 445 × 543 |
| `GOES_GEOFIRE_CIRA` | CIRA SLIDER | Sí | PNG real OK | 17:50:21 | 445 × 543 |
| `GOES_GEOPROXY_CIRA` | CIRA SLIDER | Sí | PNG real OK | 17:50:21 | 445 × 543 |
| `GOES_GEOSST_CIRA` | CIRA SLIDER | Sí | PNG real OK | 17:50:21 | 445 × 543 |
| `GOES_SINGLE_CHANNEL_PROXYVIS` | CIRA SLIDER | Sí | Pendiente: índice CIRA HTTP 404 | — | — |
| `GOES_DUST___DEBRA_CIRA` | CIRA SLIDER | Sí | PNG real OK | 17:50:21 | 445 × 543 |
| `GOES_PROXYVIS_CIRA` | CIRA SLIDER | Sí | Pendiente: índice CIRA HTTP 404 | — | — |
| `GOES_SHORTWAVE_ALBEDO_CIRA` | CIRA SLIDER | Sí | PNG real OK | 17:50:21 | 445 × 543 |
| `GOES_SNOW_CLOUD_CIRA` | CIRA SLIDER | Sí | PNG real OK | 17:50:21 | 445 × 543 |
| `GOES_SNOW_CLOUD_LAYERS_CIRA` | CIRA SLIDER | Sí | PNG real OK | 17:50:21 | 445 × 543 |
| `GOES_SPLIT_WINDOW_DIFFERENCE` | CIRA SLIDER | Sí | PNG real OK | 17:50:21 | 445 × 557 |
| `GOES_SPLIT_WINDOW_DIFFERENCE_DUST` | CIRA SLIDER | Sí | PNG real OK | 17:50:21 | 445 × 543 |
| `GOES_SPLIT_WINDOW_DIFFERENCE_GRAYSCALE` | CIRA SLIDER | Sí | PNG real OK | 17:50:21 | 445 × 543 |
| `GOES_ACSPO_SST` | CIRA SLIDER | Sí | PNG real OK | 16:00:00 | 445 × 543 |
| `GOES_GREMLIN` | CIRA SLIDER | Sí | PNG real OK | 17:50:00 | 445 × 557 |
| `GOES_CLOUD_TOP_HEIGHT` | NOAA | Sí | PNG real OK | 17:50:21 | 640 × 856 |
| `GOES_GLM_FED` | NOAA | No | Pendiente: grilla CSPP no disponible | — | — |
| `GOES_FOG_LOW_STRATUS` | NOAA | No | Pendiente: prefijo NOAA S3 sin objetos | — | — |
| `GOES_DMW` | NOAA | No | PNG real OK | 17:00:21 | 640 × 798 |
| `GOES_TPW` | NOAA | Sí | PNG real OK | 17:50:21 | 640 × 856 |
| `GOES_CLOUD_LWP` | NOAA | No | Pendiente: sin recuperación líquida no degradada | 17:50:21 | — |
| `GOES_CLOUD_TOP_PHASE` | NOAA | Sí | PNG real OK | 17:50:21 | 640 × 798 |

## Resultados detallados y correcciones

### ACTP (Cloud Top Phase)

- Día 17:50:21.5 UTC: 199 596/224 725 celdas válidas (88,8 %); 40 051 cielo despejado,
  41 085 líquido, 544 líquido superenfriado, 5 934 mixto, 111 982 hielo; 25 129 sin datos.
- Noche 05:50:21.7 UTC: 211 474/224 725 celdas válidas (94,1 %); 41 523 cielo despejado,
  29 365 líquido, 1 123 líquido superenfriado, 17 962 mixto, 121 501 hielo; 13 251 sin datos.
- Clases categóricas oficiales preservadas mediante vecino más cercano; no se interpola una clase física.
  No interpretar la fase de tope como diagnóstico de engelamiento o fase de toda la columna.

### TPW

El producto real contiene TPW, DQF_Overall, DQF_Retrieval y DQF_SkinTemp; no contiene DQF a secas.
El código esperaba el nombre incorrecto y fallaba. Se corrigió la selección y se exige calidad
global cero y, cuando existe, recuperación cero verificada. Se deja DQF enumerado como compatibilidad
para archivos legados. La escena real posterior a la corrección generó 68 703/224 725 píxeles
válidos (30,6 %); las áreas sin recuperación se muestran en gris, no como agua precipitable cero.

### COD/CPS para LWP

El archivo GOES-19 real usa 10 bits de calidad relacionados con el algoritmo día/noche y degradación,
no un enumerado DQF=0. Se valida el esquema CF completo de `flag_values`, `flag_masks` y
`flag_meanings`, y se acepta el código 2 (día, no nocturno, sin degradación) únicamente.
Los tests ahora simulan los atributos NOAA reales y rechazan degradación, noche, bits desconocidos
y ausencia de calidad. La ecuación diurna, fase agua y límite de ángulo cenital solar se mantienen.
Los cuatro escaneos 14:50, 15:50, 16:50 y 17:50 UTC de PERU no presentaron estimaciones válidas.
En la escena 17:50, las muestras de COD con DQF=2 eran cero, y CPS no tuvo radio positivo de
calidad estricta en PERU. No se generó una imagen sin contenido ni se relajaron los filtros.
Se recomienda mantener inactivo hasta obtener una escena con recuperaciones conjuntas válidas
y comprobar unidades y precisión con un referente independiente.

### FLS y FED

El listado de todo el bucket público GOES-19 con prefijos ABI-L2-GFLSF/, ABI-L2-GFLSC/,
ABI-L2-FLS/ y ABI-L2-FLSF/ devolvió KeyCount=0. No prueba ausencia en otros archivos NOAA:
solicitar un verdadero NetCDF FLS IFR de GOES-19 a NCEI/CLASS o disponer de un feed autorizado.
El lector y renderer pasaron sus tests sintéticos, no una escena real.

Se descargaron tres granulos GLM-L2-LCFA de 17:59:00 a 18:00:00 UTC, con 459, 424 y 437
destellos respectivamente (Full Disk, no conteo de Perú). La entrada real está disponible;
el entorno de prueba no incluye el ejecutable CSPP Geo gridded GLM. No se reemplazó FED por
un histograma de centroids. La salida CSPP validada sintéticamente espera una grilla de 60 s.
Instalar/configurar CSPP según documentación de la fase 2 y reproducir la prueba de extremo a extremo.

### CIRA

16 visualizaciones con PNG real. Los directorios de Proxy Visible y Single-channel Proxy Visible
respondieron HTTP 200 pero sin índices diarios; las consultas por 30 dic., 1 y 2 ene. respondieron
404; los inventarios available_dates.json y latest_times.json, fechados el 6 de julio de 2026,
contenían listas vacías.
No se sustituyen por GeoProxy, que sí tuvo una imagen real. No habilitar los dos productos
hasta que exista una fuente actual con el identificador correcto.

### RGB Día/Noche DIRMA y restantes

RGB Día/Noche produjo imágenes tanto a 17:50 como 05:50 UTC. En la inspección del mosaico
no se observó el artefacto de manchas negras anómalas descrito previamente; zonas oscuras
naturales de noche no son por sí solas un defecto. Una pareja de escenas no garantiza ausencia
de manchas en todos los dominios ni en el terminador. DMW C14 dibujó 513 vectores de 2 370
válidos en PERU; ACHA 193 709 celdas válidas. Los 16 canales y la variante C09, RGB especializados,
True Color y visualizaciones CIRA conservaron sus encabezados/logos; las leyendas correspondientes
estuvieron presentes. Esto no cuantifica la exactitud científica de sus paletas o productos.

## Reproducibilidad y puesta en servicio

Suite: `python -m pytest -q` (258 passed). Obtener los archivos de los prefijos indicados,
usar el mismo dominio y resolución y pasar los indicadores de calidad a los lectores reales.
Escena ABI día: s20270021750215; noche: s20270020550217. DMW: s20270021700215.
Para verificar tras actualizar localmente, detener el timer y el servicio, comprobar que
ningún proceso mantenga runtime/goes-service.lock, actualizar PR 13, ejecutar pytest y doctor.
No activar automáticamente los cinco productos pendientes ni modificar el inventario operativo.
