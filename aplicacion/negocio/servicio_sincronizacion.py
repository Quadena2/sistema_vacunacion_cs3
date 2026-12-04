"""Servicio de sincronización asíncrona (02N/03N -> 01N) y conciliación idempotente de cola."""

from __future__ import annotations

import threading
from time import perf_counter
from typing import Any

from aplicacion.configuracion import Configuracion, ahora_bolivia
from aplicacion.datos.conexiones import ErrorConexionNodo, ErrorIntegridadDatos
from aplicacion.datos.repositorio_central import RepositorioCentral
from aplicacion.datos.repositorio_occidente import RepositorioOccidente
from aplicacion.datos.repositorio_oriente import RepositorioOriente
from aplicacion.negocio.servicio_monitor import ServicioMonitor
from aplicacion.negocio.servicio_vacunacion import calcular_ci_hash


class ServicioSincronizacion:
    """Gestiona la replicación asíncrona y conciliación manual o automática (worker ON/OFF)."""

    def __init__(
        self,
        config: Configuracion,
        repo_central: RepositorioCentral,
        repo_oriente: RepositorioOriente,
        repo_occidente: RepositorioOccidente,
        monitor: ServicioMonitor,
    ) -> None:
        self.config = config
        self.repo_central = repo_central
        self.repo_oriente = repo_oriente
        self.repo_occidente = repo_occidente
        self.monitor = monitor

        self._lock_sync = threading.Lock()
        self._evento_detener = threading.Event()
        self._hilo_worker: threading.Thread | None = None
        self._auto_activo: bool = config.AUTO_SYNC_ACTIVO
        self._ultimo_resultado: dict[str, Any] | None = None

        if self._auto_activo:
            self.activar_automatico()

    def _replicar_pacientes_nodo_a_central(
        self, codigo: str, repo_regional: RepositorioOriente | RepositorioOccidente
    ) -> int:
        """Replica paciente_publico e indice_paciente atómicamente en 01N."""
        pacientes = repo_regional.obtener_pacientes_no_sincronizados()
        ids_pac_ok: list[str] = []
        for p in pacientes:
            self.repo_central.guardar_paciente_e_indice_atomico(
                ci_hash=calcular_ci_hash(p["ci"]),
                id_paciente=p["id_paciente"],
                cod_depto=p["cod_depto"],
                nodo_origen=codigo,
                fecha_nac=p["fecha_nac"],
                sexo=p["sexo"],
            )
            ids_pac_ok.append(p["id_paciente"])
        if ids_pac_ok:
            repo_regional.marcar_pacientes_sincronizados(ids_pac_ok)
        return len(ids_pac_ok)

    def _replicar_dosis_nodo_a_central(
        self, repo_regional: RepositorioOriente | RepositorioOccidente
    ) -> int:
        """Replica dosis pendientes hacia 01N.dosis (incluidas dosis de viajeros)."""
        dosis_pendientes = repo_regional.obtener_dosis_no_sincronizadas()
        ids_dosis_ok: list[str] = []
        for d in dosis_pendientes:
            self.repo_central.upsert_dosis(d)
            ids_dosis_ok.append(d["id_dosis"])
        if ids_dosis_ok:
            repo_regional.marcar_dosis_sincronizadas(ids_dosis_ok)
        return len(ids_dosis_ok)

    def sincronizar_todo(self, origen: str = "MANUAL") -> dict[str, Any]:
        """Ejecuta replicación hacia 01N (pacientes primero en ambos nodos, luego dosis) y conciliación."""
        with self._lock_sync:
            inicio = perf_counter()
            resumen: dict[str, Any] = {
                "origen": origen,
                "hora": ahora_bolivia().strftime("%Y-%m-%d %H:%M:%S"),
                "lotes_replicados": 0,
                "pacientes_replicados": 0,
                "dosis_replicadas": 0,
                "cola_conciliada": 0,
                "errores": [],
            }

            nodos_regionales = (("02N", self.repo_oriente), ("03N", self.repo_occidente))

            # 0. Replicar fragmento vertical lote_operativo desde 01N -> 02N/03N
            #    (asegura que nuevos lotes y bloqueos AGEMED existan antes de conciliar dosis)
            try:
                lotes_central = self.repo_central.listar_lotes_operativos()
                for codigo, repo in nodos_regionales:
                    try:
                        for lote in lotes_central:
                            repo.upsert_lote_operativo(
                                {
                                    "nro_lote": lote["nro_lote"],
                                    "id_vacuna": lote["id_vacuna"],
                                    "fecha_vencimiento": str(lote["fecha_vencimiento"])[:10],
                                    "estado_lote": lote["estado_lote"],
                                }
                            )
                        resumen["lotes_replicados"] += len(lotes_central)
                    except ErrorConexionNodo as exc:
                        resumen["errores"].append(f"Réplica lote_operativo 01N -> {codigo} omitida: {exc.causa}")
                    except ErrorIntegridadDatos as exc:
                        resumen["errores"].append(f"Error de integridad replicando lotes hacia {codigo}: {exc.causa}")
            except ErrorConexionNodo as exc:
                resumen["errores"].append(f"01N Central inaccesible para leer lote_operativo: {exc.causa}")

            # 1a. Replicar primero paciente_publico + indice_paciente de AMBOS nodos hacia 01N
            #     (asegura la FK global 01N.dosis -> 01N.paciente_publico incluso para viajeros)
            for codigo, repo in nodos_regionales:
                try:
                    p_cnt = self._replicar_pacientes_nodo_a_central(codigo, repo)
                    resumen["pacientes_replicados"] += p_cnt
                except ErrorConexionNodo as exc:
                    resumen["errores"].append(f"Réplica pacientes {codigo} -> 01N omitida: {exc.causa}")
                except ErrorIntegridadDatos as exc:
                    resumen["errores"].append(f"Error de integridad replicando pacientes {codigo}: {exc.causa}")

            # 1b. Luego replicar dosis de ambos nodos hacia 01N
            for codigo, repo in nodos_regionales:
                try:
                    d_cnt = self._replicar_dosis_nodo_a_central(repo)
                    resumen["dosis_replicadas"] += d_cnt
                except ErrorConexionNodo as exc:
                    resumen["errores"].append(f"Réplica dosis {codigo} -> 01N omitida: {exc.causa}")
                except ErrorIntegridadDatos as exc:
                    resumen["errores"].append(f"Error de integridad replicando dosis {codigo}: {exc.causa}")

            # 2. Conciliación idempotente de 01N.cola_contingencia -> 02N/03N y transacción local en 01N
            try:
                pendientes = self.repo_central.listar_cola_contingencia(solo_pendientes=True)
                for reg in pendientes:
                    es_oriente = reg["cod_depto"] in ("SC", "BE", "PD", "CB")
                    repo_destino = self.repo_oriente if es_oriente else self.repo_occidente
                    codigo_dest = "02N" if es_oriente else "03N"
                    try:
                        # Verificar que exista paciente_publico en 01N antes de consolidar en 01N.dosis
                        if not self.repo_central.obtener_paciente_publico(reg["id_paciente"]):
                            pac_reg = None
                            for r_busq in (repo_destino, self.repo_occidente if es_oriente else self.repo_oriente):
                                try:
                                    pac_reg = r_busq.buscar_paciente_por_id(reg["id_paciente"])
                                    if pac_reg:
                                        break
                                except ErrorConexionNodo:
                                    continue
                            if pac_reg:
                                self.repo_central.upsert_paciente_publico(
                                    id_paciente=pac_reg["id_paciente"],
                                    cod_depto=pac_reg["cod_depto"],
                                    fecha_nac=pac_reg["fecha_nac"],
                                    sexo=pac_reg["sexo"],
                                )

                        datos_dosis = {
                            "id_dosis": reg["id_dosis"],
                            "id_paciente": reg["id_paciente"],
                            "id_vacuna": reg["id_vacuna"],
                            "nro_dosis": reg["nro_dosis"],
                            "nro_lote": reg["nro_lote"],
                            "cod_depto": reg["cod_depto"],
                            "id_centro": reg["id_centro"],
                            "fecha_aplicacion": reg["fecha_aplicacion"],
                            "estado": "APLICADA",
                        }
                        # Paso 1: persistir de forma idempotente en el nodo regional vacunador
                        repo_destino.insertar_dosis(datos_dosis, ya_sincronizada=True)
                        # Paso 2: en UNA sola transacción local en 01N, consolidar dosis y marcar SINCRONIZADO
                        self.repo_central.consolidar_dosis_y_marcar_cola(datos_dosis, reg["id_evento"])
                        resumen["cola_conciliada"] += 1
                    except ErrorConexionNodo as exc:
                        resumen["errores"].append(
                            f"Conciliación {reg['id_dosis']} hacia {codigo_dest} diferida (red): {exc.causa}"
                        )
                    except ErrorIntegridadDatos as exc:
                        resumen["errores"].append(
                            f"Conciliación {reg['id_dosis']} rechazada por integridad ({codigo_dest}): {exc.causa}"
                        )
            except ErrorConexionNodo as exc:
                resumen["errores"].append(f"01N Central inaccesible para leer cola: {exc.causa}")

            ms = (perf_counter() - inicio) * 1000
            resumen["tiempo_ms"] = round(ms, 2)
            self._ultimo_resultado = resumen
            estado_met = "CON_ERRORES" if resumen["errores"] else "OK"
            self.monitor.registrar_metrica(f"Sincronización ({origen})", "ASINCRONA", "01N+02N+03N", ms, estado_met)
            return resumen

    def _bucle_worker(self) -> None:
        while not self._evento_detener.wait(self.config.AUTO_SYNC_INTERVALO_SEG):
            if self._auto_activo:
                self.sincronizar_todo(origen="WORKER_AUTO")

    def activar_automatico(self) -> None:
        self._auto_activo = True
        self._evento_detener.clear()
        if self._hilo_worker is None or not self._hilo_worker.is_alive():
            self._hilo_worker = threading.Thread(
                target=self._bucle_worker, name="worker-sync-vacunacion", daemon=True
            )
            self._hilo_worker.start()

    def desactivar_automatico(self) -> None:
        self._auto_activo = False

    def obtener_estado_worker(self) -> dict[str, Any]:
        return {
            "activo": self._auto_activo,
            "intervalo_seg": self.config.AUTO_SYNC_INTERVALO_SEG,
            "ultimo_resultado": self._ultimo_resultado,
        }
