-- ==============================================================================
-- NODO 02N ORIENTE (POSTGRESQL - REGIONAL: SC, BE, PD, CB)
-- Base de datos: vacunacion_oriente
-- Nota: Si la BD no existe, crearla primero:
--   CREATE DATABASE vacunacion_oriente WITH ENCODING 'UTF8';
-- Luego ejecutar este script conectado a vacunacion_oriente.
-- ==============================================================================

-- 1. Catalogo global: departamento
CREATE TABLE IF NOT EXISTS departamento (
    cod_depto varchar(2) PRIMARY KEY,
    nombre    varchar(50) NOT NULL
);

-- 2. Fragmento vertical operativo: vacuna_operativa (SIN vacuna_regulatoria)
CREATE TABLE IF NOT EXISTS vacuna_operativa (
    id_vacuna     int PRIMARY KEY,
    nombre        varchar(100) NOT NULL,
    enfermedad    varchar(100) NOT NULL,
    dosis_esquema int NOT NULL CHECK (dosis_esquema >= 1)
);

-- 3. Fragmento horizontal Oriente: centro_salud
CREATE TABLE IF NOT EXISTS centro_salud (
    id_centro int PRIMARY KEY,
    nombre    varchar(120) NOT NULL,
    direccion varchar(200) NOT NULL,
    cod_depto varchar(2) NOT NULL REFERENCES departamento(cod_depto),
    CONSTRAINT chk_centro_oriente CHECK (cod_depto IN ('SC', 'BE', 'PD', 'CB'))
);

-- 4. Fragmento hibrido Oriente (parte publica): paciente_publico
CREATE TABLE IF NOT EXISTS paciente_publico (
    id_paciente uuid PRIMARY KEY,
    cod_depto   varchar(2) NOT NULL REFERENCES departamento(cod_depto),
    fecha_nac   date NOT NULL,
    sexo        char(1) NOT NULL CHECK (sexo IN ('M', 'F')),
    sync_01n    boolean NOT NULL DEFAULT false,
    CONSTRAINT chk_pac_pub_oriente CHECK (cod_depto IN ('SC', 'BE', 'PD', 'CB'))
);

-- 5. Fragmento hibrido Oriente (identidad privada, nunca se replica a 01N): paciente_privado
CREATE TABLE IF NOT EXISTS paciente_privado (
    id_paciente uuid PRIMARY KEY REFERENCES paciente_publico(id_paciente),
    cod_depto   varchar(2) NOT NULL REFERENCES departamento(cod_depto),
    ci          varchar(20) NOT NULL UNIQUE,
    nombre      varchar(80) NOT NULL,
    apellidos   varchar(100) NOT NULL,
    telefono    varchar(20),
    direccion   varchar(200),
    CONSTRAINT chk_pac_priv_oriente CHECK (cod_depto IN ('SC', 'BE', 'PD', 'CB'))
);

-- 6. Fragmento horizontal Oriente: dosis
CREATE TABLE IF NOT EXISTS dosis (
    id_dosis         uuid PRIMARY KEY,
    id_paciente      uuid NOT NULL REFERENCES paciente_publico(id_paciente),
    id_vacuna        int NOT NULL REFERENCES vacuna_operativa(id_vacuna),
    nro_dosis        int NOT NULL CHECK (nro_dosis >= 1),
    nro_lote         varchar(50) NOT NULL,
    cod_depto        varchar(2) NOT NULL REFERENCES departamento(cod_depto),
    id_centro        int NOT NULL REFERENCES centro_salud(id_centro),
    fecha_aplicacion timestamp(0) NOT NULL,
    estado           varchar(20) NOT NULL,
    sync_01n         boolean NOT NULL DEFAULT false,
    CONSTRAINT chk_dosis_oriente CHECK (cod_depto IN ('SC', 'BE', 'PD', 'CB'))
);

-- ==============================================================================
-- DATOS SEMILLA (IDEMPOTENTES)
-- ==============================================================================

INSERT INTO departamento (cod_depto, nombre) VALUES
    ('SC', 'Santa Cruz'),
    ('BE', 'Beni'),
    ('PD', 'Pando'),
    ('CB', 'Cochabamba'),
    ('LP', 'La Paz'),
    ('OR', 'Oruro'),
    ('PT', 'Potosí'),
    ('CH', 'Chuquisaca'),
    ('TJ', 'Tarija')
ON CONFLICT (cod_depto) DO NOTHING;

