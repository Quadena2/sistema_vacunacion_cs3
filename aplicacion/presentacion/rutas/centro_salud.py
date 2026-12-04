"""Rutas operativas de Centros de Salud (T1, T2 y T3 Carnet de Vacunación)."""

from __future__ import annotations

from flask import Blueprint, current_app, flash, render_template, request, session

from aplicacion.datos.conexiones import ErrorConexionNodo, ErrorIntegridadDatos
from aplicacion.negocio.servicio_autenticacion import requerir_rol

bp_centro_salud = Blueprint("centro_salud", __name__, url_prefix="/centro")


@bp_centro_salud.route("")
@requerir_rol("oriente", "occidente")
def panel():
    usuario = session["usuario"]
    servicio_vac = current_app.extensions["servicios"]["vacunacion"]
    catalogos = servicio_vac.obtener_catalogos_operativos(usuario["rol"])
    return render_template("centro_panel.html", catalogos=catalogos)


@bp_centro_salud.route("/paciente", methods=["GET", "POST"])
@requerir_rol("oriente", "occidente")
def registrar_paciente():
    usuario = session["usuario"]
    servicio_vac = current_app.extensions["servicios"]["vacunacion"]
    catalogos = servicio_vac.obtener_catalogos_operativos(usuario["rol"])
    resultado = None

    if request.method == "POST":
        try:
            resultado = servicio_vac.registrar_paciente(request.form, usuario["rol"])
            flash(
                f"Ciudadano registrado en nodo {resultado['nodo']} ({resultado['tiempo_ms']} ms).",
                "success",
            )
            if resultado.get("advertencia"):
                flash(resultado["advertencia"], "warning")
        except (ValueError, ErrorIntegridadDatos, ErrorConexionNodo) as exc:
            flash(str(exc), "danger")

    return render_template(
        "centro_paciente.html",
        catalogos=catalogos,
        resultado=resultado,
    )


@bp_centro_salud.route("/dosis", methods=["GET", "POST"])
@requerir_rol("oriente", "occidente")
def registrar_dosis():
    usuario = session["usuario"]
    servicio_vac = current_app.extensions["servicios"]["vacunacion"]
    catalogos = servicio_vac.obtener_catalogos_operativos(usuario["rol"])
    resultado = None
    ci_inicial = request.args.get("ci", "")

    if request.method == "POST":
        ci_inicial = request.form.get("ci", "")
        try:
            resultado = servicio_vac.registrar_dosis(request.form, usuario["rol"])
            tipo_flash = "success" if resultado["modo"] == "REGIONAL" else "warning"
            flash(resultado["mensaje"], tipo_flash)
        except (ValueError, ErrorIntegridadDatos, ErrorConexionNodo) as exc:
            flash(str(exc), "danger")

    return render_template(
        "centro_dosis.html",
        catalogos=catalogos,
        resultado=resultado,
        ci_inicial=ci_inicial,
    )


@bp_centro_salud.route("/carnet", methods=["GET", "POST"])
@requerir_rol("oriente", "occidente", "minsalud")
def carnet():
    usuario = session["usuario"]
    servicio_carnet = current_app.extensions["servicios"]["carnet"]
    ci_buscado = (request.values.get("ci") or "").strip()
    resultado = None

    if ci_buscado:
        try:
            resultado = servicio_carnet.consultar_carnet_por_ci(ci_buscado, usuario["rol"])
            if resultado.get("advertencia"):
                flash(resultado["advertencia"], "warning")
        except ValueError as exc:
            flash(str(exc), "danger")

    return render_template(
        "centro_carnet.html",
        ci_buscado=ci_buscado,
        resultado=resultado,
    )


@bp_centro_salud.route("/datos")
@requerir_rol("oriente", "occidente")
def datos_nodo():
    usuario = session["usuario"]
    servicio_vac = current_app.extensions["servicios"]["vacunacion"]
    datos = servicio_vac.obtener_datos_propios_regional(usuario["rol"])
    if not datos["online"] and datos["error"]:
        flash(f"Nodo {datos['nodo']} sin conexión: {datos['error']}", "warning")
    return render_template("centro_datos.html", datos=datos)
