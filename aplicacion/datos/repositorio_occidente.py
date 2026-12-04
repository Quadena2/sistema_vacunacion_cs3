"""Repositorio de acceso a datos para el nodo 03N Occidente (SQL Server)."""

from __future__ import annotations

from typing import Any

from aplicacion.datos.conexiones import GestorConexiones, filas_a_dict


class RepositorioOccidente:
    """Ejecuta operaciones T-SQL sobre 03N Occidente (LP, OR, PT, CH, TJ)."""

    def __init__(self, gestor: GestorConexiones) -> None:
        self.gestor = gestor

    def listar_departamentos(self) -> list[dict[str, Any]]:
        with self.gestor.conexion_occidente() as conn:
            cur = conn.cursor()
            cur.execute(
                "SELECT cod_depto, nombre FROM dbo.departamento "
                "WHERE cod_depto IN ('LP','OR','PT','CH','TJ') ORDER BY nombre"
            )
            return filas_a_dict(cur)

    def listar_vacunas(self) -> list[dict[str, Any]]:
        with self.gestor.conexion_occidente() as conn:
            cur = conn.cursor()
            cur.execute(
                "SELECT id_vacuna, nombre, enfermedad, dosis_esquema "
                "FROM dbo.vacuna ORDER BY id_vacuna"
            )
            return filas_a_dict(cur)

    def listar_lotes_operativos(self) -> list[dict[str, Any]]:
        with self.gestor.conexion_occidente() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT l.nro_lote, l.id_vacuna, v.nombre AS vacuna_nombre, v.enfermedad,
                       l.fecha_vencimiento, l.estado_lote
                FROM dbo.lote_operativo l
                INNER JOIN dbo.vacuna v ON l.id_vacuna = v.id_vacuna
                ORDER BY CASE WHEN l.estado_lote = 'ACTIVO' THEN 0 ELSE 1 END, l.nro_lote
                """
            )
            return filas_a_dict(cur)

    def obtener_lote_operativo(self, nro_lote: str) -> dict[str, Any] | None:
        with self.gestor.conexion_occidente() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT l.nro_lote, l.id_vacuna, v.nombre AS vacuna_nombre,
                       l.fecha_vencimiento, l.estado_lote
                FROM dbo.lote_operativo l
                INNER JOIN dbo.vacuna v ON l.id_vacuna = v.id_vacuna
                WHERE l.nro_lote = ?
                """,
                (nro_lote,),
            )
            filas = filas_a_dict(cur)
            return filas[0] if filas else None

    def upsert_lote_operativo(self, datos: dict[str, Any]) -> None:
        """Replica únicamente el fragmento vertical operativo (4 columnas) en 03N SQL Server."""
        with self.gestor.conexion_occidente() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                MERGE dbo.lote_operativo AS t
                USING (SELECT ? AS nro_lote, ? AS id_vacuna,
                              CAST(? AS date) AS fecha_vencimiento, ? AS estado_lote) AS s
                ON t.nro_lote = s.nro_lote
                WHEN MATCHED THEN
                    UPDATE SET id_vacuna = s.id_vacuna,
                               fecha_vencimiento = s.fecha_vencimiento,
                               estado_lote = s.estado_lote
                WHEN NOT MATCHED THEN
                    INSERT (nro_lote, id_vacuna, fecha_vencimiento, estado_lote)
                    VALUES (s.nro_lote, s.id_vacuna, s.fecha_vencimiento, s.estado_lote);
                """,
                (
                    datos["nro_lote"],
                    int(datos["id_vacuna"]),
                    datos["fecha_vencimiento"],
                    datos["estado_lote"],
                ),
            )

    def listar_centros_salud(self) -> list[dict[str, Any]]:
        with self.gestor.conexion_occidente() as conn:
            cur = conn.cursor()
            cur.execute(
                "SELECT id_centro, nombre, direccion, cod_depto "
                "FROM dbo.centro_salud ORDER BY cod_depto, nombre"
            )
            return filas_a_dict(cur)

    def insertar_paciente(self, datos: dict[str, Any]) -> None:
        """Inserta con ACID en paciente_publico y paciente_privado dentro de 03N."""
        with self.gestor.conexion_occidente() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                INSERT INTO dbo.paciente_publico (id_paciente, cod_depto, fecha_nac, sexo, sync_01n)
                VALUES (CAST(? AS uniqueidentifier), ?, CAST(? AS date), ?, 0)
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
                INSERT INTO dbo.paciente_privado
                    (id_paciente, cod_depto, ci, nombre, apellidos, telefono, direccion)
                VALUES (CAST(? AS uniqueidentifier), ?, ?, ?, ?, ?, ?)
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
        with self.gestor.conexion_occidente() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT CAST(priv.id_paciente AS varchar(36)) AS id_paciente,
                       priv.cod_depto, d.nombre AS departamento_nombre,
                       priv.ci, priv.nombre, priv.apellidos, priv.telefono, priv.direccion,
                       pub.fecha_nac, pub.sexo
                FROM dbo.paciente_privado priv
                INNER JOIN dbo.paciente_publico pub ON priv.id_paciente = pub.id_paciente
                INNER JOIN dbo.departamento d ON priv.cod_depto = d.cod_depto
                WHERE priv.ci = ?
                """,
                (ci,),
            )
            filas = filas_a_dict(cur)
            return filas[0] if filas else None

    def buscar_paciente_por_id(self, id_paciente: str) -> dict[str, Any] | None:
        with self.gestor.conexion_occidente() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT CAST(priv.id_paciente AS varchar(36)) AS id_paciente,
                       priv.cod_depto, d.nombre AS departamento_nombre,
                       priv.ci, priv.nombre, priv.apellidos, priv.telefono, priv.direccion,
                       pub.fecha_nac, pub.sexo
                FROM dbo.paciente_privado priv
                INNER JOIN dbo.paciente_publico pub ON priv.id_paciente = pub.id_paciente
                INNER JOIN dbo.departamento d ON priv.cod_depto = d.cod_depto
                WHERE priv.id_paciente = CAST(? AS uniqueidentifier)
                """,
                (id_paciente,),
            )
            filas = filas_a_dict(cur)
            return filas[0] if filas else None

    def obtener_contactos_por_ids(self, ids_paciente: list[str]) -> dict[str, dict[str, Any]]:
        if not ids_paciente:
            return {}
        marcadores = ",".join("CAST(? AS uniqueidentifier)" for _ in ids_paciente)
        with self.gestor.conexion_occidente() as conn:
            cur = conn.cursor()
            cur.execute(
                f"""
                SELECT CAST(id_paciente AS varchar(36)) AS id_paciente,
                       ci, nombre, apellidos, telefono
                FROM dbo.paciente_privado
                WHERE id_paciente IN ({marcadores})
                """,
                ids_paciente,
            )
            return {f["id_paciente"]: f for f in filas_a_dict(cur)}

    def insertar_dosis(self, datos: dict[str, Any], ya_sincronizada: bool = False) -> None:
        """Inserta dosis de manera idempotente por id_dosis en SQL Server (sin FK local a paciente)."""
        flag_sync = 1 if ya_sincronizada else 0
        with self.gestor.conexion_occidente() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                IF NOT EXISTS (
                    SELECT 1 FROM dbo.dosis WHERE id_dosis = CAST(? AS uniqueidentifier)
                )
                BEGIN
                    INSERT INTO dbo.dosis
                        (id_dosis, id_paciente, id_vacuna, nro_dosis, nro_lote,
                         cod_depto, id_centro, fecha_aplicacion, estado, sync_01n)
                    VALUES
                        (CAST(? AS uniqueidentifier), CAST(? AS uniqueidentifier),
                         ?, ?, ?, ?, ?, CAST(? AS datetime2(0)), ?, ?)
                END
                """,
                (
                    datos["id_dosis"],
                    datos["id_dosis"],
                    datos["id_paciente"],
                    int(datos["id_vacuna"]),
                    int(datos["nro_dosis"]),
                    datos["nro_lote"],
                    datos["cod_depto"],
                    int(datos["id_centro"]),
                    datos["fecha_aplicacion"],
                    datos.get("estado", "APLICADA"),
                    flag_sync,
                ),
            )

    def obtener_dosis_por_paciente(self, id_paciente: str) -> list[dict[str, Any]]:
        with self.gestor.conexion_occidente() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT CAST(d.id_dosis AS varchar(36)) AS id_dosis,
                       d.id_vacuna, v.nombre AS vacuna_nombre, v.enfermedad, v.dosis_esquema,
                       d.nro_dosis, d.nro_lote, d.cod_depto, d.id_centro,
                       cs.nombre AS centro_nombre, d.fecha_aplicacion, d.estado
                FROM dbo.dosis d
                INNER JOIN dbo.vacuna v ON d.id_vacuna = v.id_vacuna
                INNER JOIN dbo.centro_salud cs ON d.id_centro = cs.id_centro
                WHERE d.id_paciente = CAST(? AS uniqueidentifier)
                ORDER BY d.fecha_aplicacion ASC, d.nro_dosis ASC
                """,
                (id_paciente,),
            )
            return filas_a_dict(cur)

    def rastrear_lote_local(self, nro_lote: str) -> list[dict[str, Any]]:
        """Rastrea dosis del lote con LEFT JOIN a paciente_privado para no omitir viajeros."""
        with self.gestor.conexion_occidente() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT CAST(d.id_paciente AS varchar(36)) AS id_paciente,
                       p.ci, p.nombre, p.apellidos, p.telefono,
                       d.cod_depto, d.id_vacuna, d.nro_dosis, d.nro_lote,
                       d.fecha_aplicacion,
                       '03N Occidente (SQL Server)' AS nodo_fuente
                FROM dbo.dosis d
                LEFT JOIN dbo.paciente_privado p ON p.id_paciente = d.id_paciente
                WHERE d.nro_lote = ?
                ORDER BY d.fecha_aplicacion DESC
                """,
                (nro_lote,),
            )
            return filas_a_dict(cur)

    def obtener_pacientes_no_sincronizados(self) -> list[dict[str, Any]]:
        with self.gestor.conexion_occidente() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT CAST(pub.id_paciente AS varchar(36)) AS id_paciente,
                       pub.cod_depto, pub.fecha_nac, pub.sexo, priv.ci
                FROM dbo.paciente_publico pub
                INNER JOIN dbo.paciente_privado priv ON pub.id_paciente = priv.id_paciente
                WHERE pub.sync_01n = 0
                """
            )
            return filas_a_dict(cur)

    def marcar_pacientes_sincronizados(self, ids_paciente: list[str]) -> None:
        if not ids_paciente:
            return
        marcadores = ",".join("CAST(? AS uniqueidentifier)" for _ in ids_paciente)
        with self.gestor.conexion_occidente() as conn:
            cur = conn.cursor()
            cur.execute(
                f"UPDATE dbo.paciente_publico SET sync_01n = 1 WHERE id_paciente IN ({marcadores})",
                ids_paciente,
            )

    def obtener_dosis_no_sincronizadas(self) -> list[dict[str, Any]]:
        with self.gestor.conexion_occidente() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT CAST(id_dosis AS varchar(36)) AS id_dosis,
                       CAST(id_paciente AS varchar(36)) AS id_paciente,
                       id_vacuna, nro_dosis, nro_lote, cod_depto,
                       id_centro, fecha_aplicacion, estado
                FROM dbo.dosis
                WHERE sync_01n = 0
                ORDER BY fecha_aplicacion ASC
                """
            )
            return filas_a_dict(cur)

    def marcar_dosis_sincronizadas(self, ids_dosis: list[str]) -> None:
        if not ids_dosis:
            return
        marcadores = ",".join("CAST(? AS uniqueidentifier)" for _ in ids_dosis)
        with self.gestor.conexion_occidente() as conn:
            cur = conn.cursor()
            cur.execute(
                f"UPDATE dbo.dosis SET sync_01n = 1 WHERE id_dosis IN ({marcadores})",
                ids_dosis,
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
        with self.gestor.conexion_occidente() as conn:
            cur = conn.cursor()
            for tabla in tablas:
                cur.execute(f"SELECT COUNT(*) FROM dbo.{tabla}")
                conteos[tabla] = int(cur.fetchone()[0])
            cur.execute("SELECT COUNT(*) FROM dbo.dosis WHERE sync_01n = 0")
            conteos["dosis_pendientes_01n"] = int(cur.fetchone()[0])
        return conteos

    def listar_pacientes(self, limite: int = 100) -> list[dict[str, Any]]:
        """Lista los pacientes propios de 03N Occidente (privado + público)."""
        with self.gestor.conexion_occidente() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT TOP (?)
                       CAST(priv.id_paciente AS varchar(36)) AS id_paciente,
                       priv.ci, priv.nombre, priv.apellidos,
                       priv.cod_depto, d.nombre AS departamento_nombre,
                       pub.fecha_nac, pub.sexo, priv.telefono, priv.direccion,
                       pub.sync_01n
                FROM dbo.paciente_privado priv
                INNER JOIN dbo.paciente_publico pub ON priv.id_paciente = pub.id_paciente
                INNER JOIN dbo.departamento d ON priv.cod_depto = d.cod_depto
                ORDER BY priv.apellidos ASC, priv.nombre ASC
                """,
                (limite,),
            )
            return filas_a_dict(cur)

    def listar_dosis_recientes(self, limite: int = 100) -> list[dict[str, Any]]:
        """Lista las dosis aplicadas en 03N Occidente (LEFT JOIN para incluir viajeros)."""
        with self.gestor.conexion_occidente() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT TOP (?)
                       CAST(d.id_dosis AS varchar(36)) AS id_dosis,
                       CAST(d.id_paciente AS varchar(36)) AS id_paciente,
                       priv.ci, priv.nombre, priv.apellidos,
                       CASE WHEN priv.id_paciente IS NULL THEN 1 ELSE 0 END AS es_viajero,
                       v.nombre AS vacuna_nombre, d.nro_dosis, v.dosis_esquema,
                       d.nro_lote, d.cod_depto, cs.nombre AS centro_nombre,
                       d.fecha_aplicacion, d.estado, d.sync_01n
                FROM dbo.dosis d
                LEFT JOIN dbo.paciente_privado priv ON d.id_paciente = priv.id_paciente
                INNER JOIN dbo.vacuna v ON d.id_vacuna = v.id_vacuna
                INNER JOIN dbo.centro_salud cs ON d.id_centro = cs.id_centro
                ORDER BY d.fecha_aplicacion DESC
                """,
                (limite,),
            )
            return filas_a_dict(cur)
