"""Repositorio de acceso a datos para el nodo 01N Central (SQL Server)."""

from __future__ import annotations

import re
from typing import Any

from aplicacion.datos.conexiones import GestorConexiones, filas_a_dict

_PATRON_LOTE = re.compile(r"^[A-Za-z0-9._-]+$")
_PATRON_IDENTIFICADOR = re.compile(r"^[A-Za-z0-9_.-]+$")


class RepositorioCentral:
    """Ejecuta operaciones T-SQL sobre 01N Central (réplicas, índice, cola y analítica)."""

    def __init__(self, gestor: GestorConexiones) -> None:
        self.gestor = gestor

    def listar_departamentos(self) -> list[dict[str, Any]]:
        with self.gestor.conexion_central() as conn:
            cur = conn.cursor()
            cur.execute("SELECT cod_depto, nombre FROM dbo.departamento ORDER BY nombre")
            return filas_a_dict(cur)

    def listar_vacunas_operativas(self) -> list[dict[str, Any]]:
        with self.gestor.conexion_central() as conn:
            cur = conn.cursor()
            cur.execute(
                "SELECT id_vacuna, nombre, enfermedad, dosis_esquema "
                "FROM dbo.vacuna_operativa ORDER BY id_vacuna"
            )
            return filas_a_dict(cur)

    def listar_vacunas_completas(self) -> list[dict[str, Any]]:
        """Reconstruye el fragmento vertical completo (vacuna_operativa ⋈ vacuna_regulatoria)."""
        with self.gestor.conexion_central() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT o.id_vacuna, o.nombre, o.enfermedad, o.dosis_esquema,
                       r.fabricante, r.temp_conservacion, r.registro_sanitario
                FROM dbo.vacuna_operativa o
                INNER JOIN dbo.vacuna_regulatoria r ON o.id_vacuna = r.id_vacuna
                ORDER BY o.id_vacuna
                """
            )
            return filas_a_dict(cur)

    def obtener_vacunas_regulatorias_por_ids(
        self, ids_vacuna: list[int]
    ) -> dict[int, dict[str, Any]]:
        if not ids_vacuna:
            return {}
        marcadores = ",".join("?" for _ in ids_vacuna)
        with self.gestor.conexion_central() as conn:
            cur = conn.cursor()
            cur.execute(
                f"""
                SELECT o.id_vacuna, o.nombre, o.enfermedad, o.dosis_esquema,
                       r.fabricante, r.temp_conservacion, r.registro_sanitario
                FROM dbo.vacuna_operativa o
                INNER JOIN dbo.vacuna_regulatoria r ON o.id_vacuna = r.id_vacuna
                WHERE o.id_vacuna IN ({marcadores})
                """,
                ids_vacuna,
            )
            filas = filas_a_dict(cur)
            return {int(f["id_vacuna"]): f for f in filas}

    def listar_centros_salud(self, codigos_depto: tuple[str, ...] | None = None) -> list[dict[str, Any]]:
        with self.gestor.conexion_central() as conn:
            cur = conn.cursor()
            if codigos_depto:
                marcadores = ",".join("?" for _ in codigos_depto)
                cur.execute(
                    f"""
                    SELECT id_centro, nombre, direccion, cod_depto
                    FROM dbo.centro_salud
                    WHERE cod_depto IN ({marcadores})
                    ORDER BY cod_depto, nombre
                    """,
                    list(codigos_depto),
                )
            else:
                cur.execute(
                    "SELECT id_centro, nombre, direccion, cod_depto "
                    "FROM dbo.centro_salud ORDER BY cod_depto, nombre"
                )
            return filas_a_dict(cur)

    def guardar_indice_paciente(
        self, ci_hash: str, id_paciente: str, cod_depto: str, nodo_origen: str
    ) -> None:
        with self.gestor.conexion_central() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                MERGE dbo.indice_paciente AS t
                USING (SELECT ? AS ci_hash, CAST(? AS uniqueidentifier) AS id_paciente,
                              ? AS cod_depto, ? AS nodo_origen) AS s
                ON t.ci_hash = s.ci_hash
                WHEN MATCHED THEN
                    UPDATE SET cod_depto = s.cod_depto, nodo_origen = s.nodo_origen
                WHEN NOT MATCHED THEN
                    INSERT (ci_hash, id_paciente, cod_depto, nodo_origen)
                    VALUES (s.ci_hash, s.id_paciente, s.cod_depto, s.nodo_origen);
                """,
                (ci_hash, id_paciente, cod_depto, nodo_origen),
            )

    def buscar_indice_por_ci_hash(self, ci_hash: str) -> dict[str, Any] | None:
        with self.gestor.conexion_central() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT ci_hash, CAST(id_paciente AS varchar(36)) AS id_paciente,
                       cod_depto, nodo_origen
                FROM dbo.indice_paciente
                WHERE ci_hash = ?
                """,
                (ci_hash,),
            )
            filas = filas_a_dict(cur)
            return filas[0] if filas else None

    def upsert_paciente_publico(
        self, id_paciente: str, cod_depto: str, fecha_nac: Any, sexo: str
    ) -> None:
        with self.gestor.conexion_central() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                MERGE dbo.paciente_publico AS t
                USING (SELECT CAST(? AS uniqueidentifier) AS id_paciente,
                              ? AS cod_depto, CAST(? AS date) AS fecha_nac, ? AS sexo) AS s
                ON t.id_paciente = s.id_paciente
                WHEN NOT MATCHED THEN
                    INSERT (id_paciente, cod_depto, fecha_nac, sexo)
                    VALUES (s.id_paciente, s.cod_depto, s.fecha_nac, s.sexo);
                """,
                (id_paciente, cod_depto, fecha_nac, sexo),
            )

    def upsert_dosis(self, datos: dict[str, Any]) -> None:
        with self.gestor.conexion_central() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                MERGE dbo.dosis AS t
                USING (SELECT CAST(? AS uniqueidentifier) AS id_dosis,
                              CAST(? AS uniqueidentifier) AS id_paciente,
                              ? AS id_vacuna, ? AS nro_dosis, ? AS nro_lote,
                              ? AS cod_depto, ? AS id_centro,
                              CAST(? AS datetime2(0)) AS fecha_aplicacion, ? AS estado) AS s
                ON t.id_dosis = s.id_dosis
                WHEN NOT MATCHED THEN
                    INSERT (id_dosis, id_paciente, id_vacuna, nro_dosis, nro_lote,
                            cod_depto, id_centro, fecha_aplicacion, estado)
                    VALUES (s.id_dosis, s.id_paciente, s.id_vacuna, s.nro_dosis, s.nro_lote,
                            s.cod_depto, s.id_centro, s.fecha_aplicacion, s.estado);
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
                ),
            )

    def insertar_cola_contingencia(self, datos: dict[str, Any]) -> None:
        """Registra dosis en cola_contingencia de forma idempotente por id_dosis."""
        with self.gestor.conexion_central() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                IF NOT EXISTS (
                    SELECT 1 FROM dbo.cola_contingencia WHERE id_dosis = CAST(? AS uniqueidentifier)
                )
                BEGIN
                    INSERT INTO dbo.cola_contingencia
                        (id_evento, id_dosis, id_paciente, id_vacuna, nro_dosis, nro_lote,
                         cod_depto, id_centro, fecha_aplicacion, estado_sync, fecha_registro)
                    VALUES
                        (CAST(? AS uniqueidentifier), CAST(? AS uniqueidentifier),
                         CAST(? AS uniqueidentifier), ?, ?, ?, ?, ?,
                         CAST(? AS datetime2(0)), 'PENDIENTE', CAST(? AS datetime2(0)));
                END
                """,
                (
                    datos["id_dosis"],
                    datos["id_evento"],
                    datos["id_dosis"],
                    datos["id_paciente"],
                    int(datos["id_vacuna"]),
                    int(datos["nro_dosis"]),
                    datos["nro_lote"],
                    datos["cod_depto"],
                    int(datos["id_centro"]),
                    datos["fecha_aplicacion"],
                    datos["fecha_registro"],
                ),
            )

    def listar_cola_contingencia(self, solo_pendientes: bool = False) -> list[dict[str, Any]]:
        with self.gestor.conexion_central() as conn:
            cur = conn.cursor()
            filtro = "WHERE c.estado_sync = 'PENDIENTE'" if solo_pendientes else ""
            cur.execute(
                f"""
                SELECT CAST(c.id_evento AS varchar(36)) AS id_evento,
                       CAST(c.id_dosis AS varchar(36)) AS id_dosis,
                       CAST(c.id_paciente AS varchar(36)) AS id_paciente,
                       c.id_vacuna, v.nombre AS vacuna_nombre, c.nro_dosis, c.nro_lote,
                       c.cod_depto, c.id_centro, cs.nombre AS centro_nombre,
                       c.fecha_aplicacion, c.estado_sync, c.fecha_registro
                FROM dbo.cola_contingencia c
                LEFT JOIN dbo.vacuna_operativa v ON c.id_vacuna = v.id_vacuna
                LEFT JOIN dbo.centro_salud cs ON c.id_centro = cs.id_centro
                {filtro}
                ORDER BY c.fecha_registro DESC
                """
            )
            return filas_a_dict(cur)

    def marcar_contingencia_sincronizada(self, id_evento: str) -> None:
        with self.gestor.conexion_central() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                UPDATE dbo.cola_contingencia
                SET estado_sync = 'SINCRONIZADO'
                WHERE id_evento = CAST(? AS uniqueidentifier)
                """,
                (id_evento,),
            )

    def obtener_paciente_publico(self, id_paciente: str) -> dict[str, Any] | None:
        with self.gestor.conexion_central() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT CAST(p.id_paciente AS varchar(36)) AS id_paciente,
                       p.cod_depto, d.nombre AS departamento_nombre, p.fecha_nac, p.sexo
                FROM dbo.paciente_publico p
                INNER JOIN dbo.departamento d ON p.cod_depto = d.cod_depto
                WHERE p.id_paciente = CAST(? AS uniqueidentifier)
                """,
                (id_paciente,),
            )
            filas = filas_a_dict(cur)
            return filas[0] if filas else None

    def obtener_dosis_por_paciente(self, id_paciente: str) -> list[dict[str, Any]]:
        with self.gestor.conexion_central() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT CAST(d.id_dosis AS varchar(36)) AS id_dosis,
                       d.id_vacuna, v.nombre AS vacuna_nombre, v.enfermedad, v.dosis_esquema,
                       d.nro_dosis, d.nro_lote, d.cod_depto, d.id_centro,
                       cs.nombre AS centro_nombre, d.fecha_aplicacion, d.estado
                FROM dbo.dosis d
                INNER JOIN dbo.vacuna_operativa v ON d.id_vacuna = v.id_vacuna
                INNER JOIN dbo.centro_salud cs ON d.id_centro = cs.id_centro
                WHERE d.id_paciente = CAST(? AS uniqueidentifier)
                ORDER BY d.fecha_aplicacion ASC, d.nro_dosis ASC
                """,
                (id_paciente,),
            )
            return filas_a_dict(cur)

    def obtener_dosis_contingencia_pendientes_paciente(self, id_paciente: str) -> list[dict[str, Any]]:
        with self.gestor.conexion_central() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT CAST(c.id_dosis AS varchar(36)) AS id_dosis,
                       c.id_vacuna, v.nombre AS vacuna_nombre, v.enfermedad, v.dosis_esquema,
                       c.nro_dosis, c.nro_lote, c.cod_depto, c.id_centro,
                       cs.nombre AS centro_nombre, c.fecha_aplicacion,
                       'CONTINGENCIA (PENDIENTE)' AS estado
                FROM dbo.cola_contingencia c
                INNER JOIN dbo.vacuna_operativa v ON c.id_vacuna = v.id_vacuna
                INNER JOIN dbo.centro_salud cs ON c.id_centro = cs.id_centro
                WHERE c.id_paciente = CAST(? AS uniqueidentifier)
                  AND c.estado_sync = 'PENDIENTE'
                ORDER BY c.fecha_aplicacion ASC
                """,
                (id_paciente,),
            )
            return filas_a_dict(cur)

    def obtener_cobertura_vacunacion(
        self, cod_depto: str | None = None, id_vacuna: int | None = None
    ) -> list[dict[str, Any]]:
        """Consulta analítica A1 sobre réplicas consolidadas en 01N."""
        filtros: list[str] = []
        params: list[Any] = []
        if cod_depto:
            filtros.append("d.cod_depto = ?")
            params.append(cod_depto)
        if id_vacuna:
            filtros.append("d.id_vacuna = ?")
            params.append(id_vacuna)
        where_sql = f"WHERE {' AND '.join(filtros)}" if filtros else ""

        with self.gestor.conexion_central() as conn:
            cur = conn.cursor()
            cur.execute(
                f"""
                SELECT dep.cod_depto, dep.nombre AS departamento_nombre,
                       v.id_vacuna, v.nombre AS vacuna_nombre, v.enfermedad, v.dosis_esquema,
                       COUNT(DISTINCT d.id_paciente) AS personas_vacunadas,
                       COUNT(d.id_dosis) AS total_dosis_aplicadas,
                       SUM(CASE WHEN d.nro_dosis >= v.dosis_esquema THEN 1 ELSE 0 END) AS esquemas_completados
                FROM dbo.dosis d
                INNER JOIN dbo.departamento dep ON d.cod_depto = dep.cod_depto
                INNER JOIN dbo.vacuna_operativa v ON d.id_vacuna = v.id_vacuna
                {where_sql}
                GROUP BY dep.cod_depto, dep.nombre, v.id_vacuna, v.nombre, v.enfermedad, v.dosis_esquema
                ORDER BY dep.nombre, v.nombre
                """,
                params,
            )
            return filas_a_dict(cur)

    def obtener_esquemas_incompletos(self, cod_depto: str | None = None) -> list[dict[str, Any]]:
        """Consulta analítica A2 sobre 01N: personas con dosis aplicadas < dosis_esquema."""
        filtro = "WHERE p.cod_depto = ?" if cod_depto else ""
        params = [cod_depto] if cod_depto else []
        with self.gestor.conexion_central() as conn:
            cur = conn.cursor()
            cur.execute(
                f"""
                SELECT CAST(p.id_paciente AS varchar(36)) AS id_paciente,
                       p.cod_depto, dep.nombre AS departamento_nombre,
                       p.fecha_nac, p.sexo,
                       v.id_vacuna, v.nombre AS vacuna_nombre, v.dosis_esquema,
                       COUNT(d.id_dosis) AS dosis_aplicadas,
                       (v.dosis_esquema - COUNT(d.id_dosis)) AS dosis_faltantes,
                       MAX(d.fecha_aplicacion) AS ultima_dosis
                FROM dbo.dosis d
                INNER JOIN dbo.paciente_publico p ON d.id_paciente = p.id_paciente
                INNER JOIN dbo.departamento dep ON p.cod_depto = dep.cod_depto
                INNER JOIN dbo.vacuna_operativa v ON d.id_vacuna = v.id_vacuna
                {filtro}
                GROUP BY p.id_paciente, p.cod_depto, dep.nombre, p.fecha_nac, p.sexo,
                         v.id_vacuna, v.nombre, v.dosis_esquema
                HAVING COUNT(d.id_dosis) < v.dosis_esquema
                ORDER BY dosis_faltantes DESC, ultima_dosis ASC
                """,
                params,
            )
            return filas_a_dict(cur)

    def rastrear_lote_linked_server(self, nro_lote: str) -> list[dict[str, Any]]:
        """Consulta distribuida A3 exacta vía Linked Servers (T-SQL + OPENQUERY)."""
        lote_limpio = nro_lote.strip()
        if not _PATRON_LOTE.match(lote_limpio):
            raise ValueError("El número de lote solo puede contener letras, números, '.', '_' o '-'.")

        ls_02n = self.gestor.config.LINKED_SERVER_02N
        ls_03n = self.gestor.config.LINKED_SERVER_03N
        bd_03n = self.gestor.config.LINKED_BD_03N
        for ident in (ls_02n, ls_03n, bd_03n):
            if not _PATRON_IDENTIFICADOR.match(ident):
                raise ValueError(f"Identificador de Linked Server inválido: {ident}")

        sql = f"""
            SELECT
                CAST(p.id_paciente AS varchar(36)) AS id_paciente,
                p.ci, p.nombre, p.apellidos, p.telefono,
                d.cod_depto, d.id_vacuna, d.nro_dosis, d.nro_lote, d.fecha_aplicacion,
                '03N Occidente (Linked Server)' AS nodo_fuente
            FROM [{ls_03n}].[{bd_03n}].dbo.paciente_privado p
            INNER JOIN [{ls_03n}].[{bd_03n}].dbo.dosis d
                ON p.id_paciente = d.id_paciente
            WHERE d.nro_lote = '{lote_limpio}'
            UNION ALL
            SELECT
                id_paciente, ci, nombre, apellidos, telefono,
                cod_depto, id_vacuna, nro_dosis, nro_lote, fecha_aplicacion,
                '02N Oriente (OPENQUERY)' AS nodo_fuente
            FROM OPENQUERY([{ls_02n}], '
                SELECT
                    p.id_paciente::varchar(36) AS id_paciente,
                    p.ci, p.nombre, p.apellidos, p.telefono,
                    d.cod_depto, d.id_vacuna, d.nro_dosis, d.nro_lote, d.fecha_aplicacion
                FROM paciente_privado p
                INNER JOIN dosis d ON p.id_paciente = d.id_paciente
                WHERE d.nro_lote = ''{lote_limpio}''
            ')
        """
        with self.gestor.conexion_central() as conn:
            cur = conn.cursor()
            cur.execute(sql)
            return filas_a_dict(cur)

    def contar_tablas(self) -> dict[str, int]:
        tablas = [
            "departamento",
            "vacuna_operativa",
            "vacuna_regulatoria",
            "centro_salud",
            "paciente_publico",
            "dosis",
            "indice_paciente",
            "cola_contingencia",
        ]
        conteos: dict[str, int] = {}
        with self.gestor.conexion_central() as conn:
            cur = conn.cursor()
            for tabla in tablas:
                cur.execute(f"SELECT COUNT(*) FROM dbo.{tabla}")
                conteos[tabla] = int(cur.fetchone()[0])
            cur.execute("SELECT COUNT(*) FROM dbo.cola_contingencia WHERE estado_sync = 'PENDIENTE'")
            conteos["cola_pendiente"] = int(cur.fetchone()[0])
        return conteos

    def listar_pacientes_publicos(self, limite: int = 100) -> list[dict[str, Any]]:
        """Lista los pacientes consolidados en 01N Central (sin PII)."""
        with self.gestor.conexion_central() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT TOP (?)
                       CAST(p.id_paciente AS varchar(36)) AS id_paciente,
                       p.cod_depto, d.nombre AS departamento_nombre,
                       p.fecha_nac, p.sexo
                FROM dbo.paciente_publico p
                INNER JOIN dbo.departamento d ON p.cod_depto = d.cod_depto
                ORDER BY d.nombre ASC, p.fecha_nac DESC
                """,
                (limite,),
            )
            return filas_a_dict(cur)

    def listar_dosis_consolidadas(self, limite: int = 100) -> list[dict[str, Any]]:
        """Lista las dosis replicadas en 01N Central."""
        with self.gestor.conexion_central() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT TOP (?)
                       CAST(d.id_dosis AS varchar(36)) AS id_dosis,
                       CAST(d.id_paciente AS varchar(36)) AS id_paciente,
                       v.nombre AS vacuna_nombre, d.nro_dosis, v.dosis_esquema,
                       d.nro_lote, d.cod_depto, cs.nombre AS centro_nombre,
                       d.fecha_aplicacion, d.estado
                FROM dbo.dosis d
                INNER JOIN dbo.vacuna_operativa v ON d.id_vacuna = v.id_vacuna
                INNER JOIN dbo.centro_salud cs ON d.id_centro = cs.id_centro
                ORDER BY d.fecha_aplicacion DESC
                """,
                (limite,),
            )
            return filas_a_dict(cur)

    def listar_indice_pacientes(self, limite: int = 100) -> list[dict[str, Any]]:
        """Lista las entradas de enrutamiento (ci_hash -> id_paciente) en 01N Central."""
        with self.gestor.conexion_central() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT TOP (?)
                       i.ci_hash,
                       CAST(i.id_paciente AS varchar(36)) AS id_paciente,
                       i.cod_depto, d.nombre AS departamento_nombre,
                       i.nodo_origen
                FROM dbo.indice_paciente i
                INNER JOIN dbo.departamento d ON i.cod_depto = d.cod_depto
                ORDER BY i.nodo_origen ASC, i.cod_depto ASC
                """,
                (limite,),
            )
            return filas_a_dict(cur)
