"""Servicio de autenticación y control de acceso por roles."""

from __future__ import annotations

from functools import wraps
from typing import Any, Callable

from flask import flash, redirect, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from aplicacion.configuracion import Configuracion, DEPTOS_OCCIDENTE, DEPTOS_ORIENTE


class ServicioAutenticacion:
    """Gestiona usuarios por rol (oriente, occidente, minsalud) y permisos."""

    def __init__(self, config: Configuracion) -> None:
        self._usuarios: dict[str, dict[str, Any]] = {
            config.USER_ORIENTE: {
                "usuario": config.USER_ORIENTE,
                "hash_clave": generate_password_hash(config.PASS_ORIENTE),
                "rol": "oriente",
                "nombre_rol": "Centro de Salud - Oriente (02N PostgreSQL)",
                "nodo_preferido": "02N",
                "deptos": DEPTOS_ORIENTE,
            },
            config.USER_OCCIDENTE: {
                "usuario": config.USER_OCCIDENTE,
                "hash_clave": generate_password_hash(config.PASS_OCCIDENTE),
                "rol": "occidente",
                "nombre_rol": "Centro de Salud - Occidente (03N SQL Server)",
                "nodo_preferido": "03N",
                "deptos": DEPTOS_OCCIDENTE,
            },
            config.USER_MINSALUD: {
                "usuario": config.USER_MINSALUD,
                "hash_clave": generate_password_hash(config.PASS_MINSALUD),
                "rol": "minsalud",
                "nombre_rol": "SEDES / Ministerio de Salud (01N Central)",
                "nodo_preferido": "01N",
                "deptos": DEPTOS_ORIENTE + DEPTOS_OCCIDENTE,
            },
        }

    def autenticar(self, usuario: str, clave: str) -> dict[str, Any] | None:
        """Valida credenciales y retorna los datos públicos de la sesión si son correctas."""
        datos = self._usuarios.get(usuario.strip())
        if not datos or not check_password_hash(datos["hash_clave"], clave):
            return None
        return {
            "usuario": datos["usuario"],
            "rol": datos["rol"],
            "nombre_rol": datos["nombre_rol"],
            "nodo_preferido": datos["nodo_preferido"],
            "deptos": list(datos["deptos"]),
        }

    @staticmethod
    def deptos_permitidos(rol: str) -> tuple[str, ...]:
        if rol == "oriente":
            return DEPTOS_ORIENTE
        if rol == "occidente":
            return DEPTOS_OCCIDENTE
        return DEPTOS_ORIENTE + DEPTOS_OCCIDENTE


def requerir_rol(*roles_permitidos: str) -> Callable[..., Any]:
    """Decorador para proteger rutas Flask según rol en sesión."""

    def decorador(funcion: Callable[..., Any]) -> Callable[..., Any]:
        @wraps(funcion)
        def envoltura(*args: Any, **kwargs: Any) -> Any:
            usuario = session.get("usuario")
            if not usuario:
                flash("Inicia sesión para acceder al sistema.", "warning")
                return redirect(url_for("autenticacion.ingresar"))
            if roles_permitidos and usuario.get("rol") not in roles_permitidos:
                flash("Tu rol no tiene permisos para acceder a ese módulo.", "danger")
                if usuario.get("rol") == "minsalud":
                    return redirect(url_for("minsalud.cobertura"))
                return redirect(url_for("centro_salud.panel"))
            return funcion(*args, **kwargs)

        return envoltura

    return decorador
