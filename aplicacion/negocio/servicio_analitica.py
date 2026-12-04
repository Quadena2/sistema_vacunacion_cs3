"""Servicio de analítica nacional (A1, A2, A3 híbrida) y catálogo vertical de Lote_Vacuna."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import date
import re
from time import perf_counter
from typing import Any

from aplicacion.configuracion import NOMBRES_DEPTOS
from aplicacion.datos.conexiones import ErrorConexionNodo
from aplicacion.datos.repositorio_central import RepositorioCentral
from aplicacion.datos.repositorio_occidente import RepositorioOccidente
from aplicacion.datos.repositorio_oriente import RepositorioOriente
from aplicacion.negocio.servicio_monitor import ServicioMonitor, resumir_error_conexion

_PATRON_LOTE_NUEVO = re.compile(r"^[A-Za-z0-9._-]{3,50}$")


class ServicioAnalitica:
    """Resuelve consultas nacionales sobre 01N Central, rastreo distribuido A3 y Lote_Vacuna vertical."""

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

    def obtener_filtros_catalogo(self) -> dict[str, Any]:
        departamentos = [{"cod_depto": k, "nombre": v} for k, v in NOMBRES_DEPTOS.items()]
        vacunas = self.repo_central.listar_vacunas()
        return {"departamentos": departamentos, "vacunas": vacunas}

    def obtener_cobertura(
        self, cod_depto: str | None = None, id_vacuna: int | None = None
    ) -> dict[str, Any]:
        """Consulta analítica A1 sobre la réplica consolidada en 01N."""
        inicio = perf_counter()
        filas = self.repo_central.obtener_cobertura_vacunacion(
            cod_depto=cod_depto or None,
            id_vacuna=id_vacuna or None,
        )
        total_dosis = sum(int(f["total_dosis_aplicadas"]) for f in filas)
        total_personas = sum(int(f["personas_vacunadas"]) for f in filas)
        total_completados = sum(int(f["esquemas_completados"]) for f in filas)
        ms = (perf_counter() - inicio) * 1000
        self.monitor.registrar_metrica("A1 Cobertura Nacional", "REPLICA_01N", "01N", ms, "OK")
        return {
            "filas": filas,
            "resumen": {
                "total_dosis": total_dosis,
                "total_personas": total_personas,
                "total_completados": total_completados,
            },
            "tiempo_ms": round(ms, 2),
        }

    def obtener_esquemas_incompletos(
        self, cod_depto: str | None = None, incluir_contacto: bool = False
    ) -> dict[str, Any]:
        """Consulta analítica A2 en 01N con enriquecimiento opcional de contacto desde 02N/03N."""
        inicio = perf_counter()
        filas = self.repo_central.obtener_esquemas_incompletos(cod_depto=cod_depto or None)
        advertencias: list[str] = []

        if incluir_contacto and filas:
            ids_oriente = [f["id_paciente"] for f in filas if f["cod_depto"] in ("SC", "BE", "PD", "CB")]
            ids_occidente = [f["id_paciente"] for f in filas if f["cod_depto"] in ("LP", "OR", "PT", "CH", "TJ")]
            contactos: dict[str, dict[str, Any]] = {}

            if ids_oriente:
                try:
                    contactos.update(self.repo_oriente.obtener_contactos_por_ids(ids_oriente))
                except ErrorConexionNodo as exc:
                    advertencias.append(f"02N Oriente inaccesible para contacto: {resumir_error_conexion(exc.causa)}")

            if ids_occidente:
                try:
                    contactos.update(self.repo_occidente.obtener_contactos_por_ids(ids_occidente))
                except ErrorConexionNodo as exc:
                    advertencias.append(f"03N Occidente inaccesible para contacto: {resumir_error_conexion(exc.causa)}")

            for f in filas:
                c = contactos.get(f["id_paciente"])
                if c:
                    f["contacto_nombre"] = f"{c['nombre']} {c['apellidos']}"
                    f["contacto_ci"] = c["ci"]
                    f["contacto_telefono"] = c.get("telefono") or "—"
                else:
                    f["contacto_nombre"] = "Sin acceso regional"
                    f["contacto_ci"] = "—"
                    f["contacto_telefono"] = "—"

        ms = (perf_counter() - inicio) * 1000
        modo = "01N+REGIONAL" if incluir_contacto else "REPLICA_01N"
        self.monitor.registrar_metrica("A2 Esquemas Incompletos", modo, "01N", ms, "OK")
        return {
            "filas": filas,
            "incluir_contacto": incluir_contacto,
            "advertencias": advertencias,
            "tiempo_ms": round(ms, 2),
        }

    def _resolver_contactos_viajeros_y_cola(
        self, filas: list[dict[str, Any]], advertencias: list[str]
    ) -> None:
        """Resuelve PII de filas sin contacto local (viajeros o cola_contingencia) vía indice_paciente."""
        ids_sin_pii = sorted({str(f["id_paciente"]) for f in filas if not f.get("ci")})
        if not ids_sin_pii:
            return

        indices: dict[str, dict[str, Any]] = {}
        try:
            indices = self.repo_central.obtener_indices_por_ids(ids_sin_pii)
        except ErrorConexionNodo as exc:
            advertencias.append(
                f"No se pudo consultar 01N.indice_paciente para viajeros/cola: {resumir_error_conexion(exc.causa)}"
            )
            return

        ids_02n = [pid for pid, info in indices.items() if info.get("nodo_origen") == "02N"]
        ids_03n = [pid for pid, info in indices.items() if info.get("nodo_origen") == "03N"]
        contactos: dict[str, dict[str, Any]] = {}

        if ids_02n:
            try:
                contactos.update(self.repo_oriente.obtener_contactos_por_ids(ids_02n))
            except ErrorConexionNodo as exc:
                advertencias.append(
                    f"02N Oriente inaccesible para resolver PII de viajeros/contingencia: {resumir_error_conexion(exc.causa)}"
                )

        if ids_03n:
            try:
                contactos.update(self.repo_occidente.obtener_contactos_por_ids(ids_03n))
            except ErrorConexionNodo as exc:
                advertencias.append(
                    f"03N Occidente inaccesible para resolver PII de viajeros/contingencia: {resumir_error_conexion(exc.causa)}"
                )

        for f in filas:
            if not f.get("ci"):
                pid = str(f["id_paciente"])
                contacto = contactos.get(pid)
                idx = indices.get(pid)
                if contacto:
                    f["ci"] = contacto["ci"]
                    f["nombre"] = contacto["nombre"]
                    f["apellidos"] = contacto["apellidos"]
                    f["telefono"] = contacto.get("telefono")
                    if idx and "Contingencia" not in str(f.get("nodo_fuente", "")):
                        f["es_viajero"] = True
                        f["nodo_fuente"] = f"{f['nodo_fuente']} · Viajero ({idx['nodo_origen']})"
                else:
                    nodo_orig = idx["nodo_origen"] if idx else "regional"
                    f["ci"] = f"UUID {pid[:8]}…"
                    f["nombre"] = f"[PII en nodo {nodo_orig} caído]"
                    f["apellidos"] = ""
                    f["telefono"] = "—"

    def rastrear_lote(self, nro_lote: str) -> dict[str, Any]:
        """Consulta A3 Híbrida: Linked Server/OPENQUERY o Flask paralelo + cola_contingencia + lote_regulatorio."""
        lote = nro_lote.strip()
        if not lote:
            raise ValueError("Ingresa un número de lote para rastrear (ej. LOT-2026-X).")

        inicio = perf_counter()
        advertencias: list[str] = []
        filas: list[dict[str, Any]] = []
        modo = "LINKED_SERVER_OPENQUERY"

        try:
            filas = self.repo_central.rastrear_lote_linked_server(lote)
        except (ErrorConexionNodo, ValueError) as exc:
            modo = "RESPALDO_FLASK_PARALELO"
            motivo = resumir_error_conexion(exc.causa) if isinstance(exc, ErrorConexionNodo) else str(exc)
            advertencias.append(
                f"Linked Server/OPENQUERY no disponible ({motivo}). Se ejecutó consulta distribuida en paralelo desde Flask."
            )

            def _consultar_oriente() -> list[dict[str, Any]]:
                return self.repo_oriente.rastrear_lote_local(lote)

            def _consultar_occidente() -> list[dict[str, Any]]:
                return self.repo_occidente.rastrear_lote_local(lote)

            def _consultar_cola() -> list[dict[str, Any]]:
                return self.repo_central.obtener_dosis_contingencia_por_lote(lote)

            with ThreadPoolExecutor(max_workers=3) as pool:
                fut_02n = pool.submit(_consultar_oriente)
                fut_03n = pool.submit(_consultar_occidente)
                fut_cola = pool.submit(_consultar_cola)

                try:
                    filas.extend(fut_02n.result())
                except ErrorConexionNodo as err_02:
                    advertencias.append(f"02N Oriente sin respuesta: {resumir_error_conexion(err_02.causa)}")

                try:
                    filas.extend(fut_03n.result())
                except ErrorConexionNodo as err_03:
                    advertencias.append(f"03N Occidente sin respuesta: {resumir_error_conexion(err_03.causa)}")

                try:
                    filas.extend(fut_cola.result())
                except ErrorConexionNodo as err_01:
                    advertencias.append(f"01N Cola contingencia sin respuesta: {resumir_error_conexion(err_01.causa)}")

        # Resolver PII faltante de viajeros interregionales y dosis pendientes en cola_contingencia
        self._resolver_contactos_viajeros_y_cola(filas, advertencias)

        # Enriquecer con el fragmento vertical exclusivo lote_regulatorio en 01N Central
        lote_info: dict[str, Any] | None = None
        codigos_lote = sorted({str(f.get("nro_lote") or lote) for f in filas} | {lote})
        try:
            reg_map = self.repo_central.obtener_lotes_regulatorios_por_codigos(codigos_lote)
            lote_info = reg_map.get(lote)
            for f in filas:
                info = reg_map.get(str(f.get("nro_lote") or lote))
                if info:
                    f["vacuna_nombre"] = f.get("vacuna_nombre") or info["vacuna_nombre"]
                    f["fabricante"] = f.get("fabricante") or info["fabricante"]
                    f["temp_conservacion"] = f.get("temp_conservacion") or info["temp_conservacion"]
                    f["registro_sanitario"] = f.get("registro_sanitario") or info["registro_sanitario"]
                    f["proveedor"] = f.get("proveedor") or info["proveedor"]
                    f["nro_contrato"] = f.get("nro_contrato") or info["nro_contrato"]
                    f["dictamen_calidad"] = f.get("dictamen_calidad") or info["dictamen_calidad"]
        except ErrorConexionNodo as exc:
            advertencias.append(
                f"No se pudo enriquecer con lote_regulatorio en 01N: {resumir_error_conexion(exc.causa)}"
            )

        ms = (perf_counter() - inicio) * 1000
        self.monitor.registrar_metrica("A3 Rastreo de Lote", modo, "01N+02N+03N", ms, "OK")
        return {
            "nro_lote": lote,
            "modo": modo,
            "lote_info": lote_info,
            "filas": filas,
            "advertencias": advertencias,
            "tiempo_ms": round(ms, 2),
        }

    def obtener_catalogo_lotes(self) -> list[dict[str, Any]]:
        """Retorna el catálogo vertical reconstruido (lote_operativo ⋈ lote_regulatorio)."""
        return self.repo_central.listar_lotes_completos()

    def _replicar_lote_operativo_a_regiones(
        self, payload_operativo: dict[str, Any]
    ) -> tuple[list[str], list[str]]:
        """Replica solo las 4 columnas de lote_operativo a 02N y 03N sin exponer lote_regulatorio."""
        replicados: list[str] = []
        advertencias: list[str] = []
        for codigo, repo in (("02N", self.repo_oriente), ("03N", self.repo_occidente)):
            try:
                repo.upsert_lote_operativo(payload_operativo)
                replicados.append(codigo)
            except ErrorConexionNodo as exc:
                advertencias.append(
                    f"Lote guardado en 01N, pero {codigo} no respondió ({resumir_error_conexion(exc.causa)}). "
                    "Se replicará en la próxima sincronización."
                )
        return replicados, advertencias

    def registrar_lote_vertical(self, datos: dict[str, Any]) -> dict[str, Any]:
        """Registra lote_operativo + lote_regulatorio en 01N y replica solo lote_operativo a 02N/03N."""
        inicio = perf_counter()
        nro_lote = datos.get("nro_lote", "").strip().upper()
        fecha_vencimiento = datos.get("fecha_vencimiento", "").strip()
        estado_lote = (datos.get("estado_lote", "ACTIVO").strip().upper() or "ACTIVO")
        fabricante = datos.get("fabricante", "").strip()
        temp_conservacion = datos.get("temp_conservacion", "").strip()
        registro_sanitario = datos.get("registro_sanitario", "").strip()
        proveedor = datos.get("proveedor", "").strip()
        nro_contrato = datos.get("nro_contrato", "").strip()
        dictamen_calidad = datos.get("dictamen_calidad", "").strip()

        try:
            id_vacuna = int(datos.get("id_vacuna", 0))
            costo_unitario_usd = float(datos.get("costo_unitario_usd", -1))
        except (TypeError, ValueError) as exc:
            raise ValueError("La vacuna y el costo unitario USD deben ser numéricos.") from exc

        if not _PATRON_LOTE_NUEVO.match(nro_lote):
            raise ValueError("El número de lote debe tener 3 a 50 caracteres (letras, números, '-', '_' o '.').")
        if id_vacuna <= 0 or costo_unitario_usd < 0:
            raise ValueError("Selecciona una vacuna válida e ingresa un costo unitario mayor o igual a 0.")
        if estado_lote not in ("ACTIVO", "BLOQUEADO", "VENCIDO"):
            raise ValueError("El estado del lote debe ser ACTIVO, BLOQUEADO o VENCIDO.")
        try:
            date.fromisoformat(fecha_vencimiento)
        except ValueError as exc:
            raise ValueError("Ingresa una fecha de vencimiento válida (AAAA-MM-DD).") from exc
        if not all([fabricante, temp_conservacion, registro_sanitario, proveedor, nro_contrato, dictamen_calidad]):
            raise ValueError("Completa todos los campos regulatorios del lote (AGEMED / compras).")

        if self.repo_central.obtener_lote_operativo(nro_lote):
            raise ValueError(f"El lote '{nro_lote}' ya existe registrado en 01N Central.")

        payload_completo = {
            "nro_lote": nro_lote,
            "id_vacuna": id_vacuna,
            "fecha_vencimiento": fecha_vencimiento,
            "estado_lote": estado_lote,
            "fabricante": fabricante,
            "temp_conservacion": temp_conservacion,
            "registro_sanitario": registro_sanitario,
            "proveedor": proveedor,
            "nro_contrato": nro_contrato,
            "costo_unitario_usd": costo_unitario_usd,
            "dictamen_calidad": dictamen_calidad,
        }
        self.repo_central.insertar_lote_completo_atomico(payload_completo)

        # Fragmentación vertical estricta: solo las 4 columnas operativas salen hacia 02N y 03N
        payload_operativo = {
            "nro_lote": nro_lote,
            "id_vacuna": id_vacuna,
            "fecha_vencimiento": fecha_vencimiento,
            "estado_lote": estado_lote,
        }
        replicados, advertencias = self._replicar_lote_operativo_a_regiones(payload_operativo)

        ms = (perf_counter() - inicio) * 1000
        self.monitor.registrar_metrica("Registrar Lote (Vertical)", "VERTICAL_01N", "01N+02N+03N", ms, "OK")
        return {
            "nro_lote": nro_lote,
            "estado_lote": estado_lote,
            "replicados": replicados,
            "advertencias": advertencias,
            "tiempo_ms": round(ms, 2),
        }

    def cambiar_estado_lote(self, nro_lote: str, nuevo_estado: str) -> dict[str, Any]:
        """Bloquea o activa un lote en 01N y propaga solo el estado operativo a 02N y 03N."""
        inicio = perf_counter()
        lote = nro_lote.strip()
        estado = nuevo_estado.strip().upper()
        if estado not in ("ACTIVO", "BLOQUEADO"):
            raise ValueError("El estado objetivo debe ser ACTIVO o BLOQUEADO.")

        actual = self.repo_central.obtener_lote_operativo(lote)
        if not actual:
            raise ValueError(f"No existe el lote '{lote}' en 01N Central.")

        dictamen = (
            "BLOQUEADO preventivamente por AGEMED desde 01N Central"
            if estado == "BLOQUEADO"
            else "Reactivado por AGEMED desde 01N Central"
        )
        self.repo_central.actualizar_estado_lote(lote, estado, dictamen_calidad=dictamen)

        payload_operativo = {
            "nro_lote": lote,
            "id_vacuna": int(actual["id_vacuna"]),
            "fecha_vencimiento": str(actual["fecha_vencimiento"])[:10],
            "estado_lote": estado,
        }
        replicados, advertencias = self._replicar_lote_operativo_a_regiones(payload_operativo)

        ms = (perf_counter() - inicio) * 1000
        self.monitor.registrar_metrica("Cambiar Estado Lote", "VERTICAL_01N", "01N+02N+03N", ms, "OK")
        return {
            "nro_lote": lote,
            "estado_lote": estado,
            "replicados": replicados,
            "advertencias": advertencias,
            "tiempo_ms": round(ms, 2),
        }

    def obtener_datos_propios_central(self) -> dict[str, Any]:
        """Lista los datos propios consolidados en 01N Central (sin PII)."""
        inicio = perf_counter()
        try:
            pacientes_pub = self.repo_central.listar_pacientes_publicos(limite=100)
            indices = self.repo_central.listar_indice_pacientes(limite=100)
            dosis = self.repo_central.listar_dosis_consolidadas(limite=100)
            centros = self.repo_central.listar_centros_salud()
            ms = round((perf_counter() - inicio) * 1000, 2)
            return {
                "online": True,
                "tiempo_ms": ms,
                "error": None,
                "pacientes_publicos": pacientes_pub,
                "indices": indices,
                "dosis": dosis,
                "centros": centros,
                "resumen": {
                    "total_pacientes_pub": len(pacientes_pub),
                    "total_indices": len(indices),
                    "total_dosis": len(dosis),
                    "total_centros": len(centros),
                },
            }
        except ErrorConexionNodo as exc:
            ms = round((perf_counter() - inicio) * 1000, 2)
            return {
                "online": False,
                "tiempo_ms": ms,
                "error": resumir_error_conexion(exc.causa),
                "error_detalle": exc.causa,
                "pacientes_publicos": [],
                "indices": [],
                "dosis": [],
                "centros": [],
                "resumen": {
                    "total_pacientes_pub": 0,
                    "total_indices": 0,
                    "total_dosis": 0,
                    "total_centros": 0,
                },
            }
