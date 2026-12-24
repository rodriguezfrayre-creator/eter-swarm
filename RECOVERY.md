# Recuperación verificada

Procedimiento preparado el 2026-12-16. No se han migrado ni restaurado datos reales.

Antes de editar archivos, copiar el árbol afectado, incluidos archivos no versionados, conservar el diff contra HEAD y verificar SHA-256 de copia y restauración aislada. No incluir `.git`, entornos, montajes protegidos o respaldos previos en copias recursivas. Mantener el respaldo fuera del repositorio y en un directorio privado. El respaldo de esta intervención figura en CONSOLIDATED_REPORT.md.

Para un conjunto explícito de archivos y bases SQLite:

```bash
.venv/bin/python tools/recovery_snapshot.py snapshot /tmp/eter-backup-NUEVO /ruta/archivo.json /ruta/base.sqlite
.venv/bin/python tools/recovery_snapshot.py restore /tmp/eter-restore-NUEVO /tmp/eter-backup-NUEVO
```

Los destinos deben ser nuevos. La herramienta no importa el servidor, no inicia proveedores y no restaura sobre archivos existentes. Detecta SQLite por cabecera y usa `Connection.backup` con origen abierto en lectura, incorporando transacciones confirmadas en WAL. Nunca pasar sidecars WAL/SHM/journal como fuentes independientes. Un origen ilegible, corrupto o bloqueado impide la marca `VERIFIED`; no usar un directorio incompleto como respaldo. Conservar las fuentes y resolver el error antes de modificarlas.

La copia comprueba `integrity_check`. Cada snapshot incluye manifiesto SHA-256 y ejecuta una restauración en `restore-rehearsal/`. El ensayo comprueba nuevamente integridad SQLite, igualdad del volcado lógico, `user_version`, `application_id` y hashes de archivos normales. `VERIFIED` acredita ese ensayo, no validación funcional de cualquier aplicación ni consistencia global. Los nombres recuperados son `0000.payload`, etc.; consultar el manifiesto privado para mapearlos a sus rutas originales. Los manifiestos pueden revelar rutas personales y no deben publicarse.

Cada base corresponde a su propio instante consistente. Los archivos normales que cambien durante la copia se rechazan. Para una migración que afecte varias bases o relaciones entre archivos, coordinar primero una pausa de escrituras y obtener un conjunto coherente; esta herramienta por sí sola no proporciona esa garantía. No confundir SHA-256 con autenticidad frente a modificaciones deliberadas. `/tmp` es temporal y el respaldo no sustituye una copia durable en otro dispositivo.

Si una migración posterior falla, detener sus escrituras, conservar la salida fallida para diagnóstico y restaurar primero en un destino aislado nuevo. Verificar registros, configuración, integridad y arranque con integraciones simuladas; sólo después planificar el reemplazo de los archivos originales con el servicio detenido y sus sidecars retirados del conjunto activo. No automatizar el reemplazo desde este script. Los respaldos parciales antiguos descritos en AUDIT_HANDOFF.md y BASELINE_REPORT.md no permiten una recuperación global de producción.
