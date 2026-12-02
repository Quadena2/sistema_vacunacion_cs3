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
from aplicacion.datos.conexiones import ErrorConexionNodo
from aplicacion.negocio.servicio_analitica import ServicioAnalitica
from aplicacion.negocio.servicio_autenticacion import ServicioAutenticacion
from aplicacion.negocio.servicio_carnet import ServicioCarnet
from aplicacion.negocio.servicio_monitor import ServicioMonitor, resumir_error_conexion
from aplicacion.negocio.servicio_nosql import ServicioNosql
from aplicacion.negocio.servicio_sincronizacion import ServicioSincronizacion
from aplicacion.negocio.servicio_vacunacion import ServicioVacunacion, calcular_ci_hash


class _GestorSimulado:
    def probar_nodo(self, codigo: str) -> dict:
        return {"online": True, "latencia_ms": 1.0, "error": None}


class _RepoCentralSimulado:
    def __init__(self) -> None:
        self.indices: dict[str, dict] = {}
        self.pacientes_pub: dict[str, dict] = {}
        self.dosis: dict[str, dict] = {}
        self.cola: dict[str, dict] = {}
        self.orden_upserts: list[str] = []
        self.fallar_openquery = False
        self.vacunas_reg = {
            1: {
                "id_vacuna": 1,
                "nombre": "Pfizer-BioNTech Comirnaty",
                "enfermedad": "COVID-19",
                "dosis_esquema": 2,
                "fabricante": "Pfizer Inc.",
                "temp_conservacion": "-70°C a -60°C",
                "registro_sanitario": "AGEMED-BOL-2021-001",
            },
            5: {
                "id_vacuna": 5,
                "nombre": "Janssen Ad26.COV2.S",
                "enfermedad": "COVID-19",
                "dosis_esquema": 1,
                "fabricante": "Janssen Pharmaceutica",
                "temp_conservacion": "2°C a 8°C",
                "registro_sanitario": "AGEMED-BOL-2021-005",
            },
        }

    def listar_vacunas_operativas(self) -> list[dict]:
        return [
            {"id_vacuna": 1, "nombre": "Pfizer-BioNTech Comirnaty", "enfermedad": "COVID-19", "dosis_esquema": 2},
            {"id_vacuna": 5, "nombre": "Janssen Ad26.COV2.S", "enfermedad": "COVID-19", "dosis_esquema": 1},
        ]

    def listar_vacunas_completas(self) -> list[dict]:
        return list(self.vacunas_reg.values())

    def obtener_vacunas_regulatorias_por_ids(self, ids_vacuna: list[int]) -> dict[int, dict]:
        return {i: self.vacunas_reg[i] for i in ids_vacuna if i in self.vacunas_reg}

    def listar_centros_salud(self, codigos_depto=None) -> list[dict]:
        return [{"id_centro": 101, "nombre": "Hospital San Juan de Dios - SCZ", "direccion": "Av. Cuéllar", "cod_depto": "SC"}]

    def guardar_indice_paciente(self, ci_hash: str, id_paciente: str, cod_depto: str, nodo_origen: str) -> None:
        self.indices[ci_hash] = {
            "ci_hash": ci_hash,
            "id_paciente": id_paciente,
            "cod_depto": cod_depto,
            "nodo_origen": nodo_origen,
        }

    def buscar_indice_por_ci_hash(self, ci_hash: str) -> dict | None:
        return self.indices.get(ci_hash)

    def upsert_paciente_publico(self, id_paciente: str, cod_depto: str, fecha_nac, sexo: str) -> None:
        self.orden_upserts.append(f"pac:{id_paciente}")
        self.pacientes_pub[id_paciente] = {
            "id_paciente": id_paciente,
            "cod_depto": cod_depto,
            "departamento_nombre": "Santa Cruz",
            "fecha_nac": str(fecha_nac),
            "sexo": sexo,
        }

    def upsert_dosis(self, datos: dict) -> None:
        self.orden_upserts.append(f"dosis:{datos['id_dosis']}")
        self.dosis[datos["id_dosis"]] = dict(datos)

    def insertar_cola_contingencia(self, datos: dict) -> None:
        if datos["id_dosis"] not in {c["id_dosis"] for c in self.cola.values()}:
            self.cola[datos["id_evento"]] = {**datos, "estado_sync": "PENDIENTE"}

    def listar_cola_contingencia(self, solo_pendientes: bool = False) -> list[dict]:
        vals = list(self.cola.values())
        if solo_pendientes:
            return [v for v in vals if v["estado_sync"] == "PENDIENTE"]
        return vals

    def marcar_contingencia_sincronizada(self, id_evento: str) -> None:
        if id_evento in self.cola:
            self.cola[id_evento]["estado_sync"] = "SINCRONIZADO"

    def obtener_paciente_publico(self, id_paciente: str) -> dict | None:
        return self.pacientes_pub.get(id_paciente)

    def obtener_dosis_por_paciente(self, id_paciente: str) -> list[dict]:
        res = []
        for d in self.dosis.values():
            if d["id_paciente"] == id_paciente:
                vac = self.vacunas_reg[int(d["id_vacuna"])]
                res.append({
                    **d,
                    "vacuna_nombre": vac["nombre"],
                    "enfermedad": vac["enfermedad"],
                    "dosis_esquema": vac["dosis_esquema"],
                    "centro_nombre": "Hospital San Juan de Dios - SCZ",
                })
        return res

    def obtener_dosis_contingencia_pendientes_paciente(self, id_paciente: str) -> list[dict]:
        return [
            {
                **c,
                "vacuna_nombre": self.vacunas_reg[int(c["id_vacuna"])]["nombre"],
                "enfermedad": self.vacunas_reg[int(c["id_vacuna"])]["enfermedad"],
                "dosis_esquema": self.vacunas_reg[int(c["id_vacuna"])]["dosis_esquema"],
                "centro_nombre": "Hospital San Juan de Dios - SCZ",
                "estado": "CONTINGENCIA (PENDIENTE)",
            }
            for c in self.cola.values()
            if c["id_paciente"] == id_paciente and c["estado_sync"] == "PENDIENTE"
        ]

    def rastrear_lote_linked_server(self, nro_lote: str) -> list[dict]:
        if self.fallar_openquery:
            raise ErrorConexionNodo("01N", "Linked Server MSDASQL no configurado")
        return [{
            "id_paciente": "11111111-1111-4111-8111-000000000001",
            "ci": "7001001",
            "nombre": "Mateo",
            "apellidos": "Rojas",
            "telefono": "71020301",
            "cod_depto": "SC",
            "id_vacuna": 1,
            "nro_dosis": 1,
            "nro_lote": nro_lote,
            "fecha_aplicacion": "2026-01-15 09:30:00",
            "nodo_fuente": "02N Oriente (OPENQUERY)",
        }]

    def obtener_cobertura_vacunacion(self, cod_depto=None, id_vacuna=None) -> list[dict]:
        return []

    def obtener_esquemas_incompletos(self, cod_depto=None) -> list[dict]:
        return []

    def contar_tablas(self) -> dict[str, int]:
        return {"dosis": len(self.dosis), "cola_pendiente": len(self.listar_cola_contingencia(True))}

    def listar_pacientes_publicos(self, limite: int = 100) -> list[dict]:
        return list(self.pacientes_pub.values())[:limite]

    def listar_dosis_consolidadas(self, limite: int = 100) -> list[dict]:
        res = []
        for d in list(self.dosis.values())[:limite]:
            vac = self.vacunas_reg[int(d["id_vacuna"])]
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
        self.pacientes: dict[str, dict] = {}
        self.dosis: dict[str, dict] = {}

    def _verificar(self) -> None:
        if self.caido:
            raise ErrorConexionNodo(self.codigo, "Servicio detenido simulado")

    def listar_vacunas_operativas(self) -> list[dict]:
        self._verificar()
        return [
            {"id_vacuna": 1, "nombre": "Pfizer-BioNTech Comirnaty", "enfermedad": "COVID-19", "dosis_esquema": 2},
            {"id_vacuna": 5, "nombre": "Janssen Ad26.COV2.S", "enfermedad": "COVID-19", "dosis_esquema": 1},
        ]

    def listar_centros_salud(self) -> list[dict]:
        self._verificar()
        return [{"id_centro": 101, "nombre": "Hospital San Juan de Dios - SCZ", "direccion": "Av. Cuéllar", "cod_depto": "SC"}]

    def insertar_paciente(self, datos: dict) -> None:
        self._verificar()
        self.pacientes[datos["id_paciente"]] = {**datos, "departamento_nombre": "Santa Cruz", "sync_01n": False}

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
        if datos["id_dosis"] not in self.dosis:
            self.dosis[datos["id_dosis"]] = {**datos, "sync_01n": ya_sincronizada}

    def obtener_dosis_por_paciente(self, id_paciente: str) -> list[dict]:
        self._verificar()
        vac_map = {
            1: ("Pfizer-BioNTech Comirnaty", "COVID-19", 2),
            5: ("Janssen Ad26.COV2.S", "COVID-19", 1),
        }
        res = []
        for d in self.dosis.values():
            if d["id_paciente"] == id_paciente:
                nombre_v, enf, esq = vac_map[int(d["id_vacuna"])]
                res.append({
                    **d,
                    "vacuna_nombre": nombre_v,
                    "enfermedad": enf,
                    "dosis_esquema": esq,
                    "centro_nombre": "Hospital San Juan de Dios - SCZ",
                })
        return res

    def rastrear_lote_local(self, nro_lote: str) -> list[dict]:
        self._verificar()
        return [
            {
                "id_paciente": d["id_paciente"],
                "ci": self.pacientes[d["id_paciente"]]["ci"],
                "nombre": self.pacientes[d["id_paciente"]]["nombre"],
                "apellidos": self.pacientes[d["id_paciente"]]["apellidos"],
                "telefono": self.pacientes[d["id_paciente"]].get("telefono"),
                "cod_depto": d["cod_depto"],
                "id_vacuna": d["id_vacuna"],
                "nro_dosis": d["nro_dosis"],
                "nro_lote": d["nro_lote"],
                "fecha_aplicacion": d["fecha_aplicacion"],
                "nodo_fuente": f"{self.codigo} Local",
            }
            for d in self.dosis.values()
            if d["nro_lote"] == nro_lote and d["id_paciente"] in self.pacientes
        ]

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
        return {"dosis": len(self.dosis)}

    def listar_pacientes(self, limite: int = 100) -> list[dict]:
        self._verificar()
        return list(self.pacientes.values())[:limite]

    def listar_dosis_recientes(self, limite: int = 100) -> list[dict]:
        self._verificar()
        res = []
        for d in list(self.dosis.values())[:limite]:
            pac = self.pacientes.get(d["id_paciente"], {})
            res.append({
                **d,
                "ci": pac.get("ci", ""),
                "nombre": pac.get("nombre", ""),
                "apellidos": pac.get("apellidos", ""),
                "vacuna_nombre": "Pfizer-BioNTech Comirnaty" if int(d["id_vacuna"]) == 1 else "Janssen Ad26.COV2.S",
                "dosis_esquema": 2 if int(d["id_vacuna"]) == 1 else 1,
                "centro_nombre": "Hospital San Juan de Dios - SCZ",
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

    def test_consistencia_sql_ci_hashes(self) -> None:
        sql_central = (RAIZ / "sql" / "01n_central_sqlserver.sql").read_text(encoding="utf-8")
        sql_oriente = (RAIZ / "sql" / "02n_oriente_postgres.sql").read_text(encoding="utf-8")
        sql_occidente = (RAIZ / "sql" / "03n_occidente_sqlserver.sql").read_text(encoding="utf-8")

        cis_oriente = re.findall(r"'(700100\d)'", sql_oriente)
        cis_occidente = re.findall(r"'(600200\d)'", sql_occidente)
        self.assertEqual(len(cis_oriente), 4)
        self.assertEqual(len(cis_occidente), 4)

        for ci in cis_oriente + cis_occidente:
            esperado = hashlib.sha256(ci.encode("utf-8")).hexdigest()
            self.assertIn(esperado, sql_central, f"Falta hash exacto para CI {ci} en 01n_central_sqlserver.sql")

    def test_t2_t1_contingencia_t3_respaldo_y_sincronizacion(self) -> None:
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
                "nro_lote": "LOT-JAN-99",
                "id_centro": 101,
            },
            rol="oriente",
        )
        self.assertEqual(res_d2["modo"], "CONTINGENCIA")
        self.assertEqual(len(self.central.listar_cola_contingencia(solo_pendientes=True)), 1)

        carnet_respaldo = self.carnet.consultar_carnet_por_ci("9900112", rol="oriente")
        self.assertEqual(carnet_respaldo["modo"], "RESPALDO_01N")
        self.assertFalse(carnet_respaldo["con_pii"])
        self.assertEqual(len(carnet_respaldo["dosis"]), 2)
        estados_vac = {e["id_vacuna"]: e["estado_esquema"] for e in carnet_respaldo["esquemas"]}
        self.assertEqual(estados_vac[1], "ESQUEMA INCOMPLETO")
        self.assertEqual(estados_vac[5], "ESQUEMA COMPLETO")

        # Recuperar 02N y conciliar idempotentemente
        self.oriente.caido = False
        res_sync2 = self.sync.sincronizar_todo()
        self.assertEqual(res_sync2["cola_conciliada"], 1)
        self.assertEqual(len(self.central.listar_cola_contingencia(solo_pendientes=True)), 0)
        self.assertIn(res_d2["id_dosis"], self.oriente.dosis)

    def test_a3_hibrida_openquery_y_respaldo_flask(self) -> None:
        # Caso 1: Linked Server funciona
        r_ls = self.analitica.rastrear_lote("LOT-2026-X")
        self.assertEqual(r_ls["modo"], "LINKED_SERVER_OPENQUERY")
        self.assertEqual(r_ls["filas"][0]["fabricante"], "Pfizer Inc.")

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
                "nro_lote": "LOT-2026-X",
                "id_centro": 101,
            },
            rol="oriente",
        )
        self.central.fallar_openquery = True
        r_fb = self.analitica.rastrear_lote("LOT-2026-X")
        self.assertEqual(r_fb["modo"], "RESPALDO_FLASK_PARALELO")
        self.assertEqual(len(r_fb["filas"]), 1)
        self.assertEqual(r_fb["filas"][0]["registro_sanitario"], "AGEMED-BOL-2021-005")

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

        # Oriente sí ve sus datos propios en /centro/datos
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

        # Login como minsalud accede a vacunas, datos 01N y monitor, pero no a /centro/datos
        cliente.post("/ingresar", data={"usuario": self.cfg.USER_MINSALUD, "clave": self.cfg.PASS_MINSALUD})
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
        # Registrar una operación persiste el log en MongoDB y se visualiza en ServicioNosql
        self.monitor.registrar_metrica("T1 Registrar Dosis", "REGIONAL", "02N", 14.2, "OK")
        self.monitor.registrar_metrica("T1 Registrar Dosis", "CONTINGENCIA", "01N", 22.0, "CONTINGENCIA")

        panel_all = self.nosql.obtener_logs()
        self.assertTrue(panel_all["online"])
        self.assertEqual(panel_all["total_logs"], 2)
        self.assertIn("json_vista", panel_all["logs"][0])

        panel_cont = self.nosql.obtener_logs(estado="CONTINGENCIA")
        self.assertEqual(len(panel_cont["logs"]), 1)

        # Si MongoDB cae, registrar_metrica y obtener_metricas hacen fallback a RAM sin fallar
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

        # Si el nodo regional está caído, obtener_datos_propios_regional no revienta y da error amigable
        self.oriente.caido = True
        datos_caido = self.vacunacion.obtener_datos_propios_regional("oriente")
        self.assertFalse(datos_caido["online"])
        self.assertIsNotNone(datos_caido["error"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
