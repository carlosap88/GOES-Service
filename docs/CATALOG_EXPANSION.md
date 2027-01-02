# Ampliación científica del catálogo GOES-19 DIRMA — fase 1

## Procedencia y estado

La implementación conserva los identificadores PRODUCTO_ID de AppSheet, la
activación por solicitud y el control de inventario. El código no activa
solicitudes ni modifica credenciales. Son dos métodos distintos de integración:

1. **Visualización oficial CIRA SLIDER**, no recálculo local del algoritmo ni
   acceso a valores geofísicos. Se preservan los colores de la imagen fuente.
2. **Datos nativos NOAA ABI L2**: ACHA y TPW, con lectura del NetCDF, unidades,
   georreferenciación, controles de calidad y escala DIRMA. ACTP ya dispone de
   su propio módulo categórico, documentado en CLOUD_TOP_PHASE.md.

| ID AppSheet | Fuente / identificador |
|---|---|
| GOES_GEOSST_CIRA | CIRA: cira_geosst |
| GOES_PROXYVIS_CIRA | CIRA: cira_proxy_visible |
| GOES_SINGLE_CHANNEL_PROXYVIS | CIRA: cira_single_channel_proxyvis |
| GOES_GEOPROXY_CIRA | CIRA: cira_geoproxy |
| GOES_SHORTWAVE_ALBEDO_CIRA | CIRA: shortwave_albedo_cira |
| GOES_DUST___DEBRA_CIRA | CIRA: cira_debra_dust |
| GOES_GEODEBRA_CIRA | CIRA: cira_geodebra |
| GOES_SNOW_CLOUD_CIRA | CIRA: cira_cloud_snow_discriminator |
| GOES_SNOW_CLOUD_LAYERS_CIRA | CIRA: cira_high_low_cloud_and_snow |
| GOES_SPLIT_WINDOW_DIFFERENCE | CIRA: split_window_difference_10_3-12_3 |
| GOES_SPLIT_WINDOW_DIFFERENCE_DUST | CIRA: split_window_difference_dust |
| GOES_GEODUST_CIRA | CIRA: cira_geodust |
| GOES_SPLIT_WINDOW_DIFFERENCE_GRAYSCALE | CIRA: split_window_difference_grayscale |
| GOES_GEOFIRE_CIRA | CIRA: cira_geofire |
| GOES_DAY_CLOUD_PHASE_MICROPHYSICS | CIRA: day_cloud_phase_microphysics_rgb |
| GOES_ACSPO_SST | CIRA: acspo_sst (solo imagen, no temperatura cuantitativa) |
| GOES_GREMLIN | CIRA: gremlin (reflectividad sintética, no radar observado ni QPE) |
| GOES_CLOUD_TOP_HEIGHT | NOAA: ABI-L2-ACHAF, HT, metros geopotenciales; visualización en ft |
| GOES_TPW | NOAA: ABI-L2-TPWF, TPW, mm |
| GOES_CLOUD_TOP_PHASE | NOAA: ABI-L2-ACTPF, Phase |

### Descubrimiento, proyección y publicación

- La consulta independiente de cada índice SLIDER Full Disk utiliza una
  ventana móvil de dos horas (histórico: ±10 min). Guarda marcadores JSON
  atómicos en input/G19/CIRA-<slug>; no exige archivos ABI L1b. Las teselas
  se descargan al renderizar, incluso con --skip-download, salvo dry-run.
- La hora del índice es la hora de la imagen. No se sustituye por la del
  escaneo radiométrico. Se usa la navegación GOES-19 existente y se reduce
  el zoom de todo el mosaico si CIRA devuelve 404 para el zoom solicitado.
  No se sustituye una escena ausente por otra ni se rellenan teselas faltantes.
- La etiqueta del encabezado identifica CIRA/NOAA. Los colores se conservan
  en PNG/WebP sin pérdida. Las escalas cuantitativas y leyendas originales
  de las teselas no se han verificado: consultar SLIDER para interpretación.
- Las series Proxy Visible y Single-channel Proxy Visible aparecen en el
  índice, pero su última actualización visible era de julio de 2026.
  No afirmar disponibilidad operativa; si no existen observaciones nuevas,
  se registra el aviso y no se publica una observación antigua como vigente.
- ACHA: lectura HT en m; conversión a pies con 1 ft = 0.3048 m.
  La altitud geopotencial no es nivel de vuelo ni altura sobre el terreno.
  TPW: lectura TPW en mm, sin convertir a precipitación. Se conservan las
  máscaras CF; solo DQF=0 si los metadatos confirman buena calidad. No se
  rellenan dominios sin recuperación. Gris: sin recuperación válida.
- Cada flujo tiene su propia cola y límite. Se respetan las políticas
  globales de frescura y retención. Si ACSPO u otro producto tiene cadencia
  horaria/latencia mayor que el límite global, el histórico se conserva,
  pero no se promueve una imagen antigua a latest.
- En el ID DEBRA, triple guion bajo se mantiene en AppSheet y se normaliza
  solamente en las rutas y nombres a GOES_DUST_DEBRA_CIRA, porque el doble
  guion bajo separa capas de etiquetas. La conciliación usa el ID de salida normalizado.

## Validación y límites

Pruebas con NetCDF de datos sintéticos, índices y teselas simulados:
registro, enrutamiento, máscara DQF, unidades, recorte temporal, retención,
dry-run, publicación e idempotencia. Antes de declarar listo para producción,
comprobar en DIRMA con NetCDF GOES-19 y teselas reales: navegación,
disponibilidad, leyendas, tiempo de publicación y dominio PERU.

No se implementan aproximaciones de **GLM FED**, **DMW**, **FLS** ni **Cloud
Liquid Water Path**: requieren, respectivamente, grillas de huellas de
flashes, vectores por banda/nivel con su control de calidad, algoritmo
satélite/modelo con cobertura validada en Perú y una recuperación de agua
líquida con distribución y variables confirmadas. No confundir densidad de
flashes con conteo de grupos GLM, ni LWP con TPW.

## Bibliografía técnica

- CIRA, [índices GOES-19 Full Disk](https://slider.cira.colostate.edu/data/json/goes-19/full_disk/).
- CIRA, [SLIDER](https://slider.cira.colostate.edu/).
- NOAA NODD, [estructura de datos y productos GOES](https://github.com/NOAA-Big-Data-Program/nodd-data-docs/tree/main/GOES).
- NOAA OSPO, [PUG Vol. 5 v2.5](https://ospo.noaa.gov/resources/documents/PUG/GS%20Series%20416-R-PUG-L2%20Plus-0349%20Vol%205%20v2.5.pdf), secciones 5.4 (ACHA) y 5.15 (TPW).
- NOAA NCEI, [ACHA](https://www.ncei.noaa.gov/access/metadata/landing-page/bin/iso?id=gov.noaa.ncdc:C01505), [TPW](https://www.ncei.noaa.gov/access/metadata/landing-page/bin/iso?id=gov.noaa.ncdc:C01515).
- NOAA STAR, [navegación fija ABI](https://www.star.nesdis.noaa.gov/atmospheric-composition-training/satellite_data_goes_imager_projection.php).
