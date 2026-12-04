-- ==============================================================================
-- NODO 01N CENTRAL (SQL SERVER - COORDINADOR Y ANALITICA NACIONAL)
-- Base de datos: vacunacion_central
-- Fragmentacion:
--   - Catalogos replicados completos: departamento, vacuna
--   - Fragmentacion Vertical (Lote_Vacuna): lote_operativo (3 nodos) + lote_regulatorio (solo 01N)
--   - Replicas consolidadas: centro_salud, paciente_publico (sin PII), dosis
--   - Soporte distribuido: indice_paciente (SHA-256), cola_contingencia
-- ==============================================================================

IF DB_ID(N'vacunacion_central') IS NULL
BEGIN
    CREATE DATABASE vacunacion_central;
END
GO

USE vacunacion_central;
GO

-- Limpieza segura si la BD provenia de la version anterior (vista dbo.vacuna / vacuna_regulatoria)
IF OBJECT_ID(N'dbo.vacuna', N'V') IS NOT NULL
    DROP VIEW dbo.vacuna;
GO

IF OBJECT_ID(N'dbo.vacuna_regulatoria', N'U') IS NOT NULL
    DROP TABLE dbo.vacuna_regulatoria;
GO

IF OBJECT_ID(N'dbo.vacuna_operativa', N'U') IS NOT NULL
BEGIN
    IF OBJECT_ID(N'dbo.fk_dosis_vac', N'F') IS NOT NULL
        ALTER TABLE dbo.dosis DROP CONSTRAINT fk_dosis_vac;
    IF OBJECT_ID(N'dbo.fk_cola_vac', N'F') IS NOT NULL
        ALTER TABLE dbo.cola_contingencia DROP CONSTRAINT fk_cola_vac;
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

