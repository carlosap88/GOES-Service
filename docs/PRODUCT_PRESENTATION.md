# Presentación de productos GOES

## Etiquetas y marcadores INI

Cada solicitud puede asociar un archivo `.ini` de puntos desde AppSheet/Google Drive. Se conserva la compatibilidad con archivos antiguos: los campos nuevos son opcionales.

Ejemplo:

```ini
[estacion_1]
label = SPIM
lon = -77.1143
lat = -12.0219
x_offset = 0.05
y_offset = 0.05
size = 10
color = gold
marker_type = o
marker_color = red
marker_size = 3
```

| Clave | Función | Valor predeterminado |
| --- | --- | --- |
| `label` | Texto que se dibuja junto al punto. | Obligatorio |
| `lon`, `lat` | Coordenadas geográficas en grados. | Obligatorio |
| `x_offset`, `y_offset` | Desplazamiento del texto en grados; no mueve el marcador. | 0.05 |
| `size` | Tamaño base del texto. | 10 |
| `color` | Color de relleno del texto. | `gold` |
| `marker_type` | Forma del marcador. | `o` |
| `marker_color` | Color de relleno del marcador, independiente del texto. | `red` |
| `marker_size` | Tamaño base del marcador. | 3 |

El texto utiliza **contorno negro** y relleno `gold` por defecto. Los marcadores geométricos utilizan contorno negro. Se admiten los tipos `o`, `.`, `s`, `^`, `v`, `+`, `x`, `D`, `*`, `P` y `X`. Los colores admiten nombres y formatos reconocidos por Matplotlib, incluidos colores CSS y códigos hexadecimales.

Se validan coordenadas, tamaños y tipos de marcador antes de dibujar. Cada archivo debe contener entre 1 y 500 puntos. Los desplazamientos solo afectan al texto, y las etiquetas se mantienen dentro de la imagen cuando es posible.

## Compresión de imágenes y publicación

- Los PNG originales se generan y conservan localmente sin reducción de resolución por este ajuste.
- Dropbox recibe WebP cuando `publishers.dropbox.image_format: webp`.
- La configuración recomendada usa `webp_lossless: false` y `webp_quality: 85` para reducir el tamaño de la copia remota.
- El ahorro real depende del contenido de cada escena. El registro de publicación informa el tamaño PNG, tamaño WebP y porcentaje de ahorro medido.
- Para volver a WebP sin pérdida, configure `webp_lossless: true`. Para publicar el PNG original, configure `image_format: png`. En modo sin pérdida, `webp_quality` regula el esfuerzo del codificador; los píxeles permanecen exactos.

Ejemplo:

```yaml
publishers:
  dropbox:
    image_format: webp
    webp_lossless: false
    webp_quality: 85
```

La compresión WebP solo afecta a la copia enviada a Dropbox. No modifica los PNG locales, sus píxeles, su resolución ni el histórico de imágenes.
