# Registro Nacional de Vacunación — Base de Datos Distribuida (Caso de Estudio 3)

Sistema web distribuido en **Python / Flask** con arquitectura en **3 capas** sobre **3 nodos nativos heterogéneos** (**SQL Server + PostgreSQL**), diseñado para priorizar disponibilidad, privacidad de identidad y tolerancia a fallos (UMSA — Base de Datos III).

---

## 1. Topología de 3 Nodos y Fragmentación

| Nodo | Motor | Cobertura | Rol y Fragmentos |
| :--- | :--- | :--- | :--- |
| **`01N Central`** | SQL Server | Nacional (9 deptos) | Coordinador y analítica (`A1`, `A2`, `A3`). Contiene `departamento`, `vacuna_operativa`, **`vacuna_regulatoria`** (vertical exclusiva), `centro_salud`, `paciente_publico` (sin PII), `dosis`, `indice_paciente` (`ci_hash` SHA-256) y `cola_contingencia`. |
| **`02N Oriente`** | PostgreSQL | `SC`, `BE`, `PD`, `CB` | Transaccional regional. Contiene `departamento`, `vacuna_operativa`, `centro_salud` (horizontal), `paciente_privado` + `paciente_publico` (híbrido) y `dosis` (horizontal). |
| **`03N Occidente`** | SQL Server | `LP`, `OR`, `PT`, `CH`, `TJ` | Transaccional regional con la misma estructura de fragmentos que `02N` para Occidente. |

* **Fragmentación Horizontal:** `dosis` y `centro_salud` por `cod_depto`.
* **Fragmentación Vertical:** `vacuna` dividida en `vacuna_operativa` (regiones + `01N`) y `vacuna_regulatoria` (solo `01N`), reconstruible mediante `JOIN` por `id_vacuna` (vista `dbo.vacuna` en `01N`).
* **Fragmentación Híbrida:** `paciente` dividido verticalmente en `paciente_privado` (resguardado solo en regiones) vs. `paciente_publico` (anonimizado en `01N`), y horizontalmente por región.

---

## 2. Arquitectura en 3 Capas (`aplicacion/`)

```text
aplicacion/
├── presentacion/   # Rutas Flask, plantillas HTML y CSS/JS (cero SQL)
├── negocio/        # Enrutamiento, contingencia, carnet QR, A1-A3, sync y monitor
└── datos/          # Conexiones ODBC/psycopg y repositorios SQL por motor
```

### Módulos principales
* **`T2` Registrar Ciudadano (`/centro/paciente`):** inserción ACID regional + registro de `ci_hash` en `01N.indice_paciente`.
* **`T1` Registrar Dosis (`/centro/dosis`):** inserción regional con desvío automático a `01N.cola_contingencia` si cae el nodo regional.
* **`T3` Carnet Digital QR (`/centro/carnet`):** cálculo automático de esquema completo/incompleto según fabricante (`dosis_esquema`), generación de código QR PNG y **modo respaldo `01N` sin PII** cuando cae el nodo regional.
* **Mis Datos (`/centro/datos` y `/minsalud/datos`):** inspección en vivo de los registros propios almacenados en `02N`, `03N` o `01N`.
* **`A1` Cobertura (`/minsalud/cobertura`) y `A2` Esquemas Incompletos (`/minsalud/esquemas`):** analítica sobre réplicas consolidadas en `01N` (con consulta opcional de contacto en `02N`/`03N`).
* **`A3` Rastreo de Lote Híbrido (`/minsalud/lotes`):** intenta primero `OPENQUERY` + T-SQL distribuido desde `01N` y respalda automáticamente con consulta paralela desde Flask enriquecida con `vacuna_regulatoria`.
* **Monitor de 3 Nodos (`/monitor`):** estado `ONLINE`/`OFFLINE`, latencia en `ms`, conteos por tabla, tiempos recientes, botón manual **"Sincronizar / Conciliar ahora"** e interruptor opcional para *worker* automático.

---

## 3. Inicio Rápido

1. **Crear entorno virtual e instalar dependencias:**
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\pip.exe install -r requirements.txt
   ```
2. **Configurar variables de entorno:**
   ```powershell
   copy .env.example .env
   ```
   Completa las IPs de Tailscale y credenciales en `.env` (nunca subas `.env` a GitHub). Para el paso a paso de red, Firewall y Tailscale entre las 3 PCs, sigue **[GUIA_VPN_3_PCS.md](GUIA_VPN_3_PCS.md)**.
3. **Ejecutar los scripts SQL en cada nodo (`sql/`):**
   * `01N`: `sql/01n_central_sqlserver.sql` *(y `sql/01n_linked_servers.sql` si usan `OPENQUERY`)*
   * `02N`: `sql/02n_oriente_postgres.sql`
   * `03N`: `sql/03n_occidente_sqlserver.sql`
4. **Arrancar el servidor Flask:**
   ```powershell
   .\.venv\Scripts\python.exe ejecutar.py
   ```
   Accede a `http://localhost:5000`. Cuentas iniciales configurables en `.env`:
   * `oriente` / `oriente2026`
   * `occidente` / `occidente2026`
   * `minsalud` / `minsalud2026`

---

## 4. Pruebas Automatizadas

```powershell
.\.venv\Scripts\python.exe pruebas\verificar_proyecto.py
```
Valida la consistencia de `ci_hash` entre los scripts SQL, los flujos `T1`/`T2`/`T3` (incluyendo contingencia, carnet QR y respaldo sin PII), `A3` híbrida, vistas de datos por nodo y mensajes de error amigables.
