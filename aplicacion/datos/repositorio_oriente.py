"""Repositorio de acceso a datos para el nodo 02N Oriente (PostgreSQL)."""

from __future__ import annotations

from typing import Any

from aplicacion.datos.conexiones import GestorConexiones, filas_a_dict


class RepositorioOriente:
    """Ejecuta operaciones PostgreSQL sobre 02N Oriente (SC, BE, PD, CB)."""

    def __init__(self, gestor: GestorConexiones) -> None:
        self.gestor = gestor

    def listar_departamentos(self) -> list[dict[str, Any]]:
        with self.gestor.conexion_oriente() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT cod_depto, nombre FROM departamento "
                    "WHERE cod_depto IN ('SC','BE','PD','CB') ORDER BY nombre"
                )
                return filas_a_dict(cur)

    def listar_vacunas(self) -> list[dict[str, Any]]:
        with self.gestor.conexion_oriente() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT id_vacuna, nombre, enfermedad, dosis_esquema "
                    "FROM vacuna ORDER BY id_vacuna"
                )
                return filas_a_dict(cur)

    def listar_lotes_operativos(self) -> list[dict[str, Any]]:
        with self.gestor.conexion_oriente() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT l.nro_lote, l.id_vacuna, v.nombre AS vacuna_nombre, v.enfermedad,
                           l.fecha_vencimiento, l.estado_lote
                    FROM lote_operativo l
                    INNER JOIN vacuna v ON l.id_vacuna = v.id_vacuna
                    ORDER BY CASE WHEN l.estado_lote = 'ACTIVO' THEN 0 ELSE 1 END, l.nro_lote
                    """
                )
                return filas_a_dict(cur)

    def obtener_lote_operativo(self, nro_lote: str) -> dict[str, Any] | None:
        with self.gestor.conexion_oriente() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT l.nro_lote, l.id_vacuna, v.nombre AS vacuna_nombre,
                           l.fecha_vencimiento, l.estado_lote
                    FROM lote_operativo l
                    INNER JOIN vacuna v ON l.id_vacuna = v.id_vacuna
                    WHERE l.nro_lote = %s
                    """,
                    (nro_lote,),
                )
                filas = filas_a_dict(cur)
                return filas[0] if filas else None

    def upsert_lote_operativo(self, datos: dict[str, Any]) -> None:
        """Replica únicamente el fragmento vertical operativo (4 columnas) en 02N PostgreSQL."""
        with self.gestor.conexion_oriente() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO lote_operativo (nro_lote, id_vacuna, fecha_vencimiento, estado_lote)
                    VALUES (%s, %s, %s::date, %s)
                    ON CONFLICT (nro_lote) DO UPDATE SET
                        id_vacuna = EXCLUDED.id_vacuna,
                        fecha_vencimiento = EXCLUDED.fecha_vencimiento,
                        estado_lote = EXCLUDED.estado_lote
                    """,
                    (
                        datos["nro_lote"],
                        int(datos["id_vacuna"]),
                        datos["fecha_vencimiento"],
                        datos["estado_lote"],
                    ),
                )

    def listar_centros_salud(self) -> list[dict[str, Any]]:
        with self.gestor.conexion_oriente() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT id_centro, nombre, direccion, cod_depto "
                    "FROM centro_salud ORDER BY cod_depto, nombre"
                )
                return filas_a_dict(cur)

    def insertar_paciente(self, datos: dict[str, Any]) -> None:
        """Inserta con ACID en paciente_publico y paciente_privado dentro de 02N."""
        with self.gestor.conexion_oriente() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO paciente_publico (id_paciente, cod_depto, fecha_nac, sexo, sync_01n)
                    VALUES (%s::uuid, %s, %s::date, %s, false)
                    """,
                    (
                        datos["id_paciente"],
                        datos["cod_depto"],
                        datos["fecha_nac"],
                        datos["sexo"],
                    ),
                )
                cur.execute(
                    """
                    INSERT INTO paciente_privado
                        (id_paciente, cod_depto, ci, nombre, apellidos, telefono, direccion)
                    VALUES (%s::uuid, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        datos["id_paciente"],
                        datos["cod_depto"],
                        datos["ci"],
                        datos["nombre"],
                        datos["apellidos"],
                        datos.get("telefono") or None,
                        datos.get("direccion") or None,
                    ),
                )

    def buscar_paciente_por_ci(self, ci: str) -> dict[str, Any] | None:
        with self.gestor.conexion_oriente() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT priv.id_paciente::varchar(36) AS id_paciente,
                           priv.cod_depto, d.nombre AS departamento_nombre,
                           priv.ci, priv.nombre, priv.apellidos, priv.telefono, priv.direccion,
                           pub.fecha_nac, pub.sexo
                    FROM paciente_privado priv
                    INNER JOIN paciente_publico pub ON priv.id_paciente = pub.id_paciente
                    INNER JOIN departamento d ON priv.cod_depto = d.cod_depto
                    WHERE priv.ci = %s
                    """,
                    (ci,),
                )
                filas = filas_a_dict(cur)
                return filas[0] if filas else None

    def buscar_paciente_por_id(self, id_paciente: str) -> dict[str, Any] | None:
        with self.gestor.conexion_oriente() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT priv.id_paciente::varchar(36) AS id_paciente,
                           priv.cod_depto, d.nombre AS departamento_nombre,
                           priv.ci, priv.nombre, priv.apellidos, priv.telefono, priv.direccion,
                           pub.fecha_nac, pub.sexo
                    FROM paciente_privado priv
                    INNER JOIN paciente_publico pub ON priv.id_paciente = pub.id_paciente
                    INNER JOIN departamento d ON priv.cod_depto = d.cod_depto
                    WHERE priv.id_paciente = %s::uuid
                    """,
                    (id_paciente,),
                )
                filas = filas_a_dict(cur)
                return filas[0] if filas else None

    def obtener_contactos_por_ids(self, ids_paciente: list[str]) -> dict[str, dict[str, Any]]:
        if not ids_paciente:
            return {}
        with self.gestor.conexion_oriente() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id_paciente::varchar(36) AS id_paciente,
                           ci, nombre, apellidos, telefono
                    FROM paciente_privado
                    WHERE id_paciente = ANY(%s::uuid[])
                    """,
                    (ids_paciente,),
                )
                return {f["id_paciente"]: f for f in filas_a_dict(cur)}

    def insertar_dosis(self, datos: dict[str, Any], ya_sincronizada: bool = False) -> None:
        """Inserta dosis de manera idempotente por id_dosis en PostgreSQL (sin FK local a paciente)."""
        with self.gestor.conexion_oriente() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO dosis
                        (id_dosis, id_paciente, id_vacuna, nro_dosis, nro_lote,
                         cod_depto, id_centro, fecha_aplicacion, estado, sync_01n)
                    VALUES
                        (%s::uuid, %s::uuid, %s, %s, %s, %s, %s, %s::timestamp(0), %s, %s)
                    ON CONFLICT (id_dosis) DO NOTHING
                    """,
                    (
                        datos["id_dosis"],
                        datos["id_paciente"],
                        int(datos["id_vacuna"]),
                        int(datos["nro_dosis"]),
                        datos["nro_lote"],
                        datos["cod_depto"],
                        int(datos["id_centro"]),
                        datos["fecha_aplicacion"],
                        datos.get("estado", "APLICADA"),
                        ya_sincronizada,
                    ),
                )

    def obtener_dosis_por_paciente(self, id_paciente: str) -> list[dict[str, Any]]:
        with self.gestor.conexion_oriente() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT d.id_dosis::varchar(36) AS id_dosis,
                           d.id_vacuna, v.nombre AS vacuna_nombre, v.enfermedad, v.dosis_esquema,
                           d.nro_dosis, d.nro_lote, d.cod_depto, d.id_centro,
                           cs.nombre AS centro_nombre, d.fecha_aplicacion, d.estado
                    FROM dosis d
                    INNER JOIN vacuna v ON d.id_vacuna = v.id_vacuna
                    INNER JOIN centro_salud cs ON d.id_centro = cs.id_centro
                    WHERE d.id_paciente = %s::uuid
                    ORDER BY d.fecha_aplicacion ASC, d.nro_dosis ASC
                    """,
                    (id_paciente,),
                )
                return filas_a_dict(cur)

    def rastrear_lote_local(self, nro_lote: str) -> list[dict[str, Any]]:
        """Rastrea dosis del lote con LEFT JOIN a paciente_privado para no omitir viajeros."""
        with self.gestor.conexion_oriente() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT d.id_paciente::varchar(36) AS id_paciente,
                           p.ci, p.nombre, p.apellidos, p.telefono,
                           d.cod_depto, d.id_vacuna, d.nro_dosis, d.nro_lote,
                           d.fecha_aplicacion,
                           '02N Oriente (PostgreSQL)' AS nodo_fuente
                    FROM dosis d
                    LEFT JOIN paciente_privado p ON p.id_paciente = d.id_paciente
                    WHERE d.nro_lote = %s
                    ORDER BY d.fecha_aplicacion DESC
                    """,
                    (nro_lote,),
                )
                return filas_a_dict(cur)

    def obtener_pacientes_no_sincronizados(self) -> list[dict[str, Any]]:
        with self.gestor.conexion_oriente() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT pub.id_paciente::varchar(36) AS id_paciente,
                           pub.cod_depto, pub.fecha_nac, pub.sexo, priv.ci
                    FROM paciente_publico pub
                    INNER JOIN paciente_privado priv ON pub.id_paciente = priv.id_paciente
                    WHERE pub.sync_01n = false
                    """
                )
                return filas_a_dict(cur)

    def marcar_pacientes_sincronizados(self, ids_paciente: list[str]) -> None:
        if not ids_paciente:
            return
        with self.gestor.conexion_oriente() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE paciente_publico SET sync_01n = true WHERE id_paciente = ANY(%s::uuid[])",
                    (ids_paciente,),
                )

    def obtener_dosis_no_sincronizadas(self) -> list[dict[str, Any]]:
        with self.gestor.conexion_oriente() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id_dosis::varchar(36) AS id_dosis,
                           id_paciente::varchar(36) AS id_paciente,
                           id_vacuna, nro_dosis, nro_lote, cod_depto,
                           id_centro, fecha_aplicacion, estado
                    FROM dosis
                    WHERE sync_01n = false
                    ORDER BY fecha_aplicacion ASC
                    """
                )
                return filas_a_dict(cur)

    def marcar_dosis_sincronizadas(self, ids_dosis: list[str]) -> None:
        if not ids_dosis:
            return
        with self.gestor.conexion_oriente() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE dosis SET sync_01n = true WHERE id_dosis = ANY(%s::uuid[])",
                    (ids_dosis,),
                )

    def contar_tablas(self) -> dict[str, int]:
        tablas = [
            "departamento",
            "vacuna",
            "lote_operativo",
            "centro_salud",
            "paciente_publico",
            "paciente_privado",
            "dosis",
        ]
        conteos: dict[str, int] = {}
        with self.gestor.conexion_oriente() as conn:
            with conn.cursor() as cur:
                for tabla in tablas:
                    cur.execute(f"SELECT COUNT(*) FROM {tabla}")
                    conteos[tabla] = int(cur.fetchone()[0])
                cur.execute("SELECT COUNT(*) FROM dosis WHERE sync_01n = false")
                conteos["dosis_pendientes_01n"] = int(cur.fetchone()[0])
        return conteos

    def listar_pacientes(self, limite: int = 100) -> list[dict[str, Any]]:
        """Lista los pacientes propios de 02N Oriente (privado + público)."""
        with self.gestor.conexion_oriente() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT priv.id_paciente::varchar(36) AS id_paciente,
                           priv.ci, priv.nombre, priv.apellidos,
                           priv.cod_depto, d.nombre AS departamento_nombre,
                           pub.fecha_nac, pub.sexo, priv.telefono, priv.direccion,
                           pub.sync_01n
                    FROM paciente_privado priv
                    INNER JOIN paciente_publico pub ON priv.id_paciente = pub.id_paciente
                    INNER JOIN departamento d ON priv.cod_depto = d.cod_depto
                    ORDER BY priv.apellidos ASC, priv.nombre ASC
                    LIMIT %s
                    """,
                    (limite,),
                )
                return filas_a_dict(cur)

    def listar_dosis_recientes(self, limite: int = 100) -> list[dict[str, Any]]:
        """Lista las dosis aplicadas en 02N Oriente (LEFT JOIN para incluir viajeros)."""
        with self.gestor.conexion_oriente() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT d.id_dosis::varchar(36) AS id_dosis,
                           d.id_paciente::varchar(36) AS id_paciente,
                           priv.ci, priv.nombre, priv.apellidos,
                           CASE WHEN priv.id_paciente IS NULL THEN true ELSE false END AS es_viajero,
                           v.nombre AS vacuna_nombre, d.nro_dosis, v.dosis_esquema,
                           d.nro_lote, d.cod_depto, cs.nombre AS centro_nombre,
                           d.fecha_aplicacion, d.estado, d.sync_01n
                    FROM dosis d
                    LEFT JOIN paciente_privado priv ON d.id_paciente = priv.id_paciente
                    INNER JOIN vacuna v ON d.id_vacuna = v.id_vacuna
                    INNER JOIN centro_salud cs ON d.id_centro = cs.id_centro
                    ORDER BY d.fecha_aplicacion DESC
                    LIMIT %s
                    """,
                    (limite,),
                )
                return filas_a_dict(cur)
