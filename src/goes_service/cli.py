from __future__ import annotations

import argparse
import json
import time
from datetime import datetime, timedelta, timezone

from goes_service import __version__
from goes_service.application.container import build_container
from goes_service.adapters.providers.native import NativeDownloadProvider
from goes_service.application.orchestrator import Orchestrator
from goes_service.core.config import load_settings
from goes_service.core.locking import ProcessLock
from goes_service.core.errors import ConfigurationError, LockError
from goes_service.core.logging import configure_logging
from goes_service.monitoring.doctor import run_doctor
from goes_service.monitoring.retention import remove_older_than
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
        processing_options = {}
        if args.command in {"discover", "process"} and isinstance(c.provider, NativeDownloadProvider):
            executions = c.processing_service._executions()
            if not executions:
                console.print("No hay solicitudes GOES activas.")
                return 0
            discovery_options["channels"] = c.processing_service.required_download_channels(
                executions, c.provider.config.channels,
            )
            processing_options["executions"] = executions
        if args.command == "discover":
            print_banner("discover")
            discovered = c.discovery_service.execute(persist=True, **discovery_options)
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
                **processing_options,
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
        if args.command == "clean":
            print_banner("clean")
            retention = s.section("retention")
            removed = []
            removed += remove_older_than(s.path("temp"), timedelta(hours=int(retention.get("temp_hours", 24))), dry_run=args.dry_run)
            removed += remove_older_than(s.path("logs"), timedelta(days=int(retention.get("logs_days", 30))), dry_run=args.dry_run)
            if removed:
                for path in removed:
                    console.print(f"[green]✓[/green] {path}")
            else:
                console.print("[yellow]Nada que eliminar.[/yellow]")
            return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
