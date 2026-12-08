# Historial de cambios

Este archivo resume cambios relevantes para quienes usan o mantienen SESAES.
El detalle de decisiones y verificaciones permanece en PLAN_DE_MEJORAS.md.
No se asigna una versión de release que todavía no ha sido publicada.

## Sin publicar — feriados y avisos de ausencias, 05-12-2026

### Cambiado

- Capacidades clínicas: el superadmin ya puede retirar de una especialidad lo que trae de fábrica (por ejemplo, la receta) además de agregar autorizaciones. Lo retirado queda como regla inactiva, aparece como «Retirada» en la pantalla y deja registro en auditoría. Sin migración.
- Cierres del centro: se quitó el formulario antiguo de «Días en que el centro no atiende» (un día a la vez) de Configuración, junto con su pestaña «Horarios». Queda solo «Cierres del centro» en el menú, que sirve para un día o un rango. La agenda actualiza sus días cerrados al abrirse.

### Agregado

- Receta rediseñada según el modelo sugerido por el jefe de proyecto: encabezado con folio, fecha de emisión, código de barras y QR con código verificador; bloques de profesional y estudiante; detalle por medicamento; verificación al pie. Muestra el N° de registro del profesional (Superintendencia de Salud) y la dirección del centro, y no declara firma electrónica avanzada. Las recetas ya emitidas siguen renderizando.
- Campo «N° de registro» del profesional (solo dígitos, máximo 10) en el alta y la edición del superadmin. Migración Alembic `d6e8f0a1b345` (columna `profesional.registro_profesional`).

- Calendario de feriados de Chile 2026 y 2027 cargado al arrancar. Solo se siembra un año que no tiene ningún feriado, así que no pisa lo que el equipo agregue o quite. Sin él, el 1 de enero contaba como día hábil.
- Avisos a la administración: una solicitud nueva, una licencia médica registrada y la anulación de una ausencia aprobada notifican en pantalla y por correo (cola en segundo plano) al superadmin y a los administradores con `ausencias.resolver` cuyo alcance cubre la especialidad del solicitante. Quien anula no se avisa a sí mismo y el aviso nunca incluye el motivo.

## Sin publicar — ausencias del personal, 27-11-2026

### Corregido

- La capacidad de recetar ya no se concede por fragmentos de texto en cualquier parte de la especialidad: «Paramédico», «Higienista Dental», «Asistente Dental», «Secretaría Dental», «Estudiante en práctica – Medicina» o «Medicina Alternativa» no reciben nada. Una especialidad que no calza con ninguna regla no recibe nada.
- Asignar o quitar una especialidad que prescribe (al crear o editar un profesional) es solo del superadmin; el intento de un ADMIN se rechaza con 403 y queda auditado.
- `completar_cita` solo completa una cita pendiente: una cita completada, cancelada o con inasistencia ya no se sobrescribe. Reemitir un documento en una cita completada conserva el medicamento y las observaciones (antes los borraba). Un profesional no activo no registra atenciones.
- Medicamento suministrado y observaciones de la atención tienen tope de 500 y 5000 caracteres (también en el formulario).
- Las búsquedas de estudiantes (búsqueda global, listado, citas del admin e Historial Clínico del profesional) ignoran tildes, aceptan el RUT con o sin puntos y guion, tratan `%` y `_` como texto y limpian caracteres de control (un byte nulo daba error 500 en PostgreSQL). Los filtros de Configuración y Administradores del frontend hacen lo mismo.
- La búsqueda global del admin ya no muestra resultados de una consulta anterior que llegó tarde.
- Una ausencia no puede abarcar más de 366 días ni salirse de los años 2000 a 2100 (antes un rango hasta el año 9999 provocaba un error 500 tras ~2 s de CPU).
- Las faltas solo se registran al personal; una licencia médica ya no se rechaza por solaparse con otra ausencia (se registra y se avisa a quien resuelve).
- Los cambios de estado de una solicitud bloquean la fila (`FOR UPDATE`) para que dos resolutores simultáneos no la aprueben dos veces.
- «Historial Clínico» y «Mis ausencias» ya no repiten su título dentro de la sección (una prueba vigila los tres dashboards).
- La pantalla «Permisos delegados» muestra etiquetas legibles para `agenda.sobrecupo` y `ausencias.resolver` (antes la clave técnica).
- `PLAN_DE_MEJORAS.md`: nueva sección 11 con el estado de ausencias, riesgos de producción, pruebas que dependen del reloj y lo que falta.
- La descarga del PDF de una cita desde el panel de administración respondía 401 (usaba `window.open`, que no envía el token): ahora usa el mismo mecanismo autenticado que las exportaciones.
- El cierre de un día con fecha sin cero (`2026-12-1`) quedaba registrado sin cancelar citas ni avisar: ahora se valida y normaliza.
- Las licencias médicas ya no guardan motivo ni diagnóstico.

