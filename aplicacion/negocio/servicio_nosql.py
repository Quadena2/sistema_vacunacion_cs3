"""Servicio NoSQL (MongoDB) exclusivamente para consulta de logs de auditoría."""

from __future__ import annotations

import json
from time import perf_counter
from typing import Any

from aplicacion.datos.conexiones import ErrorConexionNodo
from aplicacion.datos.repositorio_nosql import RepositorioNoSQL
from aplicacion.negocio.servicio_monitor import resumir_error_conexion


class ServicioNosql:
    """Consulta y formatea los logs persistidos en MongoDB local (04N NoSQL)."""

    def __init__(self, repo_nosql: RepositorioNoSQL) -> None:
        self.repo_nosql = repo_nosql

    def obtener_logs(
        self,
        operacion: str | None = None,
        estado: str | None = None,
        limite: int = 50,
    ) -> dict[str, Any]:
        """Obtiene conteo total y documentos JSON de logs_auditoria en MongoDB."""
        inicio = perf_counter()
        try:
            conteos = self.repo_nosql.contar_colecciones()
            logs = self.repo_nosql.listar_logs(
                limite=limite,
                operacion=operacion or None,
                estado=estado or None,
            )
            for l in logs:
                l["json_vista"] = json.dumps(l, ensure_ascii=False, indent=2)
            ms = round((perf_counter() - inicio) * 1000, 2)
            return {
                "online": True,
                "tiempo_ms": ms,
                "error": None,
                "error_detalle": None,
                "total_logs": conteos.get("logs_auditoria", len(logs)),
                "logs": logs,
            }
        except ErrorConexionNodo as exc:
            ms = round((perf_counter() - inicio) * 1000, 2)
            return {
                "online": False,
                "tiempo_ms": ms,
                "error": resumir_error_conexion(exc.causa),
                "error_detalle": exc.causa,
                "total_logs": 0,
                "logs": [],
            }
