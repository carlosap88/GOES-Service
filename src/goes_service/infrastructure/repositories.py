from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from goes_service.core.time import iso_now
from goes_service.domain.models import ProductResult, RunStatus, Scan, ScanStatus

from .database import Database


class ScanRepository:
    def __init__(self, db: Database):
        self.db = db
        self.latest_only = False

    def upsert(
        self,
        scan: Scan,
        status: ScanStatus = ScanStatus.READY,
    ) -> str:
        now = iso_now()

        observed_at = (
            scan.observed_at.isoformat()
            if scan.observed_at is not None
            else None
        )

        metadata_json = json.dumps(
            scan.metadata,
            ensure_ascii=False,
            default=str,
        )

        with self.db.connect() as connection:
            connection.execute(
                """
                INSERT INTO scans (
                    scan_id,
                    path,
                    satellite,
                    product,
                    observed_at,
                    metadata_json,
                    status,
                    discovered_at,
                    updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)

                ON CONFLICT(scan_id) DO UPDATE SET
                    path = excluded.path,
                    satellite = excluded.satellite,
                    product = excluded.product,
                    observed_at = excluded.observed_at,
                    metadata_json = excluded.metadata_json,
                    updated_at = excluded.updated_at
                """,
                (
                    scan.scan_id,
                    str(scan.path),
                    scan.satellite,
                    scan.product,
                    observed_at,
                    metadata_json,
                    status.value,
                    now,
                    now,
                ),
            )

            return connection.execute(
                "SELECT status FROM scans WHERE scan_id = ?", (scan.scan_id,)
            ).fetchone()["status"]

    def recover_interrupted(self) -> list[str]:
        """Release interrupted scans while the caller holds the process lock."""
        with self.db.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            scan_ids = [
                row["scan_id"] for row in connection.execute(
                    "SELECT scan_id FROM scans WHERE status = 'processing'"
                )
            ]
            connection.execute(
                "UPDATE scans SET status = 'ready', updated_at = ?, last_error = ? "
                "WHERE status = 'processing'",
                (iso_now(), "Escaneo recuperado tras una interrupción"),
            )
        return scan_ids

    def ready(self, limit: int = 100):
        """Compatibilidad: devuelve escaneos READY o ERROR."""
        with self.db.connect() as connection:
            return connection.execute(
                """
                SELECT *
                FROM scans
                WHERE status IN ('ready', 'error')
                ORDER BY discovered_at
                LIMIT ?
                """,
                (limit,),
            ).fetchall()

    def pending_for_products(
        self,
        products: list[str],
        *,
        max_attempts: int,
        limit: int = 100,
        available_scan_ids: list[str] | None = None,
        newest_first: bool = False,
        input_product: str | None = None,
        exclude_input_products: tuple[str, ...] = (),
    ):
        """Devuelve escaneos con al menos un producto realmente pendiente.

        Incluye escaneos ``done`` cuando se habilita un producto nuevo que nunca
        fue ejecutado para ellos. Una ejecución se considera terminal cuando su
        estado es ``succeeded`` o ``skipped``. Esto evita reintentos infinitos
        para entradas que legítimamente no existen en un escaneo. El límite de
        intentos se aplica de forma independiente a cada producto.

        Cuando ``latest_only`` está activo, devuelve exclusivamente el escaneo
        pendiente más reciente según ``observed_at`` y, como respaldo,
        ``discovered_at``.
        """
        if not products:
            return []

        available = None if available_scan_ids is None else json.dumps(available_scan_ids)

        direction = "DESC" if self.latest_only or newest_first else "ASC"
        effective_limit = 1 if self.latest_only else limit

        query = f"""
            SELECT scans.*
            FROM scans
            WHERE scans.status IN ('ready', 'error', 'done')
              AND (? IS NULL OR scans.scan_id IN (SELECT value FROM json_each(?)))
              AND (? IS NULL OR scans.product = ?)
              AND scans.product NOT IN (SELECT value FROM json_each(?))
              AND EXISTS (
                  SELECT 1
                  FROM json_each(?) AS enabled_products
                  WHERE NOT EXISTS (
                      SELECT 1
                      FROM product_runs
                      WHERE product_runs.scan_id = scans.scan_id
                        AND product_runs.product = enabled_products.value
                        AND (product_runs.status IN ('succeeded', 'skipped')
                             OR product_runs.attempts >= ?)
                  )
              )
            ORDER BY
                COALESCE(julianday(scans.observed_at), julianday(scans.discovered_at)) {direction},
                julianday(scans.discovered_at) {direction}, scans.scan_id {direction}
            LIMIT ?
        """

        parameters = [available, available, input_product, input_product,
                      json.dumps(exclude_input_products), json.dumps(products),
                      max_attempts, effective_limit]
        with self.db.connect() as connection:
            return connection.execute(query, parameters).fetchall()

    @staticmethod
    def scan_from_row(row) -> Scan:
        metadata = json.loads(row["metadata_json"] or "{}")

        observed_at = None
        if row["observed_at"]:
            try:
                observed_at = datetime.fromisoformat(row["observed_at"])
            except ValueError:
                observed_at = None

        return Scan(
            scan_id=row["scan_id"],
            path=Path(row["path"]),
            satellite=row["satellite"],
            product=row["product"],
            observed_at=observed_at,
            metadata=metadata,
        )

    def set_status(
        self,
        scan_id: str,
        status: ScanStatus,
        error: str | None = None,
        increment: bool = False,
    ) -> None:
        with self.db.connect() as connection:
            connection.execute(
                """
                UPDATE scans
                SET
                    status = ?,
                    updated_at = ?,
                    last_error = ?,
                    attempts = attempts + ?
                WHERE scan_id = ?
                """,
                (
                    status.value,
                    iso_now(),
                    error,
                    1 if increment else 0,
                    scan_id,
                ),
            )

    def counts(self) -> dict[str, int]:
        with self.db.connect() as connection:
            rows = connection.execute(
                """
                SELECT status, COUNT(*) AS n
                FROM scans
                GROUP BY status
                """
            )

            return {
                row["status"]: row["n"]
                for row in rows
            }


