// ==============================================================================
// NODO 04N NOSQL (MONGODB LOCAL - LOGS DE AUDITORIA DISTRIBUIDOS)
// Base de datos: vacunacion_nosql
// Opcional: ejecutar con `mongosh < sql/04n_nosql_mongodb.js`
// (La app Flask crea la coleccion automaticamente al registrar operaciones.)
// ==============================================================================

use("vacunacion_nosql");

db.logs_auditoria.createIndex({ fecha_registro: -1 });
db.logs_auditoria.createIndex({ operacion: 1 });
db.logs_auditoria.createIndex({ estado: 1 });
