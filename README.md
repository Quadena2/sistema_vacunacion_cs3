# Registro Nacional de Vacunación — Base de Datos Distribuida (Caso de Estudio 3)

Sistema web distribuido en **Python / Flask** con arquitectura en **3 capas** sobre **3 nodos SQL nativos heterogéneos** (**SQL Server + PostgreSQL**) más una capa documental **NoSQL local (MongoDB)** exclusiva para logs de auditoría, diseñado para priorizar disponibilidad, privacidad de identidad y tolerancia a fallos (UMSA — Base de Datos III).

---

## 1. Topología de Nodos (SQL + NoSQL) y Fragmentación

| Nodo | Motor | Cobertura | Puerto | Rol y Fragmentos |
| :--- | :--- | :--- | :--- | :--- |
| **`01N Central`** | SQL Server | Nacional (9 deptos) | `1433` | Coordinador y analítica (`A1`, `A2`, `A3`). Contiene `departamento`, `vacuna` (catálogo completo), `lote_operativo`, **`lote_regulatorio`** (vertical exclusiva AGEMED), `centro_salud`, `paciente_publico` (sin PII), `dosis`, `indice_paciente` (`ci_hash` SHA-256) y `cola_contingencia`. |
| **`02N Oriente`** | PostgreSQL 17 | `SC`, `BE`, `PD`, `CB` | `5432` | Transaccional regional (instancia Flask local). Contiene `departamento`, `vacuna`, `lote_operativo` (vertical operativo), `centro_salud` (horizontal), `paciente_privado` + `paciente_publico` (híbrido con rol SQL `rol_analitica_oriente`) y `dosis` (horizontal por centro vacunador, sin FK local a paciente para viajeros). |
| **`03N Occidente`** | SQL Server | `LP`, `OR`, `PT`, `CH`, `TJ` | `1433` | Transaccional regional (instancia Flask local) con la misma estructura de fragmentos que `02N` y rol SQL `rol_analitica_occidente` para Occidente. |
| **`04N NoSQL`** | MongoDB (Local) | Local por PC | `27017` | Almacenamiento documental (`vacunacion_nosql.logs_auditoria`) para persistir logs de auditoría, métricas de latencia y eventos de contingencia/failover en JSON. |

* **Fragmentación Horizontal:** `dosis` y `centro_salud` por `cod_depto` del centro vacunador (reglas `CHECK` excluyentes en `02N` y `03N`, sin FK local `dosis.id_paciente → paciente_publico` para permitir vacunar viajeros interregionales con autonomía local).
* **Fragmentación Vertical:** `lote_vacuna` dividida en `lote_operativo` (regiones + `01N` para validar vigencia/bloqueo en `T1`) y `lote_regulatorio` (exclusiva en `01N` con contratos, costos USD, cadena de frío y dictámenes AGEMED), reconstruible sin pérdida mediante `JOIN` por `nro_lote` (vista `dbo.lote_vacuna` en `01N`). `vacuna` se replica completa en los 3 nodos junto con `departamento`.
* **Fragmentación Híbrida:** `paciente` dividido verticalmente en `paciente_privado` (resguardado solo en regiones) vs. `paciente_publico` (con permisos SQL diferenciados en regiones y consolidado anonimizado en `01N`), y horizontalmente por región.

---

## 2. Arquitectura en 3 Capas (`aplicacion/`)

```text
aplicacion/
├── presentacion/   # Rutas Flask, plantillas HTML y CSS/JS (cero SQL)
├── negocio/        # Enrutamiento, contingencia, carnet QR, A1-A3, sync, monitor y logs
└── datos/          # Conexiones ODBC/psycopg/pymongo y repositorios por motor
```

