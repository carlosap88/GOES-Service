# GOES-19 DIRMA — integración del catálogo técnico, fase 2

Los cuatro identificadores restantes del catálogo técnico tienen un módulo
de adquisición/lectura y representación. **Candidato a validación, no
certificación científica ni confirmación de disponibilidad en tiempo real.**
La hoja operativa y las solicitudes no se activan automáticamente. La
referencia oficial define la magnitud; la simbología, escala y tamaño son
elecciones DIRMA.

| Identificador AppSheet | Fuente real | Magnitud implementada | Alcance inicial |
|---|---|---|---|
| GOES_FOG_LOW_STRATUS | NOAA ABI-L2-GFLSF | IFR_Fog_Prob, 0–100% | Región geográfica; probabilidad IFR, no un METAR |
| GOES_DMW | NOAA ABI-L2-DMWF-M6C14 | Viento derivado en kt, niveles por presión (hPa) | Región geográfica; solo canal infrarrojo C14 |
| GOES_CLOUD_LWP | NOAA CODF + CPSF + ACTPF | Estimación DIRMA de agua líquida, g/m² | Región geográfica; solo día, fase líquida |
| GOES_GLM_FED | CSPP Geo Gridded GLM v1.1, a partir de NOAA GLM-L2-LCFA | Flash extent density de 1 min | Grilla ABI o dominio geográfico; CSPP instalado o NetCDF CSPP externo |

## FLS: probabilidad IFR

NOAA anuncia el producto de disco completo en su inventario NODD; CLASS
documenta sus nombres particulares con fechas de calendario y código
de satélite en minúsculas. No se simula IFR mediante una diferencia de
temperaturas de brillo. Las variables IFR_Fog_Prob, Latitude y Longitude
están documentadas en la tabla 1-3 del EUM v3.1. Se lee la probabilidad
directamente con escala/offset y máscaras NetCDF, se rechazan valores fuera
de 0–100% y, si existe, cualquier degradación en granule_level_quality_flag
(tabla 3-3). Para navegación lat/lon 2D se utiliza vecino más cercano en
espacio esférico, limitando la distancia al tamaño del píxel fuente local;
no se rellenan vacíos a partir de observaciones distantes. En una grilla
ABI regular se usa el remapeador existente.

El manual describe banderas que codifican rangos de probabilidad (no
excluir automáticamente los valores bajos). No se han decodificado los
campos tridimensionales Fog_Qf/Fog_Qpi ni validado su esquema GOES-19
operativo. No asumir cobertura/pericia IFR en aeródromos peruanos por
la mera existencia de un archivo Full Disk. El entrenamiento CIRA/VISIT documenta la validación con techo y visibilidad sobre CONUS y la dependencia de los predictores de satélite y modelo. Validar con METAR de
DIRMA/CORPAC y la topografía de cada sector; la imagen es una ayuda,
no determina mínimos de operación, techo ni visibilidad observada.

## DMW: vientos de seguimiento de nubes

Se usa el canal C14 de los archivos NOAA de vectores, sin calcular vientos
desde un solo fotograma. Variables: geolocalización, wind_speed (m/s),
wind_direction (dirección de procedencia), pressure (hPa; Pa convertido
si declarado), DQF. Se verifica el esquema de banderas, se retiene la
categoría cero de buena calidad y se rechazan datos ausentes o físicamente
incoherentes. Las barbas utilizan nudos (1 kt = 0.514444… m/s), plumas de
5/10/50 kt, y se selecciona un vector observado por celda de dibujo para
reducir superposición, sin interpolar o promediar vientos. Tres rangos de
presión: alto ≤400 hPa, medio >400–700 hPa, bajo >700 hPa, colores DIRMA.

La primera versión usa fondo neutro con cartografía DIRMA; no se presenta
una imagen ABI de distinta hora como si fuese simultánea. Superposición
de una escena ABI co-temporal y combinación de otros cinco canales de
DMW quedan para una fase de validación. El producto Full Disk es horario
y tiene latencia, por lo que el límite DMW por defecto es 90 minutos
(configurable en products.dmw.max_image_age_minutes); los demás
productos mantienen el límite global. No equivale a un viento de
superficie, viento a nivel fijo de vuelo ni a un pronóstico de grilla.

