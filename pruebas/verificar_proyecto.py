"""Suite de verificación integral: consistencia SQL, rutas Flask y lógica distribuida."""

from __future__ import annotations

import base64
import hashlib
from pathlib import Path
import re
import sys
import unittest

RAIZ = Path(__file__).resolve().parent.parent
if str(RAIZ) not in sys.path:
    sys.path.insert(0, str(RAIZ))

from aplicacion import crear_aplicacion
from aplicacion.configuracion import Configuracion
from aplicacion.datos.conexiones import ErrorConexionNodo, ErrorIntegridadDatos
from aplicacion.negocio.servicio_analitica import ServicioAnalitica
from aplicacion.negocio.servicio_autenticacion import ServicioAutenticacion
from aplicacion.negocio.servicio_carnet import ServicioCarnet
from aplicacion.negocio.servicio_monitor import ServicioMonitor, resumir_error_conexion
from aplicacion.negocio.servicio_nosql import ServicioNosql
from aplicacion.negocio.servicio_sincronizacion import ServicioSincronizacion
from aplicacion.negocio.servicio_vacunacion import ServicioVacunacion, calcular_ci_hash


_VACUNAS_DEMO = [
    {"id_vacuna": 1, "nombre": "Pfizer-BioNTech Comirnaty", "enfermedad": "COVID-19", "dosis_esquema": 2},
    {"id_vacuna": 2, "nombre": "Sinopharm BBIBP-CorV", "enfermedad": "COVID-19", "dosis_esquema": 2},
    {"id_vacuna": 4, "nombre": "AstraZeneca Vaxzevria", "enfermedad": "COVID-19", "dosis_esquema": 2},
    {"id_vacuna": 5, "nombre": "Janssen Ad26.COV2.S", "enfermedad": "COVID-19", "dosis_esquema": 1},
]

_VAC_POR_ID = {v["id_vacuna"]: v for v in _VACUNAS_DEMO}

_LOTES_COMPLETOS_DEMO = {
    "LOT-2026-X": {
        "nro_lote": "LOT-2026-X",
        "id_vacuna": 1,
        "vacuna_nombre": "Pfizer-BioNTech Comirnaty",
        "enfermedad": "COVID-19",
        "dosis_esquema": 2,
        "fecha_vencimiento": "2028-06-30",
        "estado_lote": "ACTIVO",
        "fabricante": "Pfizer Inc. / BioNTech",
        "temp_conservacion": "-70°C a -60°C",
        "registro_sanitario": "AGEMED-BOL-2026-001",
        "proveedor": "COVAX / OPS Bolivia",
        "nro_contrato": "CONT-MSYD-2026-014",
        "costo_unitario_usd": 11.50,
        "dictamen_calidad": "Aprobado con observacion preventiva",
    },
    "LOT-JAN-01": {
        "nro_lote": "LOT-JAN-01",
        "id_vacuna": 5,
        "vacuna_nombre": "Janssen Ad26.COV2.S",
        "enfermedad": "COVID-19",
        "dosis_esquema": 1,
        "fecha_vencimiento": "2028-10-31",
        "estado_lote": "ACTIVO",
        "fabricante": "Janssen Pharmaceutica",
        "temp_conservacion": "2°C a 8°C",
        "registro_sanitario": "AGEMED-BOL-2026-007",
        "proveedor": "COVAX / Janssen Global",
        "nro_contrato": "CONT-MSYD-2026-045",
        "costo_unitario_usd": 8.50,
        "dictamen_calidad": "Liberado por AGEMED",
    },
    "LOT-OBS-99": {
        "nro_lote": "LOT-OBS-99",
        "id_vacuna": 4,
        "vacuna_nombre": "AstraZeneca Vaxzevria",
        "enfermedad": "COVID-19",
        "dosis_esquema": 2,
        "fecha_vencimiento": "2028-06-30",
        "estado_lote": "BLOQUEADO",
        "fabricante": "AstraZeneca / Univ. Oxford",
        "temp_conservacion": "2°C a 8°C",
        "registro_sanitario": "AGEMED-BOL-2026-099",
        "proveedor": "Importadora Biomedica Sur",
        "nro_contrato": "CONT-MSYD-2026-099",
        "costo_unitario_usd": 4.10,
        "dictamen_calidad": "BLOQUEADO por AGEMED: desvio de cadena de frio",
    },
    "LOT-VEN-25": {
        "nro_lote": "LOT-VEN-25",
        "id_vacuna": 2,
        "vacuna_nombre": "Sinopharm BBIBP-CorV",
        "enfermedad": "COVID-19",
        "dosis_esquema": 2,
        "fecha_vencimiento": "2025-12-31",
        "estado_lote": "VENCIDO",
        "fabricante": "Sinopharm CNBG",
        "temp_conservacion": "2°C a 8°C",
        "registro_sanitario": "AGEMED-BOL-2024-088",
        "proveedor": "China National Biotec Group",
        "nro_contrato": "CONT-MSYD-2024-052",
        "costo_unitario_usd": 9.10,
        "dictamen_calidad": "INHABILITADO: lote caducado",
    },
}


class _GestorSimulado:
    def probar_nodo(self, codigo: str) -> dict:
        return {"online": True, "latencia_ms": 1.0, "error": None}


