from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from typing import Any

from goes_service.core.time import utcnow
from goes_service.domain.exceptions import RecoverableProductError
from goes_service.domain.models import ProductResult, RunStatus, Scan, ScanStatus
from goes_service.download.auxiliary import INDEPENDENT_LEVEL2
from goes_service.products.cira_catalog import CIRA_PRODUCTS, CIRA_STREAMS
from goes_service.infrastructure.repositories import RunRepository, ScanRepository
from goes_service.monitoring.freshness import image_freshness, log_freshness
from goes_service.products.common.output_paths import is_latest_image
from goes_service.products.multispectral_rgb_composites.catalog import RGB_RECIPES
from goes_service.products.registry import ProductRegistry
from goes_service.products.single_channel.catalog import (
    get_channel_definition,
    is_single_channel_product,
)
from goes_service.services import RequestService
from goes_service.workflow.markers import MarkerStore

log = logging.getLogger(__name__)

_BAND09_ALT_IDS = frozenset({"GOES_CH09_ALT", "GOES_BAND09_ALT"})

INDEPENDENT_STREAMS = {**INDEPENDENT_LEVEL2, **{name: d.stream for name, d in CIRA_PRODUCTS.items()}}

_PRODUCT_ALIASES: dict[str, dict[str, str]] = {
    **{f"GOES_{name.upper()}": {"product_name": name, "plugin_name": name} for name in INDEPENDENT_STREAMS},
    "GOES_MANIFEST": {"product_name": "manifest", "plugin_name": "manifest"},
    "GOES_RGB_DIA_NOCHE_DIRMA": {"product_name": "rgb_day_night", "plugin_name": "rgb_day_night"},
    "GOES_GEOCOLOR_CIRA": {"product_name": "geocolor_cira", "plugin_name": "geocolor_cira"},
    "GOES_CLOUD_TOP_PHASE": {"product_name": "cloud_top_phase", "plugin_name": "cloud_top_phase"},
    "GOES_TRUECOLOR": {"product_name": "truecolor", "plugin_name": "truecolor"},
    "GOES_SIMPLE_WATER_VAPOR": {
        "product_name": "simple_water_vapor",
        "plugin_name": "simple_water_vapor",
    },
    "GOES_BANDS": {"product_name": "bands", "plugin_name": "bands"},
    **{
        f"GOES_{name.upper()}": {"product_name": name, "plugin_name": name}
        for name in RGB_RECIPES
    },
}


def execution_stream(execution: dict[str, Any]) -> str | None:
    """None representa las entradas ABI existentes; ACTP tiene su propia cola."""
    return INDEPENDENT_STREAMS.get(execution.get("plugin_name"))


def required_level2_products(executions) -> tuple[str, ...]:
    return tuple(sorted({stream for item in executions if (stream := execution_stream(item)) in INDEPENDENT_LEVEL2.values()}))

def required_cira_products(executions):
    return tuple(sorted({stream for item in executions if (stream := execution_stream(item)) in CIRA_STREAMS}))


def _stream_groups(executions):
    groups: dict[str | None, list] = {}
    for item in executions:
        groups.setdefault(execution_stream(item), []).append(item)
    return groups


def _scan_stream(scan: Scan) -> str | None:
    return scan.product if scan.product in INDEPENDENT_STREAMS.values() else None


