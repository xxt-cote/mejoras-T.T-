# Vacaciones, permisos y cargos del personal — diseño

Estado: **bloques 1, 2, 3a y 3b implementados** (motor legal, solicitudes, bloqueo de agenda y cierre por rango).
Faltan el PDF de resolución con QR y los avisos a la administración (secciones 8 a 12).

Este documento no es asesoría jurídica. Las reglas están en
`backend/app/services/ausencias_reglas.py`, citan su base legal y deben ser
revisadas por la Unidad de Personas antes de usarse con casos reales.

## 1. Qué se resuelve

1. Que SUPERADMIN asigne el **cargo** de cada persona (profesional, técnico en
   enfermería, secretaría, otros trabajadores) y, con él, lo que puede hacer.
2. Que el personal **solicite vacaciones y permisos** y que SUPERADMIN o un
   ADMIN autorizado los **acepte o rechace**, con trazabilidad.
3. Que todo respete la normativa laboral chilena vigente a noviembre de 2026.

## 2. Estudiantes: no requieren permisos individuales

El estudiante es usuario de autoservicio con un rol fijo (citas propias,
perfil, documentos propios). Dar permisos por persona aumentaría el riesgo sin
beneficio. Lo que sí corresponde administrar es el **estado de la cuenta**
(activar/desactivar), que ya existe. Con la Ley 21.719 (vigencia prevista para
el 1-dic-2026) se suma atender solicitudes de acceso, rectificación o supresión
de datos, que son un proceso, no un permiso.

## 3. Régimen laboral: el dato que decide todo

La ley aplicable depende del vínculo de cada persona. No se adivina: se declara
en una **ficha laboral** y el motor aplica la regla correspondiente.

| Régimen | Feriado | Permisos |
|---|---|---|
| Código del Trabajo | 15 días hábiles tras más de un año de servicio (art. 67), más progresivo (art. 68) | arts. 66, 66 bis, 195, 207 bis |
| Estatuto Administrativo (Ley 18.834) | 15 / 20 / 25 días hábiles según años de servicio (arts. 102-107) | art. 109 (6 días hábiles al año), art. 110 (sin goce), art. 104 bis (los del art. 66 CT) |
| Honorarios | no hay feriado legal; rige el convenio | no hay permisos legales de dependiente |

Reglas comunes: el sábado es inhábil para el feriado; el feriado es
irrenunciable, por lo que la institución puede acordar **la fecha** según las
necesidades del servicio pero no negar el descanso; los permisos del art. 66 no
se compensan en dinero y son adicionales al feriado.

## 4. Datos nuevos (todo aditivo, sin tocar tablas existentes)

- `ficha_laboral`: `usuario_id` (único), `regimen`, `fecha_ingreso`,
  `anios_previos`, `jornada_con_sabado`. Datos laborales, no de salud.
- `cargo_institucional`: catálogo con `categoria` (`profesional_clinico`,
  `apoyo_clinico`, `administrativo`) y sus capacidades clínicas por defecto.
  Sustituye la coincidencia por fragmentos de texto libre de la especialidad.
- `capacidad_excepcion`: por persona, `otorgar` o `denegar`, con motivo y
  vigencia. Denegar siempre gana.
- `feriado_nacional`: `fecha`, `nombre`. El calendario es dato administrable;
  el motor lo recibe por parámetro. Si falta el año, la solicitud muestra una
  advertencia en vez de contar mal en silencio.
- `solicitud_ausencia`: `usuario_id`, `tipo`, `desde`, `hasta`, `dias`,
  `estado` (`pendiente`, `aprobada`, `rechazada`, `cancelada`), `motivo`,
  `resuelto_por`, `motivo_resolucion`, fechas de solicitud y resolución.

## 5. Permisos (RBAC)

Nuevos, separados de los clínicos:

- `ausencias.solicitar_propias`: todo el personal.
- `ausencias.resolver`: SUPERADMIN y, solo por asignación explícita, ADMIN. Se
  suma al techo del perfil administrativo, igual que `agenda.sobrecupo`.
