# Arquitectura

La capa `domain` no depende de infraestructura. `application` orquesta puertos. `adapters` conecta downloader/publicadores. `products` implementa plugins. SQLite mantiene idempotencia y trazabilidad.
