"""Gestor de conexiones heterogéneas (SQL Server 01N/03N y PostgreSQL 02N)."""

from __future__ import annotations

from contextlib import contextmanager
from decimal import Decimal
from time import perf_counter
from typing import Any, Iterator
import uuid

import psycopg
import pyodbc

from aplicacion.configuracion import Configuracion


class ErrorConexionNodo(Exception):
    """Error lanzado cuando un nodo de base de datos no responde o falla la red."""

    def __init__(self, nodo: str, causa: str) -> None:
        self.nodo = nodo
        self.causa = causa
        super().__init__(f"Nodo {nodo} inaccesible: {causa}")


class ErrorIntegridadDatos(Exception):
    """Error lanzado ante violaciones de integridad (FK, CHECK, UNIQUE) o datos inválidos."""

    def __init__(self, nodo: str, causa: str) -> None:
        self.nodo = nodo
        self.causa = causa
        super().__init__(f"Error de integridad/validación en {nodo}: {causa}")


def _es_error_integridad_pyodbc(exc: pyodbc.Error) -> bool:
    """Distingue errores de integridad/datos (SQLSTATE 22xxx/23xxx) de fallos de conexión."""
    if isinstance(exc, (pyodbc.IntegrityError, pyodbc.DataError)):
        return True
    sqlstate = str(exc.args[0]) if exc.args else ""
    return sqlstate.startswith(("22", "23"))


def _es_error_integridad_psycopg(exc: psycopg.Error) -> bool:
    """Distingue errores de integridad/datos (SQLSTATE 22xxx/23xxx) de fallos de conexión."""
    if isinstance(exc, (psycopg.IntegrityError, psycopg.DataError)):
        return True
    sqlstate = getattr(exc, "sqlstate", None) or ""
    return str(sqlstate).startswith(("22", "23"))


def filas_a_dict(cursor: Any) -> list[dict[str, Any]]:
    """Convierte las filas de un cursor pyodbc o psycopg a una lista de diccionarios."""
    if not cursor.description:
        return []
    columnas = [col[0].lower() for col in cursor.description]
    resultado: list[dict[str, Any]] = []
    for fila in cursor.fetchall():
        registro: dict[str, Any] = {}
        for indice, nombre_col in enumerate(columnas):
            valor = fila[indice]
            if isinstance(valor, uuid.UUID):
                valor = str(valor)
            elif isinstance(valor, Decimal):
                valor = float(valor)
            registro[nombre_col] = valor
        resultado.append(registro)
    return resultado


