"""Fábrica de la aplicación Flask con inyección de las 3 capas."""

from __future__ import annotations

from flask import Flask

from aplicacion.configuracion import Configuracion
from aplicacion.datos.conexiones import GestorConexiones
from aplicacion.datos.repositorio_central import RepositorioCentral
from aplicacion.datos.repositorio_nosql import RepositorioNoSQL
from aplicacion.datos.repositorio_occidente import RepositorioOccidente
from aplicacion.datos.repositorio_oriente import RepositorioOriente
from aplicacion.negocio.servicio_analitica import ServicioAnalitica
from aplicacion.negocio.servicio_autenticacion import ServicioAutenticacion
from aplicacion.negocio.servicio_carnet import ServicioCarnet
from aplicacion.negocio.servicio_monitor import ServicioMonitor
from aplicacion.negocio.servicio_nosql import ServicioNosql
from aplicacion.negocio.servicio_sincronizacion import ServicioSincronizacion
from aplicacion.negocio.servicio_vacunacion import ServicioVacunacion
from aplicacion.presentacion.rutas.autenticacion import bp_autenticacion
from aplicacion.presentacion.rutas.centro_salud import bp_centro_salud
from aplicacion.presentacion.rutas.minsalud import bp_minsalud
from aplicacion.presentacion.rutas.monitor import bp_monitor
from aplicacion.presentacion.rutas.nosql import bp_nosql


def crear_aplicacion(
    config: Configuracion | None = None,
    servicios_personalizados: dict | None = None,
) -> Flask:
    """Construye y configura la instancia Flask enlazando Datos -> Negocio -> Presentación."""
    cfg = config or Configuracion()
    app = Flask(
        __name__,
        template_folder="presentacion/plantillas",
        static_folder="presentacion/estaticos",
    )
    app.secret_key = cfg.FLASK_SECRET_KEY
    app.config["CONFIG_DISTRIBUIDA"] = cfg

    if servicios_personalizados is not None:
        app.extensions["servicios"] = servicios_personalizados
    else:
        gestor = GestorConexiones(cfg)
        repo_central = RepositorioCentral(gestor)
        repo_oriente = RepositorioOriente(gestor)
        repo_occidente = RepositorioOccidente(gestor)
        repo_nosql = RepositorioNoSQL(cfg)

        monitor = ServicioMonitor(
            gestor, repo_central, repo_oriente, repo_occidente, repo_nosql=repo_nosql
        )
        servicios = {
            "autenticacion": ServicioAutenticacion(cfg),
            "monitor": monitor,
            "vacunacion": ServicioVacunacion(
                repo_central, repo_oriente, repo_occidente, monitor
            ),
            "carnet": ServicioCarnet(repo_central, repo_oriente, repo_occidente, monitor),
            "analitica": ServicioAnalitica(repo_central, repo_oriente, repo_occidente, monitor),
            "nosql": ServicioNosql(repo_nosql),
            "sincronizacion": ServicioSincronizacion(
                cfg, repo_central, repo_oriente, repo_occidente, monitor
            ),
        }
        app.extensions["servicios"] = servicios

    app.register_blueprint(bp_autenticacion)
    app.register_blueprint(bp_centro_salud)
    app.register_blueprint(bp_minsalud)
    app.register_blueprint(bp_monitor)
    app.register_blueprint(bp_nosql)

    return app
