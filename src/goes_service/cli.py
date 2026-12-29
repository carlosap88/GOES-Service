from __future__ import annotations

import argparse
import json
import logging
import time
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from goes_service import __version__
from goes_service.adapters.providers.native import NativeDownloadProvider
from goes_service.application.container import build_container
from goes_service.application.download_factory import build_native_download_provider
from goes_service.application.orchestrator import Orchestrator
from goes_service.core.config import load_settings
from goes_service.core.errors import ConfigurationError, LockError
from goes_service.core.locking import ProcessLock
from goes_service.core.logging import configure_logging
from goes_service.download.auxiliary import clean_level2, plan_level2
from goes_service.download.retention import NetcdfRetentionCleaner
from goes_service.download.utils import extract_scan_id
from goes_service.monitoring.doctor import run_doctor
from goes_service.monitoring.retention import (
    remove_images_older_than,
    remove_older_than,
)
from goes_service.monitoring.status import status_payload
from goes_service.monitoring.terminal import (
    console,
    print_banner,
    print_discovery_summary,
    print_processing_summary,
)

DEFAULT_CONFIG = "config/settings.yaml"


def _observation_time(value: str) -> datetime:
    try:
        instant = datetime.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("Use una fecha ISO 8601 con zona horaria.") from exc
    if instant.tzinfo is None:
        raise argparse.ArgumentTypeError("Indique zona horaria: -05:00 para Lima o Z para UTC.")
    return instant.astimezone(timezone.utc)


def parser():
    p = argparse.ArgumentParser(prog="goes-service")
    p.add_argument("--config", default=DEFAULT_CONFIG)
    sub = p.add_subparsers(dest="command", required=True)
    for name in ("run", "discover", "process", "clean"):
        q = sub.add_parser(name)
        q.add_argument("--dry-run", action="store_true")
        if name == "clean":
            q.add_argument(
                "--wait-for-lock",
                action="store_true",
                help="espera a que termine otro proceso GOES antes de limpiar",
            )
            q.add_argument(
                "--lock-timeout",
                type=float,
                default=3600,
                help="segundos máximos de espera cuando se usa --wait-for-lock",
            )
        if name == "run":
            q.add_argument("--skip-download", action="store_true")
            selection = q.add_mutually_exclusive_group()
            selection.add_argument("--latest", action="store_true", help="procesa únicamente el escaneo más reciente disponible")
            selection.add_argument("--at", type=_observation_time, help="selecciona la observación más cercana dentro de ±10 minutos")
            q.add_argument("--domain", help="limita el procesamiento a un dominio activo")
        if name == "process":
            q.add_argument("--limit", type=int, default=100)
            q.add_argument("--latest", action="store_true", help="procesa únicamente el escaneo pendiente más reciente")
    sub.add_parser("doctor")
    sub.add_parser("status")
    sub.add_parser("health")
    sub.add_parser("publish")
    sub.add_parser("publish-media")
    authorize = sub.add_parser("dropbox-authorize")
    authorize.add_argument("--app-key", required=True)
    authorize.add_argument("--inventory", action="store_true", help="autorizar solo lectura de metadatos")
    folders = sub.add_parser("dropbox-list")
    folders.add_argument("--inventory", action="store_true", help="usar la autorización separada de inventario")
    folders.add_argument("--path", default="/", help="carpeta inicial relativa a la raíz autorizada")
    folders.add_argument("--recursive", action="store_true")
    sub.add_parser("products")
    sub.add_parser("config-check")
    sub.add_parser("version")
    sub.add_parser("recover")
    return p



