"""Servicio de vacunación: transacciones T1 (con validación de lote, viajeros y contingencia) y T2."""

from __future__ import annotations

from datetime import date, datetime
import hashlib
from time import perf_counter
from typing import Any
import uuid

from aplicacion.configuracion import (
    DEPTOS_OCCIDENTE,
    DEPTOS_ORIENTE,
    NOMBRES_DEPTOS,
    ahora_bolivia,
)
from aplicacion.datos.conexiones import ErrorConexionNodo
from aplicacion.datos.repositorio_central import RepositorioCentral
from aplicacion.datos.repositorio_occidente import RepositorioOccidente
from aplicacion.datos.repositorio_oriente import RepositorioOriente
from aplicacion.negocio.servicio_autenticacion import ServicioAutenticacion
from aplicacion.negocio.servicio_monitor import ServicioMonitor, resumir_error_conexion


def calcular_ci_hash(ci: str) -> str:
    """Calcula SHA-256 normalizado del CI para almacenar en 01N.indice_paciente sin PII."""
    return hashlib.sha256(ci.strip().upper().encode("utf-8")).hexdigest()


def _parsear_fecha(valor: Any) -> date | None:
    if isinstance(valor, datetime):
        return valor.date()
    if isinstance(valor, date):
        return valor
    if isinstance(valor, str) and valor.strip():
        try:
            return date.fromisoformat(valor.strip()[:10])
        except ValueError:
            return None
    return None


