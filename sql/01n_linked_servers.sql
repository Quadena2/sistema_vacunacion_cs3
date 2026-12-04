-- ==============================================================================
-- LINKED SERVERS EN 01N CENTRAL (SQL SERVER WINDOWS) PARA CONSULTA A3
-- Ejecutar en SQL Server 01N Central despues de:
--   1) Instalar psqlODBC (64-bit) en la PC de 01N Central.
--   2) Crear las BD en 02N (PostgreSQL) y 03N (SQL Server).
--   3) Reemplazar las IPs y credenciales de ejemplo abajo por las reales / VPN.
-- ==============================================================================

USE master;
GO

-- ------------------------------------------------------------------------------
-- 1. Linked Server hacia 02N Oriente (PostgreSQL via MSDASQL + psqlODBC 64-bit)
-- ------------------------------------------------------------------------------
IF EXISTS (SELECT 1 FROM sys.servers WHERE name = N'02N_ORIENTE_PG')
    EXEC master.dbo.sp_dropserver @server = N'02N_ORIENTE_PG', @droplogins = 'droplogins';
GO

-- Configuracion para Postgres: reemplaza Server (IP Tailscale de 02N) y Pwd por los reales
EXEC master.dbo.sp_addlinkedserver
    @server     = N'02N_ORIENTE_PG',
    @srvproduct = N'PostgreSQL',
    @provider   = N'MSDASQL',
    @provstr    = N'Driver={PostgreSQL Unicode(x64)};Server=100.x.x.2;Port=5432;Database=vacunacion_oriente;Uid=postgres;Pwd=<CLAVE_POSTGRES_02N>;';
GO

EXEC master.dbo.sp_serveroption @server = N'02N_ORIENTE_PG', @optname = N'rpc', @optvalue = N'true';
EXEC master.dbo.sp_serveroption @server = N'02N_ORIENTE_PG', @optname = N'rpc out', @optvalue = N'true';
GO

-- ------------------------------------------------------------------------------
-- 2. Linked Server hacia 03N Occidente (SQL Server via OLE DB / MSOLEDBSQL)
-- ------------------------------------------------------------------------------
IF EXISTS (SELECT 1 FROM sys.servers WHERE name = N'03N_OCCIDENTE')
    EXEC master.dbo.sp_dropserver @server = N'03N_OCCIDENTE', @droplogins = 'droplogins';
GO

-- Nota: Por Tailscale coloca la IP fija de 03N con puerto (ej. 100.x.x.3,1433) y configura sp_addlinkedsrvlogin.
-- Para pruebas locales en la misma instancia, cambia @datasrc a localhost\SQLEXPRESS.
EXEC master.dbo.sp_addlinkedserver
    @server     = N'03N_OCCIDENTE',
    @srvproduct = N'',
    @provider   = N'SQLNCLI11', -- Tambien puede usarse MSOLEDBSQL segun el entorno
    @datasrc    = N'100.x.x.3,1433';
GO

-- Autenticacion SQL remota para 03N (descomenta y coloca tus credenciales reales):
-- EXEC master.dbo.sp_addlinkedsrvlogin
--     @rmtsrvname  = N'03N_OCCIDENTE',
--     @useself     = N'False',
--     @rmtuser     = N'vacunacion_user',
--     @rmtpassword = N'<CLAVE_SQL_03N>';

EXEC master.dbo.sp_serveroption @server = N'03N_OCCIDENTE', @optname = N'rpc', @optvalue = N'true';
EXEC master.dbo.sp_serveroption @server = N'03N_OCCIDENTE', @optname = N'rpc out', @optvalue = N'true';
GO

-- ------------------------------------------------------------------------------
-- 3. Prueba de conectividad y Consulta Distribuida A3 (Anexo 9.2)
--    Usa LEFT JOIN (viajeros), suma cola_contingencia PENDIENTE y cruza con lote_regulatorio.
-- ------------------------------------------------------------------------------
-- EXEC master.dbo.sp_testlinkedserver @servername = N'02N_ORIENTE_PG';
-- EXEC master.dbo.sp_testlinkedserver @servername = N'03N_OCCIDENTE';

USE vacunacion_central;
GO

WITH dosis_lote AS (
    SELECT
        CAST(d.id_paciente AS varchar(36)) AS id_paciente,
        p.ci, p.nombre, p.apellidos, p.telefono,
        d.cod_depto, d.id_vacuna, d.nro_dosis, d.nro_lote, d.fecha_aplicacion,
        '03N Occidente (Linked Server)' AS nodo_fuente
    FROM [03N_OCCIDENTE].vacunacion_occidente.dbo.dosis d
    LEFT JOIN [03N_OCCIDENTE].vacunacion_occidente.dbo.paciente_privado p
        ON p.id_paciente = d.id_paciente
    WHERE d.nro_lote = 'LOT-2026-X'
    UNION ALL
    SELECT
        id_paciente, ci, nombre, apellidos, telefono,
        cod_depto, id_vacuna, nro_dosis, nro_lote, fecha_aplicacion,
        '02N Oriente (OPENQUERY)' AS nodo_fuente
    FROM OPENQUERY([02N_ORIENTE_PG], '
        SELECT
            d.id_paciente::varchar(36) AS id_paciente,
            p.ci, p.nombre, p.apellidos, p.telefono,
            d.cod_depto, d.id_vacuna, d.nro_dosis, d.nro_lote, d.fecha_aplicacion
        FROM dosis d
        LEFT JOIN paciente_privado p ON p.id_paciente = d.id_paciente
        WHERE d.nro_lote = ''LOT-2026-X''
    ')
    UNION ALL
    SELECT
        CAST(c.id_paciente AS varchar(36)) AS id_paciente,
        NULL AS ci, NULL AS nombre, NULL AS apellidos, NULL AS telefono,
        c.cod_depto, c.id_vacuna, c.nro_dosis, c.nro_lote, c.fecha_aplicacion,
        '01N Cola Contingencia (PENDIENTE)' AS nodo_fuente
    FROM dbo.cola_contingencia c
    WHERE c.nro_lote = 'LOT-2026-X' AND c.estado_sync = 'PENDIENTE'
)
SELECT
    dl.*,
    v.nombre AS vacuna_nombre,
    lr.fabricante,
    lr.temp_conservacion,
    lr.registro_sanitario,
    lr.proveedor,
    lr.nro_contrato,
    lr.dictamen_calidad
FROM dosis_lote dl
LEFT JOIN dbo.vacuna v ON dl.id_vacuna = v.id_vacuna
LEFT JOIN dbo.lote_regulatorio lr ON dl.nro_lote = lr.nro_lote;
GO
