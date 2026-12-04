from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from goes_service import __version__
from goes_service.products.common.output_paths import is_latest_image
from goes_service.domain.models import RunStatus

console = Console()


def print_banner(command: str) -> None:
    title = Text("GOES SERVICE", style="bold cyan")
    title.append(f" v{__version__}", style="bold white")
    subtitle = Text("DIRMA · Dirección de Meteorología Aeronáutica y Espacial", style="white")
    body = Text.assemble(
        title,
        "\n",
        subtitle,
        "\n\n",
        ("Modo: ", "dim"),
        (command.upper(), "bold yellow"),
        ("    UTC: ", "dim"),
        (datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"), "white"),
    )
    console.print(Panel.fit(body, border_style="cyan", padding=(1, 3)))


def print_processing_summary(results: Iterable, elapsed: float) -> int:
    rows = list(results)
    console.print()
    console.rule("[bold cyan]RESUMEN DE PROCESAMIENTO[/bold cyan]")

    if not rows:
        console.print(Panel("No se encontraron productos pendientes para procesar.", border_style="yellow"))
        return 0

    table = Table(show_header=True, header_style="bold cyan", expand=True)
    table.add_column("#", justify="right", width=4)
    table.add_column("Estado", width=13)
    table.add_column("Producto", overflow="fold")
    table.add_column("Escaneo", overflow="fold")
    table.add_column("Tiempo", justify="right", width=10)
    table.add_column("Detalle", overflow="fold")

    succeeded = 0
    failed = 0
    for index, result in enumerate(rows, start=1):
        if result.status == RunStatus.SUCCEEDED:
            status = "[bold green]✓ COMPLETADO[/bold green]"
            succeeded += 1
        elif result.status == RunStatus.FAILED:
            status = "[bold red]✗ FALLÓ[/bold red]"
            failed += 1
        else:
            status = "[yellow]– OMITIDO[/yellow]"

        duration = float(result.duration_seconds or 0.0)
        detail = str(result.message or "")
        outputs = [Path(output) for output in result.outputs]
        generated = [str(path) for path in outputs if not is_latest_image(path)]
        if generated:
            detail = f"{detail}\n[dim]Salida: {generated[0]}[/dim]" if detail else f"[dim]Salida: {generated[0]}[/dim]"

        table.add_row(
            str(index),
            status,
            str(result.product),
            str(result.scan_id),
            f"{duration:.2f} s",
            detail,
        )

    console.print(table)

    skipped = len(rows) - succeeded - failed
    summary = Text()
    summary.append(f"{succeeded} completados", style="bold green")
    summary.append(" · ")
    summary.append(f"{skipped} omitidos", style="yellow")
    summary.append(" · ")
    summary.append(f"{failed} fallidos", style="bold red" if failed else "dim")
    summary.append(f"    Tiempo total: {elapsed:.2f} s", style="white")
    console.print(Panel(summary, border_style="green" if not failed else "red"))
    return 2 if failed else 0


def print_discovery_summary(count: int) -> None:
    style = "green" if count else "yellow"
    console.print(Panel(f"Escaneos descubiertos: [bold]{count}[/bold]", title="DESCUBRIMIENTO", border_style=style))