class ServicioVacunacion:
    """Enruta transacciones T1 y T2 hacia 02N/03N y gestiona contingencia en 01N."""

    def __init__(
        self,
        repo_central: RepositorioCentral,
        repo_oriente: RepositorioOriente,
        repo_occidente: RepositorioOccidente,
        monitor: ServicioMonitor,
    ) -> None:
        self.repo_central = repo_central
        self.repo_oriente = repo_oriente
        self.repo_occidente = repo_occidente
        self.monitor = monitor

    @staticmethod
    def obtener_nodo_por_depto(cod_depto: str) -> str:
        codigo = cod_depto.strip().upper()
        if codigo in DEPTOS_ORIENTE:
            return "02N"
        if codigo in DEPTOS_OCCIDENTE:
            return "03N"
        raise ValueError(f"Departamento desconocido: {cod_depto}")

    def _repo_regional(self, nodo: str) -> RepositorioOriente | RepositorioOccidente:
        return self.repo_oriente if nodo == "02N" else self.repo_occidente

    @staticmethod
    def _validar_lote_operativo(
        lote_info: dict[str, Any] | None,
        nro_lote: str,
        id_vacuna: int,
        hoy: date,
    ) -> None:
        """Valida existencia, estado ACTIVO, vencimiento y correspondencia de vacuna en lote_operativo."""
        if not lote_info:
            raise ValueError(
                f"El lote '{nro_lote}' no existe en el catálogo operativo (lote_operativo)."
            )
        estado_lote = str(lote_info.get("estado_lote", "")).strip().upper()
        if estado_lote != "ACTIVO":
            raise ValueError(
                f"El lote '{nro_lote}' está inhabilitado para aplicación (estado: {estado_lote})."
            )
        fecha_venc = _parsear_fecha(lote_info.get("fecha_vencimiento"))
        if fecha_venc is not None and fecha_venc < hoy:
            raise ValueError(
                f"El lote '{nro_lote}' se encuentra vencido desde {fecha_venc.isoformat()}."
            )
        if int(lote_info["id_vacuna"]) != id_vacuna:
            vac_lote = lote_info.get("vacuna_nombre") or f"ID {lote_info['id_vacuna']}"
            raise ValueError(
                f"El lote '{nro_lote}' corresponde a la vacuna '{vac_lote}', no a la seleccionada."
            )

    def obtener_catalogos_operativos(self, rol: str) -> dict[str, Any]:
        """Carga departamentos, vacunas, lotes operativos y centros con fallback automático a 01N."""
        deptos_rol = ServicioAutenticacion.deptos_permitidos(rol)
        departamentos = [
            {"cod_depto": d, "nombre": NOMBRES_DEPTOS[d]} for d in deptos_rol if d in NOMBRES_DEPTOS
        ]

        fuente = "01N Central"
        advertencia = None
        vacunas: list[dict[str, Any]] = []
        centros: list[dict[str, Any]] = []
        lotes: list[dict[str, Any]] = []

        if rol in ("oriente", "occidente"):
            nodo = "02N" if rol == "oriente" else "03N"
            repo = self._repo_regional(nodo)
            try:
                vacunas = repo.listar_vacunas()
                centros = repo.listar_centros_salud()
                lotes = repo.listar_lotes_operativos()
                fuente = f"{nodo} Regional"
            except ErrorConexionNodo as exc:
                advertencia = (
                    f"El nodo regional {nodo} está inaccesible ({resumir_error_conexion(exc.causa)}). "
                    "Catálogos cargados desde la réplica 01N Central para operar en contingencia."
                )

        if not vacunas or not centros or not lotes:
            try:
                vacunas = self.repo_central.listar_vacunas()
                centros = self.repo_central.listar_centros_salud(deptos_rol)
                lotes = self.repo_central.listar_lotes_operativos()
                fuente = "01N Central (Respaldo)" if advertencia else "01N Central"
            except ErrorConexionNodo as exc:
                resumen_err = resumir_error_conexion(exc.causa)
                if advertencia:
                    advertencia += f" | 01N Central tampoco responde: {resumen_err}"
                else:
                    advertencia = f"01N Central no responde: {resumen_err}"

        return {
            "departamentos": departamentos,
            "vacunas": vacunas,
            "centros": centros,
            "lotes": lotes,
            "fuente": fuente,
            "advertencia": advertencia,
        }

    def registrar_paciente(self, datos: dict[str, Any], rol: str) -> dict[str, Any]:
        """Transacción T2: inscribe ciudadano con ACID en 02N/03N y actualiza 01N atómicamente."""
        inicio = perf_counter()
        cod_depto = datos.get("cod_depto", "").strip().upper()
        ci = datos.get("ci", "").strip()
        nombre = datos.get("nombre", "").strip()
        apellidos = datos.get("apellidos", "").strip()
        fecha_nac = datos.get("fecha_nac", "").strip()
        sexo = datos.get("sexo", "").strip().upper()
        telefono = datos.get("telefono", "").strip()
        direccion = datos.get("direccion", "").strip()

        if not all([cod_depto, ci, nombre, apellidos, fecha_nac, sexo in ("M", "F")]):
            raise ValueError("Completa todos los campos obligatorios del ciudadano.")
        if cod_depto not in ServicioAutenticacion.deptos_permitidos(rol):
            raise ValueError(f"El rol '{rol}' no tiene permisos para registrar en '{cod_depto}'.")

        nodo = self.obtener_nodo_por_depto(cod_depto)
        repo = self._repo_regional(nodo)

        existente = repo.buscar_paciente_por_ci(ci)
        if existente:
            raise ValueError(f"Ya existe un paciente registrado con CI {ci} en {nodo}.")

        ci_hash = calcular_ci_hash(ci)
        try:
            idx_existente = self.repo_central.buscar_indice_por_ci_hash(ci_hash)
        except ErrorConexionNodo:
            idx_existente = None

        if idx_existente:
            raise ValueError(
                f"El CI {ci} ya está registrado en el nodo {idx_existente['nodo_origen']} "
                f"({idx_existente['cod_depto']}). Puedes vacunarlo directamente en T1 como ciudadano viajero."
            )

        id_paciente = str(uuid.uuid4())
        payload = {
            "id_paciente": id_paciente,
            "cod_depto": cod_depto,
            "ci": ci,
            "nombre": nombre,
            "apellidos": apellidos,
            "fecha_nac": fecha_nac,
            "sexo": sexo,
            "telefono": telefono,
            "direccion": direccion,
        }
        repo.insertar_paciente(payload)

        indice_ok = True
        aviso_indice = None
        try:
            self.repo_central.guardar_paciente_e_indice_atomico(
                ci_hash=ci_hash,
                id_paciente=id_paciente,
                cod_depto=cod_depto,
                nodo_origen=nodo,
                fecha_nac=fecha_nac,
                sexo=sexo,
            )
        except ErrorConexionNodo as exc:
            indice_ok = False
            aviso_indice = (
                f"Paciente guardado en {nodo}, pero 01N Central no respondió ({resumir_error_conexion(exc.causa)}). "
                "Se sincronizará automáticamente en el próximo ciclo."
            )

        ms = (perf_counter() - inicio) * 1000
        self.monitor.registrar_metrica("T2 Registrar Paciente", "REGIONAL", nodo, ms, "OK")
        return {
            "id_paciente": id_paciente,
            "nodo": nodo,
            "cod_depto": cod_depto,
            "ci": ci,
            "indice_actualizado": indice_ok,
            "advertencia": aviso_indice,
            "tiempo_ms": round(ms, 2),
        }

    def registrar_dosis(self, datos: dict[str, Any], rol: str) -> dict[str, Any]:
        """Transacción T1: valida lote_operativo, soporta viajeros y desvía a cola solo por error de red."""
        inicio = perf_counter()
        ci = datos.get("ci", "").strip()
        cod_depto = datos.get("cod_depto", "").strip().upper()
        nro_lote = datos.get("nro_lote", "").strip()
        estado = datos.get("estado", "APLICADA").strip().upper() or "APLICADA"

        try:
            id_vacuna = int(datos.get("id_vacuna", 0))
            nro_dosis = int(datos.get("nro_dosis", 0))
            id_centro = int(datos.get("id_centro", 0))
        except (TypeError, ValueError) as exc:
            raise ValueError("Vacuna, número de dosis y centro de salud deben ser numéricos.") from exc

        if not all([ci, cod_depto, nro_lote, id_vacuna > 0, nro_dosis > 0, id_centro > 0]):
            raise ValueError("Completa todos los datos obligatorios de la dosis.")
        if cod_depto not in ServicioAutenticacion.deptos_permitidos(rol):
            raise ValueError(f"El rol '{rol}' no tiene permisos para operar en '{cod_depto}'.")

        nodo = self.obtener_nodo_por_depto(cod_depto)
        repo = self._repo_regional(nodo)
        ahora = ahora_bolivia()

        nodo_caido = False
        error_red_regional: str | None = None

        # 1. Validar lote contra el fragmento vertical lote_operativo (regional o respaldo 01N si cayó)
        lote_info: dict[str, Any] | None = None
        try:
            lote_info = repo.obtener_lote_operativo(nro_lote)
        except ErrorConexionNodo as exc:
            nodo_caido = True
            error_red_regional = exc.causa
            lote_info = self.repo_central.obtener_lote_operativo(nro_lote)

        self._validar_lote_operativo(lote_info, nro_lote, id_vacuna, ahora.date())

        # 2. Resolver id_paciente (local en nodo vacunador, o viajero / respaldo vía 01N.indice_paciente)
        id_paciente: str | None = None
        es_viajero = False
        nodo_origen_paciente = nodo

        if not nodo_caido:
            try:
                paciente = repo.buscar_paciente_por_ci(ci)
                if paciente:
                    id_paciente = paciente["id_paciente"]
            except ErrorConexionNodo as exc:
                nodo_caido = True
                error_red_regional = exc.causa

        if id_paciente is None:
            try:
                idx = self.repo_central.buscar_indice_por_ci_hash(calcular_ci_hash(ci))
            except ErrorConexionNodo as exc:
                if not nodo_caido:
                    raise ValueError(
                        f"El CI {ci} no figura en {nodo} y 01N Central no respondió para verificar "
                        f"si es ciudadano viajero ({resumir_error_conexion(exc.causa)})."
                    ) from exc
                raise

            if not idx:
                if nodo_caido:
                    raise ValueError(
                        f"Nodo {nodo} caído y el CI {ci} no figura en el índice de 01N Central."
                    )
                raise ValueError(
                    f"No existe un ciudadano con CI {ci} en {nodo} ni en el índice nacional 01N. "
                    "Regístralo primero (T2)."
                )
            id_paciente = idx["id_paciente"]
            nodo_origen_paciente = idx["nodo_origen"]
            es_viajero = nodo_origen_paciente != nodo

        id_dosis = str(uuid.uuid4())
        payload_dosis = {
            "id_dosis": id_dosis,
            "id_paciente": id_paciente,
            "id_vacuna": id_vacuna,
            "nro_dosis": nro_dosis,
            "nro_lote": nro_lote,
            "cod_depto": cod_depto,
            "id_centro": id_centro,
            "fecha_aplicacion": ahora,
            "estado": estado,
        }

        # 3. Intentar inserción directa en nodo regional (solo ErrorConexionNodo activa contingencia)
        if not nodo_caido:
            try:
                repo.insertar_dosis(payload_dosis, ya_sincronizada=False)
                ms = (perf_counter() - inicio) * 1000
                modo_met = "REGIONAL_VIAJERO" if es_viajero else "REGIONAL"
                self.monitor.registrar_metrica("T1 Registrar Dosis", modo_met, nodo, ms, "OK")
                nota_viajero = (
                    f" Ciudadano viajero (origen {nodo_origen_paciente}) vacunado localmente en {nodo}."
                    if es_viajero
                    else ""
                )
                return {
                    "modo": "REGIONAL",
                    "nodo": nodo,
                    "es_viajero": es_viajero,
                    "nodo_origen_paciente": nodo_origen_paciente,
                    "id_dosis": id_dosis,
                    "id_paciente": id_paciente,
                    "fecha_aplicacion": ahora.strftime("%Y-%m-%d %H:%M:%S"),
                    "mensaje": (
                        f"Dosis registrada con ACID en nodo regional {nodo}.{nota_viajero} "
                        "Pendiente réplica asíncrona a 01N."
                    ),
                    "tiempo_ms": round(ms, 2),
                }
            except ErrorConexionNodo as exc:
                error_red_regional = exc.causa

        # 4. Failover por error de conexión: insertar en 01N.cola_contingencia con UUID único
        payload_cola = {
            **payload_dosis,
            "id_evento": str(uuid.uuid4()),
            "fecha_registro": ahora,
        }
        self.repo_central.insertar_cola_contingencia(payload_cola)
        ms = (perf_counter() - inicio) * 1000
        self.monitor.registrar_metrica("T1 Registrar Dosis", "CONTINGENCIA", "01N", ms, "CONTINGENCIA")
        return {
            "modo": "CONTINGENCIA",
            "nodo": "01N",
            "nodo_destino": nodo,
            "es_viajero": es_viajero,
            "nodo_origen_paciente": nodo_origen_paciente,
            "id_dosis": id_dosis,
            "id_evento": payload_cola["id_evento"],
            "id_paciente": id_paciente,
            "fecha_aplicacion": ahora.strftime("%Y-%m-%d %H:%M:%S"),
            "mensaje": (
                f"Nodo regional {nodo} inaccesible ({resumir_error_conexion(error_red_regional)}). "
                "Dosis guardada en cola_contingencia de 01N Central para conciliación idempotente."
            ),
            "tiempo_ms": round(ms, 2),
        }

    def obtener_datos_propios_regional(self, rol: str) -> dict[str, Any]:
        """Lista pacientes, dosis, lotes operativos y centros almacenados físicamente en el nodo regional."""
        nodo = "02N" if rol == "oriente" else "03N"
        motor = "PostgreSQL (Oriente)" if nodo == "02N" else "SQL Server (Occidente)"
        repo = self._repo_regional(nodo)
        inicio = perf_counter()

        try:
            pacientes = repo.listar_pacientes(limite=100)
            dosis = repo.listar_dosis_recientes(limite=100)
            centros = repo.listar_centros_salud()
            vacunas = repo.listar_vacunas()
            lotes = repo.listar_lotes_operativos()
            ms = round((perf_counter() - inicio) * 1000, 2)
            pendientes_pac = sum(1 for p in pacientes if not p.get("sync_01n"))
            pendientes_dosis = sum(1 for d in dosis if not d.get("sync_01n"))
            return {
                "online": True,
                "nodo": nodo,
                "motor": motor,
                "tiempo_ms": ms,
                "error": None,
                "pacientes": pacientes,
                "dosis": dosis,
                "centros": centros,
                "vacunas": vacunas,
                "lotes": lotes,
                "resumen": {
                    "total_pacientes": len(pacientes),
                    "total_dosis": len(dosis),
                    "total_centros": len(centros),
                    "total_lotes": len(lotes),
                    "pendientes_sync": pendientes_pac + pendientes_dosis,
                },
            }
        except ErrorConexionNodo as exc:
            ms = round((perf_counter() - inicio) * 1000, 2)
            return {
                "online": False,
                "nodo": nodo,
                "motor": motor,
                "tiempo_ms": ms,
                "error": resumir_error_conexion(exc.causa),
                "error_detalle": exc.causa,
                "pacientes": [],
                "dosis": [],
                "centros": [],
                "vacunas": [],
                "lotes": [],
                "resumen": {
                    "total_pacientes": 0,
                    "total_dosis": 0,
                    "total_centros": 0,
                    "total_lotes": 0,
                    "pendientes_sync": 0,
                },
            }
