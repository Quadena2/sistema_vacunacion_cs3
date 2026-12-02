"""Servicio de historial y carnet digital de vacunación (T3 con failover a 01N y QR)."""

from __future__ import annotations

import base64
from io import BytesIO
from time import perf_counter
from typing import Any

import qrcode

from aplicacion.datos.conexiones import ErrorConexionNodo
from aplicacion.datos.repositorio_central import RepositorioCentral
from aplicacion.datos.repositorio_occidente import RepositorioOccidente
from aplicacion.datos.repositorio_oriente import RepositorioOriente
from aplicacion.negocio.servicio_monitor import ServicioMonitor, resumir_error_conexion
from aplicacion.negocio.servicio_vacunacion import calcular_ci_hash


class ServicioCarnet:
    """Construye el historial y carnet digital de vacunación con cálculo automático de esquema."""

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
    def _generar_qr_base64(texto: str) -> str:
        img = qrcode.make(texto)
        buffer = BytesIO()
        img.save(buffer, format="PNG")
        return base64.b64encode(buffer.getvalue()).decode("ascii")

    @staticmethod
    def _resumir_esquemas(dosis_lista: list[dict[str, Any]]) -> list[dict[str, Any]]:
        agrupado: dict[int, dict[str, Any]] = {}
        for d in dosis_lista:
            vid = int(d["id_vacuna"])
            if vid not in agrupado:
                agrupado[vid] = {
                    "id_vacuna": vid,
                    "vacuna_nombre": d["vacuna_nombre"],
                    "enfermedad": d["enfermedad"],
                    "dosis_esquema": int(d["dosis_esquema"]),
                    "aplicadas": 0,
                }
            agrupado[vid]["aplicadas"] += 1

        resumen: list[dict[str, Any]] = []
        for item in agrupado.values():
            faltantes = max(0, item["dosis_esquema"] - item["aplicadas"])
            item["faltantes"] = faltantes
            item["estado_esquema"] = "ESQUEMA COMPLETO" if faltantes == 0 else "ESQUEMA INCOMPLETO"
            resumen.append(item)
        return resumen

    def _nodos_candidatos(self, indice: dict[str, Any] | None, rol: str) -> list[str]:
        if indice and indice.get("nodo_origen") in ("02N", "03N"):
            otro = "03N" if indice["nodo_origen"] == "02N" else "02N"
            return [indice["nodo_origen"], otro]
        if rol == "oriente":
            return ["02N"]
        if rol == "occidente":
            return ["03N"]
        return ["02N", "03N"]

    def consultar_carnet_por_ci(self, ci: str, rol: str) -> dict[str, Any]:
        """Consulta historial T3 en nodo regional y conmuta a 01N Central ante caída."""
        inicio = perf_counter()
        ci_limpio = ci.strip()
        if not ci_limpio:
            raise ValueError("Ingresa un número de CI para consultar el carnet.")

        ci_hash = calcular_ci_hash(ci_limpio)
        indice: dict[str, Any] | None = None
        central_online = True
        try:
            indice = self.repo_central.buscar_indice_por_ci_hash(ci_hash)
        except ErrorConexionNodo:
            central_online = False

        candidatos = self._nodos_candidatos(indice, rol)
        errores_regionales: dict[str, str] = {}

        # 1. Intentar lectura completa (con PII) desde nodo regional
        for codigo in candidatos:
            repo = self.repo_oriente if codigo == "02N" else self.repo_occidente
            try:
                paciente = repo.buscar_paciente_por_ci(ci_limpio)
                if paciente:
                    dosis = repo.obtener_dosis_por_paciente(paciente["id_paciente"])
                    pendientes_cola: list[dict[str, Any]] = []
                    if central_online:
                        try:
                            pendientes_cola = (
                                self.repo_central.obtener_dosis_contingencia_pendientes_paciente(
                                    paciente["id_paciente"]
                                )
                            )
                        except ErrorConexionNodo:
                            pendientes_cola = []

                    todas_dosis = dosis + pendientes_cola
                    esquemas = self._resumir_esquemas(todas_dosis)
                    qr_texto = (
                        f"CARNET-VAC-BOL|ID:{paciente['id_paciente']}|CI:{paciente['ci']}|"
                        f"DEPTO:{paciente['cod_depto']}|DOSIS:{len(todas_dosis)}|FUENTE:{codigo}"
                    )
                    ms = (perf_counter() - inicio) * 1000
                    self.monitor.registrar_metrica("T3 Carnet Vacunación", "REGIONAL", codigo, ms, "OK")
                    return {
                        "modo": "REGIONAL",
                        "nodo_fuente": f"{codigo} ({'PostgreSQL' if codigo == '02N' else 'SQL Server'})",
                        "con_pii": True,
                        "paciente": paciente,
                        "dosis": todas_dosis,
                        "esquemas": esquemas,
                        "qr_base64": self._generar_qr_base64(qr_texto),
                        "advertencia": None,
                        "tiempo_ms": round(ms, 2),
                    }
            except ErrorConexionNodo as exc:
                errores_regionales[codigo] = exc.causa

        # 2. Failover a 01N Central si el nodo regional correspondiente cayó
        if indice and errores_regionales:
            try:
                pac_pub = self.repo_central.obtener_paciente_publico(indice["id_paciente"])
                if pac_pub:
                    dosis_central = self.repo_central.obtener_dosis_por_paciente(indice["id_paciente"])
                    dosis_cola = self.repo_central.obtener_dosis_contingencia_pendientes_paciente(
                        indice["id_paciente"]
                    )
                    todas_dosis = dosis_central + dosis_cola
                    esquemas = self._resumir_esquemas(todas_dosis)
                    qr_texto = (
                        f"CARNET-RESPALDO-01N|ID:{pac_pub['id_paciente']}|"
                        f"DEPTO:{pac_pub['cod_depto']}|DOSIS:{len(todas_dosis)}"
                    )
                    ms = (perf_counter() - inicio) * 1000
                    self.monitor.registrar_metrica(
                        "T3 Carnet Vacunación", "RESPALDO_01N", "01N", ms, "FAILOVER"
                    )
                    return {
                        "modo": "RESPALDO_01N",
                        "nodo_fuente": "01N Central (SQL Server - Réplica consolidada)",
                        "con_pii": False,
                        "paciente": {
                            **pac_pub,
                            "ci": f"{ci_limpio} (verificado vía hash)",
                            "nombre": "[Protegido en nodo regional caído]",
                            "apellidos": "",
                            "telefono": "—",
                            "direccion": "—",
                        },
                        "dosis": todas_dosis,
                        "esquemas": esquemas,
                        "qr_base64": self._generar_qr_base64(qr_texto),
                        "advertencia": (
                            f"El nodo regional {indice['nodo_origen']} no responde. "
                            "Mostrando carnet en modo respaldo desde 01N Central sin exponer identidad privada (PII)."
                        ),
                        "tiempo_ms": round(ms, 2),
                    }
            except ErrorConexionNodo as exc:
                errores_regionales["01N"] = exc.causa

        if errores_regionales:
            detalle = "; ".join(
                f"{k}: {resumir_error_conexion(v)}" for k, v in errores_regionales.items()
            )
            raise ValueError(f"No se pudo consultar el historial ({detalle}).")

        raise ValueError(f"No se encontró ningún ciudadano registrado con CI {ci_limpio}.")
