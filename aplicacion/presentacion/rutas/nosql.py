"""Rutas del módulo NoSQL (MongoDB local: visor de logs de auditoría)."""

from __future__ import annotations

from flask import Blueprint, current_app, flash, render_template, request

from aplicacion.negocio.servicio_autenticacion import requerir_rol

bp_nosql = Blueprint("nosql", __name__, url_prefix="/nosql")


@bp_nosql.route("")
@requerir_rol("oriente", "occidente", "minsalud")
def panel():
    servicio = current_app.extensions["servicios"]["nosql"]
    operacion = request.args.get("operacion", "").strip()
    estado = request.args.get("estado", "").strip().upper()

    datos = servicio.obtener_logs(
        operacion=operacion or None,
        estado=estado or None,
        limite=50,
    )
    if not datos["online"] and datos["error"]:
        flash(f"04N NoSQL (MongoDB) fuera de línea: {datos['error']}", "warning")

    return render_template(
        "nosql_panel.html",
        datos=datos,
        filtros={"operacion": operacion, "estado": estado},
    )
