# Migración de `bands` a `single_channel`

Copiar estos archivos en:

```text
src/goes_service/products/single_channel/
├── __init__.py
├── catalog.py
└── product.py
```

El nuevo producto exige:

```python
config = {
    "product_id": "GOES_CH13",
    "channel": 13,
    "variant": "standard",
}
```

Para `GOES_CH09_ALT`:

```python
config = {
    "product_id": "GOES_CH09_ALT",
    "channel": 9,
    "variant": "alternative",
}
```

No eliminar todavía `products/bands/` hasta actualizar el registro y comprobar
que el nuevo plugin funciona.
