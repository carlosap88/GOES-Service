from __future__ import annotations

import logging
from typing import Any

from goes_service.domain.models import (
    ProductResult,
    RunStatus,
    Scan,
    ScanStatus,
)
from goes_service.infrastructure.repositories import (
    RunRepository,
    ScanRepository,
)
from goes_service.products.registry import ProductRegistry
from goes_service.products.single_channel.catalog import (
    get_channel_definition,
    is_single_channel_product,
)
from goes_service.services import RequestService
from goes_service.workflow.markers import MarkerStore

log = logging.getLogger(__name__)


_PRODUCT_ALIASES: dict[str, dict[str, str]] = {
    "GOES_MANIFEST": {
        "product_name": "manifest",
        "plugin_name": "manifest",
    },
    "GOES_TRUECOLOR": {
        "product_name": "truecolor",
        "plugin_name": "truecolor",
    },
}


class DiscoveryService:
    def __init__(
        self,
        discovery,
        repo: ScanRepository,
        markers: MarkerStore,
    ) -> None:
        self.discovery = discovery
        self.repo = repo
        self.markers = markers

    def execute(self, *, persist: bool = True) -> list[Scan]:
        scans = list(self.discovery.discover())

        if persist:
            for scan in scans:
                self.repo.upsert(scan)
                self.markers.set(
                    scan.scan_id,
                    "READY",
                    str(scan.path),
                )

        return scans