- `capacidades.gestionar`: solo SUPERADMIN. Hoy cambiar la especialidad
  equivale a cambiar capacidades clínicas sin pasar por SUPERADMIN.

Reglas: nadie resuelve su propia solicitud; el rechazo exige motivo; el
solicitante puede cancelar mientras no haya comenzado; toda resolución queda en
auditoría; las listas respetan el alcance por especialidad ya existente.

## 6. Flujo y relación con la agenda

1. La persona elige tipo y fechas; el sistema calcula días y muestra saldo y
   advertencias con `evaluar_solicitud`.
2. La solicitud queda `pendiente` y se notifica a quien resuelve.
3. Al **aprobar** un profesional con agenda, el sistema detecta las citas
   pendientes del período y exige confirmar: se cancelan y se avisa a cada
   estudiante, igual que el cierre de día existente. Sin confirmar no se aprueba.
4. El período aprobado debe contar como **no disponible** en
   `agenda_disponibilidad_service`. Es la parte más delicada: toca la
   disponibilidad real y lleva sus propios tests de concurrencia.

## 7. Decisiones pendientes

1. ¿Qué régimen aplica a cada grupo (planta, contrata, honorarios, Código del
   Trabajo)? Define qué tipos de ausencia se habilitan.
2. ¿Quién resuelve: solo SUPERADMIN o también ADMIN con permiso explícito?
3. ¿De dónde sale el calendario de feriados nacionales y quién lo mantiene?
4. Adjuntos (certificados de defunción, matrimonio): dónde se guardan. Son
   datos personales sensibles; se deben pedir solo si son necesarios y con
   plazo de retención definido.
5. ¿Los técnicos en enfermería y otros trabajadores inician sesión? Si es así,
   con qué rol de acceso.

## 8. Plan por bloques

| Bloque | Contenido | Estado |
|---|---|---|
| 1 | Motor de reglas legales con tests | hecho |
| 2 | Ficha laboral, solicitudes, resolución, notificaciones y auditoría (backend) | pendiente de decisiones 1-3 |
| 3 | Bloqueo de disponibilidad y cancelación de citas en conflicto | pendiente |
| 4 | Cargos, excepciones por persona y `capacidades.gestionar` | pendiente |
| 5 | Pantallas de solicitud y de resolución | pendiente |
| 6 | Adjuntos y retención | pendiente de decisión 4 |

## 9. Fuentes consultadas (noviembre de 2026)

- Dirección del Trabajo: dictámenes sobre feriado anual y progresivo
  (CT arts. 67 a 70) y Código del Trabajo actualizado a noviembre de 2026.
- Estatuto Administrativo (Ley 18.834), arts. 102-110, según circulares y
  preguntas frecuentes de universidades estatales.
- Ley 21.797 (Diario Oficial, 07-02-2026): precisión del fuero en el art. 66.
- Ley 21.719: vigencia prevista el 01-12-2026. Existe un proyecto de postergación
  en trámite; confirmar la fecha antes de depender de ella.
- Hay proyectos de ley en trámite sobre duelo y exámenes preventivos. No son
  ley vigente y el motor no los aplica.

## 8. Bloque 2: lo implementado y las decisiones tomadas

Decisiones del equipo (27-11-2026):

- **Régimen laboral:** el equipo no lo maneja. Queda **sin definir** por defecto y el
  superadmin puede declararlo después en la ficha laboral. Sin régimen, la solicitud
  se registra y se cuentan los días, pero **no se validan límites legales**: quien
  resuelve recibe el aviso de confirmar el derecho con la Unidad de Personas.
- **Cuentas:** todo el personal (incluidos técnicos en enfermería) inicia sesión; el
  superadmin crea las cuentas y un admin puede hacerlo si tiene el permiso asignado.
- **Quién resuelve:** superadmin, o admin con `ausencias.resolver` asignado, solo
  dentro de su alcance por especialidad. Las secretarías no pueden recibirlo. Nadie
  resuelve su propia solicitud.

