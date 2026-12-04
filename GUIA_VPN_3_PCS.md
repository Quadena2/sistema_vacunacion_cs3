# Guía de Despliegue en 3 PCs por VPN (Tailscale — Forma 2)

Esta guía detalla cómo configurar los **3 nodos nativos (sin Docker)** conectados mediante **Tailscale** (IPs fijas `100.x.x.x`), corriendo Flask en cada máquina para poder observar y demostrar caídas reales de nodos en vivo.

---

## Mapa de Nodos en la Red Tailscale

| Nodo | Motor | Rol / Departamentos | Puerto | PC |
| :--- | :--- | :--- | :--- | :--- |
| **`01N Central`** | SQL Server | Coordinador, analítica, `lote_regulatorio`, `cola_contingencia` | `1433` | PC 1 (`100.x.x.1`) |
| **`02N Oriente`** | PostgreSQL 17 | Regional Oriente (`SC`, `BE`, `PD`, `CB`) | `5432` | PC 2 (`100.x.x.2`) |
| **`03N Occidente`** | SQL Server | Regional Occidente (`LP`, `OR`, `PT`, `CH`, `TJ`) | `1433` | PC 3 (`100.x.x.3`) |

> Antes de empezar, verifica que las 3 PCs estén conectadas a la misma red Tailscale y que respondan entre sí (`Test-NetConnection <IP_TAILSCALE> -Port 1433` o `5432`).

---

## Paso 1 — Configurar PC 1 (`01N Central` — SQL Server)

1. **Habilitar TCP/IP y puerto fijo `1433`:**
   * Abrir **SQL Server Configuration Manager** → *SQL Server Network Configuration* → *Protocols for SQLEXPRESS* (o `MSSQLSERVER`).
   * Habilitar **TCP/IP**.
   * Clic derecho en **TCP/IP** → *Properties* → pestaña *IP Addresses* → bajar hasta **IPAll**:
     * Dejar `TCP Dynamic Ports` **vacío**.
     * Colocar `TCP Port = 1433`.
   * Iniciar el servicio **SQL Server Browser** y reiniciar el servicio **SQL Server**.
2. **Habilitar Modo Mixto y crear login SQL remoto:**
   * En SSMS: clic derecho en el servidor → *Properties* → *Security* → marcar **SQL Server and Windows Authentication mode**.
   * Reiniciar el servicio SQL Server.
   * Ejecutar `sql/01n_central_sqlserver.sql` para crear `vacunacion_central` con sus 9 tablas, la vista `dbo.lote_vacuna` y datos semilla.
   * En *Security → Logins*, crear el usuario SQL (ej. `vacunacion_user`) con contraseña segura y rol `db_owner` sobre `vacunacion_central`.
3. **Firewall de Windows:**
   * Crear regla de entrada para puerto **TCP `1433`** aplicada a **los 3 perfiles** (Dominio, Privado y Público — las interfaces VPN suelen quedar como red Pública).
4. *(Opcional, para `A3` con `OPENQUERY` real dentro de SQL Server):*
   * Instalar **psqlODBC (64-bit)** en PC 1.
   * Editar las IPs de Tailscale (`100.x.x.2`, `100.x.x.3`) y credenciales en `sql/01n_linked_servers.sql` y ejecutarlo en `01N`. *(Si no se configura, Flask usará automáticamente el respaldo paralelo `RESPALDO_FLASK_PARALELO`.)*

---

## Paso 2 — Configurar PC 2 (`02N Oriente` — PostgreSQL)

1. **Permitir escucha en todas las interfaces (`postgresql.conf`):**
   * En `C:\Program Files\PostgreSQL\17\data\postgresql.conf` verificar:
     ```ini
     listen_addresses = '*'
     port = 5432
     ```
2. **Permitir conexiones desde la red Tailscale (`pg_hba.conf`):**
   * En `C:\Program Files\PostgreSQL\17\data\pg_hba.conf` agregar la subred CGNAT de Tailscale:
     ```text
     host    vacunacion_oriente    all    100.64.0.0/10    scram-sha-256
     ```
   * Reiniciar el servicio `postgresql-x64-17`.
3. **Firewall de Windows:**
   * Crear regla de entrada para puerto **TCP `5432`** en los perfiles **Dominio, Privado y Público**.
4. **Crear la base de datos y cargar tablas:**
   ```powershell
   psql -U postgres -c "CREATE DATABASE vacunacion_oriente WITH ENCODING 'UTF8';"
   psql -U postgres -d vacunacion_oriente -f sql/02n_oriente_postgres.sql
   ```

---

## Paso 3 — Configurar PC 3 (`03N Occidente` — SQL Server)

