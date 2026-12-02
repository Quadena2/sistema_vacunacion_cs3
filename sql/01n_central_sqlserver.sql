-- ==============================================================================
-- NODO 01N CENTRAL (SQL SERVER - COORDINADOR Y ANALITICA NACIONAL)
-- Base de datos: vacunacion_central
-- ==============================================================================

IF DB_ID(N'vacunacion_central') IS NULL
BEGIN
    CREATE DATABASE vacunacion_central;
END
GO

USE vacunacion_central;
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

-- 2. Fragmento vertical operativo: vacuna_operativa (replica global)
IF OBJECT_ID(N'dbo.vacuna_operativa', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.vacuna_operativa (
        id_vacuna     int NOT NULL PRIMARY KEY,
        nombre        nvarchar(100) NOT NULL,
        enfermedad    nvarchar(100) NOT NULL,
        dosis_esquema int NOT NULL CHECK (dosis_esquema >= 1)
    );
END
GO

-- 3. Fragmento vertical exclusivo de 01N: vacuna_regulatoria
IF OBJECT_ID(N'dbo.vacuna_regulatoria', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.vacuna_regulatoria (
        id_vacuna          int NOT NULL PRIMARY KEY,
        fabricante         nvarchar(120) NOT NULL,
        temp_conservacion  nvarchar(50) NOT NULL,
        registro_sanitario nvarchar(50) NOT NULL,
        CONSTRAINT fk_vacuna_reg_op FOREIGN KEY (id_vacuna) REFERENCES dbo.vacuna_operativa(id_vacuna)
    );
END
GO

-- 4. Catalogo consolidado nacional: centro_salud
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

-- 5. Replica consolidada nacional sin PII: paciente_publico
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

-- 6. Replica consolidada asincrona: dosis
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
        CONSTRAINT fk_dosis_vac FOREIGN KEY (id_vacuna) REFERENCES dbo.vacuna_operativa(id_vacuna),
        CONSTRAINT fk_dosis_depto FOREIGN KEY (cod_depto) REFERENCES dbo.departamento(cod_depto),
        CONSTRAINT fk_dosis_centro FOREIGN KEY (id_centro) REFERENCES dbo.centro_salud(id_centro)
    );
END
GO

-- 7. Indice de enrutamiento y respaldo T3 (sin CI en claro ni nombres)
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

-- 8. Cola temporal de contingencia T1 (sin FK estricta en id_dosis/id_paciente para tolerancia a fallos)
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
        CONSTRAINT fk_cola_vac FOREIGN KEY (id_vacuna) REFERENCES dbo.vacuna_operativa(id_vacuna),
        CONSTRAINT fk_cola_depto FOREIGN KEY (cod_depto) REFERENCES dbo.departamento(cod_depto),
        CONSTRAINT fk_cola_centro FOREIGN KEY (id_centro) REFERENCES dbo.centro_salud(id_centro)
    );
END
GO

-- Vista logica vacuna (reconstruccion sin perdida de la fragmentacion vertical)
CREATE OR ALTER VIEW dbo.vacuna AS
SELECT
    o.id_vacuna,
    o.nombre,
    o.enfermedad,
    o.dosis_esquema,
    r.fabricante,
    r.temp_conservacion,
    r.registro_sanitario
FROM dbo.vacuna_operativa o
INNER JOIN dbo.vacuna_regulatoria r ON o.id_vacuna = r.id_vacuna;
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

MERGE dbo.vacuna_operativa AS t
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