class DiscoveryService:
    def __init__(self, discovery, repo: ScanRepository, markers: MarkerStore) -> None:
        self.discovery = discovery
        self.repo = repo
        self.markers = markers

    def execute(
        self, *, persist: bool = True, channels=None,
        level2_products: tuple[str, ...] = (), include_abi: bool = True,
        cira_products: tuple[str, ...] = (),
    ) -> list[Scan]:
        scans = []
        if include_abi:
            scans.extend(self.discovery.discover() if channels is None else self.discovery.discover(channels=channels))
        if level2_products:
            scans.extend(self.discovery.discover_level2(level2_products))
        if cira_products:
            scans.extend(self.discovery.discover_cira(cira_products))
        if persist:
            for scan in scans:
                state = self.repo.upsert(scan).upper()
                if not (self.markers.state_dir / state / f"{scan.scan_id}.state").is_file():
                    self.markers.set(scan.scan_id, state, str(scan.path))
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
        publisher=None,
        max_image_age_minutes: int = 25,
        output_layout: str = "standard",
        media_factory=None,
    ) -> None:
        self.scan_repo = scan_repo
        self.run_repo = run_repo
        self.registry = registry
        self.products = {
            name: {"enabled": True}
            for name in ("geocolor_cira", "rgb_day_night", *INDEPENDENT_STREAMS, *RGB_RECIPES)
        }
        self.products.update(products)
        self.markers = markers
        self.request_service = request_service
        self.continue_on_error = continue_on_error
        self.max_attempts = max_attempts
        self.publisher = publisher
        self.max_image_age_minutes = max_image_age_minutes
        self.output_layout = output_layout
        self.media_factory = media_factory
        self.cleanup_snapshot_valid = False

    @staticmethod
    def _missing_input(scan: Scan) -> Path | None:
        for value in scan.metadata.get("files", []):
            path = Path(value)
            if not path.is_file():
                return path
        return None

    def _defer_scan(self, scan: Scan, missing: Path) -> None:
        message = f"NetCDF no disponible: {missing}"
        self.scan_repo.set_status(scan.scan_id, ScanStatus.READY, message)
        self.markers.set(scan.scan_id, "READY", message)
        log.warning("Escaneo %s aplazado para recuperar entradas: %s", scan.scan_id, missing)

    @staticmethod
    def _external_product_id(request: dict[str, Any]) -> str:
        external_id = str(request.get("product", {}).get("id", "")).strip().upper()
        if not external_id:
            raise ValueError("La solicitud activa no tiene PRODUCTO_ID.")
        return external_id

    @classmethod
    def _product_definition(cls, request: dict[str, Any]) -> dict[str, Any]:
        """Traduce el producto externo al producto interno.

        Los productos especializados se resuelven antes del catálogo genérico de
        canales para que conserven su configuración científica, paleta y leyenda.
        """
        external_id = cls._external_product_id(request)

        if external_id in _BAND09_ALT_IDS:
            return {
                "external_id": external_id,
                "product_name": "band09_alt",
                "plugin_name": "band09_alt",
                "overrides": {"product_id": "GOES_CH09_ALT"},
            }

        if is_single_channel_product(external_id):
            definition = get_channel_definition(external_id)
            return {
                "external_id": external_id,
                "product_name": "single_channel",
                "plugin_name": "single_channel",
                "overrides": {
                    "product_id": definition.product_id,
                    "channel": definition.channel,
                    "variant": definition.variant,
                    "output_subdir": definition.output_subdir,
                },
            }

        try:
            alias = _PRODUCT_ALIASES[external_id]
        except KeyError as exc:
            raise ValueError(
                f"Producto de Google Sheets no soportado: {external_id!r}"
            ) from exc

        return {
            "external_id": external_id,
            "product_name": alias["product_name"],
            "plugin_name": alias["plugin_name"],
            "overrides": {"product_id": CIRA_PRODUCTS[alias["plugin_name"]].output_id if alias["plugin_name"] in CIRA_PRODUCTS else external_id},
        }

    def _executions(self, domain: str | None = None) -> list[dict[str, Any]]:
        executions: list[dict[str, Any]] = []
        target = domain.strip().casefold() if domain else None
        self.cleanup_snapshot_valid = False
        requests = self.request_service.get_active_requests()
        eligible = 0
        for request in requests:
            if target and target not in {
                str(request.get("domain", {}).get(key, "")).strip().casefold() for key in ("id", "name")
            }:
                continue
            eligible += 1
            try:
                definition = self._product_definition(request)
            except ValueError as exc:
                log.warning("Configuración %s omitida: %s", request.get("request_id", ""), exc)
                continue
            external_id = definition["external_id"]
            product_name = definition["product_name"]
            plugin_name = definition["plugin_name"]
            product_config = self.products.get(product_name)

            if not isinstance(product_config, dict):
                log.warning("Configuración omitida: %s carece de un mapa técnico en el YAML.", product_name)
                continue
            if not bool(product_config.get("enabled", False)):
                log.warning(
                    "La solicitud %s fue omitida porque el producto %s está deshabilitado.",
                    request.get("request_id", ""),
                    product_name,
                )
                continue

            request_domain = request.get("domain", {})
            domain_id = str(request_domain.get("id", "")).strip()
            if not domain_id:
                log.warning("Configuración %s omitida: DOMINIO_ID vacío.", request.get("request_id", ""))
                continue
            if (
                str(request_domain.get("projection", "")).strip().upper() == "ABI"
                and (plugin_name in {"fog_low_stratus", "dmw", "cloud_lwp"} or
                     plugin_name not in {"single_channel", "band09_alt", "manifest", "bands", "geocolor_cira", *INDEPENDENT_STREAMS})
            ):
                log.warning(
                    "Solicitud %s, producto %s y dominio %s omitidos: "
                    "el producto aún no admite la grilla nativa ABI.",
                    request.get("request_id", ""),
                    external_id,
                    domain_id,
                )
                continue

            labels_ref = str(request.get("labels_attachment") or "").strip()
            layer = ""
            run_name = f"{external_id.lower()}@{domain_id.lower()}"
            if labels_ref and plugin_name != "manifest":
                layer = str(request.get("request_id") or "").strip().upper()
                if not re.fullmatch(r"[A-Z0-9][A-Z0-9_-]{0,79}", layer):
                    log.warning("Solicitud con archivo de puntos omitida: SOLICITUD_ID inválido %r.", layer)
                    continue
                # AppSheet assigns a new relative path when the attachment is replaced.
                # Keep the rendered series stable while reprocessing the affected scan.
                revision = sha256(labels_ref.encode("utf-8")).hexdigest()[:16]
                run_name = f"{run_name}#{layer.lower()}:{revision}"

            executions.append(
                {
                    "request": request,
                    "external_id": external_id,
                    "product_name": product_name,
                    "plugin_name": plugin_name,
                    "run_name": run_name,
                    "labels_ref": labels_ref if layer else "",
                    "label_layer": layer,
                    "overrides": definition["overrides"],
                }
            )
        self.cleanup_snapshot_valid = (
            target is None and len(executions) == eligible
            and self.request_service.snapshot_valid_for_cleanup is True
        )
        if self.cleanup_snapshot_valid:
            log.info("Inventario GOES válido: %d ejecuciones activas.", len(executions))
        elif target is None and eligible != len(executions):
            log.warning("Inventario GOES incompleto: limpieza remota bloqueada.")
        if target and not executions:
            raise ValueError(f"No hay productos activos para el dominio {domain!r}.")
        return executions

    def required_download_channels(self, executions, configured_channels) -> tuple[int, ...]:
        channels = set()
        for item in executions:
            plugin = item["plugin_name"]
            config = self.products[item["product_name"]] | item["overrides"]
            if plugin == "geocolor_cira" or execution_stream(item) is not None:
                continue  # CIRA usa teselas; ACTP tiene datos y tiempos propios.
            if plugin == "single_channel":
                required = (config["channel"],)
            elif plugin == "band09_alt":
                required = (9,)
            elif plugin == "bands":
                required = config.get("channels")
                if required is None:
                    required = configured_channels
            elif plugin == "manifest":
                required = configured_channels
            else:
                required = self.registry.create(plugin).required_channels
            channels.update(int(channel) for channel in required)
        if not channels.issubset(range(1, 17)):
            raise ValueError("La solicitud contiene canales ABI fuera del rango 1–16.")
        return tuple(sorted(channels))

    def enabled_products(self) -> list[str]:
        return [execution["run_name"] for execution in self._executions()]

    def recover(self) -> list[str]:
        scan_ids = self.scan_repo.recover_interrupted()
        for scan_id in scan_ids:
            self.markers.set(scan_id, "READY", "Escaneo recuperado tras una interrupción")
            log.warning("Escaneo interrumpido recuperado: %s", scan_id)
        return scan_ids

    def freshness(self, executions=None) -> dict:
        if executions is None:
            executions = self._executions()
        report = image_freshness(
            (item["run_name"] for item in executions if item["plugin_name"] != "manifest"),
            self.run_repo, self.publisher, self.max_image_age_minutes,
            limits={item["run_name"]: self._freshness_limit(item["run_name"]) for item in executions},
        )
        if self.request_service.inventory_snapshot_valid is not None:
            report["inventory_valid"] = self.cleanup_snapshot_valid
            report["ok"] = report["ok"] and self.cleanup_snapshot_valid
        return report

    def _freshness_limit(self, name: str = "") -> int:
        # Full Disk DMW is hourly, unlike ABI radiometric imagery.
        if name.split("@", 1)[0].lower() == "goes_dmw":
            override = self.products.get("dmw", {}).get("max_image_age_minutes")
            if type(override) is int and override > 0:
                return override
            return max(90, self.max_image_age_minutes)
        return self.max_image_age_minutes

    def _is_fresh_observation(self, observed_at: datetime | str | None, name: str = "") -> bool:
        """Solo una observación fechada y vigente puede publicarse como latest."""
        if observed_at is None:
            return False
        try:
            observed = (
                datetime.fromisoformat(observed_at) if isinstance(observed_at, str)
                else observed_at
            )
            if observed.tzinfo is None:
                observed = observed.replace(tzinfo=timezone.utc)
            age = (utcnow() - observed).total_seconds() / 60
        except (AttributeError, TypeError, ValueError):
            return False
        return 0 <= age <= self._freshness_limit(name)

    def _current_success(self, name: str):
        success = self.run_repo.latest_success(name)
        if success and not self._is_fresh_observation(success["observed_at"], name):
            log.warning(
                "Publicación vigente omitida | producto=%s | observación=%s | límite=%d min",
                name, success["observed_at"], self._freshness_limit(name),
            )
            return None
        return success

    def restore_publication(self, executions=None) -> tuple[int, int]:
        """Republish recent successful outputs without recalculating products."""
        if self.publisher is None:
            return 0, 0
        if executions is None:
            executions = self._executions()

        restored = failed = 0
        names = dict.fromkeys(
            item["run_name"] for item in executions if item["plugin_name"] != "manifest"
        )
        for name in names:
            success = self._current_success(name)
            if not success:
                continue
            paths = [Path(path) for path in json.loads(success["outputs_json"] or "[]")]
            try:
                if not self.publisher.needs_repair(paths):
                    continue
                self.publisher.publish(paths)
            except (OSError, ValueError):
                log.exception("No se pudo restaurar la publicación de %s.", name)
                failed += 1
                continue
            restored += 1
            log.info("Publicación restaurada para %s, observado %s.", name, success["observed_at"])
        return restored, failed

    def _publish_media(self, media, paths, attempted: set[Path], *, retry: bool = False) -> None:
        if media is None or self.publisher is None:
            return
        try:
            if self.publisher.flat_latest:
                items = [
                    item for item in self.publisher.latest_publications(paths)
                    if not retry or item.image not in attempted
                ]
                if items:
                    report = media.publish_flat(items)
                    if not report["errors"]:
                        attempted.update(item.image for item in items)
                return
            images = {
                self.publisher.destination_for(path) for path in paths if is_latest_image(path)
            }
            images = {image for image in images if image.is_file()}
            if retry:
                images -= attempted
            if images:
                report = media.publish(images)
                if not report["errors"]:
                    attempted.update(images)
        except Exception:
            log.exception("Falló la sincronización con Dropbox. El PNG local se conserva.")

    @staticmethod
    def _animation_frames(executions) -> dict[tuple[str, str], int]:
        return {
            (str(item["request"]["domain"]["id"]).strip().upper(),
             str(item["overrides"].get("product_id", item["external_id"])).upper()
             + (f"__{item['label_layer']}" if item["label_layer"] else "")):
                item["request"].get("animation_frames", 10)
            for item in executions if item["plugin_name"] != "manifest"
        }

    def reconcile_dropbox(self, executions) -> None:
        if self.media_factory is None or not self.cleanup_snapshot_valid:
            return
        try:
            media = self.media_factory()
            if not media.prune_inactive or media.publisher is None:
                return
            active = {}
            for item in executions:
                plugin = item["plugin_name"]
                if plugin == "manifest":
                    continue
                domain = str(item["request"]["domain"]["id"]).strip().upper()
                if not re.fullmatch(r"[A-Z0-9][A-Z0-9._-]*", domain):
                    raise ValueError(f"Dominio inválido para conciliar Dropbox: {domain!r}")
                product = str(item["overrides"].get("product_id", item["external_id"])).upper()
                if plugin == "bands":
                    config = self.products[item["product_name"]] | item["overrides"]
                    channels = config.get("channels")
                    # Sin filtro, el producto puede emitir cualquiera de las 16 bandas ABI.
                    channels = range(1, 17) if channels is None else channels
                    products = [f"GOES_BANDS_C{int(channel):02d}" for channel in channels]
                else:
                    products = [product]
                for product in products:
                    key = (domain, product.removeprefix("GOES_"))
                    active[key] = active.get(key, False) or item["request"].get("animation_frames", 10) > 0
            media.publisher.prune_inactive(active, snapshot_valid=True)
        except Exception:
            log.exception("GOES | no se pudo completar la limpieza de Dropbox; continúa el ciclo.")

    def publish_current_media(self) -> dict[str, int]:
        if self.media_factory is None or self.publisher is None:
            raise ValueError("Habilite el publicador filesystem.")
        media = self.media_factory()
        if media.publisher is None:
            raise ValueError("El publicador Dropbox está deshabilitado o no pudo inicializarse. Revise la configuración y el registro.")
        executions = self._executions()
        media.animation_frames = self._animation_frames(executions)
        media.ensure_structure()
        self.restore_publication(executions)
        items = {}
        images: set[Path] = set()
        for execution in executions:
            success = self._current_success(execution["run_name"])
            if not success:
                continue
            paths = [Path(path) for path in json.loads(success["outputs_json"] or "[]")]
            if self.publisher.flat_latest:
                for item in self.publisher.latest_publications(paths):
                    items[item.image] = item
            else:
                images.update(
                    self.publisher.destination_for(path) for path in paths
                    if is_latest_image(path)
                )
        if self.publisher.flat_latest and items:
            return media.publish_flat(items.values())
        if images:
            return media.publish(images)
        return {"series": 0, "images": 0, "animations": 0, "unchanged": 0, "errors": 0}

    def preview(
        self, scans: list[Scan], limit: int = 100, *, domain: str | None = None, executions=None,
    ) -> list[ProductResult]:
        results: list[ProductResult] = []
        if executions is None:
            executions = self._executions(domain)
        grouped = _stream_groups(executions)
        counts: dict[str | None, int] = {}
        for scan in scans:
            stream = _scan_stream(scan)
            if stream not in grouped or counts.get(stream, 0) >= limit:
                continue
            counts[stream] = counts.get(stream, 0) + 1
            for execution in grouped[stream]:
                run_name = execution["run_name"]
                if not self.run_repo.is_pending(scan.scan_id, run_name, self.max_attempts):
                    continue
                results.append(
                    ProductResult(
                        run_name,
                        scan.scan_id,
                        RunStatus.SKIPPED,
                        (),
                        "dry-run: no se modificó SQLite, estados ni archivos",
                    )
                )
        return results

    def execute(
        self,
        *,
        dry_run: bool = False,
        limit: int = 100,
        available_scan_ids: list[str] | None = None,
        domain: str | None = None,
        publish: bool = True,
        newest_first: bool = False,
        executions=None,
    ) -> list[ProductResult]:
        if dry_run:
            return []

        results: list[ProductResult] = []
        if executions is None:
            executions = self._executions(domain)
        if not executions:
            log.info("No existen solicitudes GOES activas.")
            return results

        media = None
        if publish and self.media_factory is not None:
            try:
                media = self.media_factory()
                media.animation_frames = self._animation_frames(executions)
                media.ensure_structure()
            except Exception:
                log.exception("Dropbox no pudo iniciarse. El procesamiento local continúa.")
        else:
            log.info("Publicación local y animaciones desactivadas en este ciclo")
        attempted_media: set[Path] = set()
        labels_cache: dict[str, Path] = {}
        run_names = [execution["run_name"] for execution in executions]
        if available_scan_ids:
            reopened = self.run_repo.requeue_missing_outputs(available_scan_ids, run_names)
            if reopened:
                log.info("Se regenerarán %d productos con salidas faltantes o vacías.", reopened)
        # Cada flujo recibe su propio límite de escaneos pendientes. Un ACTP
        # retrasado no bloquea el L1b, ni el L1b más reciente oculta un ACTP listo.
        planned = []
        for stream, group in _stream_groups(executions).items():
            group_names = [item["run_name"] for item in group]
            rows = self.scan_repo.pending_for_products(
                group_names, max_attempts=self.max_attempts, limit=limit,
                available_scan_ids=available_scan_ids, newest_first=newest_first,
                input_product=stream,
                exclude_input_products=tuple(INDEPENDENT_STREAMS.values()) if stream is None else (),
            )
            planned.extend((row, group, group_names) for row in rows)

        for row, group, group_names in planned:
            scan = self.scan_repo.scan_from_row(row)
            missing = self._missing_input(scan)
            if missing is not None:
                self._defer_scan(scan, missing)
                continue
            self.scan_repo.set_status(scan.scan_id, ScanStatus.PROCESSING)
            self.markers.set(scan.scan_id, "PROCESSING")
            failed = False

            for execution in group:
                request = execution["request"]
                external_id = execution["external_id"]
                product_name = execution["product_name"]
                plugin_name = execution["plugin_name"]
                run_name = execution["run_name"]

                if not self.run_repo.is_pending(scan.scan_id, run_name, self.max_attempts):
                    continue

                domain = request["domain"]
                publish_scan = publish and self._is_fresh_observation(scan.observed_at, run_name)
                local = dict(self.products[product_name])
                local.update(execution["overrides"])
                local.update(
                    {
                        "_product_name": run_name,
                        "_product_id": external_id,
                        "_request_id": request.get("request_id", ""),
                        "_output_layout": self.output_layout,
                        "_write_latest": publish_scan and not (self.publisher and self.publisher.flat_latest),
                        "_domain": domain,
                        "domain": domain,
                    }
                )
                if domain.get("resolution") is not None:
                    local["resolution"] = float(domain["resolution"])

                try:
                    log.info(
                        "Procesando %s en dominio %s para escaneo %s | prioridad=%s.",
                        external_id,
                        domain.get("id", ""),
                        scan.scan_id,
                        request.get("priority", "NORMAL"),
                    )
                    labels_ref = execution["labels_ref"]
                    if labels_ref:
                        if labels_ref not in labels_cache:
                            labels_cache[labels_ref] = self.request_service.resolve_labels(labels_ref)
                        local["_labels_file"] = labels_cache[labels_ref]
                        local["_label_layer"] = execution["label_layer"]
                        log.info("INI de etiquetas cargado | dominio=%s | producto=%s | capa=%s",
                                 domain.get("id", ""), external_id, execution["label_layer"])
                    plugin = self.registry.create(plugin_name)
                    result = plugin.process(scan, local, dry_run=False)
                    # Un render largo puede superar el límite mientras se procesa.
                    publish_scan = publish_scan and self._is_fresh_observation(scan.observed_at, run_name)
                    if publish_scan and self.publisher and result.status == RunStatus.SUCCEEDED:
                        self.publisher.publish(result.outputs)
                    self.run_repo.save(result)
                    results.append(result)
                    if result.status == RunStatus.SUCCEEDED and publish_scan:
                        self._publish_media(media, result.outputs, attempted_media)
                    log.info(
                        "Producto %s completado en %.2f s.",
                        external_id,
                        result.duration_seconds,
                    )
                except RecoverableProductError as exc:
                    result = ProductResult(
                        run_name,
                        scan.scan_id,
                        RunStatus.SKIPPED,
                        (),
                        str(exc),
                    )
                    self.run_repo.save(result)
                    results.append(result)
                    log.warning(
                        "Solicitud %s, producto %s y dominio %s omitidos para %s: %s",
                        request.get("request_id", ""),
                        external_id,
                        domain.get("id", ""),
                        scan.scan_id,
                        exc,
                    )
                    continue
                except Exception as exc:
                    if isinstance(exc, FileNotFoundError):
                        missing = self._missing_input(scan)
                        if missing is not None:
                            self._defer_scan(scan, missing)
                            results.append(ProductResult(
                                run_name, scan.scan_id, RunStatus.SKIPPED, (),
                                f"Entrada NetCDF desapareció: {missing.name}. Se reintentará.",
                            ))
                            break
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
                        "Solicitud %s, producto %s y dominio %s fallaron.",
                        request.get("request_id", ""),
                        external_id,
                        domain.get("id", ""),
                    )
                    if not self.continue_on_error:
                        break

            if missing is not None:
                continue
            if failed or self.run_repo.has_failed(scan.scan_id, group_names):
                self.scan_repo.set_status(
                    scan.scan_id,
                    ScanStatus.ERROR,
                    "uno o más productos fallaron",
                    increment=failed,
                )
                self.markers.set(scan.scan_id, "ERROR")
            else:
                self.scan_repo.set_status(scan.scan_id, ScanStatus.DONE)
                self.markers.set(scan.scan_id, "DONE")

        if publish:
            self.restore_publication(executions)
        if media is not None:
            for run_name in dict.fromkeys(run_names):
                success = self._current_success(run_name)
                if success:
                    paths = [Path(path) for path in json.loads(success["outputs_json"] or "[]")]
                    self._publish_media(media, paths, attempted_media, retry=True)
            # No recorrer aliases sueltos del espejo: solo la BD aporta una
            # observación verificable para decidir si pueden republicarse.
        log_freshness(self.freshness(executions))
        return results