def _run_cleanup(s, args, lock):
    """Ejecuta la retención sin construir el contenedor ni acceder a Sheets."""
    retention = s.section("retention")
    if not bool(retention.get("enabled", True)):
        console.print(
            "[yellow]La retención está deshabilitada; "
            "no se modificó ningún archivo.[/yellow]"
        )
        return 0

    timeout = args.lock_timeout if args.wait_for_lock else 0
    if timeout < 0:
        console.print("--lock-timeout no puede ser negativo.", markup=False)
        return 2

    try:
        with ProcessLock(lock, timeout=timeout):
            print_banner("clean")
            dry_run = args.dry_run
            removed = []
            removed.extend(
                remove_older_than(
                    s.path("temp"),
                    timedelta(hours=int(retention.get("temp_hours", 24))),
                    dry_run=dry_run,
                )
            )
            removed.extend(
                remove_older_than(
                    s.path("logs"),
                    timedelta(days=int(retention.get("logs_days", 30))),
                    dry_run=dry_run,
                )
            )

            output_hours = int(retention.get("output_hours", 12))
            images = remove_images_older_than(
                s.path("output"),
                hours=output_hours,
                dry_run=dry_run,
            )

            netcdf_plan: dict[str, list[Path]] = {"netcdf": [], "aux": []}
            level2_plan: list[Path] = []
            netcdf_deleted = netcdf_scans = level2_deleted = 0
            provider_type = str(
                s.section("provider").get("type", "")
            ).strip().lower()
            if (
                bool(retention.get("netcdf_enabled", True))
                and provider_type == "native_noaa"
            ):
                native_provider = build_native_download_provider(s)
                cleaner = NetcdfRetentionCleaner(
                    native_provider.config,
                    logging.getLogger("goes_service.retention"),
                )
                download_lock = native_provider.config.lock_file.resolve()
                lock_context = (
                    nullcontext()
                    if download_lock == lock.resolve()
                    else ProcessLock(download_lock, timeout=timeout)
                )
                # El bloqueo del proveedor impide borrar archivos mientras
                # una descarga NOAA independiente sigue escribiendo en Input.
                with lock_context:
                    netcdf_plan = cleaner.plan()
                    level2_plan = plan_level2(
                        native_provider.config,
                        datetime.now(timezone.utc),
                        logging.getLogger("goes_service.retention"),
                    )
                    if dry_run:
                        netcdf_deleted = (
                            len(netcdf_plan["netcdf"]) + len(netcdf_plan["aux"])
                        )
                        netcdf_scans = len({
                            scan_id
                            for path in (*netcdf_plan["netcdf"], *netcdf_plan["aux"])
                            if (scan_id := extract_scan_id(path.name)) is not None
                        })
                        level2_deleted = len(level2_plan)
                    else:
                        netcdf_deleted, netcdf_scans = cleaner.clean()
                        level2_deleted = clean_level2(
                            native_provider.config,
                            datetime.now(timezone.utc),
                            logging.getLogger("goes_service.retention"),
                        )

            action = "para eliminar" if dry_run else "eliminado(s)"
            console.print(
                f"[cyan]Imágenes antiguas ({output_hours} h):[/cyan] "
                f"{len(images)} archivo(s) {action}"
            )
            console.print(
                f"[cyan]NetCDF ABI y auxiliares:[/cyan] {netcdf_deleted} "
                f"archivo(s), {netcdf_scans} escaneo(s) {action}"
            )
            console.print(
                f"[cyan]NetCDF Level 2:[/cyan] {level2_deleted} archivo(s) {action}"
            )
            console.print(
                f"[cyan]Temporales y logs antiguos:[/cyan] "
                f"{len(removed)} archivo(s) {action}"
            )

            report_paths = [*images, *removed]
            if dry_run:
                report_paths.extend(netcdf_plan["netcdf"])
                report_paths.extend(netcdf_plan["aux"])
                report_paths.extend(level2_plan)
            for path in report_paths:
                console.print(f"[green]✓[/green] {path}")
            if not report_paths:
                console.print("[yellow]Nada que eliminar.[/yellow]")
            if dry_run:
                console.print(
                    "[bold yellow]Simulación: no se eliminó ningún archivo.[/bold yellow]"
                )
            return 0
    except LockError as exc:
        console.print(str(exc), markup=False)
        return 2
    except (OSError, ValueError, ConfigurationError) as exc:
        console.print(f"No se pudo completar la limpieza: {exc}", markup=False)
        return 2