Qué hay:

| Pieza | Detalle |
|---|---|
| Tablas (revisión Alembic `b4c6d8e0f123`) | `ficha_laboral`, `feriado_nacional`, `solicitud_ausencia`; el constraint de `acceso_admin_permiso` admite `ausencias.resolver` |
| Estados | `pendiente` → `aprobada` / `rechazada`; `retirada` (el dueño, si sigue pendiente); `anulada` (aprobada, con motivo). **No existe borrado.** |
| Licencia médica | La registra la persona con el folio de su licencia, rige de inmediato y quien resuelve la confirma después |
| Falta | La registra quien resuelve; no pasa por aprobación |
| Anulación | El dueño solo antes de que comience; quien resuelve, siempre. Con motivo y autor |
| Feriado legal | No se niega por saldo (puede acumularse): se muestra una estimación como advertencia |
| Auditoría | Cada acción queda registrada con tipo y estado; el motivo (puede contener datos de salud) no se audita |
| Calendario | El superadmin carga los feriados; si falta el año se avisa en cada solicitud |

Pendiente (ver sección 9 para lo ya hecho): certificados adjuntos (fuera de esta versión; se guarda solo el folio de la
licencia), PDF de resolución con folio y QR, bloqueo de agenda y reasignación de citas
al aprobar, correos de aviso y recordatorio, cierre del centro por rango de fechas,
pantallas, y que otros cargos sin perfil profesional puedan solicitar.

## 9. Bloque 3a: agenda, citas afectadas y correo en segundo plano

- **Agenda:** una ausencia **aprobada** (vacaciones, permiso, licencia o falta) bloquea al
  profesional en todas sus fechas: horas del día, disponibilidad por rango y validación
  de cada cita nueva. El motivo es `profesional_ausente`, **bloqueo duro**: no se puede
  forzar con sobrecupo. Pendiente, rechazada, retirada o anulada no bloquean; al anular,
  la agenda se reabre sola.
- **Citas afectadas:** al aprobar, si el profesional tiene citas pendientes en el período,
  la aprobación se detiene (409) con la lista, y quien resuelve decide `cancelar`
  (con aviso a cada estudiante) o `mantener` (las reubica a mano). Para licencias y faltas,
  que rigen de inmediato, la respuesta informa cuántas citas quedan afectadas y
  `POST /ausencias/{id}/cancelar-citas` las cancela cuando quien resuelve lo decide.
- **Privacidad:** el aviso al estudiante dice solo que el profesional no atenderá esa fecha.
  Nunca nombra el tipo de ausencia.
- **Correo:** se registra en `correo_log` como pendiente y se envía **después de responder**
  (tarea en segundo plano). Un fallo de SMTP queda visible en el panel "Correos" y no
  revierte la aprobación. Pendiente = `enviado` falso y sin error.
- **Frontend:** el calendario del admin muestra el día como bloqueado (3 líneas en
  `dashboard-admin.ts`; sin probar con `ng test`).

## 10. Bloque 3b: cierre del centro por rango

Se corrigieron tres fallas del cierre de un día y se agregó el cierre por rango.

- **Fecha:** antes se guardaba el texto tal cual; `2026-12-1` quedaba registrado pero no
  coincidía con ninguna cita (0 canceladas, nadie avisado). Ahora el cierre de un día y el
  de rango usan `canonicalizar_fecha_valida` (la misma forma que la agenda) y una fecha
  inválida responde 400/422 sin crear nada.
- **Rango:** `POST /admin/cierres-centro` con `desde`, `hasta` y `tipo` (feriado, receso,
  mantención). Cierra solo los días hábiles (lunes a viernes) aún no cerrados, hasta 120 días,
  no en fechas pasadas. Mismo acceso que el cierre de un día: `agenda.gestionar` + alcance
  institucional. Cada día queda como `DiaCerrado` con `cierre_id`, así que la agenda no cambia.
