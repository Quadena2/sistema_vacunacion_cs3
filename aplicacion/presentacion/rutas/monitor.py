"""Rutas del Panel de Estado de los 3 Nodos, métricas y sincronización manual/automática."""

from __future__ import annotations

from flask import Blueprint, current_app, flash, jsonify, redirect, render_template, request, url_for

from aplicacion.negocio.servicio_autenticacion import requerir_rol

bp_monitor = Blueprint("monitor", __name__, url_prefix="/monitor")


@bp_monitor.route("")
@requerir_rol("oriente", "occidente", "minsalud")
def panel():
    servicios = current_app.extensions["servicios"]
    estado = servicios["monitor"].obtener_estado_completo()
    worker = servicios["sincronizacion"].obtener_estado_worker()
    return render_template("monitor.html", estado=estado, worker=worker)


@bp_monitor.route("/api/estado")
@requerir_rol("oriente", "occidente", "minsalud")
def api_estado():
    servicios = current_app.extensions["servicios"]
    estado = servicios["monitor"].obtener_estado_completo()
    estado["worker"] = servicios["sincronizacion"].obtener_estado_worker()
    return jsonify(estado)


@bp_monitor.route("/sincronizar", methods=["POST"])
@requerir_rol("oriente", "occidente", "minsalud")
def sincronizar_manual():
    servicio_sync = current_app.extensions["servicios"]["sincronizacion"]
    resumen = servicio_sync.sincronizar_todo(origen="MANUAL")
    if resumen["errores"]:
        flash(
            f"Sincronización parcial ({resumen['tiempo_ms']} ms): "
            f"{resumen.get('lotes_replicados', 0)} lotes op, "
            f"{resumen['pacientes_replicados']} pac, {resumen['dosis_replicadas']} dosis, "
            f"{resumen['cola_conciliada']} conciliadas. Avisos: {' | '.join(resumen['errores'])}",
            "warning",
        )
    else:
        flash(
            f"Sincronización completa ({resumen['tiempo_ms']} ms): "
            f"{resumen.get('lotes_replicados', 0)} lotes operativos, "
            f"{resumen['pacientes_replicados']} pacientes y {resumen['dosis_replicadas']} dosis replicadas; "
            f"{resumen['cola_conciliada']} registros conciliados desde cola_contingencia.",
            "success",
        )
    return redirect(url_for("monitor.panel"))


@bp_monitor.route("/modo-automatico", methods=["POST"])
@requerir_rol("oriente", "occidente", "minsalud")
def alternar_modo_automatico():
    servicio_sync = current_app.extensions["servicios"]["sincronizacion"]
    accion = request.form.get("accion", "")
    if accion == "activar":
        servicio_sync.activar_automatico()
        flash("Worker automático ACTIVADO en segundo plano.", "info")
    else:
        servicio_sync.desactivar_automatico()
        flash("Worker automático DESACTIVADO (modo manual activo).", "info")
    return redirect(url_for("monitor.panel"))
