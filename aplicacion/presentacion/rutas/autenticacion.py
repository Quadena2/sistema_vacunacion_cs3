"""Rutas de autenticación (inicio y cierre de sesión por rol)."""

from __future__ import annotations

from flask import Blueprint, current_app, flash, redirect, render_template, request, session, url_for

bp_autenticacion = Blueprint("autenticacion", __name__)


@bp_autenticacion.route("/")
def inicio():
    usuario = session.get("usuario")
    if not usuario:
        return redirect(url_for("autenticacion.ingresar"))
    if usuario["rol"] == "minsalud":
        return redirect(url_for("minsalud.cobertura"))
    return redirect(url_for("centro_salud.panel"))


@bp_autenticacion.route("/ingresar", methods=["GET", "POST"])
def ingresar():
    if request.method == "POST":
        usuario_txt = request.form.get("usuario", "")
        clave = request.form.get("clave", "")
        servicio = current_app.extensions["servicios"]["autenticacion"]
        datos_usuario = servicio.autenticar(usuario_txt, clave)
        if not datos_usuario:
            flash("Usuario o contraseña incorrectos.", "danger")
            return render_template("ingresar.html"), 401

        session["usuario"] = datos_usuario
        flash(f"Bienvenido: {datos_usuario['nombre_rol']}", "success")
        if datos_usuario["rol"] == "minsalud":
            return redirect(url_for("minsalud.cobertura"))
        return redirect(url_for("centro_salud.panel"))

    return render_template("ingresar.html")


@bp_autenticacion.route("/salir")
def salir():
    session.clear()
    flash("Sesión cerrada correctamente.", "info")
    return redirect(url_for("autenticacion.ingresar"))