MERGE dbo.vacuna_regulatoria AS t
USING (VALUES
    (1, N'Pfizer Inc. / BioNTech', N'-70°C a -60°C', N'AGEMED-BOL-2021-001'),
    (2, N'Sinopharm CNBG', N'2°C a 8°C', N'AGEMED-BOL-2021-002'),
    (3, N'Centro Nacional Gamaleya', N'-18°C', N'AGEMED-BOL-2021-003'),
    (4, N'AstraZeneca / Univ. Oxford', N'2°C a 8°C', N'AGEMED-BOL-2021-004'),
    (5, N'Janssen Pharmaceutica', N'2°C a 8°C', N'AGEMED-BOL-2021-005'),
    (6, N'Serum Institute of India', N'2°C a 8°C', N'AGEMED-PAI-2020-010'),
    (7, N'GlaxoSmithKline Biologicals', N'2°C a 8°C', N'AGEMED-PAI-2020-011')
) AS s (id_vacuna, fabricante, temp_conservacion, registro_sanitario)
ON t.id_vacuna = s.id_vacuna
WHEN NOT MATCHED THEN INSERT (id_vacuna, fabricante, temp_conservacion, registro_sanitario)
VALUES (s.id_vacuna, s.fabricante, s.temp_conservacion, s.registro_sanitario);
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
    ('aaaaaaaa-aaaa-4aaa-8aaa-000000000003', '11111111-1111-4111-8111-000000000002', 2, 1, N'LOT-2026-X', 'CB', 104, CAST('2026-03-05T11:00:00' AS datetime2(0)), N'APLICADA'),
    ('aaaaaaaa-aaaa-4aaa-8aaa-000000000004', '11111111-1111-4111-8111-000000000003', 5, 1, N'LOT-JAN-01', 'BE', 102, CAST('2026-03-20T14:20:00' AS datetime2(0)), N'APLICADA'),
    ('aaaaaaaa-aaaa-4aaa-8aaa-000000000005', '11111111-1111-4111-8111-000000000004', 3, 1, N'LOT-SPU-02', 'PD', 103, CAST('2026-04-02T08:45:00' AS datetime2(0)), N'APLICADA'),
    ('bbbbbbbb-bbbb-4bbb-8bbb-000000000001', '22222222-2222-4222-8222-000000000001', 1, 1, N'LOT-2026-X', 'LP', 201, CAST('2026-01-20T10:00:00' AS datetime2(0)), N'APLICADA'),
    ('bbbbbbbb-bbbb-4bbb-8bbb-000000000002', '22222222-2222-4222-8222-000000000001', 1, 2, N'LOT-PFZ-09', 'LP', 201, CAST('2026-02-22T10:30:00' AS datetime2(0)), N'APLICADA'),
    ('bbbbbbbb-bbbb-4bbb-8bbb-000000000003', '22222222-2222-4222-8222-000000000002', 4, 1, N'LOT-AZ-04',  'OR', 202, CAST('2026-03-11T15:10:00' AS datetime2(0)), N'APLICADA'),
    ('bbbbbbbb-bbbb-4bbb-8bbb-000000000004', '22222222-2222-4222-8222-000000000003', 5, 1, N'LOT-2026-X', 'PT', 203, CAST('2026-03-25T16:00:00' AS datetime2(0)), N'APLICADA'),
    ('bbbbbbbb-bbbb-4bbb-8bbb-000000000005', '22222222-2222-4222-8222-000000000004', 7, 1, N'LOT-PEN-03', 'TJ', 205, CAST('2026-04-10T09:00:00' AS datetime2(0)), N'APLICADA'),
    ('bbbbbbbb-bbbb-4bbb-8bbb-000000000006', '22222222-2222-4222-8222-000000000004', 7, 2, N'LOT-PEN-03', 'TJ', 205, CAST('2026-06-10T09:15:00' AS datetime2(0)), N'APLICADA')
) AS s (id_dosis, id_paciente, id_vacuna, nro_dosis, nro_lote, cod_depto, id_centro, fecha_aplicacion, estado)
ON t.id_dosis = CAST(s.id_dosis AS uniqueidentifier)
WHEN NOT MATCHED THEN INSERT (id_dosis, id_paciente, id_vacuna, nro_dosis, nro_lote, cod_depto, id_centro, fecha_aplicacion, estado)
VALUES (CAST(s.id_dosis AS uniqueidentifier), CAST(s.id_paciente AS uniqueidentifier), s.id_vacuna, s.nro_dosis, s.nro_lote, s.cod_depto, s.id_centro, s.fecha_aplicacion, s.estado);
GO