class RunRepository:
    def __init__(self, db: Database):
        self.db = db

    def has_succeeded(self, scan_id: str, product: str) -> bool:
        with self.db.connect() as connection:
            row = connection.execute(
                """
                SELECT status
                FROM product_runs
                WHERE scan_id = ? AND product = ?
                """,
                (scan_id, product),
            ).fetchone()

            return bool(row and row["status"] == "succeeded")

    def is_pending(self, scan_id: str, product: str, max_attempts: int) -> bool:
        with self.db.connect() as connection:
            row = connection.execute(
                "SELECT status, attempts FROM product_runs WHERE scan_id = ? AND product = ?",
                (scan_id, product),
            ).fetchone()
        return not row or (
            row["status"] not in {"succeeded", "skipped"} and row["attempts"] < max_attempts
        )

    def requeue_missing_outputs(self, scan_ids: list[str], products: list[str]) -> int:
        """Reabre ejecuciones exitosas con archivos de salida faltantes o vacíos."""
        reopened = 0
        with self.db.connect() as connection:
            rows = connection.execute(
                "SELECT scan_id, product, outputs_json FROM product_runs "
                "WHERE status = 'succeeded' "
                "AND scan_id IN (SELECT value FROM json_each(?)) "
                "AND product IN (SELECT value FROM json_each(?))",
                (json.dumps(scan_ids), json.dumps(products)),
            ).fetchall()
            for row in rows:
                paths = [
                    Path(path) for path in json.loads(row["outputs_json"] or "[]")
                    if not Path(path).name.lower().endswith("latest.png")
                ]
                if paths and any(not path.is_file() or path.stat().st_size == 0 for path in paths):
                    cursor = connection.execute(
                        "UPDATE product_runs SET status = 'pending', attempts = 0 "
                        "WHERE scan_id = ? AND product = ? AND status = 'succeeded'",
                        (row["scan_id"], row["product"]),
                    )
                    reopened += cursor.rowcount
        return reopened

    def has_failed(self, scan_id: str, products: list[str]) -> bool:
        with self.db.connect() as connection:
            return connection.execute(
                "SELECT 1 FROM product_runs WHERE scan_id = ? AND status = 'failed' "
                "AND product IN (SELECT value FROM json_each(?)) LIMIT 1",
                (scan_id, json.dumps(products)),
            ).fetchone() is not None

    def latest_success(self, product: str):
        with self.db.connect() as connection:
            return connection.execute(
                "SELECT scans.observed_at, product_runs.outputs_json FROM product_runs "
                "JOIN scans USING (scan_id) WHERE product_runs.product = ? "
                "AND product_runs.status = 'succeeded' AND scans.observed_at IS NOT NULL "
                "ORDER BY julianday(scans.observed_at) DESC, product_runs.id DESC LIMIT 1",
                (product,),
            ).fetchone()

    def save(self, result: ProductResult) -> None:
        now = iso_now()

        with self.db.connect() as connection:
            connection.execute(
                """
                INSERT INTO product_runs (
                    scan_id,
                    product,
                    status,
                    started_at,
                    finished_at,
                    duration_seconds,
                    message,
                    outputs_json,
                    attempts
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)

                ON CONFLICT(scan_id, product) DO UPDATE SET
                    status = excluded.status,
                    finished_at = excluded.finished_at,
                    duration_seconds = excluded.duration_seconds,
                    message = excluded.message,
                    outputs_json = excluded.outputs_json,
                    attempts = CASE WHEN excluded.status = 'failed'
                        THEN product_runs.attempts + 1 ELSE 0 END
                """,
                (
                    result.scan_id,
                    result.product,
                    result.status.value,
                    now,
                    now,
                    result.duration_seconds,
                    result.message,
                    json.dumps(
                        [str(path) for path in result.outputs],
                        ensure_ascii=False,
                    ),
                    int(result.status == RunStatus.FAILED),
                ),
            )