INSERT INTO vacuna_operativa (id_vacuna, nombre, enfermedad, dosis_esquema) VALUES
    (1, 'Pfizer-BioNTech Comirnaty', 'COVID-19', 2),
    (2, 'Sinopharm BBIBP-CorV', 'COVID-19', 2),
    (3, 'Sputnik V', 'COVID-19', 2),
    (4, 'AstraZeneca Vaxzevria', 'COVID-19', 2),
    (5, 'Janssen Ad26.COV2.S', 'COVID-19', 1),
    (6, 'BCG', 'Tuberculosis', 1),
    (7, 'Pentavalente', 'Difteria / Tétanos / Tosferina / Hib / HepB', 3)
ON CONFLICT (id_vacuna) DO NOTHING;

INSERT INTO centro_salud (id_centro, nombre, direccion, cod_depto) VALUES
    (101, 'Hospital San Juan de Dios - SCZ', 'Av. Cuéllar N° 120, Santa Cruz', 'SC'),
    (102, 'Hospital Germán Busch', 'Av. 6 de Agosto s/n, Trinidad', 'BE'),
    (103, 'Hospital Roberto Galindo Terán', 'Av. 9 de Febrero, Cobija', 'PD'),
    (104, 'Hospital Clínico Viedma', 'Calle Venezuela N° 150, Cochabamba', 'CB')
ON CONFLICT (id_centro) DO NOTHING;

INSERT INTO paciente_publico (id_paciente, cod_depto, fecha_nac, sexo, sync_01n) VALUES
    ('11111111-1111-4111-8111-000000000001', 'SC', '1994-05-12', 'M', true),
    ('11111111-1111-4111-8111-000000000002', 'CB', '1998-09-21', 'F', true),
    ('11111111-1111-4111-8111-000000000003', 'BE', '1988-03-14', 'M', true),
    ('11111111-1111-4111-8111-000000000004', 'PD', '2001-11-03', 'F', true)
ON CONFLICT (id_paciente) DO NOTHING;

INSERT INTO paciente_privado (id_paciente, cod_depto, ci, nombre, apellidos, telefono, direccion) VALUES
    ('11111111-1111-4111-8111-000000000001', 'SC', '7001001', 'Mateo', 'Rojas Vargas', '71020301', 'B/ Equipetrol Calle 4, Santa Cruz'),
    ('11111111-1111-4111-8111-000000000002', 'CB', '7001002', 'Valeria', 'Quispe Mamani', '72245610', 'Av. América N° 320, Cochabamba'),
    ('11111111-1111-4111-8111-000000000003', 'BE', '7001003', 'Carlos', 'Justiniano Roca', '73911220', 'Zona Pompeya, Trinidad'),
    ('11111111-1111-4111-8111-000000000004', 'PD', '7001004', 'Lucía', 'Chávez Flores', '74890112', 'B/ Mapajo, Cobija')
ON CONFLICT (id_paciente) DO NOTHING;

INSERT INTO dosis (id_dosis, id_paciente, id_vacuna, nro_dosis, nro_lote, cod_depto, id_centro, fecha_aplicacion, estado, sync_01n) VALUES
    ('aaaaaaaa-aaaa-4aaa-8aaa-000000000001', '11111111-1111-4111-8111-000000000001', 1, 1, 'LOT-2026-X', 'SC', 101, '2026-01-15 09:30:00', 'APLICADA', true),
    ('aaaaaaaa-aaaa-4aaa-8aaa-000000000002', '11111111-1111-4111-8111-000000000001', 1, 2, 'LOT-PFZ-08', 'SC', 101, '2026-02-15 10:15:00', 'APLICADA', true),
    ('aaaaaaaa-aaaa-4aaa-8aaa-000000000003', '11111111-1111-4111-8111-000000000002', 2, 1, 'LOT-2026-X', 'CB', 104, '2026-03-05 11:00:00', 'APLICADA', true),
    ('aaaaaaaa-aaaa-4aaa-8aaa-000000000004', '11111111-1111-4111-8111-000000000003', 5, 1, 'LOT-JAN-01', 'BE', 102, '2026-03-20 14:20:00', 'APLICADA', true),
    ('aaaaaaaa-aaaa-4aaa-8aaa-000000000005', '11111111-1111-4111-8111-000000000004', 3, 1, 'LOT-SPU-02', 'PD', 103, '2026-04-02 08:45:00', 'APLICADA', true)
ON CONFLICT (id_dosis) DO NOTHING;
