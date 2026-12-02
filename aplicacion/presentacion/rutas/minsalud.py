"""Rutas analíticas de SEDES / Ministerio de Salud (A1, A2, A3 híbrida y Vacunas)."""

from __future__ import annotations

from flask import Blueprint, current_app, flash, render_template, request

from aplicacion.datos.conexiones import ErrorConexionNodo
from aplicacion.negocio.servicio_autenticacion import requerir_rol
from aplicacion.negocio.servicio_monitor import resumir_error_conexion

bp_minsalud = Blueprint("minsalud", __name__, url_prefix="/minsalud")


@bp_minsalud.route("/cobertura")
@requerir_rol("minsalud")
def cobertura():
    servicio = current_app.extensions["servicios"]["analitica"]
    cod_depto = request.args.get("cod_depto", "").strip().upper()
    id_vacuna_txt = request.args.get("id_vacuna", "").strip()
    id_vacuna = int(id_vacuna_txt) if id_vacuna_txt.isdigit() else None

    filtros = {"departamentos": [], "vacunas": []}
    datos = {"filas": [], "resumen": {"total_dosis": 0, "total_personas": 0, "total_completados": 0}, "tiempo_ms": 0}
    try:
        filtros = servicio.obtener_filtros_catalogo()
        datos = servicio.obtener_cobertura(cod_depto=cod_depto or None, id_vacuna=id_vacuna)
    except ErrorConexionNodo as exc:
        flash(f"No se pudo consultar 01N Central: {resumir_error_conexion(exc.causa)}", "danger")

    return render_template(
        "minsalud_cobertura.html",
        filtros=filtros,
        datos=datos,
        cod_depto_sel=cod_depto,
        id_vacuna_sel=id_vacuna,
    )


@bp_minsalud.route("/esquemas")
@requerir_rol("minsalud")
def esquemas_incompletos():
    servicio = current_app.extensions["servicios"]["analitica"]
    cod_depto = request.args.get("cod_depto", "").strip().upper()
    incluir_contacto = request.args.get("contacto") == "1"

    filtros = {"departamentos": [], "vacunas": []}
    datos = {"filas": [], "incluir_contacto": incluir_contacto, "advertencias": [], "tiempo_ms": 0}
    try:
        filtros = servicio.obtener_filtros_catalogo()
        datos = servicio.obtener_esquemas_incompletos(
            cod_depto=cod_depto or None, incluir_contacto=incluir_contacto
        )
        for adv in datos["advertencias"]:
            flash(adv, "warning")
    except ErrorConexionNodo as exc:
        flash(f"No se pudo consultar 01N Central: {resumir_error_conexion(exc.causa)}", "danger")

    return render_template(
        "minsalud_esquemas.html",
        filtros=filtros,
        datos=datos,
        cod_depto_sel=cod_depto,
    )


@bp_minsalud.route("/lotes", methods=["GET", "POST"])
@requerir_rol("minsalud")
def rastrear_lotes():
    servicio = current_app.extensions["servicios"]["analitica"]
    nro_lote = (request.values.get("nro_lote") or "").strip()
    resultado = None

    if nro_lote:
        try:
            resultado = servicio.rastrear_lote(nro_lote)
            for adv in resultado["advertencias"]:
                flash(adv, "warning")
        except (ValueError, ErrorConexionNodo) as exc:
            msg = resumir_error_conexion(exc.causa) if isinstance(exc, ErrorConexionNodo) else str(exc)
            flash(msg, "danger")

    return render_template(
        "minsalud_lotes.html",
        nro_lote=nro_lote,
        resultado=resultado,
    )


@bp_minsalud.route("/vacunas")
@requerir_rol("minsalud")
def catalogo_vacunas():
    servicio = current_app.extensions["servicios"]["analitica"]
    vacunas = []
    try:
        vacunas = servicio.obtener_catalogo_vacunas()
    except ErrorConexionNodo as exc:
        flash(f"No se pudo consultar 01N Central: {resumir_error_conexion(exc.causa)}", "danger")
    return render_template("minsalud_vacunas.html", vacunas=vacunas)


@bp_minsalud.route("/datos")
@requerir_rol("minsalud")
def datos_central():
    servicio = current_app.extensions["servicios"]["analitica"]
    datos = servicio.obtener_datos_propios_central()
    if not datos["online"] and datos["error"]:
        flash(f"01N Central sin conexión: {datos['error']}", "warning")
    return render_template("minsalud_datos.html", datos=datos)