- **Motivo público e interno:** solo el público sale en correos, notificaciones y citas
  canceladas. El interno lo ve únicamente quien administra.
- **Avisos** (por la cola de correo, con 2 intentos por mensaje): un correo por estudiante
  con todas sus citas canceladas, y un correo por profesional activo (con sus citas
  afectadas, si las tiene). Los profesionales inactivos no reciben.
- **Reabrir:** `POST /admin/cierres-centro/{id}/reabrir` reabre solo los días que aún no
  pasan y avisa a profesionales y a los estudiantes cuyas citas se cancelaron. Las citas no
  se restauran: se invita a reagendar.
- **Licencias:** ya no admiten `motivo`. La licencia la autoriza el sistema de salud; aquí
  solo se registra su recepción (folio y fechas). Nunca se guarda diagnóstico.
- **Migración:** revisión Alembic `c5d7e9f1a234` (tabla `cierre_centro`, columna
  `dia_cerrado.cierre_id`).

## 11. Frontend: «Mis ausencias» del profesional

Nueva sección en el dashboard del profesional (`dashboard-profesional/ausencias/`).

- **Solicitar:** tipo (según `GET /ausencias/tipos`), fechas, medio día solo en permiso
  administrativo, fecha del hecho cuando el permiso la exige y folio para licencias. Si el
  régimen laboral no está definido, se muestra el aviso. Las reglas las decide el backend; la
  pantalla muestra una por una las que se incumplen.
- **Licencia médica:** solo folio y fechas. No existe campo de motivo y el cuerpo enviado
  nunca lo lleva, aunque el formulario tuviera texto (probado).
- **Historial:** estado y fase (próxima, en curso, finalizada, calculada por las fechas).
- **Retirar y anular:** con confirmación y advertencia visible; anular exige un motivo. Los
  botones respetan la regla del backend (solo antes de que comience); si ya comenzó, la
  pantalla remite a quien administra el centro.
- **Pendiente:** no se avisa a la administración cuando alguien anula una ausencia aprobada ni
  cuando entra una solicitud nueva (ver sección 12 para las pantallas de quien resuelve).
- **Corrección relacionada:** `descargarPdf` del admin usaba `window.open` y respondía 401; ahora
  descarga con el Bearer, como las demás exportaciones.

## 12. Frontend: pantallas de quien resuelve

Dos secciones nuevas en el panel de administración (`dashboard-admin/ausencias/` y `dashboard-admin/cierres/`).

- **Ausencias** (visible con `ausencias.resolver`, es decir, superadmin o un admin al que se le otorgó):
  lista de solicitudes con filtro por estado (pendientes por defecto), con persona, especialidad, tipo,
  fechas, días y las advertencias del sistema (por ejemplo, régimen laboral sin definir).
  - **Aprobar con citas pendientes:** el servidor detiene la aprobación y se muestran las citas.
    Quien resuelve elige **cancelar** (cada estudiante recibe un aviso sin el motivo de la ausencia) o
    **mantener** (las reubica a mano; la agenda queda bloqueada de todos modos).
  - **Rechazar y anular:** piden un motivo de al menos 5 caracteres; anular advierte que no se deshace.
  - **Licencias:** se confirman desde la lista. Las ausencias aprobadas permiten ver y cancelar las
    citas afectadas.
  - **Faltas:** formulario para registrarlas al personal; si hay citas pendientes en esas fechas se avisa.
- **Cierres del centro** (visible con `agenda.gestionar`; el backend además exige alcance
  institucional y responde 403 con un mensaje claro): formulario con tipo, rango, motivo para
  estudiantes y personal (viaja por correo) y nota interna (nunca se envía). Antes de cerrar pide
  confirmar, indicando que se cancelan las citas y se envían correos. Reabrir también pide
  confirmación y advierte que las citas canceladas no se restauran.
- Cada pantalla es dueña de su HTTP y el panel solo decide si se muestra (permiso). Las reglas puras
  (límites, días hábiles, decisión de citas) están en `ausencias-admin.utils.ts` y se prueban aparte.