class _RepoCentralSimulado:
    def __init__(self) -> None:
        self.indices: dict[str, dict] = {}
        self.pacientes_pub: dict[str, dict] = {}
        self.dosis: dict[str, dict] = {}
        self.cola: dict[str, dict] = {}
        self.lotes: dict[str, dict] = {k: dict(v) for k, v in _LOTES_COMPLETOS_DEMO.items()}
        self.orden_upserts: list[str] = []
        self.fallar_openquery = False

    def listar_vacunas(self) -> list[dict]:
        return list(_VACUNAS_DEMO)

    def listar_lotes_operativos(self) -> list[dict]:
        return [
            {
                "nro_lote": l["nro_lote"],
                "id_vacuna": l["id_vacuna"],
                "vacuna_nombre": l["vacuna_nombre"],
                "enfermedad": l["enfermedad"],
                "fecha_vencimiento": l["fecha_vencimiento"],
                "estado_lote": l["estado_lote"],
            }
            for l in self.lotes.values()
        ]

    def obtener_lote_operativo(self, nro_lote: str) -> dict | None:
        l = self.lotes.get(nro_lote)
        if not l:
            return None
        return {
            "nro_lote": l["nro_lote"],
            "id_vacuna": l["id_vacuna"],
            "vacuna_nombre": l["vacuna_nombre"],
            "fecha_vencimiento": l["fecha_vencimiento"],
            "estado_lote": l["estado_lote"],
        }

    def listar_lotes_completos(self) -> list[dict]:
        return [dict(v) for v in self.lotes.values()]

    def obtener_lotes_regulatorios_por_codigos(self, codigos_lote: list[str]) -> dict[str, dict]:
        return {c: dict(self.lotes[c]) for c in codigos_lote if c in self.lotes}

    def insertar_lote_completo_atomico(self, datos: dict) -> None:
        vac = _VAC_POR_ID[int(datos["id_vacuna"])]
        self.lotes[datos["nro_lote"]] = {
            **datos,
            "id_vacuna": int(datos["id_vacuna"]),
            "vacuna_nombre": vac["nombre"],
            "enfermedad": vac["enfermedad"],
            "dosis_esquema": vac["dosis_esquema"],
        }

    def actualizar_estado_lote(
        self, nro_lote: str, estado_lote: str, dictamen_calidad: str | None = None
    ) -> None:
        if nro_lote in self.lotes:
            self.lotes[nro_lote]["estado_lote"] = estado_lote
            if dictamen_calidad:
                self.lotes[nro_lote]["dictamen_calidad"] = dictamen_calidad

    def listar_centros_salud(self, codigos_depto=None) -> list[dict]:
        centros = [
            {"id_centro": 101, "nombre": "Hospital San Juan de Dios - SCZ", "direccion": "Av. Cuéllar", "cod_depto": "SC"},
            {"id_centro": 201, "nombre": "Hospital de Clínicas", "direccion": "Av. Saavedra", "cod_depto": "LP"},
        ]
        if codigos_depto:
            return [c for c in centros if c["cod_depto"] in codigos_depto]
        return centros

    def guardar_paciente_e_indice_atomico(
        self, ci_hash: str, id_paciente: str, cod_depto: str, nodo_origen: str, fecha_nac, sexo: str
    ) -> None:
        self.upsert_paciente_publico(id_paciente, cod_depto, fecha_nac, sexo)
        self.guardar_indice_paciente(ci_hash, id_paciente, cod_depto, nodo_origen)

    def guardar_indice_paciente(self, ci_hash: str, id_paciente: str, cod_depto: str, nodo_origen: str) -> None:
        self.indices[ci_hash] = {
            "ci_hash": ci_hash,
            "id_paciente": id_paciente,
            "cod_depto": cod_depto,
            "nodo_origen": nodo_origen,
        }

    def buscar_indice_por_ci_hash(self, ci_hash: str) -> dict | None:
        return self.indices.get(ci_hash)

    def obtener_indices_por_ids(self, ids_paciente: list[str]) -> dict[str, dict]:
        return {
            idx["id_paciente"]: idx
            for idx in self.indices.values()
            if idx["id_paciente"] in ids_paciente
        }

    def upsert_paciente_publico(self, id_paciente: str, cod_depto: str, fecha_nac, sexo: str) -> None:
        self.orden_upserts.append(f"pac:{id_paciente}")
        self.pacientes_pub[id_paciente] = {
            "id_paciente": id_paciente,
            "cod_depto": cod_depto,
            "departamento_nombre": "Santa Cruz" if cod_depto == "SC" else "La Paz",
            "fecha_nac": str(fecha_nac),
            "sexo": sexo,
        }

    def upsert_dosis(self, datos: dict) -> None:
        self.orden_upserts.append(f"dosis:{datos['id_dosis']}")
        self.dosis[datos["id_dosis"]] = dict(datos)

    def consolidar_dosis_y_marcar_cola(self, datos: dict, id_evento: str) -> None:
        self.upsert_dosis(datos)
        self.marcar_contingencia_sincronizada(id_evento)

    def insertar_cola_contingencia(self, datos: dict) -> None:
        if datos["id_dosis"] not in {c["id_dosis"] for c in self.cola.values()}:
            self.cola[datos["id_evento"]] = {**datos, "estado_sync": "PENDIENTE"}

    def listar_cola_contingencia(self, solo_pendientes: bool = False) -> list[dict]:
        vals = list(self.cola.values())
        if solo_pendientes:
            return [v for v in vals if v["estado_sync"] == "PENDIENTE"]
        return vals

    def obtener_dosis_contingencia_por_lote(self, nro_lote: str) -> list[dict]:
        return [
            {
                "id_paciente": c["id_paciente"],
                "ci": None,
                "nombre": None,
                "apellidos": None,
                "telefono": None,
                "cod_depto": c["cod_depto"],
                "id_vacuna": c["id_vacuna"],
                "nro_dosis": c["nro_dosis"],
                "nro_lote": c["nro_lote"],
                "fecha_aplicacion": c["fecha_aplicacion"],
                "nodo_fuente": "01N Cola Contingencia (PENDIENTE)",
            }
            for c in self.cola.values()
            if c["nro_lote"] == nro_lote and c["estado_sync"] == "PENDIENTE"
        ]

    def marcar_contingencia_sincronizada(self, id_evento: str) -> None:
        if id_evento in self.cola:
            self.cola[id_evento]["estado_sync"] = "SINCRONIZADO"

    def obtener_paciente_publico(self, id_paciente: str) -> dict | None:
        return self.pacientes_pub.get(id_paciente)

    def obtener_dosis_por_paciente(self, id_paciente: str) -> list[dict]:
        res = []
        for d in self.dosis.values():
            if d["id_paciente"] == id_paciente:
                vac = _VAC_POR_ID[int(d["id_vacuna"])]
                res.append({
                    **d,
                    "vacuna_nombre": vac["nombre"],
                    "enfermedad": vac["enfermedad"],
                    "dosis_esquema": vac["dosis_esquema"],
                    "centro_nombre": "Hospital San Juan de Dios - SCZ" if d["id_centro"] == 101 else "Hospital de Clínicas",
                })
        return res

    def obtener_dosis_contingencia_pendientes_paciente(self, id_paciente: str) -> list[dict]:
        return [
            {
                **c,
                "vacuna_nombre": _VAC_POR_ID[int(c["id_vacuna"])]["nombre"],
                "enfermedad": _VAC_POR_ID[int(c["id_vacuna"])]["enfermedad"],
                "dosis_esquema": _VAC_POR_ID[int(c["id_vacuna"])]["dosis_esquema"],
                "centro_nombre": "Hospital San Juan de Dios - SCZ",
                "estado": "CONTINGENCIA (PENDIENTE)",
            }
            for c in self.cola.values()
            if c["id_paciente"] == id_paciente and c["estado_sync"] == "PENDIENTE"
        ]

    def rastrear_lote_linked_server(self, nro_lote: str) -> list[dict]:
        if self.fallar_openquery:
            raise ErrorConexionNodo("01N", "Linked Server MSDASQL no configurado")
        lote = _LOTES_COMPLETOS_DEMO.get(nro_lote, _LOTES_COMPLETOS_DEMO["LOT-2026-X"])
        return [{
            "id_paciente": "11111111-1111-4111-8111-000000000001",
            "ci": "7001001",
            "nombre": "Mateo",
            "apellidos": "Rojas",
            "telefono": "71020301",
            "cod_depto": "SC",
            "id_vacuna": 1,
            "vacuna_nombre": lote["vacuna_nombre"],
            "nro_dosis": 1,
            "nro_lote": nro_lote,
            "fecha_aplicacion": "2026-01-15 09:30:00",
            "nodo_fuente": "02N Oriente (OPENQUERY)",
            "fabricante": lote["fabricante"],
            "temp_conservacion": lote["temp_conservacion"],
            "registro_sanitario": lote["registro_sanitario"],
            "proveedor": lote["proveedor"],
            "nro_contrato": lote["nro_contrato"],
            "dictamen_calidad": lote["dictamen_calidad"],
        }]

    def obtener_cobertura_vacunacion(self, cod_depto=None, id_vacuna=None) -> list[dict]:
        return []

    def obtener_esquemas_incompletos(self, cod_depto=None) -> list[dict]:
        return []

    def contar_tablas(self) -> dict[str, int]:
        return {
            "vacuna": len(_VACUNAS_DEMO),
            "lote_operativo": len(_LOTES_COMPLETOS_DEMO),
            "lote_regulatorio": len(_LOTES_COMPLETOS_DEMO),
            "dosis": len(self.dosis),
            "cola_pendiente": len(self.listar_cola_contingencia(True)),
        }

    def listar_pacientes_publicos(self, limite: int = 100) -> list[dict]:
        return list(self.pacientes_pub.values())[:limite]

    def listar_dosis_consolidadas(self, limite: int = 100) -> list[dict]:
        res = []
        for d in list(self.dosis.values())[:limite]:
            vac = _VAC_POR_ID[int(d["id_vacuna"])]
            res.append({
                **d,
                "vacuna_nombre": vac["nombre"],
                "dosis_esquema": vac["dosis_esquema"],
                "centro_nombre": "Hospital San Juan de Dios - SCZ",
            })
        return res

    def listar_indice_pacientes(self, limite: int = 100) -> list[dict]:
        return [
            {**v, "departamento_nombre": "Santa Cruz"}
            for v in list(self.indices.values())[:limite]
        ]