## LWP: estimación derivada local de DCOMP

COD y CPS NOAA se recuperan del algoritmo de propiedades ópticas y
microfísicas. Se requiere, adicionalmente, ACTP de idénticos tiempos
de comienzo y final de escaneo, no aproximación por hora. Se comprueban
las unidades de COD (adimensional) y CPS (µm), el DQF por campo, máscara
solar SZA ≤65° según el DCOMP ATBD y fase de nube líquida o superenfriada.
Se aplica la relación del ATBD DCOMP NOAA v2016, eq. 4:

    LWP (g/m²) = (5/9) × COD × CPS (µm)

con densidad de agua líquida 1000 kg/m³. Esta relación presupone la
distribución vertical adoptada en el ATBD. Es una estimación DIRMA basada
en esos productos, no un campo LWP oficial entregado por NOAA. Se
excluyen hielo, fase mixta/indeterminada, noche, crepúsculo y recuperaciones
inválidas. Los datos descartados quedan grises, no a cero. El valor de
1000 g/m² limita únicamente la escala gráfica. No usar LWP como TPW,
precipitación, contenido de agua líquida por volumen o indicador directo
de engelamiento en una altitud. Comparar contra MODIS LWP y mediciones
independientes donde estén disponibles.

## GLM FED: huella espacial de los destellos

La densidad de extensión cuenta destellos que han intersectado la celda
por intervalo y no el conteo de eventos/grupos ni los centroides solos.
Se integra el procesador especializado CSPP Geo Gridded GLM v1.1 de
CIMSS (soporte GOES-19, grilla fija ABI 2 km al nadir). El servicio **no**
implementa un sustituto simplificado de la reconstrucción de huellas.
El producto usa la variable flash_extent_density de un archivo
CG_GLM-L2-GLMF-M3_G19_s..._e..._c...nc de un minuto completo. No mezcla
minutos ni confunde una máscara de relleno con ausencia de destellos.
La intensidad se representa con inferno, de 0 a 64+ destellos/píxel/min (rango regional inspirado en la guía CIRA/NOAA/NASA para convección de baja tasa; no umbral de severidad),
en la grilla original o por vecino más cercano en la de salida. Considerar el error de posición por paralaje, especialmente en Sudamérica, y contrastar con redes terrestres disponibles.

Para automatizarlo, instalar el software oficial y seguir la guía de CSPP
incluyendo su entorno de ejecución. CIMSS soporta Rocky 8/9 o equivalente;
la compatibilidad con Ubuntu DIRMA no ha sido probada (puede requerir un
entorno compatible o un wrapper ejecutable del operador). Agregar a las
opciones existentes de `provider` en settings.site.yaml:

```yaml
  glm_gridding_script: /opt/cspp-geo-gglm/bin/cspp-geo-gglm.sh
```

El script debe poder ejecutarse con tres rutas LCFA absolutas como
argumentos y guardar el NetCDF Full Disk debajo del directorio de trabajo
recibido. La llamada no interpola shell; solo se ejecuta el script
configurado por el operador. Se descargan hasta 15 min de LCFA al activar
FED, se valida que estén las tres partes consecutivas de 20 segundos,
y se genera el minuto completo más reciente. No se ejecuta CSPP si faltan
granulos o si la grilla de ese minuto ya está presente. Tiempo máximo de
ejecución 240 s. También se admite entregar directamente grillas CSPP
en `/data/Input/GOES/G19/GLM-L2-GLMF/YYYY/JJJ/HH/`; sin script ni grilla
válida se registra una advertencia. No se inventa un prefijo S3 gridded.
La instalación y ejecución real de CSPP todavía deben verificarse.

## Formato, publicación y activación