### Módulos principales
* **`T2` Registrar Ciudadano (`/centro/paciente`):** inserción ACID regional + registro de `ci_hash` en `01N.indice_paciente`.
* **`T1` Registrar Dosis (`/centro/dosis`):** validación contra `lote_operativo` (rechaza lotes bloqueados/vencidos), soporte a viajeros interregionales e inserción regional ACID con desvío a `01N.cola_contingencia` solo ante errores de red.
* **`T3` Carnet Digital QR (`/centro/carnet`):** cálculo automático de esquema completo/incompleto unificando dosis de ambas regiones (viajeros) + cola, generación de QR PNG y **modo respaldo `01N` sin PII** cuando cae el nodo regional.
* **Mis Datos (`/centro/datos` y `/minsalud/datos`):** inspección en vivo de los registros propios almacenados en `02N`, `03N` (incluyendo `lote_operativo` y dosis de viajeros) o `01N`.
* **`A1` Cobertura (`/minsalud/cobertura`) y `A2` Esquemas Incompletos (`/minsalud/esquemas`):** analítica sobre réplicas consolidadas en `01N` (con consulta opcional de contacto en `02N`/`03N`).
* **`A3` Rastreo de Lote Híbrido (`/minsalud/lotes`) y Lotes Vertical (`/minsalud/lotes-vertical`):** intenta primero `OPENQUERY` + T-SQL distribuido desde `01N` y respalda en paralelo desde Flask incluyendo `cola_contingencia (PENDIENTE)`, resolución de viajeros y enriquecimiento con `lote_regulatorio`.
* **Logs MongoDB (`/nosql`):** visor de logs de auditoría en formato JSON persistidos en `logs_auditoria` (con filtros por operación y estado).
* **Monitor de Nodos (`/monitor`):** estado `ONLINE`/`OFFLINE` de los 4 nodos (`01N`, `02N`, `03N`, `04N`), latencia en `ms`, conteos, métricas persistentes, botón manual **"Sincronizar / Conciliar ahora"** e interruptor opcional para *worker* automático.

---

## 3. Requisitos Previos (en cada PC)

* **Python 3.11+** (probado en Python 3.14).
* **Tailscale** conectado con IPs fijas (`100.x.x.x`) entre las 3 PCs.
* **ODBC Driver 17 o 18 for SQL Server** (64-bit) instalado en Windows para que Python (`pyodbc`) conecte a `01N` y `03N`.
* **MongoDB Community Server** corriendo en local en `127.0.0.1:27017`.

---

## 4. Configuración de los Nodos (Paso a Paso por PC)

### PC 1 — `01N Central` (SQL Server, Puerto `1433`)
1. Abrir **SQL Server Configuration Manager** → *SQL Server Network Configuration* → *Protocols for SQLEXPRESS* (o `MSSQLSERVER`) y habilitar **TCP/IP**.
2. En **TCP/IP → Properties → IP Addresses → IPAll**: dejar `TCP Dynamic Ports` vacío y establecer **`TCP Port = 1433`**. Iniciar **SQL Server Browser** y reiniciar el servicio SQL Server.
3. En SSMS: clic derecho en el servidor → *Properties* → *Security* → activar **SQL Server and Windows Authentication mode** (Modo Mixto) y reiniciar SQL Server.
4. Ejecutar [sql/01n_central_sqlserver.sql](sql/01n_central_sqlserver.sql) para crear `vacunacion_central`, sus 9 tablas, la vista `dbo.lote_vacuna` y los datos semilla.
5. En *Security → Logins*, crear un usuario SQL remoto (ej. `vacunacion_user`) con contraseña segura y rol `db_owner` sobre `vacunacion_central`.
6. En **Firewall de Windows**, crear regla de entrada para **TCP `1433`** aplicada a **los 3 perfiles** (Dominio, Privado y Público).
7. *(Opcional para `A3` con `OPENQUERY` nativo):* instalar **psqlODBC (64-bit)** en PC 1, reemplazar IPs/claves en [sql/01n_linked_servers.sql](sql/01n_linked_servers.sql) y ejecutarlo en `01N`. *(Si no se configura, Flask activa automáticamente `RESPALDO_FLASK_PARALELO`.)*

### PC 2 — `02N Oriente` (PostgreSQL 17, Puerto `5432`)
1. En `postgresql.conf`, verificar:
   ```ini
   listen_addresses = '*'
   port = 5432
   ```
2. En `pg_hba.conf`, permitir conexiones desde la subred de Tailscale y reiniciar el servicio PostgreSQL:
   ```text
   host    vacunacion_oriente    all    100.64.0.0/10    scram-sha-256
   ```
3. En **Firewall de Windows**, abrir **TCP `5432`** en **los 3 perfiles** (Dominio, Privado y Público).
4. Crear la base de datos y ejecutar [sql/02n_oriente_postgres.sql](sql/02n_oriente_postgres.sql):
   ```powershell
   psql -U postgres -c "CREATE DATABASE vacunacion_oriente WITH ENCODING 'UTF8';"
   psql -U postgres -d vacunacion_oriente -f sql/02n_oriente_postgres.sql
   ```

