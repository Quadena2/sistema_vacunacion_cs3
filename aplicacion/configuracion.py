"""Configuración centralizada del Sistema Distribuido de Vacunación (Bolivia)."""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from dotenv import load_dotenv

load_dotenv()

# Hora oficial de Bolivia (UTC-4)
ZONA_BOLIVIA = timezone(timedelta(hours=-4))

DEPTOS_ORIENTE: tuple[str, ...] = ("SC", "BE", "PD", "CB")
DEPTOS_OCCIDENTE: tuple[str, ...] = ("LP", "OR", "PT", "CH", "TJ")

NOMBRES_DEPTOS: dict[str, str] = {
    "SC": "Santa Cruz",
    "BE": "Beni",
    "PD": "Pando",
    "CB": "Cochabamba",
    "LP": "La Paz",
    "OR": "Oruro",
    "PT": "Potosí",
    "CH": "Chuquisaca",
    "TJ": "Tarija",
}


def ahora_bolivia() -> datetime:
    """Retorna fecha y hora actual de Bolivia (UTC-4) naive sin microsegundos."""
    return datetime.now(ZONA_BOLIVIA).replace(tzinfo=None, microsecond=0)


def _a_booleano(valor: str | None, predeterminado: bool = False) -> bool:
    """Convierte variables de entorno tipo texto a booleano."""
    if valor is None:
        return predeterminado
    return valor.strip().lower() in {"1", "true", "si", "sí", "yes", "on"}


def _a_entero(valor: str | None, predeterminado: int) -> int:
    """Convierte variables de entorno numéricas con valor de respaldo."""
    try:
        return int(valor) if valor is not None and valor.strip() != "" else predeterminado
    except ValueError:
        return predeterminado


class Configuracion:
    """Parámetros de entorno para Flask, los 3 nodos y las reglas distribuidas."""

    def __init__(self) -> None:
        self.FLASK_SECRET_KEY: str = os.getenv(
            "FLASK_SECRET_KEY", "clave-secreta-vacunacion-bolivia-2026"
        )
        self.FLASK_HOST: str = os.getenv("FLASK_HOST", "0.0.0.0")
        self.FLASK_PORT: int = _a_entero(os.getenv("FLASK_PORT"), 5000)
        self.FLASK_DEBUG: bool = _a_booleano(os.getenv("FLASK_DEBUG"), True)

        self.CONEXION_TIMEOUT_SEG: int = _a_entero(os.getenv("CONEXION_TIMEOUT_SEG"), 3)
        self.AUTO_SYNC_ACTIVO: bool = _a_booleano(os.getenv("AUTO_SYNC_ACTIVO"), False)
        self.AUTO_SYNC_INTERVALO_SEG: int = max(
            10, _a_entero(os.getenv("AUTO_SYNC_INTERVALO_SEG"), 60)
        )

        self.SQLSERVER_DRIVER: str = os.getenv(
            "SQLSERVER_DRIVER", "ODBC Driver 17 for SQL Server"
        )

        # Nodo 01N Central (SQL Server)
        self.NODO_01N_HOST: str = os.getenv("NODO_01N_HOST", r"localhost\SQLEXPRESS")
        self.NODO_01N_PUERTO: int = _a_entero(os.getenv("NODO_01N_PUERTO"), 1433)
        self.NODO_01N_BD: str = os.getenv("NODO_01N_BD", "vacunacion_central")
        self.NODO_01N_USUARIO: str = os.getenv("NODO_01N_USUARIO", "")
        self.NODO_01N_CLAVE: str = os.getenv("NODO_01N_CLAVE", "")
        self.NODO_01N_TRUSTED: bool = _a_booleano(os.getenv("NODO_01N_TRUSTED"), True)

        # Nodo 02N Oriente (PostgreSQL)
        self.NODO_02N_HOST: str = os.getenv("NODO_02N_HOST", "localhost")
        self.NODO_02N_PUERTO: int = _a_entero(os.getenv("NODO_02N_PUERTO"), 5432)
        self.NODO_02N_BD: str = os.getenv("NODO_02N_BD", "vacunacion_oriente")
        self.NODO_02N_USUARIO: str = os.getenv("NODO_02N_USUARIO", "postgres")
        self.NODO_02N_CLAVE: str = os.getenv("NODO_02N_CLAVE", "postgres")

        # Nodo 03N Occidente (SQL Server)
        self.NODO_03N_HOST: str = os.getenv("NODO_03N_HOST", r"localhost\SQLEXPRESS")
        self.NODO_03N_PUERTO: int = _a_entero(os.getenv("NODO_03N_PUERTO"), 1433)
        self.NODO_03N_BD: str = os.getenv("NODO_03N_BD", "vacunacion_occidente")
        self.NODO_03N_USUARIO: str = os.getenv("NODO_03N_USUARIO", "")
        self.NODO_03N_CLAVE: str = os.getenv("NODO_03N_CLAVE", "")
        self.NODO_03N_TRUSTED: bool = _a_booleano(os.getenv("NODO_03N_TRUSTED"), True)

        # Linked Servers para A3 Híbrida
        self.LINKED_SERVER_02N: str = os.getenv("LINKED_SERVER_02N", "02N_ORIENTE_PG")
        self.LINKED_SERVER_03N: str = os.getenv("LINKED_SERVER_03N", "03N_OCCIDENTE")
        self.LINKED_BD_03N: str = os.getenv("LINKED_BD_03N", "vacunacion_occidente")

        # Credenciales de roles
        self.USER_ORIENTE: str = os.getenv("USER_ORIENTE", "oriente")
        self.PASS_ORIENTE: str = os.getenv("PASS_ORIENTE", "oriente2026")
        self.USER_OCCIDENTE: str = os.getenv("USER_OCCIDENTE", "occidente")
        self.PASS_OCCIDENTE: str = os.getenv("PASS_OCCIDENTE", "occidente2026")
        self.USER_MINSALUD: str = os.getenv("USER_MINSALUD", "minsalud")
        self.PASS_MINSALUD: str = os.getenv("PASS_MINSALUD", "minsalud2026")

        # Nodo 04N NoSQL (MongoDB Local)
        self.MONGO_URI: str = os.getenv("MONGO_URI", "mongodb://127.0.0.1:27017")
        self.MONGO_BD: str = os.getenv("MONGO_BD", "vacunacion_nosql")
        self.MONGO_TIMEOUT_MS: int = _a_entero(os.getenv("MONGO_TIMEOUT_MS"), 2000)
