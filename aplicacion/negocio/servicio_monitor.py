"""Servicio de monitoreo en vivo de los 3 nodos, conteos y métricas de latencia."""

from __future__ import annotations

from collections import deque
from concurrent.futures import ThreadPoolExecutor
from threading import Lock
from time import perf_counter
from typing import Any

from aplicacion.configuracion import ahora_bolivia
from aplicacion.datos.conexiones import ErrorConexionNodo, GestorConexiones
from aplicacion.datos.repositorio_central import RepositorioCentral
from aplicacion.datos.repositorio_occidente import RepositorioOccidente
from aplicacion.datos.repositorio_oriente import RepositorioOriente


def resumir_error_conexion(error_crudo: str | None) -> str | None:
    """Convierte mensajes técnicos largos de ODBC/PostgreSQL a avisos amigables."""
    if not error_crudo:
        return None
    texto = error_crudo.lower()

    if any(
        patron in texto
        for patron in (
            "08001",
            "tiempo de espera",
            "timeout",
            "connection refused",
            "server is not found",
            "could not connect",
            "failed to establish",
        )
    ):
        return "Sin conexión con el servidor (nodo apagado, VPN desconectada o puerto cerrado)."

    if any(
        patron in texto
        for patron in ("no existe la relación", "does not exist", "invalid object name")
    ):
        if "database" in texto or "base de datos" in texto:
            return "La base de datos configurada aún no existe en este servidor."
        return "Faltan crear las tablas en la base de datos (ejecuta el script SQL del nodo)."

    if "4060" in texto or "cannot open database" in texto:
        return "La base de datos configurada aún no existe en este servidor."

    if any(
        patron in texto
        for patron in ("18456", "login failed", "password authentication failed")
    ):
        return "Usuario o contraseña rechazados (revisa credenciales y TRUSTED en .env)."

    primera_linea = error_crudo.strip().splitlines()[0]
    return primera_linea[:120] + ("..." if len(primera_linea) > 120 else "")


class ServicioMonitor:
    """Centraliza el estado de los nodos y el historial reciente de tiempos (ms)."""

    def __init__(
        self,
        gestor: GestorConexiones,
        repo_central: RepositorioCentral,
        repo_oriente: RepositorioOriente,
        repo_occidente: RepositorioOccidente,
    ) -> None:
        self.gestor = gestor
        self.repo_central = repo_central
        self.repo_oriente = repo_oriente
        self.repo_occidente = repo_occidente
        self._metricas: deque[dict[str, Any]] = deque(maxlen=40)
        self._lock = Lock()

    def registrar_metrica(
        self,
        operacion: str,
        modo: str,
        nodo: str,
        tiempo_ms: float,
        estado: str = "OK",
    ) -> None:
        with self._lock:
            self._metricas.appendleft(
                {
                    "hora": ahora_bolivia().strftime("%H:%M:%S"),
                    "operacion": operacion,
                    "modo": modo,
                    "nodo": nodo,
                    "tiempo_ms": round(tiempo_ms, 2),
                    "estado": estado,
                }
            )

    def obtener_metricas(self) -> list[dict[str, Any]]:
        with self._lock:
            return list(self._metricas)

    def _inspeccionar_nodo(self, codigo: str) -> dict[str, Any]:
        meta = {
            "01N": ("01N Central", "SQL Server (Coordinador)", "Nacional + Réplicas + Cola"),
            "02N": ("02N Oriente", "PostgreSQL (Regional)", "SC, BE, PD, CB"),
            "03N": ("03N Occidente", "SQL Server (Regional)", "LP, OR, PT, CH, TJ"),
        }[codigo]

        inicio = perf_counter()
        try:
            if codigo == "01N":
                conteos = self.repo_central.contar_tablas()
            elif codigo == "02N":
                conteos = self.repo_oriente.contar_tablas()
            else:
                conteos = self.repo_occidente.contar_tablas()
            ms = round((perf_counter() - inicio) * 1000, 2)
            return {
                "codigo": codigo,
                "nombre": meta[0],
                "motor": meta[1],
                "cobertura": meta[2],
                "online": True,
                "latencia_ms": ms,
                "conteos": conteos,
                "error": None,
                "error_detalle": None,
            }
        except ErrorConexionNodo as exc:
            ms = round((perf_counter() - inicio) * 1000, 2)
            return {
                "codigo": codigo,
                "nombre": meta[0],
                "motor": meta[1],
                "cobertura": meta[2],
                "online": False,
                "latencia_ms": ms,
                "conteos": {},
                "error": resumir_error_conexion(exc.causa),
                "error_detalle": exc.causa,
            }

    def obtener_estado_completo(self) -> dict[str, Any]:
        """Consulta en paralelo la salud y conteos de los 3 nodos."""
        with ThreadPoolExecutor(max_workers=3) as pool:
            nodos = list(pool.map(self._inspeccionar_nodo, ["01N", "02N", "03N"]))

        try:
            cola = self.repo_central.listar_cola_contingencia(solo_pendientes=False)[:20]
        except ErrorConexionNodo:
            cola = []

        return {
            "actualizado": ahora_bolivia().strftime("%Y-%m-%d %H:%M:%S"),
            "nodos": nodos,
            "cola_contingencia": cola,
            "metricas": self.obtener_metricas(),
        }
