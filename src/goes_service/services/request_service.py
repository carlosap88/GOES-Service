#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Servicio de solicitudes operacionales para GOES-Service.

Obtiene las solicitudes desde el repositorio, filtra únicamente
las correspondientes a GOES y las ordena por prioridad.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Protocol


class RequestRepository(Protocol):
    """Contrato mínimo requerido por RequestService."""

    def get_active_requests(self) -> list[dict[str, Any]]:
        """Devuelve solicitudes activas enriquecidas."""


class RequestService:
    """Gestiona las solicitudes operacionales de GOES-Service."""

    _PRIORITY_ORDER = {
        "URGENTE": 0,
        "ALTA": 1,
        "NORMAL": 2,
        "BAJA": 3,
    }

    def __init__(
        self,
        repository: RequestRepository,
        *,
        source: str = "GOES",
    ) -> None:
        self._repository = repository
        self._source = source.strip().upper()

        if not self._source:
            raise ValueError("source no puede estar vacío")

    def get_active_requests(self) -> list[dict[str, Any]]:
        """
        Devuelve solicitudes activas pertenecientes a GOES-Service.

        Las solicitudes se ordenan por prioridad.
        """

        try:
            requests = self._repository.get_active_requests()
        except Exception as exc:
            raise ValueError(
                f"Prevalidación de Google Sheets fallida: {exc}"
            ) from exc

        goes_requests = [
            dict(request, priority=self._priority(request.get("priority")))
            for request in requests
            if self._normalize(request.get("source")) == self._source
        ]

        return sorted(
            goes_requests,
            key=self._priority_key,
        )

    @property
    def snapshot_valid_for_cleanup(self) -> bool:
        return getattr(self._repository, "snapshot_valid", False) is True

    @property
    def configuration_valid(self) -> bool:
        """Indica si las hojas y su estructura permiten procesar solicitudes."""
        return getattr(
            self._repository,
            "configuration_valid",
            getattr(self._repository, "snapshot_valid", True),
        ) is True

    def resolve_labels(self, reference: str) -> Path:
        resolver = getattr(self._repository, "resolve_labels", None)
        if resolver is None:
            raise ValueError("El origen de solicitudes no admite archivos de puntos.")
        return resolver(reference)

    def get_active_domains(self) -> list[dict[str, Any]]:
        """
        Devuelve los dominios utilizados por solicitudes GOES activas.

        No devuelve dominios duplicados.
        """

        domains_by_id: dict[str, dict[str, Any]] = {}

        for request in self.get_active_requests():
            domain = request.get("domain")

            if not isinstance(domain, dict):
                continue

            domain_id = self._normalize(domain.get("id"))

            if not domain_id:
                continue

            domains_by_id[domain_id] = domain

        return list(domains_by_id.values())

    @classmethod
    def _priority_key(
        cls,
        request: dict[str, Any],
    ) -> tuple[int, str]:
        priority = cls._priority(request.get("priority"))

        return (
            cls._PRIORITY_ORDER[priority],
            cls._normalize(request.get("request_id")),
        )

    @classmethod
    def _priority(cls, value: Any) -> str:
        priority = cls._normalize(value)
        return priority if priority in cls._PRIORITY_ORDER else "NORMAL"

    @staticmethod
    def _normalize(value: Any) -> str:
        if value is None:
            return ""

        return str(value).strip().upper()