Repetir los mismos pasos de red del Paso 1:
1. Habilitar **TCP/IP** con puerto fijo **`1433`** en **IPAll** y reiniciar SQL Server.
2. Activar **Modo Mixto (SQL Server Authentication)** y crear el login SQL con permisos `db_owner` sobre `vacunacion_occidente`.
3. Abrir el puerto **TCP `1433`** en Firewall de Windows (Dominio, Privado y Público).
4. Ejecutar `sql/03n_occidente_sqlserver.sql`.

---

## Paso 3.5 — MongoDB Local (`04N NoSQL`) en cada PC (sin puertos VPN extra)

Para persistir los logs de auditoría y métricas (`logs_auditoria`):
1. Tener instalado y corriendo **MongoDB Community Server** en local en el puerto predeterminado `27017`.
2. Mantener en `.env`:
   ```ini
   MONGO_URI=mongodb://127.0.0.1:27017
   MONGO_BD=vacunacion_nosql
   MONGO_TIMEOUT_MS=2000
   ```
3. *(Opcional)* Puedes crear índices ejecutando `mongosh < sql/04n_nosql_mongodb.js` (aunque la app Flask crea la colección automáticamente al registrar la primera operación). No requiere abrir puertos en Tailscale porque cada máquina usa su propio MongoDB local.

---

## Paso 4 — Instalar y ejecutar la app Flask en cada PC (Forma 2)

En cada una de las 3 PCs:

1. **Clonar el repositorio y preparar el entorno virtual:**
   ```powershell
   git clone <URL_DEL_REPOSITORIO>
   cd caso_estudio_tres
   python -m venv .venv
   .\.venv\Scripts\pip.exe install -r requirements.txt
   ```
2. **Crear `.env` a partir de `.env.example`:**
   ```powershell
   copy .env.example .env
   ```
   Completar las **3 IPs fijas de Tailscale** y contraseñas reales en `.env` (las 3 PCs usan los mismos valores):
   * Asegurar `NODO_01N_TRUSTED=false` y `NODO_03N_TRUSTED=false` (para usar autenticación SQL por VPN).
   * Dejar `AUTO_SYNC_ACTIVO=false` para controlar la sincronización manualmente en la demostración.
   * Si alguna PC usa Driver 18 de SQL Server, cambiar `SQLSERVER_DRIVER=ODBC Driver 18 for SQL Server`.
3. **Ejecutar Flask:**
   ```powershell
   .\.venv\Scripts\python.exe ejecutar.py
   ```
   Abrir `http://localhost:5000`.

---

## Paso 5 — Checklist de pruebas en vivo (Día de la defensa)

1. **Verificar salud (`/monitor`):** confirmar que `01N Central`, `02N Oriente` y `03N Occidente` aparezcan **ONLINE** con latencia en `ms` y conteos de tablas.
2. **Operación normal y demostración de las 3 fragmentaciones:**
   * Ingresar como `oriente` (`oriente2026`) → revisar **Mis Datos (02N)** (comprobar que `lote_operativo` NO tiene costos ni contratos de AGEMED), registrar un ciudadano (`T2`), probar bloqueo con lote `LOT-OBS-99` (rechazado sin ir a cola), aplicar una dosis válida (`T1`) y emitir su **Carnet QR** (`T3`).
   * **Prueba de viajero interregional (Horizontal):** ingresar como `occidente` (`occidente2026`) → en `T1` vacunar en La Paz (`LP`) al ciudadano de Santa Cruz (`7001001`) con lote `LOT-2026-X` → confirmar que se guarda localmente en `03N` sin error de FK y que su **Carnet QR (`T3`)** unifica todas sus dosis.
   * Ingresar como `minsalud` (`minsalud2026`) → revisar **Datos 01N** (sin nombres ni CI en claro), **Lotes (Vertical)** (`lote_operativo ⋈ lote_regulatorio` con contratos/costos/dictámenes) y **A3 Rastreo de Lote (`LOT-2026-X`)**.
3. **Simular caída de un nodo regional (ej. `02N Oriente`):**
   * Detener `postgresql-x64-17` en PC 2 (o desconectar Tailscale en PC 2 y probar desde PC 1 / PC 3).
   * Verificar en `/monitor` que `02N` pasa a **OFFLINE** con mensaje amigable.
   * Registrar una dosis (`T1`) para un ciudadano de Oriente (`7001001`) → confirmar que se guarda en **`01N.cola_contingencia`**.
   * Consultar el carnet (`T3`) de `7001001` → confirmar que conmuta a **`RESPALDO_01N` (sin PII)** y muestra las dosis acumuladas.
4. **Recuperación y conciliación:**
   * Volver a iniciar PostgreSQL en PC 2.
   * En `/monitor`, presionar **"Sincronizar / Conciliar ahora"** → comprobar que la cola pasa a `SINCRONIZADO` y la dosis aparece en `02N` (en **Mis Datos (02N)**) sin duplicados.
