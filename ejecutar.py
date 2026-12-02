"""Punto de entrada principal para ejecutar la aplicación Flask."""

from __future__ import annotations

from aplicacion import crear_aplicacion
from aplicacion.configuracion import Configuracion

configuracion = Configuracion()
aplicacion = crear_aplicacion(configuracion)

if __name__ == "__main__":
    # use_reloader=False evita duplicar el hilo del worker de sincronización en modo debug
    aplicacion.run(
        host=configuracion.FLASK_HOST,
        port=configuracion.FLASK_PORT,
        debug=configuracion.FLASK_DEBUG,
        use_reloader=False,
    )
