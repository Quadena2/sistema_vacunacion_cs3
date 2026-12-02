"""Repositorio de acceso a datos NoSQL (MongoDB) exclusivamente para logs de auditoría."""

from __future__ import annotations

from contextlib import contextmanager
from typing import Any, Iterator

from pymongo import DESCENDING, MongoClient
from pymongo.database import Database
from pymongo.errors import PyMongoError

from aplicacion.configuracion import Configuracion, ahora_bolivia
from aplicacion.datos.conexiones import ErrorConexionNodo


class RepositorioNoSQL:
    """Administra la colección documental logs_auditoria en MongoDB local (04N NoSQL)."""

    def __init__(self, config: Configuracion) -> None:
        self.config = config

    @contextmanager
    def _base_datos(self) -> Iterator[Database[Any]]:
        cliente: MongoClient[Any] | None = None
        try:
            cliente = MongoClient(
                self.config.MONGO_URI,
                serverSelectionTimeoutMS=self.config.MONGO_TIMEOUT_MS,
                connectTimeoutMS=self.config.MONGO_TIMEOUT_MS,
            )
            bd = cliente[self.config.MONGO_BD]
            bd.command("ping")
            yield bd
        except PyMongoError as exc:
            raise ErrorConexionNodo("04N", str(exc)) from exc
        finally:
            if cliente is not None:
                try:
                    cliente.close()
                except PyMongoError:
                    pass

    @staticmethod
    def _normalizar_doc(doc: dict[str, Any]) -> dict[str, Any]:
        copia = dict(doc)
        if "_id" in copia:
            copia["_id"] = str(copia["_id"])
        return copia

    def contar_colecciones(self) -> dict[str, int]:
        with self._base_datos() as bd:
            return {
                "logs_auditoria": int(bd["logs_auditoria"].count_documents({})),
            }

    def registrar_log(self, documento: dict[str, Any]) -> str:
        with self._base_datos() as bd:
            doc = {
                **documento,
                "fecha_registro": documento.get(
                    "fecha_registro", ahora_bolivia().strftime("%Y-%m-%d %H:%M:%S")
                ),
            }
            resultado = bd["logs_auditoria"].insert_one(doc)
            return str(resultado.inserted_id)

    def listar_logs(
        self,
        limite: int = 50,
        operacion: str | None = None,
        estado: str | None = None,
    ) -> list[dict[str, Any]]:
        filtro: dict[str, Any] = {}
        if operacion:
            filtro["operacion"] = {"$regex": operacion.strip(), "$options": "i"}
        if estado:
            filtro["estado"] = estado.strip().upper()

        with self._base_datos() as bd:
            cursor = (
                bd["logs_auditoria"]
                .find(filtro)
                .sort("_id", DESCENDING)
                .limit(limite)
            )
            return [self._normalizar_doc(d) for d in cursor]