class _RepoRegionalSimulado:
    def __init__(self, codigo: str) -> None:
        self.codigo = codigo
        self.caido = False
        self.forzar_error_integridad = False
        self.pacientes: dict[str, dict] = {}
        self.dosis: dict[str, dict] = {}
        self.lotes_operativos: dict[str, dict] = {
            k: {
                "nro_lote": v["nro_lote"],
                "id_vacuna": v["id_vacuna"],
                "fecha_vencimiento": v["fecha_vencimiento"],
                "estado_lote": v["estado_lote"],
            }
            for k, v in _LOTES_COMPLETOS_DEMO.items()
        }

    def _verificar(self) -> None:
        if self.caido:
            raise ErrorConexionNodo(self.codigo, "Servicio detenido simulado")

    def listar_vacunas(self) -> list[dict]:
        self._verificar()
        return list(_VACUNAS_DEMO)

    def listar_lotes_operativos(self) -> list[dict]:
        self._verificar()
        res = []
        for l in self.lotes_operativos.values():
            vac = _VAC_POR_ID[int(l["id_vacuna"])]
            res.append({
                **l,
                "vacuna_nombre": vac["nombre"],
                "enfermedad": vac["enfermedad"],
            })
        return res

    def obtener_lote_operativo(self, nro_lote: str) -> dict | None:
        self._verificar()
        l = self.lotes_operativos.get(nro_lote)
        if not l:
            return None
        vac = _VAC_POR_ID[int(l["id_vacuna"])]
        return {
            **l,
            "vacuna_nombre": vac["nombre"],
        }

    def upsert_lote_operativo(self, datos: dict) -> None:
        self._verificar()
        # Guarda estrictamente las 4 columnas operativas (simulando la tabla física regional)
        self.lotes_operativos[datos["nro_lote"]] = {
            "nro_lote": datos["nro_lote"],
            "id_vacuna": int(datos["id_vacuna"]),
            "fecha_vencimiento": datos["fecha_vencimiento"],
            "estado_lote": datos["estado_lote"],
        }

    def listar_centros_salud(self) -> list[dict]:
        self._verificar()
        if self.codigo == "02N":
            return [{"id_centro": 101, "nombre": "Hospital San Juan de Dios - SCZ", "direccion": "Av. Cuéllar", "cod_depto": "SC"}]
        return [{"id_centro": 201, "nombre": "Hospital de Clínicas", "direccion": "Av. Saavedra", "cod_depto": "LP"}]

    def insertar_paciente(self, datos: dict) -> None:
        self._verificar()
        self.pacientes[datos["id_paciente"]] = {
            **datos,
            "departamento_nombre": "Santa Cruz" if self.codigo == "02N" else "La Paz",
            "sync_01n": False,
        }

    def buscar_paciente_por_ci(self, ci: str) -> dict | None:
        self._verificar()
        for p in self.pacientes.values():
            if p["ci"] == ci:
                return p
        return None

    def buscar_paciente_por_id(self, id_paciente: str) -> dict | None:
        self._verificar()
        return self.pacientes.get(id_paciente)

    def obtener_contactos_por_ids(self, ids_paciente: list[str]) -> dict[str, dict]:
        self._verificar()
        return {i: self.pacientes[i] for i in ids_paciente if i in self.pacientes}

    def insertar_dosis(self, datos: dict, ya_sincronizada: bool = False) -> None:
        self._verificar()
        if self.forzar_error_integridad:
            raise ErrorIntegridadDatos(self.codigo, "Violación CHECK/FK simulada")
        if datos["id_dosis"] not in self.dosis:
            self.dosis[datos["id_dosis"]] = {**datos, "sync_01n": ya_sincronizada}

    def obtener_dosis_por_paciente(self, id_paciente: str) -> list[dict]:
        self._verificar()
        res = []
        for d in self.dosis.values():
            if d["id_paciente"] == id_paciente:
                vac = _VAC_POR_ID[int(d["id_vacuna"])]
                res.append({
                    **d,
                    "vacuna_nombre": vac["nombre"],
                    "enfermedad": vac["enfermedad"],
                    "dosis_esquema": vac["dosis_esquema"],
                    "centro_nombre": "Hospital San Juan de Dios - SCZ" if self.codigo == "02N" else "Hospital de Clínicas",
                })
        return res

    def rastrear_lote_local(self, nro_lote: str) -> list[dict]:
        """Simula LEFT JOIN dosis -> paciente_privado (incluye viajeros con ci=None)."""
        self._verificar()
        filas = []
        for d in self.dosis.values():
            if d["nro_lote"] == nro_lote:
                pac = self.pacientes.get(d["id_paciente"])
                filas.append({
                    "id_paciente": d["id_paciente"],
                    "ci": pac["ci"] if pac else None,
                    "nombre": pac["nombre"] if pac else None,
                    "apellidos": pac["apellidos"] if pac else None,
                    "telefono": pac.get("telefono") if pac else None,
                    "cod_depto": d["cod_depto"],
                    "id_vacuna": d["id_vacuna"],
                    "nro_dosis": d["nro_dosis"],
                    "nro_lote": d["nro_lote"],
                    "fecha_aplicacion": d["fecha_aplicacion"],
                    "nodo_fuente": f"{self.codigo} Local",
                })
        return filas

    def obtener_pacientes_no_sincronizados(self) -> list[dict]:
        self._verificar()
        return [p for p in self.pacientes.values() if not p.get("sync_01n")]

    def marcar_pacientes_sincronizados(self, ids_paciente: list[str]) -> None:
        for i in ids_paciente:
            if i in self.pacientes:
                self.pacientes[i]["sync_01n"] = True

    def obtener_dosis_no_sincronizadas(self) -> list[dict]:
        self._verificar()
        return [d for d in self.dosis.values() if not d.get("sync_01n")]

    def marcar_dosis_sincronizadas(self, ids_dosis: list[str]) -> None:
        for i in ids_dosis:
            if i in self.dosis:
                self.dosis[i]["sync_01n"] = True

    def contar_tablas(self) -> dict[str, int]:
        self._verificar()
        return {"dosis": len(self.dosis), "lote_operativo": len(_LOTES_COMPLETOS_DEMO)}

    def listar_pacientes(self, limite: int = 100) -> list[dict]:
        self._verificar()
        return list(self.pacientes.values())[:limite]

    def listar_dosis_recientes(self, limite: int = 100) -> list[dict]:
        self._verificar()
        res = []
        for d in list(self.dosis.values())[:limite]:
            pac = self.pacientes.get(d["id_paciente"])
            vac = _VAC_POR_ID[int(d["id_vacuna"])]
            res.append({
                **d,
                "ci": pac["ci"] if pac else None,
                "nombre": pac["nombre"] if pac else None,
                "apellidos": pac["apellidos"] if pac else None,
                "es_viajero": pac is None,
                "vacuna_nombre": vac["nombre"],
                "dosis_esquema": vac["dosis_esquema"],
                "centro_nombre": "Hospital San Juan de Dios - SCZ" if self.codigo == "02N" else "Hospital de Clínicas",
            })
        return res


