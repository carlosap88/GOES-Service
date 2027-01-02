# RGB Día/Noche DIRMA — método y control de calidad

Producto `GOES_RGB_DIA_NOCHE_DIRMA` (plugin `rgb_day_night`), calculado
localmente a partir de las radiancias ABI L1b de GOES-19. Su finalidad es
aproximar la interpretación visual de GeoColor de NOAA/CIRA, no reproducir
exactamente sus colores ni sustituir el producto `GOES_GEOCOLOR_CIRA`.

## Método

| Componente | Datos y tratamiento |
| --- | --- |
| Visible de día | C01 (0,47 µm), C02 (0,64 µm), C03 (0,86 µm). Reflectancia con kappa0 del archivo; normalización por coseno solar, con límite inferior 0,10. |
| Rayleigh | Geometría por centro de píxel, con altura ABI convertida de m a km para PyOrbital. LUT de PySpectral para C01/C02. Reducción de dispersión de hasta 70 % mediante BT C13: factor 0,30 a 233 K o menos, 1,00 a 283 K o más, interpolado entre ambos. En ausencia de C13 se conserva la relajación empírica por reflectancia roja de PySpectral. |
| Verde y contraste | Aproximación híbrida: 46,5 % C01 + 46,5 % C02 + 7 % C03. Realce logarítmico inspirado en SHAC, entre 0,025 y 1,20 de reflectancia. Nivel de negro visual 0,025. La nitidez se calcula solo espacialmente y excluye los píxeles inválidos. |
| Nubes altas | BT C13 (10,3 µm); intensidad de nubes fría a cálida entre 200–280 K en regiones tropicales, con mínimo incrementado hasta 220 K en latitudes de 60° o más. |
| Nubes bajas | Diferencia de BT C13−C07 (3,9 µm) de 1–4,5 K sobre tierra y 0–4 K sobre agua; sin realce si C13 es inferior a 230 K o C07 es inválido. El realce de nubes bajas aumenta gradualmente entre SZA 90° y 94° para reducir contaminación solar en C07. |
| Fondo nocturno | Tierra violeta oscura, agua azul muy oscura y luces de NASA Black Marble 2016, mapa global 3 km. Es un fondo estático para orientación, no una observación en tiempo real. Las capas meteorológicas quedan delante. |
| Día/noche | Ponderación continua por ángulo cenital solar (SZA) por píxel: 100 % día hasta 80°, 100 % noche desde 88°, transición suave intermedia. |

Se usa la calibración de cada NetCDF (kappa0, coeficientes de Planck y
navegación ABI). Se mantiene la exclusión de DQF distintos de 0 cuando
existe esa variable. No se interpolan valores entre observaciones válidas
e inválidas para rellenar nubes.

## Manchas negras y datos faltantes

Antes, al mezclar un RGB inválido con una capa válida o al convertir NaN a
RGB entero, el resultado podía contener manchas negras artificiales.
El nuevo compuesto selecciona capas válidas por píxel:

- Si ambas capas son válidas, se mezclan con el peso solar.
- Si solo una es válida, se utiliza sin oscurecerla por el peso de una
  capa ausente. Si ambas faltan, se usa BT C13 válida en escala de grises.
- Si falta C13, se permite respaldo monocanal C07 únicamente en oscuridad
  (SZA ≥94°); durante el día, C02 o C01 solamente cuando falta el RGB
  y el respaldo térmico.
- Si no existe ninguna medición válida aplicable, se señaliza en magenta.
  El rótulo «MAGENTA S/D» identifica estas zonas. No son un fenómeno
  meteorológico ni un color de temperatura de brillo.
- Una imagen enteramente sin datos se rechaza y no se publica como válida.
- Las nubes bajas celestes y las zonas de gris monocanal son una guía
  visual, no una clasificación automática de nubosidad o visibilidad.

El log informa el número de píxeles visibles inválidos y sin datos. Si
falta la cartografía terrestre o el fondo estático, se conserva la
información ABI; se avisa en el log. No se reemplaza una medición ausente
por luces o terreno.

## Diferencias respecto a NOAA/CIRA

El algoritmo oficial emplea un LUT de verde basado en Himawari AHI,
correcciones Rayleigh propias y un fondo nocturno contextualizado
distinto. DIRMA usa un verde híbrido, el rango espectral disponible en
PySpectral, parámetros de realce propios y el fondo de NASA. La mezcla
SZA 80–88° es una decisión operativa DIRMA. El resultado no es idéntico
al producto oficial y los colores requieren validación visual y
meteorológica. No se ha evaluado con los NetCDF correspondientes a
la incidencia de manchas del servidor de producción.

## Aceptación local

1. Ejecutar `doctor`, `pytest -q` y una simulación sin descargar archivos.
2. Con un escaneo nuevo que contenga C01, C02, C03, C07 y C13, verificar el
   PNG y revisar la línea de log `RGB DIA/NOCHE DIRMA | VIS inválidos=`.
3. Comparar para la misma fecha/hora UTC y dominio con CIRA y NOAA STAR,
   tanto en pleno día y de noche como en el terminador; revisar C13 y
   C13−C07 por separado cuando haya diferencias.
4. Confirmar que las zonas magenta corresponden a ausencia real de
   mediciones válidas, no a errores de navegación, y que las luces no
   aparecen encima de las nubes altas.
5. Revisar tiempos de ciclo, vigencia, publicación local y Dropbox. No se
   amplía el umbral de frescura para ocultar retrasos. Los registros de
   escaneos históricos exitosos no se reinician automáticamente.

El sitio NOAA STAR es informativo y advierte que sus imágenes web no son
un servicio operativo garantizado: usarlo como comparación visual, no
como sustituto de datos operacionales para las decisiones aeronáuticas.

## Bibliografía

- Miller, S. D., Lindsey, D. T., Seaman, C. J. y Solbrig, J. E. (2020).
  *GeoColor: A Blending Technique for Satellite Imagery*. Journal of
  Atmospheric and Oceanic Technology, 37(3), 429–448.
  https://doi.org/10.1175/JTECH-D-19-0134.1 —
  [NOAA Institutional Repository](https://repository.library.noaa.gov/view/noaa/30693).
- NOAA STAR / CIRA. [GeoColor Product Quick Guide](https://www.star.nesdis.noaa.gov/GOES/documents/QuickGuide_CIRA_Geocolor_20171019.pdf).
- NOAA NESDIS STAR. [GeoColor GOES-19 Full Disk](https://www.star.nesdis.noaa.gov/GOES/fulldisk_band.php?band=GEOCOLOR&length=12&sat=G19).
- NOAA GOES-R Program. [Beginner’s Guide to GOES-R Series Data](https://www.goes-r.gov/downloads/resources/documents/Beginners_Guide_to_GOES-R_Series_Data.pdf), v1.3.
- NASA Earth Observatory. [Earth at Night / Black Marble: Flat Maps](https://science.nasa.gov/earth/earth-observatory/earth-at-night/maps/).