class ProcessingService:
    def __init__(
        self,
        scan_repo: ScanRepository,
        run_repo: RunRepository,
        registry: ProductRegistry,
        products: dict[str, Any],
        markers: MarkerStore,
        request_service: RequestService,
        continue_on_error: bool = True,
        max_attempts: int = 3,
    ) -> None:
        self.scan_repo = scan_repo
        self.run_repo = run_repo
        self.registry = registry
        self.products = products
        self.markers = markers
        self.request_service = request_service
        self.continue_on_error = continue_on_error
        self.max_attempts = max_attempts

    @staticmethod
    def _external_product_id(
        request: dict[str, Any],
    ) -> str:
        external_id = str(
            request.get("product", {}).get("id", "")
        ).strip().upper()

        if not external_id:
            raise ValueError(
                "La solicitud activa no tiene PRODUCTO_ID."
            )

        return external_id

    @classmethod
    def _product_definition(
        cls,
        request: dict[str, Any],
    ) -> dict[str, Any]:
        """Traduce el producto externo al producto interno."""
        external_id = cls._external_product_id(request)

        if is_single_channel_product(external_id):
            channel_definition = get_channel_definition(
                external_id
            )

            return {
                "external_id": external_id,
                "product_name": "single_channel",
                "plugin_name": "single_channel",
                "overrides": {
                    "product_id": channel_definition.product_id,
                    "channel": channel_definition.channel,
                    "variant": channel_definition.variant,
                    "output_subdir": (
                        channel_definition.output_subdir
                    ),
                },
            }

        try:
            alias = _PRODUCT_ALIASES[external_id]
        except KeyError as exc:
            raise ValueError(
                "Producto de Google Sheets no soportado: "
                f"{external_id!r}"
            ) from exc

        return {
            "external_id": external_id,
            "product_name": alias["product_name"],
            "plugin_name": alias["plugin_name"],
            "overrides": {
                "product_id": external_id,
            },
        }

    def _executions(self) -> list[dict[str, Any]]:
        executions: list[dict[str, Any]] = []

        for request in self.request_service.get_active_requests():
            definition = self._product_definition(request)

            external_id = definition["external_id"]
            product_name = definition["product_name"]
            plugin_name = definition["plugin_name"]

            product_config = self.products.get(product_name)

            if product_config is None:
                raise ValueError(
                    "No existe configuración técnica para el producto "
                    f"{product_name!r} en settings.yaml."
                )

            if not isinstance(product_config, dict):
                raise ValueError(
                    f"La configuración de {product_name!r} "
                    "debe ser un mapa."
                )

            if not bool(product_config.get("enabled", False)):
                log.warning(
                    "La solicitud %s fue omitida porque el producto %s "
                    "está deshabilitado en settings.yaml.",
                    request.get("request_id", ""),
                    product_name,
                )
                continue

            domain = request.get("domain", {})
            domain_id = str(
                domain.get("id", "")
            ).strip()

            if not domain_id:
                raise ValueError(
                    "La solicitud activa no tiene DOMINIO_ID."
                )

            run_name = (
                f"{external_id.lower()}@{domain_id.lower()}"
            )

            executions.append(
                {
                    "request": request,
                    "external_id": external_id,
                    "product_name": product_name,
                    "plugin_name": plugin_name,
                    "run_name": run_name,
                    "overrides": definition["overrides"],
                }
            )

        return executions

    def enabled_products(self) -> list[str]:
        return [
            execution["run_name"]
            for execution in self._executions()
        ]

    def preview(
        self,
        scans: list[Scan],
        limit: int = 100,
    ) -> list[ProductResult]:
        results: list[ProductResult] = []
        executions = self._executions()

        for scan in scans[:limit]:
            for execution in executions:
                run_name = execution["run_name"]

                if self.run_repo.has_succeeded(
                    scan.scan_id,
                    run_name,
                ):
                    continue

                results.append(
                    ProductResult(
                        run_name,
                        scan.scan_id,
                        RunStatus.SKIPPED,
                        (),
                        (
                            "dry-run: no se modificó SQLite, "
                            "estados ni archivos"
                        ),
                    )
                )

        return results

    def execute(
        self,
        *,
        dry_run: bool = False,
        limit: int = 100,
    ) -> list[ProductResult]:
        if dry_run:
            return []

        results: list[ProductResult] = []
        executions = self._executions()

        if not executions:
            log.info(
                "No existen solicitudes GOES activas."
            )
            return results

        run_names = [
            execution["run_name"]
            for execution in executions
        ]

        rows = self.scan_repo.pending_for_products(
            run_names,
            max_attempts=self.max_attempts,
            limit=limit,
        )

        for row in rows:
            scan = self.scan_repo.scan_from_row(row)

            self.scan_repo.set_status(
                scan.scan_id,
                ScanStatus.PROCESSING,
            )

            self.markers.set(
                scan.scan_id,
                "PROCESSING",
            )

            failed = False

            for execution in executions:
                request = execution["request"]
                external_id = execution["external_id"]
                product_name = execution["product_name"]
                plugin_name = execution["plugin_name"]
                run_name = execution["run_name"]
                overrides = execution["overrides"]

                if self.run_repo.has_succeeded(
                    scan.scan_id,
                    run_name,
                ):
                    continue

                config = self.products[product_name]
                domain = request["domain"]

                local = dict(config)
                local.update(overrides)

                local["_product_name"] = run_name
                local["_product_id"] = external_id
                local["_request_id"] = request.get(
                    "request_id",
                    "",
                )
                local["_domain"] = domain
                local["domain"] = domain

                resolution = domain.get("resolution")
                if resolution is not None:
                    local["resolution"] = float(
                        resolution
                    )

                try:
                    plugin = self.registry.create(
                        plugin_name
                    )

                    result = plugin.process(
                        scan,
                        local,
                        dry_run=False,
                    )

                    self.run_repo.save(result)
                    results.append(result)

                except Exception as exc:
                    failed = True

                    result = ProductResult(
                        run_name,
                        scan.scan_id,
                        RunStatus.FAILED,
                        (),
                        str(exc),
                    )

                    self.run_repo.save(result)
                    results.append(result)

                    log.exception(
                        "Solicitud %s, producto %s y dominio %s "
                        "fallaron.",
                        request.get("request_id", ""),
                        external_id,
                        domain.get("id", ""),
                    )

                    if not self.continue_on_error:
                        break

            if failed:
                self.scan_repo.set_status(
                    scan.scan_id,
                    ScanStatus.ERROR,
                    "uno o más productos fallaron",
                    increment=True,
                )

                self.markers.set(
                    scan.scan_id,
                    "ERROR",
                )

            else:
                self.scan_repo.set_status(
                    scan.scan_id,
                    ScanStatus.DONE,
                )

                self.markers.set(
                    scan.scan_id,
                    "DONE",
                )

        return results