- Los cuatro módulos utilizan el encabezado común DIRMA: fondo negro,
  hora de observación UTC y local de Lima, GOES-19, identificación de
  sensor (ABI o GLM), producto y DIRMA–FAP. Logo y etiquetas existentes,
  límites administrativos y rutas estándar, guardado atómico, archivo
  histórico y latest. WebP sin pérdida para proteger barbas y escalas.
- Los flujos no dependen de una marca READY de radiancias ABI. Descarga
  por solicitud activa, tiempos propios, retención de entradas L2 y control
  de frescura del latest. No se modifican las credenciales/configuración
  local ni se activan solicitudes.
- Los tres primeros productos en la tabla requieren dominio geográfico;
  FED permite además la grilla nativa. Seleccionar PERU para la validación.
- Una escena sin recuperación válida se omite, sin generar imágenes
  falsas. LWP no genera producto de noche y DMW puede no contener
  observaciones en un dominio pequeño. No debe esperarse un mapa en todo
  momento; los mapas previos conservan su hora real.
- Pruebas automatizadas con NetCDF sintéticos, datos y proceso CSPP
  simulados. Faltan prueba de adquisición S3 real de G19, verificación de
  variables/banderas en archivos actuales, evaluación gráfica con logos
  y cartografía local, cobertura Perú, validación meteorológica y revisión
  de salida Dropbox antes de activación operativa. En particular el FED
  externo requiere una instalación funcional.

## Bibliografía oficial

1. NOAA NODD, [inventario de productos GOES (FLS Full Disk, DMW, COD, CPS, ACTP, LCFA)](https://www.noaa.gov/nodd/datasets).
2. NOAA CLASS, [GOES-R ABI Enterprise, formato de nombres FLS](https://aev.class.noaa.gov/glossary/GRABINDE.htm).
3. NOAA/NESDIS/OSPO, [GOES-R Fog and Low Stratus External Users' Manual v3.1](https://cimss.ssec.wisc.edu/csppgeo/includes/documents/GOESR_FLS_EUM.pdf), tabla 1-3 y 3-1 a 3-3.
4. NOAA NCEI, [Derived Motion Winds, DOI 10.7289/V5X63K7V](https://www.ncei.noaa.gov/access/metadata/landing-page/bin/iso?id=gov.noaa.ncdc:C01518), variables, unidades y dirección de procedencia.
5. NOAA NCEI, [Cloud Optical Depth](https://www.ncei.noaa.gov/access/metadata/landing-page/bin/iso?id=gov.noaa.ncdc:C01508), [Cloud Particle Size](https://www.ncei.noaa.gov/access/metadata/landing-page/bin/iso?id=gov.noaa.ncdc:C01509).
6. NOAA OSPO, [Daytime Cloud Optical and Microphysical Properties ATBD, 2016](https://www.ospo.noaa.gov/Products/Suites/files/atbd/DCOMP_ATBD_2016_Apr.pdf), secciones 1.4 y 2.2, ecuación 4, y validación MODIS sección 2.7.3.
7. CIMSS/SSEC, [CSPP Geo Gridded GLM v1.1, GOES-19](https://cimss.ssec.wisc.edu/csppgeo/gridded-glm_v1.1.html).
8. CIMSS, [uso de CSPP con tres archivos por minuto](https://cimss.ssec.wisc.edu/satellite-blog/archives/50958).
9. SSEC, [Geo2Grid GLM L2 Reader](https://www.ssec.wisc.edu/software/geo2grid/readers/glm_l2.html), identificación de flash_extent_density.
10. CIRA/RAMMB, [Geostationary Lightning Mapper: Regional Applications Quick Guide (NOAA/NASA)](https://ramsdis.cira.colostate.edu/rammb/training/visit/quick_guides/GLM_Regional_Applications_Quick_Guide_V3.pdf), rangos de la escala FED e interpretación operativa.
11. CIRA/VISIT, [Forecaster Training for GOES-R Fog/Low Stratus Products](https://rammb.cira.colostate.edu/training/visit/training_sessions/forecaster_training_for_the_goes-r_fog_low_stratus_products/forecaster_training_for_the_goes-r_fog_low_stratus_products_talking_points.pdf), predictores, limitaciones y evaluación con observaciones de superficie.