### Añadido

- Pantalla «Ausencias» del panel de administración (visible con `ausencias.resolver`): lista de solicitudes con filtros, aprobar con decisión explícita sobre las citas afectadas (cancelar con aviso o mantener), rechazar y anular con motivo, confirmar licencias, ver y cancelar citas afectadas, y registrar faltas.
- Pantalla «Cierres del centro» (visible con `agenda.gestionar`): cierre por rango con confirmación previa, motivo para estudiantes y personal separado de la nota interna, y reapertura con confirmación.
- Sección «Mis ausencias» en el dashboard del profesional: solicitar, registrar licencia, retirar y anular.
- Motor de reglas de vacaciones y permisos (Código del Trabajo y Estatuto Administrativo).
- Solicitudes de vacaciones, permisos, licencias médicas y faltas, con resolución por
  superadmin o admin con `ausencias.resolver`, retiro y anulación (sin borrado).
- Ficha laboral (régimen sin definir por defecto) y calendario de feriados.
- La agenda bloquea al profesional durante una ausencia aprobada (motivo `profesional_ausente`).
- Aprobar con citas pendientes exige decidir cancelarlas (con aviso) o mantenerlas.
- Cola de correos con envío en segundo plano y 2 intentos por mensaje (`correo_cola`).
- Cierre del centro por rango (feriado, receso, mantención) con motivo público/interno, avisos a estudiantes y profesionales, y reapertura.
- Revisión Alembic `c5d7e9f1a234`.
- Revisión Alembic `b4c6d8e0f123` y permisos `ausencias.resolver` y `ausencias.solicitar_propias`.

## Sin publicar — documentación de entrega, 19-11-2026

### Añadido

- Índice, manual de cuatro roles, arquitectura, diagramas Mermaid y modelo físico.
- Guías actuales de instalación, API, configuración, operación, pruebas y
  continuación de la integración institucional.
- SECURITY.md, CONTRIBUTING.md y estado explícito de licencia pendiente.
- Configuración Compose local con PostgreSQL, FastAPI y frontend en Nginx;
  ejecución en contenedores pendiente de validar.

### Actualizado

- README con rutas de lectura, inicio rápido y badges verificables o explícitos.
- Plan de mejoras como historial central y registro de documentación.
- Cobertura identificada como no medida; no se inventan porcentajes.

## Integración del equipo — 19-11-2026

Referencia local de integración: commit 194d3c5, construido desde main 854a727.
La publicación y fusión se determinan en GitHub; esta entrada no certifica
por sí misma que el Pull Request esté fusionado.

### Añadido o conservado

- Recuperación de contraseña por enlace y bloqueo temporal por cuenta.
- Workflows de CI/CodeQL y compatibilidad del storage de pruebas.
- Revisión 8d2e4f6a901b para las dos tablas de seguridad, conservando la base
  253cae9c234a.
- Aviso de medicamentos de control legal en formulario y PDF.

### Integrado

- Agenda por bloques aprobados, sobrecupos con motivo y permisos explícitos.
- Cobertura de justificativos y vigencia de recetas.
- Zona America/Santiago y compatibilidad de arranque POSIX.
- Calendario institucional compartido y mejoras de interfaz.

### Corregido durante la validación

- Conservación de search_path al configurar timezone PostgreSQL.
- Fixtures de concurrencia con bloques aprobados y fecha canónica reproducible.

### Verificado en esa ronda

- Backend: 1.691 aprobadas, 8 omitidas y 20 subtests aprobados.
- PostgreSQL: 52 aprobadas.
- Frontend: 1.007 aprobadas en 55 archivos; build correcto con dos avisos CSS.

## Antecedentes locales — 15 a 19-11-2026

- Instalación sin dump ni datos reales y evolución con Alembic.
- Seed demo de once cuentas, seis profesionales de 60 minutos y 90 bloques.
- Limpieza de ayuda profesional y filtros/acciones administrativas duplicados.
- Cabeceras coherentes, notificaciones accesibles y mejoras móviles.
- Emisiones nuevas sin firma gráfica, conservando identificación, folio,
  barras, QR y compatibilidad de documentos históricos.

Los antecedentes completos y los aportes de ambos integrantes se conservan en
el plan; no deben confundirse con un release productivo certificado.