def main(argv=None):
    args = parser().parse_args(argv)
    if args.command == "version":
        console.print(__version__)
        return 0

    try:
        s = load_settings(args.config)
    except ConfigurationError as exc:
        console.print(str(exc), markup=False)
        return 2

    if args.command == "config-check":
        console.print(f"[bold green]Configuración válida:[/bold green] {s.source}")
        return 0
    if args.command == "doctor":
        print_banner("doctor")
        checks = run_doctor(s)
        for item in checks:
            marker = "[bold green]OK[/bold green]" if item.ok else "[bold red]FAIL[/bold red]"
            console.print(f"{marker}  [bold]{item.name}[/bold] — {item.detail}")
        return 0 if all(item.ok for item in checks) else 2
    if args.command == "products":
        print_banner("products")
        for name, cfg in s.section("products").items():
            enabled = bool(cfg.get("enabled"))
            marker = "[bold green]●[/bold green]" if enabled else "[dim]○[/dim]"
            state = "enabled" if enabled else "disabled"
            console.print(f"{marker} [bold]{name}[/bold]: {state} [dim][{cfg.get('plugin')}][/dim]")
        return 0

    if args.command in {"dropbox-authorize", "dropbox-list"}:
        try:
            import dropbox as dropbox_sdk  # noqa: F401
        except ModuleNotFoundError:
            console.print("Instale el extra de Dropbox: python -m pip install -e '.[dropbox]'")
            return 2

    if args.command in {"dropbox-authorize", "dropbox-list"}:
        from goes_service.adapters.publishers.dropbox import authorize, list_folders

        dropbox = s.section("publishers").get("dropbox", {})
        credentials = s.resolve_path(dropbox.get("credentials_file", "secrets/dropbox.credentials.json"))
        if args.inventory:
            inventory_file = s.resolve_path("secrets/dropbox-inventory.credentials.json")
            if credentials == inventory_file:
                console.print("El archivo de inventario debe ser distinto al del publicador.")
                return 2
            credentials = inventory_file

        if args.command == "dropbox-list":
            try:
                paths = list_folders(credentials, args.path, recursive=args.recursive)
            except (OSError, ValueError) as exc:
                console.print(str(exc), markup=False)
                return 2
            except Exception:
                console.print("Dropbox no pudo listar esa ruta. Revise la autorización y la ruta solicitada.")
                return 2
            for path in paths:
                console.print(path, markup=False, highlight=False)
            if not paths:
                console.print("No hay subcarpetas en esa ruta.")
            return 0

        try:
            authorize(args.app_key, credentials, inventory=args.inventory)
        except FileExistsError as exc:
            console.print(str(exc), markup=False)
            return 2
        except Exception:
            console.print("Falló la autorización de Dropbox. Compruebe el App key, los permisos y el código.")
            return 2
        console.print("Autorización de Dropbox guardada.")
        return 0

    if args.command == "publish-media":
        configure_logging(s.path("logs") / "dropbox", str(s.section("service").get("log_level", "INFO")))
        try:
            lock = s.section("service").get("lock_file", "./runtime/goes-service.lock")
            with ProcessLock(s.resolve_path(lock)):
                report = build_container(s).processing_service.publish_current_media()
        except (OSError, ValueError, KeyError, LockError) as exc:
            console.print(str(exc), markup=False)
            return 2
        console.print_json(json.dumps(report))
        return 2 if report["errors"] or not report["series"] else 0

    lock_value = s.section("service").get("lock_file", "./runtime/goes-service.lock")
    lock = s.resolve_path(lock_value)
    configure_logging(s.path("logs"), str(s.section("service").get("log_level", "INFO")))

    if args.command == "clean":
        return _run_cleanup(s, args, lock)

    c = build_container(s)
    if args.command == "status":
        console.print_json(json.dumps(status_payload(c), default=str))
        return 0

    if args.command == "health":
        report = c.processing_service.freshness()
        console.print_json(json.dumps(report))
        return 0 if report["ok"] else 2

    with ProcessLock(lock):
        if args.command == "run":
            print_banner("run")
            c.scans.latest_only = args.latest
            started = time.monotonic()
            try:
                scans, results = Orchestrator(c).run(
                    dry_run=args.dry_run,
                    skip_download=args.skip_download,
                    at=args.at, domain=args.domain,
                )
            except ValueError as exc:
                console.print(str(exc), markup=False)
                return 2
            if args.at is not None and not scans:
                console.print("No se encontró un escaneo completo dentro de ±10 minutos.")
                return 2
            console.print(
                f"[cyan]Escaneos evaluados:[/cyan] [bold]{len(scans)}[/bold]"
            )
            return print_processing_summary(results, time.monotonic() - started)
        discovery_options = {}
        executions: list[dict[str, Any]] | None = None
        if args.command in {"discover", "process"} and isinstance(c.provider, NativeDownloadProvider):
            executions = c.processing_service._executions()
            if not executions:
                console.print("No hay solicitudes GOES activas.")
                return 0
            discovery_options["channels"] = c.processing_service.required_download_channels(
                executions, c.provider.config.channels,
            )
        if args.command == "discover":
            print_banner("discover")
            discovered = c.discovery_service.execute(persist=not args.dry_run, **discovery_options)
            print_discovery_summary(len(discovered))
            return 0
        if args.command == "process":
            print_banner("process")
            c.scans.latest_only = args.latest
            limit = 1 if args.latest else args.limit
            console.print("[cyan]Iniciando procesamiento de productos...[/cyan]")
            started = time.monotonic()
            if not args.dry_run:
                c.processing_service.recover()
            available = c.discovery_service.execute(persist=False, **discovery_options)
            results = c.processing_service.execute(
                dry_run=args.dry_run, limit=limit,
                available_scan_ids=[scan.scan_id for scan in available],
                executions=executions,
            )
            return print_processing_summary(results, time.monotonic() - started)
        if args.command == "publish":
            restored, failed = c.processing_service.restore_publication()
            console.print(f"Publicaciones restauradas: {restored}. Errores: {failed}.")
            return 2 if failed else 0
        if args.command == "recover":
            recovered = c.processing_service.recover()
            console.print(f"Escaneos interrumpidos recuperados: {len(recovered)}")
            return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
