"""Servicio de analítica nacional (A1, A2, A3 híbrida) y catálogo vertical de vacunas."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from time import perf_counter
from typing import Any

from aplicacion.configuracion import NOMBRES_DEPTOS
from aplicacion.datos.conexiones import ErrorConexionNodo
from aplicacion.datos.repositorio_central import RepositorioCentral
from aplicacion.datos.repositorio_occidente import RepositorioOccidente
from aplicacion.datos.repositorio_oriente import RepositorioOriente
from aplicacion.negocio.servicio_monitor import ServicioMonitor, resumir_error_conexion


class ServicioAnalitica:
    """Resuelve consultas nacionales sobre 01N Central y rastreo distribuido A3."""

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
        vacunas = self.repo_central.listar_vacunas_operativas()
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

    def rastrear_lote(self, nro_lote: str) -> dict[str, Any]:
        """Consulta A3 Híbrida: intenta Linked Server (OPENQUERY) en 01N; respalda con Flask paralelo."""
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

            with ThreadPoolExecutor(max_workers=2) as pool:
                fut_02n = pool.submit(_consultar_oriente)
                fut_03n = pool.submit(_consultar_occidente)

                try:
                    filas.extend(fut_02n.result())
                except ErrorConexionNodo as err_02:
                    advertencias.append(f"02N Oriente sin respuesta: {resumir_error_conexion(err_02.causa)}")

                try:
                    filas.extend(fut_03n.result())
                except ErrorConexionNodo as err_03:
                    advertencias.append(f"03N Occidente sin respuesta: {resumir_error_conexion(err_03.causa)}")

        # Enriquecer con el fragmento vertical exclusivo vacuna_regulatoria en 01N
        ids_vacuna = sorted({int(f["id_vacuna"]) for f in filas})
        if ids_vacuna:
            try:
                reg_map = self.repo_central.obtener_vacunas_regulatorias_por_ids(ids_vacuna)
                for f in filas:
                    info_vac = reg_map.get(int(f["id_vacuna"]))
                    if info_vac:
                        f["vacuna_nombre"] = info_vac["nombre"]
                        f["fabricante"] = info_vac["fabricante"]
                        f["temp_conservacion"] = info_vac["temp_conservacion"]
                        f["registro_sanitario"] = info_vac["registro_sanitario"]
            except ErrorConexionNodo as exc:
                advertencias.append(
                    f"No se pudo enriquecer con vacuna_regulatoria en 01N: {resumir_error_conexion(exc.causa)}"
                )

        ms = (perf_counter() - inicio) * 1000
        self.monitor.registrar_metrica("A3 Rastreo de Lote", modo, "01N+02N+03N", ms, "OK")
        return {
            "nro_lote": lote,
            "modo": modo,
            "filas": filas,
            "advertencias": advertencias,
            "tiempo_ms": round(ms, 2),
        }

    def obtener_catalogo_vacunas(self) -> list[dict[str, Any]]:
        """Retorna el catálogo vertical reconstruido (vacuna_operativa ⋈ vacuna_regulatoria)."""
        return self.repo_central.listar_vacunas_completas()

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