class GestorConexiones:
    """Administra conexiones y mediciones de latencia hacia los 3 nodos."""

    def __init__(self, config: Configuracion) -> None:
        self.config = config

    def _cadena_sqlserver(
        self,
        host: str,
        puerto: int,
        bd: str,
        usuario: str,
        clave: str,
        trusted: bool,
    ) -> str:
        """Construye la cadena de conexión ODBC para SQL Server."""
        # Si incluye barra invertida (ej. localhost\SQLEXPRESS), se pasa tal cual como SERVER.
        servidor = host if "\\" in host or "," in host else f"{host},{puerto}"
        partes = [
            f"DRIVER={{{self.config.SQLSERVER_DRIVER}}}",
            f"SERVER={servidor}",
            f"DATABASE={bd}",
        ]
        if trusted or not usuario.strip():
            partes.append("Trusted_Connection=yes")
        else:
            partes.append(f"UID={usuario}")
            partes.append(f"PWD={clave}")

        if "18" in self.config.SQLSERVER_DRIVER:
            partes.append("Encrypt=yes")
            partes.append("TrustServerCertificate=yes")
        else:
            partes.append("TrustServerCertificate=yes")

        return ";".join(partes) + ";"

    @contextmanager
    def conexion_central(self) -> Iterator[pyodbc.Connection]:
        """Abre una conexión transaccional hacia el nodo 01N Central (SQL Server)."""
        cadena = self._cadena_sqlserver(
            self.config.NODO_01N_HOST,
            self.config.NODO_01N_PUERTO,
            self.config.NODO_01N_BD,
            self.config.NODO_01N_USUARIO,
            self.config.NODO_01N_CLAVE,
            self.config.NODO_01N_TRUSTED,
        )
        conn: pyodbc.Connection | None = None
        try:
            conn = pyodbc.connect(
                cadena,
                timeout=self.config.CONEXION_TIMEOUT_SEG,
                autocommit=False,
            )
            yield conn
            conn.commit()
        except pyodbc.Error as exc:
            if conn is not None:
                try:
                    conn.rollback()
                except pyodbc.Error:
                    pass
            if _es_error_integridad_pyodbc(exc):
                raise ErrorIntegridadDatos("01N", str(exc)) from exc
            raise ErrorConexionNodo("01N", str(exc)) from exc
        finally:
            if conn is not None:
                try:
                    conn.close()
                except pyodbc.Error:
                    pass

    @contextmanager
    def conexion_oriente(self) -> Iterator[psycopg.Connection[Any]]:
        """Abre una conexión transaccional hacia el nodo 02N Oriente (PostgreSQL)."""
        conn: psycopg.Connection[Any] | None = None
        try:
            conn = psycopg.connect(
                host=self.config.NODO_02N_HOST,
                port=self.config.NODO_02N_PUERTO,
                dbname=self.config.NODO_02N_BD,
                user=self.config.NODO_02N_USUARIO,
                password=self.config.NODO_02N_CLAVE,
                connect_timeout=self.config.CONEXION_TIMEOUT_SEG,
            )
            yield conn
            conn.commit()
        except psycopg.Error as exc:
            if conn is not None:
                try:
                    conn.rollback()
                except psycopg.Error:
                    pass
            if _es_error_integridad_psycopg(exc):
                raise ErrorIntegridadDatos("02N", str(exc)) from exc
            raise ErrorConexionNodo("02N", str(exc)) from exc
        finally:
            if conn is not None:
                try:
                    conn.close()
                except psycopg.Error:
                    pass

    @contextmanager
    def conexion_occidente(self) -> Iterator[pyodbc.Connection]:
        """Abre una conexión transaccional hacia el nodo 03N Occidente (SQL Server)."""
        cadena = self._cadena_sqlserver(
            self.config.NODO_03N_HOST,
            self.config.NODO_03N_PUERTO,
            self.config.NODO_03N_BD,
            self.config.NODO_03N_USUARIO,
            self.config.NODO_03N_CLAVE,
            self.config.NODO_03N_TRUSTED,
        )
        conn: pyodbc.Connection | None = None
        try:
            conn = pyodbc.connect(
                cadena,
                timeout=self.config.CONEXION_TIMEOUT_SEG,
                autocommit=False,
            )
            yield conn
            conn.commit()
        except pyodbc.Error as exc:
            if conn is not None:
                try:
                    conn.rollback()
                except pyodbc.Error:
                    pass
            if _es_error_integridad_pyodbc(exc):
                raise ErrorIntegridadDatos("03N", str(exc)) from exc
            raise ErrorConexionNodo("03N", str(exc)) from exc
        finally:
            if conn is not None:
                try:
                    conn.close()
                except pyodbc.Error:
                    pass

    def probar_nodo(self, codigo_nodo: str) -> dict[str, Any]:
        """Mide conectividad y latencia (ms) contra un nodo específico."""
        inicio = perf_counter()
        try:
            if codigo_nodo == "01N":
                with self.conexion_central() as conn:
                    cur = conn.cursor()
                    cur.execute("SELECT 1")
                    cur.fetchone()
            elif codigo_nodo == "02N":
                with self.conexion_oriente() as conn:
                    with conn.cursor() as cur:
                        cur.execute("SELECT 1")
                        cur.fetchone()
            elif codigo_nodo == "03N":
                with self.conexion_occidente() as conn:
                    cur = conn.cursor()
                    cur.execute("SELECT 1")
                    cur.fetchone()
            else:
                return {"online": False, "latencia_ms": 0.0, "error": "Nodo desconocido"}

            ms = round((perf_counter() - inicio) * 1000, 2)
            return {"online": True, "latencia_ms": ms, "error": None}
        except ErrorConexionNodo as exc:
            ms = round((perf_counter() - inicio) * 1000, 2)
            return {"online": False, "latencia_ms": ms, "error": exc.causa}