-- 3. Fragmento vertical operativo de Lote_Vacuna (replicado en 01N, 02N y 03N): lote_operativo
IF OBJECT_ID(N'dbo.lote_operativo', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.lote_operativo (
        nro_lote          nvarchar(50) NOT NULL PRIMARY KEY,
        id_vacuna         int NOT NULL,
        fecha_vencimiento date NOT NULL,
        estado_lote       varchar(20) NOT NULL CHECK (estado_lote IN ('ACTIVO', 'BLOQUEADO', 'VENCIDO')),
        CONSTRAINT fk_lote_op_vacuna FOREIGN KEY (id_vacuna) REFERENCES dbo.vacuna(id_vacuna)
    );
END
GO

-- 4. Fragmento vertical exclusivo de 01N Central (AGEMED / compras / cadena de frio): lote_regulatorio
IF OBJECT_ID(N'dbo.lote_regulatorio', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.lote_regulatorio (
        nro_lote           nvarchar(50) NOT NULL PRIMARY KEY,
        fabricante         nvarchar(120) NOT NULL,
        temp_conservacion  nvarchar(50) NOT NULL,
        registro_sanitario nvarchar(60) NOT NULL,
        proveedor          nvarchar(140) NOT NULL,
        nro_contrato       nvarchar(60) NOT NULL,
        costo_unitario_usd decimal(10, 2) NOT NULL CHECK (costo_unitario_usd >= 0),
        dictamen_calidad   nvarchar(250) NOT NULL,
        CONSTRAINT fk_lote_reg_op FOREIGN KEY (nro_lote) REFERENCES dbo.lote_operativo(nro_lote)
    );
END
GO

-- 5. Catalogo consolidado nacional: centro_salud
IF OBJECT_ID(N'dbo.centro_salud', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.centro_salud (
        id_centro int NOT NULL PRIMARY KEY,
        nombre    nvarchar(120) NOT NULL,
        direccion nvarchar(200) NOT NULL,
        cod_depto varchar(2) NOT NULL,
        CONSTRAINT fk_centro_depto FOREIGN KEY (cod_depto) REFERENCES dbo.departamento(cod_depto)
    );
END
GO

-- 6. Replica consolidada nacional sin PII: paciente_publico
IF OBJECT_ID(N'dbo.paciente_publico', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.paciente_publico (
        id_paciente uniqueidentifier NOT NULL PRIMARY KEY,
        cod_depto   varchar(2) NOT NULL,
        fecha_nac   date NOT NULL,
        sexo        char(1) NOT NULL CHECK (sexo IN ('M', 'F')),
        CONSTRAINT fk_pac_pub_depto FOREIGN KEY (cod_depto) REFERENCES dbo.departamento(cod_depto)
    );
END
GO

-- 7. Replica consolidada asincrona: dosis (mantiene FK global a paciente_publico y lote_operativo)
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
        CONSTRAINT fk_dosis_pac FOREIGN KEY (id_paciente) REFERENCES dbo.paciente_publico(id_paciente),
        CONSTRAINT fk_dosis_vac FOREIGN KEY (id_vacuna) REFERENCES dbo.vacuna(id_vacuna),
        CONSTRAINT fk_dosis_lote FOREIGN KEY (nro_lote) REFERENCES dbo.lote_operativo(nro_lote),
        CONSTRAINT fk_dosis_depto FOREIGN KEY (cod_depto) REFERENCES dbo.departamento(cod_depto),
        CONSTRAINT fk_dosis_centro FOREIGN KEY (id_centro) REFERENCES dbo.centro_salud(id_centro)
    );
END
GO

-- 8. Indice de enrutamiento y respaldo T3 / viajeros (sin CI en claro ni nombres)
IF OBJECT_ID(N'dbo.indice_paciente', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.indice_paciente (
        ci_hash     varchar(64) NOT NULL PRIMARY KEY,
        id_paciente uniqueidentifier NOT NULL UNIQUE,
        cod_depto   varchar(2) NOT NULL,
        nodo_origen varchar(10) NOT NULL CHECK (nodo_origen IN ('02N', '03N')),
        CONSTRAINT fk_indice_depto FOREIGN KEY (cod_depto) REFERENCES dbo.departamento(cod_depto)
    );
END
GO

-- 9. Cola temporal de contingencia T1 (sin FK estricta en id_dosis/id_paciente/nro_lote para tolerancia a fallos)
IF OBJECT_ID(N'dbo.cola_contingencia', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.cola_contingencia (
        id_evento        uniqueidentifier NOT NULL PRIMARY KEY,
        id_dosis         uniqueidentifier NOT NULL UNIQUE,
        id_paciente      uniqueidentifier NOT NULL,
        id_vacuna        int NOT NULL,
        nro_dosis        int NOT NULL CHECK (nro_dosis >= 1),
        nro_lote         nvarchar(50) NOT NULL,
        cod_depto        varchar(2) NOT NULL,
        id_centro        int NOT NULL,
        fecha_aplicacion datetime2(0) NOT NULL,
        estado_sync      varchar(20) NOT NULL CHECK (estado_sync IN ('PENDIENTE', 'SINCRONIZADO')),
        fecha_registro   datetime2(0) NOT NULL,
        CONSTRAINT fk_cola_vac FOREIGN KEY (id_vacuna) REFERENCES dbo.vacuna(id_vacuna),
        CONSTRAINT fk_cola_depto FOREIGN KEY (cod_depto) REFERENCES dbo.departamento(cod_depto),
        CONSTRAINT fk_cola_centro FOREIGN KEY (id_centro) REFERENCES dbo.centro_salud(id_centro)
    );
END
GO

-- Vista logica lote_vacuna (reconstruccion sin perdida de la fragmentacion vertical)
CREATE OR ALTER VIEW dbo.lote_vacuna AS
SELECT
    o.nro_lote,
    o.id_vacuna,
    v.nombre AS vacuna_nombre,
    v.enfermedad,
    v.dosis_esquema,
    o.fecha_vencimiento,
    o.estado_lote,
    r.fabricante,
    r.temp_conservacion,
    r.registro_sanitario,
    r.proveedor,
    r.nro_contrato,
    r.costo_unitario_usd,
    r.dictamen_calidad
FROM dbo.lote_operativo o
INNER JOIN dbo.lote_regulatorio r ON o.nro_lote = r.nro_lote
INNER JOIN dbo.vacuna v ON o.id_vacuna = v.id_vacuna;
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

MERGE dbo.lote_regulatorio AS t
USING (VALUES
    (N'LOT-2026-X', N'Pfizer Inc. / BioNTech',       N'-70°C a -60°C', N'AGEMED-BOL-2026-001', N'COVAX / OPS Bolivia',          N'CONT-MSYD-2026-014', CAST(11.50 AS decimal(10,2)), N'Aprobado con observacion preventiva en vigilancia post-aplicacion'),
    (N'LOT-PFZ-08', N'Pfizer Inc. / BioNTech',       N'-70°C a -60°C', N'AGEMED-BOL-2026-002', N'COVAX / OPS Bolivia',          N'CONT-MSYD-2026-019', CAST(11.50 AS decimal(10,2)), N'Liberado por AGEMED - cadena de frio verificada'),
    (N'LOT-PFZ-09', N'Pfizer Inc. / BioNTech',       N'-70°C a -60°C', N'AGEMED-BOL-2026-003', N'COVAX / OPS Bolivia',          N'CONT-MSYD-2026-022', CAST(11.40 AS decimal(10,2)), N'Liberado por AGEMED - control de esterilidad conforme'),
    (N'LOT-SIN-05', N'Sinopharm CNBG',               N'2°C a 8°C',     N'AGEMED-BOL-2026-004', N'China National Biotec Group',  N'CONT-MSYD-2026-031', CAST(9.20  AS decimal(10,2)), N'Liberado por AGEMED - estabilidad termica conforme'),
    (N'LOT-SPU-02', N'Centro Nacional Gamaleya',     N'-18°C',         N'AGEMED-BOL-2026-005', N'RDIF / Human Vaccine LLC',     N'CONT-MSYD-2026-008', CAST(9.95  AS decimal(10,2)), N'Liberado por AGEMED - control microbiologico aprobado'),
    (N'LOT-AZ-04',  N'AstraZeneca / Univ. Oxford',   N'2°C a 8°C',     N'AGEMED-BOL-2026-006', N'Fondo Rotatorio OPS',          N'CONT-MSYD-2026-040', CAST(4.00  AS decimal(10,2)), N'Liberado por AGEMED - certificado de analisis conforme'),
    (N'LOT-JAN-01', N'Janssen Pharmaceutica',        N'2°C a 8°C',     N'AGEMED-BOL-2026-007', N'COVAX / Janssen Global',       N'CONT-MSYD-2026-045', CAST(8.50  AS decimal(10,2)), N'Liberado por AGEMED - esquema monodosis validado'),
    (N'LOT-BCG-01', N'Serum Institute of India',     N'2°C a 8°C',     N'AGEMED-PAI-2026-010', N'Fondo Rotatorio OPS (PAI)',    N'CONT-PAI-2026-003',  CAST(1.35  AS decimal(10,2)), N'Liberado por AGEMED - lote oficial PAI nacional'),
    (N'LOT-PEN-03', N'GlaxoSmithKline Biologicals',  N'2°C a 8°C',     N'AGEMED-PAI-2026-011', N'Fondo Rotatorio OPS (PAI)',    N'CONT-PAI-2026-007',  CAST(2.80  AS decimal(10,2)), N'Liberado por AGEMED - lote oficial PAI infantil'),
    (N'LOT-OBS-99', N'AstraZeneca / Univ. Oxford',   N'2°C a 8°C',     N'AGEMED-BOL-2026-099', N'Importadora Biomedica Sur',    N'CONT-MSYD-2026-099', CAST(4.10  AS decimal(10,2)), N'BLOQUEADO por AGEMED: desvio de cadena de frio en almacenaje'),
    (N'LOT-VEN-25', N'Sinopharm CNBG',               N'2°C a 8°C',     N'AGEMED-BOL-2024-088', N'China National Biotec Group',  N'CONT-MSYD-2024-052', CAST(9.10  AS decimal(10,2)), N'INHABILITADO: lote caducado el 2025-12-31')
) AS s (nro_lote, fabricante, temp_conservacion, registro_sanitario, proveedor, nro_contrato, costo_unitario_usd, dictamen_calidad)
ON t.nro_lote = s.nro_lote
WHEN NOT MATCHED THEN INSERT (nro_lote, fabricante, temp_conservacion, registro_sanitario, proveedor, nro_contrato, costo_unitario_usd, dictamen_calidad)
VALUES (s.nro_lote, s.fabricante, s.temp_conservacion, s.registro_sanitario, s.proveedor, s.nro_contrato, s.costo_unitario_usd, s.dictamen_calidad);
GO

-- Reasegurar FKs en caso de migracion sobre BD existente
IF OBJECT_ID(N'dbo.fk_dosis_vac', N'F') IS NULL
    ALTER TABLE dbo.dosis ADD CONSTRAINT fk_dosis_vac FOREIGN KEY (id_vacuna) REFERENCES dbo.vacuna(id_vacuna);
IF OBJECT_ID(N'dbo.fk_dosis_lote', N'F') IS NULL
    ALTER TABLE dbo.dosis ADD CONSTRAINT fk_dosis_lote FOREIGN KEY (nro_lote) REFERENCES dbo.lote_operativo(nro_lote);
IF OBJECT_ID(N'dbo.fk_cola_vac', N'F') IS NULL
    ALTER TABLE dbo.cola_contingencia ADD CONSTRAINT fk_cola_vac FOREIGN KEY (id_vacuna) REFERENCES dbo.vacuna(id_vacuna);
GO

MERGE dbo.centro_salud AS t
USING (VALUES
    (101, N'Hospital San Juan de Dios - SCZ', N'Av. Cuéllar N° 120, Santa Cruz', 'SC'),
    (102, N'Hospital Germán Busch', N'Av. 6 de Agosto s/n, Trinidad', 'BE'),
    (103, N'Hospital Roberto Galindo Terán', N'Av. 9 de Febrero, Cobija', 'PD'),
    (104, N'Hospital Clínico Viedma', N'Calle Venezuela N° 150, Cochabamba', 'CB'),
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
    ('11111111-1111-4111-8111-000000000001', 'SC', CAST('1994-05-12' AS date), 'M'),
    ('11111111-1111-4111-8111-000000000002', 'CB', CAST('1998-09-21' AS date), 'F'),
    ('11111111-1111-4111-8111-000000000003', 'BE', CAST('1988-03-14' AS date), 'M'),
    ('11111111-1111-4111-8111-000000000004', 'PD', CAST('2001-11-03' AS date), 'F'),
    ('22222222-2222-4222-8222-000000000001', 'LP', CAST('1990-07-18' AS date), 'M'),
    ('22222222-2222-4222-8222-000000000002', 'OR', CAST('1995-02-28' AS date), 'F'),
    ('22222222-2222-4222-8222-000000000003', 'PT', CAST('1985-12-09' AS date), 'M'),
    ('22222222-2222-4222-8222-000000000004', 'TJ', CAST('2024-06-15' AS date), 'F')
) AS s (id_paciente, cod_depto, fecha_nac, sexo)
ON t.id_paciente = CAST(s.id_paciente AS uniqueidentifier)
WHEN NOT MATCHED THEN INSERT (id_paciente, cod_depto, fecha_nac, sexo)
VALUES (CAST(s.id_paciente AS uniqueidentifier), s.cod_depto, s.fecha_nac, s.sexo);
GO

MERGE dbo.indice_paciente AS t
USING (VALUES
    ('66034c25daf2a183414e6226df83b661290aa83c74633b4abaf793f15c60d6f2', '11111111-1111-4111-8111-000000000001', 'SC', '02N'),
    ('ad7f8d238ca27411ec71f2bc5f41f7cd4895beab373f6cc8c6d2c19044a9761f', '11111111-1111-4111-8111-000000000002', 'CB', '02N'),
    ('51a6c17cf16c83336290db9767a078cf502e6d6f15060de58ee38e1d863f2ef9', '11111111-1111-4111-8111-000000000003', 'BE', '02N'),
    ('d383f50b52befc4dc92e6517409d3a6aaa47dad08597bf0068909b5846dc5358', '11111111-1111-4111-8111-000000000004', 'PD', '02N'),
    ('9126abab5f3f4660769d40366cf9866d190083e580f052ef5622b5c77c27fe15', '22222222-2222-4222-8222-000000000001', 'LP', '03N'),
    ('7388fa15c65f0a36f336de4864e6c2316a431249f21eb69777c7f19cb1853c93', '22222222-2222-4222-8222-000000000002', 'OR', '03N'),
    ('49e2a4b5a0e2f095616c836eedcc1226e9c8f6c2d7dfde103cb6d9b0ef42af8f', '22222222-2222-4222-8222-000000000003', 'PT', '03N'),
    ('44420c94d9247bcdd09129af526875fe5d1dfd32581cae17a60973afe6579301', '22222222-2222-4222-8222-000000000004', 'TJ', '03N')
) AS s (ci_hash, id_paciente, cod_depto, nodo_origen)
ON t.ci_hash = s.ci_hash
WHEN NOT MATCHED THEN INSERT (ci_hash, id_paciente, cod_depto, nodo_origen)
VALUES (s.ci_hash, CAST(s.id_paciente AS uniqueidentifier), s.cod_depto, s.nodo_origen);
GO

MERGE dbo.dosis AS t
USING (VALUES
    ('aaaaaaaa-aaaa-4aaa-8aaa-000000000001', '11111111-1111-4111-8111-000000000001', 1, 1, N'LOT-2026-X', 'SC', 101, CAST('2026-01-15T09:30:00' AS datetime2(0)), N'APLICADA'),
    ('aaaaaaaa-aaaa-4aaa-8aaa-000000000002', '11111111-1111-4111-8111-000000000001', 1, 2, N'LOT-PFZ-08', 'SC', 101, CAST('2026-02-15T10:15:00' AS datetime2(0)), N'APLICADA'),
    ('aaaaaaaa-aaaa-4aaa-8aaa-000000000003', '11111111-1111-4111-8111-000000000002', 1, 1, N'LOT-2026-X', 'CB', 104, CAST('2026-03-05T11:00:00' AS datetime2(0)), N'APLICADA'),
    ('aaaaaaaa-aaaa-4aaa-8aaa-000000000004', '11111111-1111-4111-8111-000000000003', 5, 1, N'LOT-JAN-01', 'BE', 102, CAST('2026-03-20T14:20:00' AS datetime2(0)), N'APLICADA'),
    ('aaaaaaaa-aaaa-4aaa-8aaa-000000000005', '11111111-1111-4111-8111-000000000004', 3, 1, N'LOT-SPU-02', 'PD', 103, CAST('2026-04-02T08:45:00' AS datetime2(0)), N'APLICADA'),
    ('bbbbbbbb-bbbb-4bbb-8bbb-000000000001', '22222222-2222-4222-8222-000000000001', 1, 1, N'LOT-2026-X', 'LP', 201, CAST('2026-01-20T10:00:00' AS datetime2(0)), N'APLICADA'),
    ('bbbbbbbb-bbbb-4bbb-8bbb-000000000002', '22222222-2222-4222-8222-000000000001', 1, 2, N'LOT-PFZ-09', 'LP', 201, CAST('2026-02-22T10:30:00' AS datetime2(0)), N'APLICADA'),
    ('bbbbbbbb-bbbb-4bbb-8bbb-000000000003', '22222222-2222-4222-8222-000000000002', 4, 1, N'LOT-AZ-04',  'OR', 202, CAST('2026-03-11T15:10:00' AS datetime2(0)), N'APLICADA'),
    ('bbbbbbbb-bbbb-4bbb-8bbb-000000000004', '22222222-2222-4222-8222-000000000003', 1, 1, N'LOT-2026-X', 'PT', 203, CAST('2026-03-25T16:00:00' AS datetime2(0)), N'APLICADA'),
    ('bbbbbbbb-bbbb-4bbb-8bbb-000000000005', '22222222-2222-4222-8222-000000000004', 7, 1, N'LOT-PEN-03', 'TJ', 205, CAST('2026-04-10T09:00:00' AS datetime2(0)), N'APLICADA'),
    ('bbbbbbbb-bbbb-4bbb-8bbb-000000000006', '22222222-2222-4222-8222-000000000004', 7, 2, N'LOT-PEN-03', 'TJ', 205, CAST('2026-06-10T09:15:00' AS datetime2(0)), N'APLICADA')
) AS s (id_dosis, id_paciente, id_vacuna, nro_dosis, nro_lote, cod_depto, id_centro, fecha_aplicacion, estado)
ON t.id_dosis = CAST(s.id_dosis AS uniqueidentifier)
WHEN NOT MATCHED THEN INSERT (id_dosis, id_paciente, id_vacuna, nro_dosis, nro_lote, cod_depto, id_centro, fecha_aplicacion, estado)
VALUES (CAST(s.id_dosis AS uniqueidentifier), CAST(s.id_paciente AS uniqueidentifier), s.id_vacuna, s.nro_dosis, s.nro_lote, s.cod_depto, s.id_centro, s.fecha_aplicacion, s.estado);
GO