class _RepoNoSQLSimulado:
    def __init__(self) -> None:
        self.caido = False
        self.logs: list[dict] = []

    def _verificar(self) -> None:
        if self.caido:
            raise ErrorConexionNodo("04N", "127.0.0.1:27017 connection refused")

    def contar_colecciones(self) -> dict[str, int]:
        self._verificar()
        return {"logs_auditoria": len(self.logs)}

    def registrar_log(self, documento: dict) -> str:
        self._verificar()
        doc = {"_id": f"log-{len(self.logs) + 1}", **documento}
        self.logs.insert(0, doc)
        return doc["_id"]

    def listar_logs(
        self, limite: int = 50, operacion: str | None = None, estado: str | None = None
    ) -> list[dict]:
        self._verificar()
        res = self.logs
        if operacion:
            res = [l for l in res if operacion.lower() in l.get("operacion", "").lower()]
        if estado:
            res = [l for l in res if l.get("estado") == estado.upper()]
        return res[:limite]


class PruebasSistemaDistribuido(unittest.TestCase):
    def setUp(self) -> None:
        self.cfg = Configuracion()
        self.cfg.AUTO_SYNC_ACTIVO = False
        self.central = _RepoCentralSimulado()
        self.oriente = _RepoRegionalSimulado("02N")
        self.occidente = _RepoRegionalSimulado("03N")
        self.nosql_repo = _RepoNoSQLSimulado()
        self.monitor = ServicioMonitor(
            _GestorSimulado(), self.central, self.oriente, self.occidente, repo_nosql=self.nosql_repo
        )
        self.vacunacion = ServicioVacunacion(self.central, self.oriente, self.occidente, self.monitor)
        self.carnet = ServicioCarnet(self.central, self.oriente, self.occidente, self.monitor)
        self.analitica = ServicioAnalitica(self.central, self.oriente, self.occidente, self.monitor)
        self.nosql = ServicioNosql(self.nosql_repo)
        self.sync = ServicioSincronizacion(self.cfg, self.central, self.oriente, self.occidente, self.monitor)
        self.auth = ServicioAutenticacion(self.cfg)

    def test_consistencia_sql_ci_hashes_y_fragmentacion(self) -> None:
        sql_central = (RAIZ / "sql" / "01n_central_sqlserver.sql").read_text(encoding="utf-8")
        sql_oriente = (RAIZ / "sql" / "02n_oriente_postgres.sql").read_text(encoding="utf-8")
        sql_occidente = (RAIZ / "sql" / "03n_occidente_sqlserver.sql").read_text(encoding="utf-8")

        # 1. Hashes de CI exactos entre 02N/03N y 01N
        cis_oriente = re.findall(r"'(700100\d)'", sql_oriente)
        cis_occidente = re.findall(r"'(600200\d)'", sql_occidente)
        self.assertEqual(len(cis_oriente), 4)
        self.assertEqual(len(cis_occidente), 4)
        for ci in cis_oriente + cis_occidente:
            esperado = hashlib.sha256(ci.encode("utf-8")).hexdigest()
            self.assertIn(esperado, sql_central, f"Falta hash exacto para CI {ci} en 01n_central_sqlserver.sql")

        # 2. Fragmentación vertical en Lote_Vacuna (lote_operativo en 3 nodos; lote_regulatorio solo en 01N)
        for sql in (sql_central, sql_oriente, sql_occidente):
            self.assertIn("lote_operativo", sql)
        self.assertIn("lote_regulatorio", sql_central)
        self.assertNotIn("CREATE TABLE IF NOT EXISTS lote_regulatorio", sql_oriente)
        self.assertNotIn("CREATE TABLE dbo.lote_regulatorio", sql_occidente)

        # 3. Roles analíticos regionales sin acceso a paciente_privado (Híbrida)
        self.assertIn("rol_analitica_oriente", sql_oriente)
        self.assertIn("REVOKE ALL ON paciente_privado FROM rol_analitica_oriente", sql_oriente)
        self.assertIn("rol_analitica_occidente", sql_occidente)
        self.assertIn("DENY SELECT, INSERT, UPDATE, DELETE ON dbo.paciente_privado TO rol_analitica_occidente", sql_occidente)

        # 4. Sin FK local dosis.id_paciente -> paciente_publico en nodos regionales (soporte viajeros)
        self.assertNotIn("id_paciente      uuid NOT NULL REFERENCES paciente_publico", sql_oriente)
        self.assertNotIn("ADD CONSTRAINT fk_dosis_occ_pac", sql_occidente)

    def test_validacion_lote_operativo_y_error_integridad_no_encola(self) -> None:
        self.vacunacion.registrar_paciente(
            {
                "cod_depto": "SC",
                "ci": "9900200",
                "nombre": "Ana",
                "apellidos": "Flores",
                "fecha_nac": "1995-03-10",
                "sexo": "F",
            },
            rol="oriente",
        )

        # Lote BLOQUEADO rechazado (NO va a cola_contingencia)
        with self.assertRaisesRegex(ValueError, "BLOQUEADO"):
            self.vacunacion.registrar_dosis(
                {"ci": "9900200", "cod_depto": "SC", "id_vacuna": 4, "nro_dosis": 1, "nro_lote": "LOT-OBS-99", "id_centro": 101},
                rol="oriente",
            )

        # Lote VENCIDO rechazado (NO va a cola_contingencia)
        with self.assertRaisesRegex(ValueError, "VENCIDO"):
            self.vacunacion.registrar_dosis(
                {"ci": "9900200", "cod_depto": "SC", "id_vacuna": 2, "nro_dosis": 1, "nro_lote": "LOT-VEN-25", "id_centro": 101},
                rol="oriente",
            )

        # Lote de otra vacuna rechazado
        with self.assertRaisesRegex(ValueError, "corresponde a la vacuna"):
            self.vacunacion.registrar_dosis(
                {"ci": "9900200", "cod_depto": "SC", "id_vacuna": 5, "nro_dosis": 1, "nro_lote": "LOT-2026-X", "id_centro": 101},
                rol="oriente",
            )

        # Error de integridad SQL en el nodo regional NO desvía a cola_contingencia
        self.oriente.forzar_error_integridad = True
        with self.assertRaises(ErrorIntegridadDatos):
            self.vacunacion.registrar_dosis(
                {"ci": "9900200", "cod_depto": "SC", "id_vacuna": 1, "nro_dosis": 1, "nro_lote": "LOT-2026-X", "id_centro": 101},
                rol="oriente",
            )
        self.oriente.forzar_error_integridad = False
        self.assertEqual(len(self.central.listar_cola_contingencia()), 0)

    def test_registrar_y_bloquear_lote_vertical_con_replica_selectiva(self) -> None:
        # 03N caído mientras Minsalud registra un lote nuevo
        self.occidente.caido = True
        res = self.analitica.registrar_lote_vertical(
            {
                "nro_lote": "LOT-NUEVO-26",
                "id_vacuna": "1",
                "fecha_vencimiento": "2028-11-30",
                "estado_lote": "ACTIVO",
                "fabricante": "Pfizer Inc. / BioNTech",
                "temp_conservacion": "-70°C a -60°C",
                "registro_sanitario": "AGEMED-BOL-2026-077",
                "proveedor": "COVAX Bolivia",
                "nro_contrato": "CONT-MSYD-2026-077",
                "costo_unitario_usd": "10.90",
                "dictamen_calidad": "Liberado por AGEMED",
            }
        )
        self.assertEqual(res["replicados"], ["02N"])
        self.assertEqual(len(res["advertencias"]), 1)

        # 01N tiene todo (operativo + regulatorio); 02N SOLO tiene las 4 columnas operativas
        self.assertIn("LOT-NUEVO-26", self.central.lotes)
        self.assertEqual(self.central.lotes["LOT-NUEVO-26"]["nro_contrato"], "CONT-MSYD-2026-077")
        self.assertIn("LOT-NUEVO-26", self.oriente.lotes_operativos)
        self.assertEqual(
            set(self.oriente.lotes_operativos["LOT-NUEVO-26"].keys()),
            {"nro_lote", "id_vacuna", "fecha_vencimiento", "estado_lote"},
        )
        self.assertNotIn("LOT-NUEVO-26", self.occidente.lotes_operativos)

        # Al volver 03N y sincronizar, recibe el lote_operativo automáticamente
        self.occidente.caido = False
        sync_res = self.sync.sincronizar_todo()
        self.assertGreater(sync_res["lotes_replicados"], 0)
        self.assertIn("LOT-NUEVO-26", self.occidente.lotes_operativos)

        # Bloquear el lote desde Minsalud impide inmediatamente vacunarlo en 02N (T1)
        self.vacunacion.registrar_paciente(
            {"cod_depto": "SC", "ci": "9900777", "nombre": "Luis", "apellidos": "Vega", "fecha_nac": "1991-02-02", "sexo": "M"},
            rol="oriente",
        )
        res_bloq = self.analitica.cambiar_estado_lote("LOT-NUEVO-26", "BLOQUEADO")
        self.assertEqual(res_bloq["estado_lote"], "BLOQUEADO")
        self.assertEqual(self.oriente.lotes_operativos["LOT-NUEVO-26"]["estado_lote"], "BLOQUEADO")
        with self.assertRaisesRegex(ValueError, "BLOQUEADO"):
            self.vacunacion.registrar_dosis(
                {"ci": "9900777", "cod_depto": "SC", "id_vacuna": 1, "nro_dosis": 1, "nro_lote": "LOT-NUEVO-26", "id_centro": 101},
                rol="oriente",
            )

    def test_viajero_interregional_t1_t3_y_a3(self) -> None:
        # Ciudadano registrado en Oriente (02N - SC)
        res_pac = self.vacunacion.registrar_paciente(
            {
                "cod_depto": "SC",
                "ci": "7778889",
                "nombre": "Camila",
                "apellidos": "Suárez",
                "fecha_nac": "1997-04-20",
                "sexo": "F",
                "telefono": "71112233",
            },
            rol="oriente",
        )
        # 1ra dosis en su región (02N - SC)
        self.vacunacion.registrar_dosis(
            {"ci": "7778889", "cod_depto": "SC", "id_vacuna": 1, "nro_dosis": 1, "nro_lote": "LOT-2026-X", "id_centro": 101},
            rol="oriente",
        )
        # 2da dosis viajando en Occidente (03N - LP) -> debe guardarse localmente en 03N sin error de FK
        res_viajero = self.vacunacion.registrar_dosis(
            {"ci": "7778889", "cod_depto": "LP", "id_vacuna": 1, "nro_dosis": 2, "nro_lote": "LOT-2026-X", "id_centro": 201},
            rol="occidente",
        )
        self.assertEqual(res_viajero["modo"], "REGIONAL")
        self.assertEqual(res_viajero["nodo"], "03N")
        self.assertTrue(res_viajero["es_viajero"])
        self.assertEqual(res_viajero["nodo_origen_paciente"], "02N")
        self.assertIn(res_viajero["id_dosis"], self.occidente.dosis)

        # En Mis Datos de 03N debe aparecer marcada como viajero
        datos_occ = self.vacunacion.obtener_datos_propios_regional("occidente")
        self.assertTrue(datos_occ["dosis"][0]["es_viajero"])

        # T3 Carnet unifica dosis de 02N + 03N -> ESQUEMA COMPLETO (2/2) incluso antes de sincronizar
        carnet = self.carnet.consultar_carnet_por_ci("7778889", rol="occidente")
        self.assertEqual(len(carnet["dosis"]), 2)
        self.assertEqual(carnet["esquemas"][0]["estado_esquema"], "ESQUEMA COMPLETO")

        # A3 (respaldo paralelo) devuelve las 2 dosis y resuelve PII del viajero en 03N desde 02N
        self.central.fallar_openquery = True
        a3 = self.analitica.rastrear_lote("LOT-2026-X")
        self.assertEqual(len(a3["filas"]), 2)
        self.assertTrue(all(f["ci"] == "7778889" for f in a3["filas"]))
        self.assertTrue(any(f.get("es_viajero") for f in a3["filas"]))
        self.assertEqual(a3["lote_info"]["nro_contrato"], "CONT-MSYD-2026-014")

        # Sincronización replica pacientes primero y luego dosis (incluyendo la dosis del viajero en 03N)
        sync_res = self.sync.sincronizar_todo()
        self.assertEqual(sync_res["errores"], [])
        self.assertEqual(sync_res["dosis_replicadas"], 2)
        self.assertIn(res_pac["id_paciente"], self.central.pacientes_pub)

    def test_t2_t1_contingencia_t3_respaldo_a3_cola_y_sincronizacion(self) -> None:
        # T2: Registrar paciente en Oriente (02N)
        res_pac = self.vacunacion.registrar_paciente(
            {
                "cod_depto": "SC",
                "ci": "9900112",
                "nombre": "Elena",
                "apellidos": "Vaca",
                "fecha_nac": "1996-08-10",
                "sexo": "F",
            },
            rol="oriente",
        )
        self.assertEqual(res_pac["nodo"], "02N")
        self.assertIn(calcular_ci_hash("9900112"), self.central.indices)

        # T1 normal en 02N (Pfizer 1ra dosis -> incompleto 1/2)
        res_d1 = self.vacunacion.registrar_dosis(
            {
                "ci": "9900112",
                "cod_depto": "SC",
                "id_vacuna": 1,
                "nro_dosis": 1,
                "nro_lote": "LOT-2026-X",
                "id_centro": 101,
            },
            rol="oriente",
        )
        self.assertEqual(res_d1["modo"], "REGIONAL")

        # T3 normal -> muestra PII, QR PNG válido y ESQUEMA INCOMPLETO (1/2)
        carnet_ok = self.carnet.consultar_carnet_por_ci("9900112", rol="oriente")
        self.assertEqual(carnet_ok["modo"], "REGIONAL")
        self.assertTrue(carnet_ok["con_pii"])
        self.assertEqual(carnet_ok["esquemas"][0]["estado_esquema"], "ESQUEMA INCOMPLETO")
        png_bytes = base64.b64decode(carnet_ok["qr_base64"])
        self.assertTrue(png_bytes.startswith(b"\x89PNG"))

        # Sincronizar 02N -> 01N (debe replicar paciente antes que dosis)
        res_sync1 = self.sync.sincronizar_todo()
        self.assertEqual(res_sync1["dosis_replicadas"], 1)
        self.assertLess(
            self.central.orden_upserts.index(f"pac:{res_pac['id_paciente']}"),
            self.central.orden_upserts.index(f"dosis:{res_d1['id_dosis']}"),
        )

        # Simular caída de 02N: T1 va a cola_contingencia y T3 conmuta a 01N sin PII
        self.oriente.caido = True
        res_d2 = self.vacunacion.registrar_dosis(
            {
                "ci": "9900112",
                "cod_depto": "SC",
                "id_vacuna": 5,  # Janssen (1 dosis -> completo 1/1)
                "nro_dosis": 1,
                "nro_lote": "LOT-JAN-01",
                "id_centro": 101,
            },
            rol="oriente",
        )
        self.assertEqual(res_d2["modo"], "CONTINGENCIA")
        self.assertEqual(len(self.central.listar_cola_contingencia(solo_pendientes=True)), 1)

        # A3 incluye las dosis PENDIENTE de cola_contingencia incluso con 02N caído
        self.central.fallar_openquery = True
        a3_cola = self.analitica.rastrear_lote("LOT-JAN-01")
        self.assertEqual(len(a3_cola["filas"]), 1)
        self.assertIn("Cola Contingencia", a3_cola["filas"][0]["nodo_fuente"])
        self.assertEqual(a3_cola["filas"][0]["fabricante"], "Janssen Pharmaceutica")

        carnet_respaldo = self.carnet.consultar_carnet_por_ci("9900112", rol="oriente")
        self.assertEqual(carnet_respaldo["modo"], "RESPALDO_01N")
        self.assertFalse(carnet_respaldo["con_pii"])
        self.assertEqual(len(carnet_respaldo["dosis"]), 2)
        estados_vac = {e["id_vacuna"]: e["estado_esquema"] for e in carnet_respaldo["esquemas"]}
        self.assertEqual(estados_vac[1], "ESQUEMA INCOMPLETO")
        self.assertEqual(estados_vac[5], "ESQUEMA COMPLETO")

        # Recuperar 02N y conciliar idempotentemente (01N.dosis + SINCRONIZADO atómico)
        self.oriente.caido = False
        res_sync2 = self.sync.sincronizar_todo()
        self.assertEqual(res_sync2["cola_conciliada"], 1)
        self.assertEqual(len(self.central.listar_cola_contingencia(solo_pendientes=True)), 0)
        self.assertIn(res_d2["id_dosis"], self.oriente.dosis)
        self.assertIn(res_d2["id_dosis"], self.central.dosis)

    def test_a3_hibrida_openquery_y_respaldo_flask(self) -> None:
        # Caso 1: Linked Server funciona y enriquece con lote_regulatorio
        r_ls = self.analitica.rastrear_lote("LOT-2026-X")
        self.assertEqual(r_ls["modo"], "LINKED_SERVER_OPENQUERY")
        self.assertEqual(r_ls["filas"][0]["fabricante"], "Pfizer Inc. / BioNTech")
        self.assertEqual(r_ls["lote_info"]["registro_sanitario"], "AGEMED-BOL-2026-001")

        # Caso 2: Falla Linked Server -> Respaldo paralelo Flask
        self.vacunacion.registrar_paciente(
            {
                "cod_depto": "SC",
                "ci": "7001999",
                "nombre": "Luis",
                "apellidos": "Paz",
                "fecha_nac": "1992-01-01",
                "sexo": "M",
            },
            rol="oriente",
        )
        self.vacunacion.registrar_dosis(
            {
                "ci": "7001999",
                "cod_depto": "SC",
                "id_vacuna": 5,
                "nro_dosis": 1,
                "nro_lote": "LOT-JAN-01",
                "id_centro": 101,
            },
            rol="oriente",
        )
        self.central.fallar_openquery = True
        r_fb = self.analitica.rastrear_lote("LOT-JAN-01")
        self.assertEqual(r_fb["modo"], "RESPALDO_FLASK_PARALELO")
        self.assertEqual(len(r_fb["filas"]), 1)
        self.assertEqual(r_fb["filas"][0]["registro_sanitario"], "AGEMED-BOL-2026-007")

    def test_rutas_flask_y_autenticacion(self) -> None:
        servicios = {
            "autenticacion": self.auth,
            "monitor": self.monitor,
            "vacunacion": self.vacunacion,
            "carnet": self.carnet,
            "analitica": self.analitica,
            "nosql": self.nosql,
            "sincronizacion": self.sync,
        }
        app = crear_aplicacion(self.cfg, servicios_personalizados=servicios)
        cliente = app.test_client()

        # Sin sesión redirige a /ingresar
        resp_anon = cliente.get("/centro", follow_redirects=False)
        self.assertEqual(resp_anon.status_code, 302)
        self.assertIn("/ingresar", resp_anon.headers["Location"])

        # Login como oriente
        resp_login = cliente.post(
            "/ingresar",
            data={"usuario": self.cfg.USER_ORIENTE, "clave": self.cfg.PASS_ORIENTE},
            follow_redirects=False,
        )
        self.assertEqual(resp_login.status_code, 302)
        self.assertIn("/centro", resp_login.headers["Location"])

        # Oriente no puede entrar a módulo minsalud ni a /minsalud/datos
        resp_denegado = cliente.get("/minsalud/cobertura", follow_redirects=False)
        self.assertEqual(resp_denegado.status_code, 302)
        self.assertIn("/centro", resp_denegado.headers["Location"])
        resp_denegado_datos = cliente.get("/minsalud/datos", follow_redirects=False)
        self.assertEqual(resp_denegado_datos.status_code, 302)

        # Oriente sí ve sus datos propios y lotes operativos en /centro/datos
        self.vacunacion.registrar_paciente(
            {
                "cod_depto": "SC",
                "ci": "7001555",
                "nombre": "Rosa",
                "apellidos": "Salazar",
                "fecha_nac": "1993-04-04",
                "sexo": "F",
            },
            rol="oriente",
        )
        resp_datos_oriente = cliente.get("/centro/datos")
        self.assertEqual(resp_datos_oriente.status_code, 200)
        self.assertIn(b"7001555", resp_datos_oriente.data)
        self.assertIn(b"LOT-2026-X", resp_datos_oriente.data)

        # Login como minsalud accede a lotes-vertical (y alias /vacunas), datos 01N y monitor
        cliente.post("/ingresar", data={"usuario": self.cfg.USER_MINSALUD, "clave": self.cfg.PASS_MINSALUD})
        resp_lotes_v = cliente.get("/minsalud/lotes-vertical")
        self.assertEqual(resp_lotes_v.status_code, 200)
        self.assertIn(b"CONT-MSYD-2026-014", resp_lotes_v.data)
        resp_post_lote = cliente.post(
            "/minsalud/lotes-vertical",
            data={
                "nro_lote": "LOT-WEB-26",
                "id_vacuna": "1",
                "fecha_vencimiento": "2028-12-15",
                "estado_lote": "ACTIVO",
                "fabricante": "Pfizer",
                "temp_conservacion": "-70°C",
                "registro_sanitario": "AGEMED-WEB-01",
                "proveedor": "OPS",
                "nro_contrato": "CONT-WEB-01",
                "costo_unitario_usd": "10.00",
                "dictamen_calidad": "OK",
            },
            follow_redirects=True,
        )
        self.assertEqual(resp_post_lote.status_code, 200)
        self.assertIn(b"LOT-WEB-26", resp_post_lote.data)
        resp_bloq_web = cliente.post(
            "/minsalud/lotes-vertical/LOT-WEB-26/estado",
            data={"estado_lote": "BLOQUEADO"},
            follow_redirects=True,
        )
        self.assertEqual(resp_bloq_web.status_code, 200)
        self.assertEqual(self.central.lotes["LOT-WEB-26"]["estado_lote"], "BLOQUEADO")
        self.assertEqual(cliente.get("/minsalud/vacunas").status_code, 200)
        self.assertEqual(cliente.get("/minsalud/datos").status_code, 200)
        self.assertEqual(cliente.get("/centro/datos", follow_redirects=False).status_code, 302)
        self.assertEqual(cliente.get("/monitor").status_code, 200)
        resp_api = cliente.get("/monitor/api/estado")
        self.assertEqual(resp_api.status_code, 200)
        codigos_nodos = [n["codigo"] for n in resp_api.get_json()["nodos"]]
        self.assertEqual(codigos_nodos, ["01N", "02N", "03N", "04N"])

        # Ruta /nosql accesible mostrando logs persistidos
        resp_nosql = cliente.get("/nosql")
        self.assertEqual(resp_nosql.status_code, 200)
        self.assertIn(b"T2 Registrar Paciente", resp_nosql.data)

    def test_nosql_logs_y_fallback(self) -> None:
        self.monitor.registrar_metrica("T1 Registrar Dosis", "REGIONAL", "02N", 14.2, "OK")
        self.monitor.registrar_metrica("T1 Registrar Dosis", "CONTINGENCIA", "01N", 22.0, "CONTINGENCIA")

        panel_all = self.nosql.obtener_logs()
        self.assertTrue(panel_all["online"])
        self.assertEqual(panel_all["total_logs"], 2)
        self.assertIn("json_vista", panel_all["logs"][0])

        panel_cont = self.nosql.obtener_logs(estado="CONTINGENCIA")
        self.assertEqual(len(panel_cont["logs"]), 1)

        self.nosql_repo.caido = True
        self.monitor.registrar_metrica("A1 Cobertura Nacional", "REPLICA_01N", "01N", 9.5, "OK")
        metricas = self.monitor.obtener_metricas()
        self.assertEqual(metricas[0]["operacion"], "A1 Cobertura Nacional")

        panel_caido = self.nosql.obtener_logs()
        self.assertFalse(panel_caido["online"])
        self.assertIn("Sin conexión con el servidor", panel_caido["error"])

    def test_errores_amigables_y_respaldo_datos(self) -> None:
        self.assertIn(
            "Sin conexión con el servidor",
            resumir_error_conexion("('08001', '[08001] Tiempo de espera agotado')"),
        )
        self.assertIn(
            "Faltan crear las tablas",
            resumir_error_conexion('no existe la relación "departamento"'),
        )
        self.assertIn(
            "La base de datos configurada aún no existe",
            resumir_error_conexion('Cannot open database "vacunacion_occidente" requested by the login. (4060)'),
        )
        self.assertIn(
            "Usuario o contraseña rechazados",
            resumir_error_conexion("Login failed for user 'sa'. (18456)"),
        )

        self.oriente.caido = True
        datos_caido = self.vacunacion.obtener_datos_propios_regional("oriente")
        self.assertFalse(datos_caido["online"])
        self.assertIsNotNone(datos_caido["error"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
