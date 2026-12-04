-- ==============================================================================
-- NODO 03N OCCIDENTE (SQL SERVER - REGIONAL: LP, OR, PT, CH, TJ)
-- Base de datos: vacunacion_occidente
-- ==============================================================================

IF DB_ID(N'vacunacion_occidente') IS NULL
BEGIN
    CREATE DATABASE vacunacion_occidente;
END
GO

USE vacunacion_occidente;
GO

-- Migracion idempotente si la BD provenia de la version anterior
IF OBJECT_ID(N'dbo.fk_dosis_occ_pac', N'F') IS NOT NULL
    ALTER TABLE dbo.dosis DROP CONSTRAINT fk_dosis_occ_pac;
GO

IF OBJECT_ID(N'dbo.vacuna_operativa', N'U') IS NOT NULL
BEGIN
    IF OBJECT_ID(N'dbo.fk_dosis_occ_vac', N'F') IS NOT NULL
        ALTER TABLE dbo.dosis DROP CONSTRAINT fk_dosis_occ_vac;
    DROP TABLE dbo.vacuna_operativa;
END
GO

-- 1. Catalogo global: departamento
IF OBJECT_ID(N'dbo.departamento', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.departamento (
        cod_depto varchar(2) NOT NULL PRIMARY KEY,
        nombre    nvarchar(50) NOT NULL
    );
END
GO

-- 2. Catalogo global pequeno replicado completo en los 3 nodos: vacuna
IF OBJECT_ID(N'dbo.vacuna', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.vacuna (
        id_vacuna     int NOT NULL PRIMARY KEY,
        nombre        nvarchar(100) NOT NULL,
        enfermedad    nvarchar(100) NOT NULL,
        dosis_esquema int NOT NULL CHECK (dosis_esquema >= 1)
    );
END
GO

-- 3. Fragmento vertical operativo de Lote_Vacuna (SIN lote_regulatorio): lote_operativo
IF OBJECT_ID(N'dbo.lote_operativo', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.lote_operativo (
        nro_lote          nvarchar(50) NOT NULL PRIMARY KEY,
        id_vacuna         int NOT NULL,
        fecha_vencimiento date NOT NULL,
        estado_lote       varchar(20) NOT NULL CHECK (estado_lote IN ('ACTIVO', 'BLOQUEADO', 'VENCIDO')),
        CONSTRAINT fk_lote_occ_vacuna FOREIGN KEY (id_vacuna) REFERENCES dbo.vacuna(id_vacuna)
    );
END
GO

-- 4. Fragmento horizontal Occidente: centro_salud
IF OBJECT_ID(N'dbo.centro_salud', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.centro_salud (
        id_centro int NOT NULL PRIMARY KEY,
        nombre    nvarchar(120) NOT NULL,
        direccion nvarchar(200) NOT NULL,
        cod_depto varchar(2) NOT NULL,
        CONSTRAINT fk_centro_occ_depto FOREIGN KEY (cod_depto) REFERENCES dbo.departamento(cod_depto),
        CONSTRAINT chk_centro_occidente CHECK (cod_depto IN ('LP', 'OR', 'PT', 'CH', 'TJ'))
    );
END
GO

-- 5. Fragmento hibrido Occidente (parte publica): paciente_publico
IF OBJECT_ID(N'dbo.paciente_publico', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.paciente_publico (
        id_paciente uniqueidentifier NOT NULL PRIMARY KEY,
        cod_depto   varchar(2) NOT NULL,
        fecha_nac   date NOT NULL,
        sexo        char(1) NOT NULL CHECK (sexo IN ('M', 'F')),
        sync_01n    bit NOT NULL DEFAULT 0,
        CONSTRAINT fk_pac_pub_occ_depto FOREIGN KEY (cod_depto) REFERENCES dbo.departamento(cod_depto),
        CONSTRAINT chk_pac_pub_occidente CHECK (cod_depto IN ('LP', 'OR', 'PT', 'CH', 'TJ'))
    );
END
GO

-- 6. Fragmento hibrido Occidente (identidad privada, nunca se replica a 01N): paciente_privado
IF OBJECT_ID(N'dbo.paciente_privado', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.paciente_privado (
        id_paciente uniqueidentifier NOT NULL PRIMARY KEY,
        cod_depto   varchar(2) NOT NULL,
        ci          nvarchar(20) NOT NULL UNIQUE,
        nombre      nvarchar(80) NOT NULL,
        apellidos   nvarchar(100) NOT NULL,
        telefono    nvarchar(20) NULL,
        direccion   nvarchar(200) NULL,
        CONSTRAINT fk_pac_priv_occ_pub FOREIGN KEY (id_paciente) REFERENCES dbo.paciente_publico(id_paciente),
        CONSTRAINT fk_pac_priv_occ_depto FOREIGN KEY (cod_depto) REFERENCES dbo.departamento(cod_depto),
        CONSTRAINT chk_pac_priv_occidente CHECK (cod_depto IN ('LP', 'OR', 'PT', 'CH', 'TJ'))
    );
END
GO

-- 7. Fragmento horizontal Occidente (por centro vacunador): dosis
--    NOTA DE DISENO: id_paciente es referencia UUID sin FK local hacia paciente_publico
--    para permitir vacunar viajeros registrados en Oriente (02N) manteniendo autonomia local.
IF OBJECT_ID(N'dbo.dosis', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.dosis (
        id_dosis         uniqueidentifier NOT NULL PRIMARY KEY,
        id_paciente      uniqueidentifier NOT NULL,
        id_vacuna        int NOT NULL,
        nro_dosis        int NOT NULL CHECK (nro_dosis >= 1),
        nro_lote         nvarchar(50) NOT NULL,
        cod_depto        varchar(2) NOT NULL,
        id_centro        int NOT NULL,
        fecha_aplicacion datetime2(0) NOT NULL,
        estado           nvarchar(20) NOT NULL,
        sync_01n         bit NOT NULL DEFAULT 0,
        CONSTRAINT fk_dosis_occ_vac FOREIGN KEY (id_vacuna) REFERENCES dbo.vacuna(id_vacuna),
        CONSTRAINT fk_dosis_occ_lote FOREIGN KEY (nro_lote) REFERENCES dbo.lote_operativo(nro_lote),
        CONSTRAINT fk_dosis_occ_depto FOREIGN KEY (cod_depto) REFERENCES dbo.departamento(cod_depto),
        CONSTRAINT fk_dosis_occ_centro FOREIGN KEY (id_centro) REFERENCES dbo.centro_salud(id_centro),
        CONSTRAINT chk_dosis_occidente CHECK (cod_depto IN ('LP', 'OR', 'PT', 'CH', 'TJ'))
    );
END
GO

-- ==============================================================================
-- DATOS SEMILLA (IDEMPOTENTES)
-- ==============================================================================

MERGE dbo.departamento AS t
USING (VALUES
    ('SC', N'Santa Cruz'),
    ('BE', N'Beni'),
    ('PD', N'Pando'),
    ('CB', N'Cochabamba'),
    ('LP', N'La Paz'),
    ('OR', N'Oruro'),
    ('PT', N'Potosí'),
    ('CH', N'Chuquisaca'),
    ('TJ', N'Tarija')
) AS s (cod_depto, nombre)
ON t.cod_depto = s.cod_depto
WHEN NOT MATCHED THEN INSERT (cod_depto, nombre) VALUES (s.cod_depto, s.nombre);
GO

MERGE dbo.vacuna AS t
USING (VALUES
    (1, N'Pfizer-BioNTech Comirnaty', N'COVID-19', 2),
    (2, N'Sinopharm BBIBP-CorV', N'COVID-19', 2),
    (3, N'Sputnik V', N'COVID-19', 2),
    (4, N'AstraZeneca Vaxzevria', N'COVID-19', 2),
    (5, N'Janssen Ad26.COV2.S', N'COVID-19', 1),
    (6, N'BCG', N'Tuberculosis', 1),
    (7, N'Pentavalente', N'Difteria / Tétanos / Tosferina / Hib / HepB', 3)
) AS s (id_vacuna, nombre, enfermedad, dosis_esquema)
ON t.id_vacuna = s.id_vacuna
WHEN NOT MATCHED THEN INSERT (id_vacuna, nombre, enfermedad, dosis_esquema)
VALUES (s.id_vacuna, s.nombre, s.enfermedad, s.dosis_esquema);
GO

MERGE dbo.lote_operativo AS t
USING (VALUES
    (N'LOT-2026-X', 1, CAST('2028-06-30' AS date), 'ACTIVO'),
    (N'LOT-PFZ-08', 1, CAST('2028-08-31' AS date), 'ACTIVO'),
    (N'LOT-PFZ-09', 1, CAST('2028-09-30' AS date), 'ACTIVO'),
    (N'LOT-SIN-05', 2, CAST('2028-05-31' AS date), 'ACTIVO'),
    (N'LOT-SPU-02', 3, CAST('2028-04-30' AS date), 'ACTIVO'),
    (N'LOT-AZ-04',  4, CAST('2028-07-31' AS date), 'ACTIVO'),
    (N'LOT-JAN-01', 5, CAST('2028-10-31' AS date), 'ACTIVO'),
    (N'LOT-BCG-01', 6, CAST('2028-12-31' AS date), 'ACTIVO'),
    (N'LOT-PEN-03', 7, CAST('2028-11-30' AS date), 'ACTIVO'),
    (N'LOT-OBS-99', 4, CAST('2028-06-30' AS date), 'BLOQUEADO'),
    (N'LOT-VEN-25', 2, CAST('2025-12-31' AS date), 'VENCIDO')
) AS s (nro_lote, id_vacuna, fecha_vencimiento, estado_lote)
ON t.nro_lote = s.nro_lote
WHEN NOT MATCHED THEN INSERT (nro_lote, id_vacuna, fecha_vencimiento, estado_lote)
VALUES (s.nro_lote, s.id_vacuna, s.fecha_vencimiento, s.estado_lote);
GO

-- Reasegurar FKs tras cargar semillas (en migraciones sobre BD existente)
IF OBJECT_ID(N'dbo.fk_dosis_occ_vac', N'F') IS NULL
    ALTER TABLE dbo.dosis ADD CONSTRAINT fk_dosis_occ_vac FOREIGN KEY (id_vacuna) REFERENCES dbo.vacuna(id_vacuna);
IF OBJECT_ID(N'dbo.fk_dosis_occ_lote', N'F') IS NULL
    ALTER TABLE dbo.dosis ADD CONSTRAINT fk_dosis_occ_lote FOREIGN KEY (nro_lote) REFERENCES dbo.lote_operativo(nro_lote);
GO

MERGE dbo.centro_salud AS t
USING (VALUES
    (201, N'Hospital de Clínicas', N'Av. Saavedra N° 2245, La Paz', 'LP'),
    (202, N'Hospital General San Juan de Dios - ORU', N'Calle San Felipe N° 450, Oruro', 'OR'),
    (203, N'Hospital Daniel Bracamonte', N'Av. Italia s/n, Potosí', 'PT'),
    (204, N'Hospital Santa Bárbara', N'Calle Destacamento 111, Sucre', 'CH'),
    (205, N'Hospital Regional San Juan de Dios - TJA', N'Calle Bolívar N° 845, Tarija', 'TJ')
) AS s (id_centro, nombre, direccion, cod_depto)
ON t.id_centro = s.id_centro
WHEN NOT MATCHED THEN INSERT (id_centro, nombre, direccion, cod_depto)
VALUES (s.id_centro, s.nombre, s.direccion, s.cod_depto);
GO

MERGE dbo.paciente_publico AS t
USING (VALUES
    ('22222222-2222-4222-8222-000000000001', 'LP', CAST('1990-07-18' AS date), 'M', 1),
    ('22222222-2222-4222-8222-000000000002', 'OR', CAST('1995-02-28' AS date), 'F', 1),
    ('22222222-2222-4222-8222-000000000003', 'PT', CAST('1985-12-09' AS date), 'M', 1),
    ('22222222-2222-4222-8222-000000000004', 'TJ', CAST('2024-06-15' AS date), 'F', 1)
) AS s (id_paciente, cod_depto, fecha_nac, sexo, sync_01n)
ON t.id_paciente = CAST(s.id_paciente AS uniqueidentifier)
WHEN NOT MATCHED THEN INSERT (id_paciente, cod_depto, fecha_nac, sexo, sync_01n)
VALUES (CAST(s.id_paciente AS uniqueidentifier), s.cod_depto, s.fecha_nac, s.sexo, s.sync_01n);
GO

MERGE dbo.paciente_privado AS t
USING (VALUES
    ('22222222-2222-4222-8222-000000000001', 'LP', N'6002001', N'Jorge', N'Condori Apaza', N'71540011', N'Zona Miraflores, La Paz'),
    ('22222222-2222-4222-8222-000000000002', 'OR', N'6002002', N'Andrea', N'Nina Huanca', N'72488100', N'Av. 6 de Octubre, Oruro'),
    ('22222222-2222-4222-8222-000000000003', 'PT', N'6002003', N'Diego', N'Choque Paco', N'73812345', N'Villa Imperial, Potosí'),
    ('22222222-2222-4222-8222-000000000004', 'TJ', N'6002004', N'Sofía', N'Mendoza Arce', N'75109988', N'B/ San Roque, Tarija')
) AS s (id_paciente, cod_depto, ci, nombre, apellidos, telefono, direccion)
ON t.id_paciente = CAST(s.id_paciente AS uniqueidentifier)
WHEN NOT MATCHED THEN INSERT (id_paciente, cod_depto, ci, nombre, apellidos, telefono, direccion)
VALUES (CAST(s.id_paciente AS uniqueidentifier), s.cod_depto, s.ci, s.nombre, s.apellidos, s.telefono, s.direccion);
GO

MERGE dbo.dosis AS t
USING (VALUES
    ('bbbbbbbb-bbbb-4bbb-8bbb-000000000001', '22222222-2222-4222-8222-000000000001', 1, 1, N'LOT-2026-X', 'LP', 201, CAST('2026-01-20T10:00:00' AS datetime2(0)), N'APLICADA', 1),
    ('bbbbbbbb-bbbb-4bbb-8bbb-000000000002', '22222222-2222-4222-8222-000000000001', 1, 2, N'LOT-PFZ-09', 'LP', 201, CAST('2026-02-22T10:30:00' AS datetime2(0)), N'APLICADA', 1),
    ('bbbbbbbb-bbbb-4bbb-8bbb-000000000003', '22222222-2222-4222-8222-000000000002', 4, 1, N'LOT-AZ-04',  'OR', 202, CAST('2026-03-11T15:10:00' AS datetime2(0)), N'APLICADA', 1),
    ('bbbbbbbb-bbbb-4bbb-8bbb-000000000004', '22222222-2222-4222-8222-000000000003', 1, 1, N'LOT-2026-X', 'PT', 203, CAST('2026-03-25T16:00:00' AS datetime2(0)), N'APLICADA', 1),
    ('bbbbbbbb-bbbb-4bbb-8bbb-000000000005', '22222222-2222-4222-8222-000000000004', 7, 1, N'LOT-PEN-03', 'TJ', 205, CAST('2026-04-10T09:00:00' AS datetime2(0)), N'APLICADA', 1),
    ('bbbbbbbb-bbbb-4bbb-8bbb-000000000006', '22222222-2222-4222-8222-000000000004', 7, 2, N'LOT-PEN-03', 'TJ', 205, CAST('2026-06-10T09:15:00' AS datetime2(0)), N'APLICADA', 1)
) AS s (id_dosis, id_paciente, id_vacuna, nro_dosis, nro_lote, cod_depto, id_centro, fecha_aplicacion, estado, sync_01n)
ON t.id_dosis = CAST(s.id_dosis AS uniqueidentifier)
WHEN NOT MATCHED THEN INSERT (id_dosis, id_paciente, id_vacuna, nro_dosis, nro_lote, cod_depto, id_centro, fecha_aplicacion, estado, sync_01n)
VALUES (CAST(s.id_dosis AS uniqueidentifier), CAST(s.id_paciente AS uniqueidentifier), s.id_vacuna, s.nro_dosis, s.nro_lote, s.cod_depto, s.id_centro, s.fecha_aplicacion, s.estado, s.sync_01n);
GO

-- ==============================================================================
-- SEGURIDAD REGIONAL (FRAGMENTACION HIBRIDA CON ROLES SQL DIFERENCIADOS)
-- Rol analitico regional: accede a paciente_publico y estadisticas, SIN acceso a PII.
-- ==============================================================================
IF DATABASE_PRINCIPAL_ID(N'rol_analitica_occidente') IS NULL
    CREATE ROLE rol_analitica_occidente;
GO

GRANT SELECT ON dbo.departamento     TO rol_analitica_occidente;
GRANT SELECT ON dbo.vacuna           TO rol_analitica_occidente;
GRANT SELECT ON dbo.lote_operativo   TO rol_analitica_occidente;
GRANT SELECT ON dbo.centro_salud     TO rol_analitica_occidente;
GRANT SELECT ON dbo.paciente_publico TO rol_analitica_occidente;
GRANT SELECT ON dbo.dosis            TO rol_analitica_occidente;
DENY SELECT, INSERT, UPDATE, DELETE ON dbo.paciente_privado TO rol_analitica_occidente;
GO