### PC 3 — `03N Occidente` (SQL Server, Puerto `1433`)
1. Habilitar **TCP/IP** con puerto fijo **`1433`** en **IPAll**, iniciar **SQL Server Browser** y activar **Modo Mixto (SQL Server Auth)** igual que en PC 1.
2. Ejecutar [sql/03n_occidente_sqlserver.sql](sql/03n_occidente_sqlserver.sql) para crear `vacunacion_occidente` con sus 7 tablas, rol analítico `rol_analitica_occidente` y datos semilla.
3. Crear el login SQL remoto (ej. `vacunacion_user`) con rol `db_owner` sobre `vacunacion_occidente` y abrir **TCP `1433`** en Firewall (Dominio, Privado y Público).

### Todas las PCs — `04N NoSQL` (MongoDB Local, Puerto `27017`)
1. Verificar que el servicio **MongoDB** esté corriendo localmente en `127.0.0.1:27017` (no necesita abrir puertos en Tailscale).
2. *(Opcional)* Crear índices iniciales ejecutando `mongosh < sql/04n_nosql_mongodb.js` (Flask crea la colección `logs_auditoria` automáticamente al registrar la primera operación).

---

## 5. Instalación de la App Flask y `.env` (en cada PC)

1. **Clonar el repositorio e instalar dependencias:**
   ```powershell
   git clone <URL_DEL_REPOSITORIO>
   cd caso_estudio_tres
   python -m venv .venv
   .\.venv\Scripts\pip.exe install -r requirements.txt
   ```
2. **Crear `.env` desde `.env.example`:**
   ```powershell
   copy .env.example .env
   ```
   Editar `.env` con las 3 IPs fijas de Tailscale y credenciales reales (nunca subas `.env` a GitHub):
   ```ini
   # Driver ODBC instalado en tu Windows ("ODBC Driver 17 for SQL Server" o "ODBC Driver 18 for SQL Server")
   SQLSERVER_DRIVER=ODBC Driver 17 for SQL Server
   AUTO_SYNC_ACTIVO=false

   # 01N Central (SQL Server por Tailscale)
   NODO_01N_HOST=100.x.x.1
   NODO_01N_PUERTO=1433
   NODO_01N_BD=vacunacion_central
   NODO_01N_USUARIO=vacunacion_user
   NODO_01N_CLAVE=<CLAVE_SQL_01N>
   NODO_01N_TRUSTED=false

   # 02N Oriente (PostgreSQL por Tailscale)
   NODO_02N_HOST=100.x.x.2
   NODO_02N_PUERTO=5432
   NODO_02N_BD=vacunacion_oriente
   NODO_02N_USUARIO=postgres
   NODO_02N_CLAVE=<CLAVE_POSTGRES_02N>

   # 03N Occidente (SQL Server por Tailscale)
   NODO_03N_HOST=100.x.x.3
   NODO_03N_PUERTO=1433
   NODO_03N_BD=vacunacion_occidente
   NODO_03N_USUARIO=vacunacion_user
   NODO_03N_CLAVE=<CLAVE_SQL_03N>
   NODO_03N_TRUSTED=false

   # 04N NoSQL (MongoDB local en cada PC)
   MONGO_URI=mongodb://127.0.0.1:27017
   MONGO_BD=vacunacion_nosql
   MONGO_TIMEOUT_MS=2000
   ```
   > **Importante:** En conexiones remotas por Tailscale, `NODO_01N_TRUSTED` y `NODO_03N_TRUSTED` deben estar en **`false`** para que SQL Server use el usuario/clave configurados en lugar de Windows Auth.

3. **Verificar conectividad de red desde PowerShell antes de arrancar:**
   ```powershell
   Test-NetConnection 100.x.x.1 -Port 1433
   Test-NetConnection 100.x.x.2 -Port 5432
   Test-NetConnection 100.x.x.3 -Port 1433
   ```
   *(Para más detalle y checklist de demostración en vivo, consulta [GUIA_VPN_3_PCS.md](GUIA_VPN_3_PCS.md).)*

4. **Arrancar el servidor Flask:**
   ```powershell
   .\.venv\Scripts\python.exe ejecutar.py
   ```
   Accede a `http://localhost:5000`. Cuentas iniciales (editables en `.env`):
   * **Oriente (`02N`):** `oriente` / `oriente2026`
   * **Occidente (`03N`):** `occidente` / `occidente2026`
   * **SEDES / Minsalud (`01N`):** `minsalud` / `minsalud2026`

---

## 6. Pruebas Automatizadas

```powershell
.\.venv\Scripts\python.exe pruebas\verificar_proyecto.py
```
Valida la consistencia de `ci_hash` entre los scripts SQL, los flujos `T1`/`T2`/`T3` (incluyendo contingencia, carnet QR y respaldo sin PII), `A3` híbrida, vistas de datos por nodo, persistencia de logs en MongoDB con *fallback* a RAM y mensajes de error amigables.
