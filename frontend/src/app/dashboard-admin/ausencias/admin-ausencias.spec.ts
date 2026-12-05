import { ChangeDetectorRef } from '@angular/core';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, TestRequest, provideHttpClientTesting } from '@angular/common/http/testing';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';

import { environment } from '../../config';
import { fechaCentro } from '../../shared/tiempo-centro';
import { AdminAusenciasComponent } from './admin-ausencias';

const API = environment.apiUrl;
const HOY = fechaCentro();
const sumar = (iso: string, d: number) => new Date(Date.parse(`${iso}T00:00:00Z`) + d * 86_400_000).toISOString().slice(0, 10);
const FUTURO = sumar(HOY, 10);
const FUTURO2 = sumar(HOY, 14);
const PASADO = sumar(HOY, -3);

function sol(extra: any = {}): any {
  return {
    id: 1, tipo: 'feriado_legal', tipo_nombre: 'Feriado legal', desde: FUTURO, hasta: FUTURO2, dias: 5, medio_dia: false,
    estado: 'pendiente', motivo: null, folio_licencia: null, advertencias: [], regimen_aplicado: null, fecha_solicitud: null,
    motivo_resolucion: null, motivo_anulacion: null, confirmada: false,
    solicitante: { usuario_id: 5, nombre: 'Ana Martínez', especialidad: 'Medicina General' }, ...extra
  };
}

describe('Admin — Ausencias del personal', () => {
  let fixture: ComponentFixture<AdminAusenciasComponent>;
  let comp: AdminAusenciasComponent;
  let http: HttpTestingController;
  const el = () => fixture.nativeElement as HTMLElement;
  const texto = () => (el().textContent ?? '').replace(/\s+/g, ' ');
  const refrescar = () => fixture.componentRef.injector.get(ChangeDetectorRef).detectChanges();

  const gestion = (estado: string) => (r: TestRequest['request']) => r.url === `${API}/ausencias/gestion` && r.params.get('estado') === estado;

  function iniciar(solicitudes: any[] = [], personal: any[] | 'error' = []) {
    fixture = TestBed.createComponent(AdminAusenciasComponent);
    comp = fixture.componentInstance;
    fixture.detectChanges();
    http.expectOne(gestion('pendiente')).flush(solicitudes);
    const r = http.expectOne(`${API}/admin/profesionales`);
    if (personal === 'error') r.flush({}, { status: 403, statusText: 'x' }); else r.flush(personal);
    fixture.detectChanges();
  }
  /** Tras una acción exitosa el componente recarga la lista del filtro actual. */
  function recargar(solicitudes: any[] = [], estado = 'pendiente') {
    http.expectOne(gestion(estado)).flush(solicitudes);
    fixture.detectChanges();
  }
  const botones = (i: number) => Array.from(el().querySelectorAll('.aa-item')[i].querySelectorAll('button')).map(b => b.textContent?.trim());

  beforeEach(() => {
    TestBed.configureTestingModule({ imports: [AdminAusenciasComponent], providers: [provideHttpClient(), provideHttpClientTesting()] });
    http = TestBed.inject(HttpTestingController);
  });
  afterEach(() => http.verify());

  // ── Lista y filtros ──────────────────────────────────────────
  it('carga por defecto las pendientes y muestra quién, qué y cuándo', () => {
    iniciar([sol({ advertencias: ['El régimen laboral de la persona no está definido'] })]);
    expect(texto()).toContain('Ana Martínez');
    expect(texto()).toContain('Medicina General');
    expect(texto()).toContain('Feriado legal');
    expect(texto()).toContain('5 días');
    expect(texto()).toContain('El régimen laboral de la persona no está definido');
  });

  it('las advertencias solo se muestran mientras la solicitud está pendiente', () => {
    iniciar([sol({ estado: 'aprobada', advertencias: ['Aviso viejo'] })]);
    expect(texto()).not.toContain('Aviso viejo');
  });

  it('sin solicitudes muestra el estado vacío; un error de carga se dice claramente', () => {
    iniciar([]);
    expect(texto()).toContain('No hay solicitudes en este estado.');
  });

  it('un error al cargar muestra el mensaje y no deja «Cargando…»', () => {
    fixture = TestBed.createComponent(AdminAusenciasComponent);
    fixture.detectChanges();
    http.expectOne(gestion('pendiente')).flush({}, { status: 500, statusText: 'x' });
    http.expectOne(`${API}/admin/profesionales`).flush([]);
    fixture.detectChanges();
    expect(el().querySelector('[role="alert"]')?.textContent).toContain('No se pudo cargar las solicitudes');
    expect(texto()).not.toContain('Cargando');
  });

  it('cambiar de filtro pide ese estado al servidor', () => {
    iniciar([]);
    comp.cambiarFiltro('aprobada');
    http.expectOne(gestion('aprobada')).flush([sol({ id: 2, estado: 'aprobada' })]);
    expect(comp.solicitudes.map(s => s.id)).toEqual([2]);
  });

  it('una respuesta lenta de un filtro anterior no pisa a la del filtro actual', () => {
    iniciar([]);
    comp.cambiarFiltro('aprobada');
    const lenta = http.expectOne(gestion('aprobada'));
    comp.cambiarFiltro('rechazada');
    http.expectOne(gestion('rechazada')).flush([sol({ id: 3, estado: 'rechazada' })]);
    lenta.flush([sol({ id: 2, estado: 'aprobada' })]);   // llega tarde
    expect(comp.solicitudes.map(s => s.id)).toEqual([3]);
    expect(comp.cargando).toBe(false);
  });

  it('elegir el filtro que ya está activo no repite la consulta', () => {
    iniciar([]);
    comp.cambiarFiltro('pendiente');
    http.expectNone(gestion('pendiente'));
  });

  // ── Qué botones ofrece cada estado ───────────────────────────
  it('pendiente: aprobar y rechazar; aprobada: ver citas y anular; licencia sin confirmar: confirmar', () => {
    iniciar([
      sol({ id: 1 }),
      sol({ id: 2, estado: 'aprobada' }),
      sol({ id: 3, estado: 'aprobada', tipo: 'licencia_medica', tipo_nombre: 'Licencia médica', folio_licencia: 'LM-1234' }),
      sol({ id: 4, estado: 'aprobada', tipo: 'licencia_medica', tipo_nombre: 'Licencia médica', confirmada: true }),
      sol({ id: 5, estado: 'rechazada', motivo_resolucion: 'Cierre de semestre' }),
      sol({ id: 6, estado: 'anulada', motivo_anulacion: 'Reintegro' })
    ]);
    expect(botones(0)).toEqual(['Aprobar', 'Rechazar']);
    expect(botones(1)).toEqual(['Ver citas afectadas', 'Anular']);
    expect(botones(2)).toEqual(['Confirmar licencia', 'Ver citas afectadas', 'Anular']);
    expect(botones(3)).toEqual(['Ver citas afectadas', 'Anular']);
    expect(botones(4)).toEqual([]);
    expect(botones(5)).toEqual([]);
    const items = Array.from(el().querySelectorAll('.aa-item')).map(i => i.textContent);
    expect(items[2]).toContain('Folio LM-1234');
    expect(items[2]).toContain('pendiente de confirmación');
    expect(items[3]).toContain('Licencia confirmada');
    expect(items[4]).toContain('Motivo de la resolución: Cierre de semestre');
    expect(items[5]).toContain('Motivo de la anulación: Reintegro');
  });

  it('una ausencia aprobada muestra su fase calculada por las fechas', () => {
    iniciar([sol({ id: 1, estado: 'aprobada', desde: PASADO, hasta: FUTURO }), sol({ id: 2, estado: 'aprobada' })]);
    const items = Array.from(el().querySelectorAll('.aa-item')).map(i => i.textContent);
    expect(items[0]).toContain('En curso');
    expect(items[1]).toContain('Próxima');
  });

  // ── Aprobar ──────────────────────────────────────────────────
  it('aprobar sin citas afectadas funciona en un solo paso y recarga', () => {
    iniciar([sol()]);
    comp.aprobar(comp.solicitudes[0]);
    const req = http.expectOne(`${API}/ausencias/1/aprobar`);
    expect(req.request.method).toBe('POST');
    expect(req.request.body).toEqual({});
    req.flush({ ...sol({ estado: 'aprobada' }), citas_canceladas: 0, citas_pendientes_sin_cancelar: 0 });
    recargar([]);
    expect(comp.exito).toBe('Ausencia aprobada: Ana Martínez.');
  });

  it('con citas pendientes el servidor detiene la aprobación y se pide una decisión explícita', () => {
    iniciar([sol()]);
    comp.aprobar(comp.solicitudes[0]);
    http.expectOne(`${API}/ausencias/1/aprobar`).flush({ detail: {
      codigo: 'citas_afectadas', mensaje: 'El profesional tiene 2 cita(s) pendiente(s).',
      citas: [{ cita_id: 7, fecha: FUTURO, hora: '09:00', estudiante: 'Luis Pérez' }, { cita_id: 8, fecha: FUTURO, hora: '10:00', estudiante: 'Marta Soto' }]
    } }, { status: 409, statusText: 'x' });
    fixture.detectChanges();
    const dialogo = el().querySelector('[role="alertdialog"]')!.textContent!.replace(/\s+/g, ' ');
    expect(dialogo).toContain('Luis Pérez');
    expect(dialogo).toContain('Marta Soto');
    expect(dialogo).toContain('sin indicar el motivo de la ausencia');
    expect(comp.error).toBe('');
    expect(comp.procesandoId).toBeNull();
  });

  it('elegir cancelar reenvía la aprobación con esa decisión y cuenta lo cancelado', () => {
    iniciar([sol()]);
    comp.aprobar(comp.solicitudes[0]);
    http.expectOne(`${API}/ausencias/1/aprobar`).flush({ detail: { codigo: 'citas_afectadas', mensaje: 'm', citas: [{ cita_id: 7, fecha: FUTURO, hora: '09:00', estudiante: 'Luis' }] } }, { status: 409, statusText: 'x' });
    comp.elegirCitas('cancelar');
    const req = http.expectOne(`${API}/ausencias/1/aprobar`);
    expect(req.request.body).toEqual({ citas_afectadas: 'cancelar' });
    req.flush({ ...sol({ estado: 'aprobada' }), citas_canceladas: 1, citas_pendientes_sin_cancelar: 0 });
    recargar([]);
    expect(comp.exito).toContain('Se cancelaron 1 cita(s) y se avisó a los estudiantes.');
    expect(comp.decision).toBeNull();
  });

  it('elegir mantener aprueba y avisa cuántas citas quedan por reubicar', () => {
    iniciar([sol()]);
    comp.decision = { solicitud: comp.solicitudes[0], mensaje: 'm', citas: [{ cita_id: 7, fecha: FUTURO, hora: '09:00', estudiante: 'Luis' }] };
    comp.elegirCitas('mantener');
    const req = http.expectOne(`${API}/ausencias/1/aprobar`);
    expect(req.request.body).toEqual({ citas_afectadas: 'mantener' });
    req.flush({ ...sol({ estado: 'aprobada' }), citas_canceladas: 0, citas_pendientes_sin_cancelar: 1 });
    recargar([]);
    expect(comp.exito).toContain('Quedan 1 cita(s) pendientes que debes reubicar.');
  });

  it('volver de la decisión no llama al servidor ni aprueba nada', () => {
    iniciar([sol()]);
    comp.decision = { solicitud: comp.solicitudes[0], mensaje: 'm', citas: [] };
    comp.volverDeDecision();
    expect(comp.decision).toBeNull();
    http.expectNone(`${API}/ausencias/1/aprobar`);
  });

  it('un segundo clic mientras se procesa no envía otra aprobación', () => {
    iniciar([sol(), sol({ id: 2 })]);
    comp.aprobar(comp.solicitudes[0]);
    comp.aprobar(comp.solicitudes[0]);
    comp.aprobar(comp.solicitudes[1]);   // tampoco otra solicitud a la vez
    const req = http.expectOne(`${API}/ausencias/1/aprobar`);
    http.expectNone(`${API}/ausencias/2/aprobar`);
    req.flush({ ...sol({ estado: 'aprobada' }), citas_canceladas: 0 });
    recargar([]);
  });

  it('un 409 de otro tipo (ya resuelta por alguien más) se muestra como error y no abre la decisión', () => {
    iniciar([sol()]);
    comp.aprobar(comp.solicitudes[0]);
    http.expectOne(`${API}/ausencias/1/aprobar`).flush({ detail: 'Solo se puede resolver una solicitud pendiente.' }, { status: 409, statusText: 'x' });
    fixture.detectChanges();
    expect(comp.decision).toBeNull();
    expect(texto()).toContain('Solo se puede resolver una solicitud pendiente.');
    expect(comp.procesandoId).toBeNull();
  });

  it('sin permiso o sin conexión el mensaje es claro', () => {
    iniciar([sol()]);
    comp.aprobar(comp.solicitudes[0]);
    http.expectOne(`${API}/ausencias/1/aprobar`).flush({}, { status: 404, statusText: 'x' });
    expect(comp.error).toContain('No se pudo aprobar la solicitud');
    comp.aprobar(comp.solicitudes[0]);
    http.expectOne(`${API}/ausencias/1/aprobar`).error(new ProgressEvent('error'));
    expect(comp.error).toContain('No se pudo conectar');
  });

  // ── Rechazar / anular ────────────────────────────────────────
  it('rechazar exige un motivo de 5 caracteres reales y lo envía recortado', () => {
    iniciar([sol()]);
    comp.pedirMotivo('rechazar', comp.solicitudes[0]); refrescar();
    expect(comp.puedeConfirmarAccion).toBe(false);
    comp.motivo = '  ab  ';
    expect(comp.puedeConfirmarAccion).toBe(false);
    comp.confirmarAccion();
    http.expectNone(`${API}/ausencias/1/rechazar`);
    comp.motivo = '   Cierre de semestre  ';
    comp.confirmarAccion();
    const req = http.expectOne(`${API}/ausencias/1/rechazar`);
    expect(req.request.body).toEqual({ motivo: 'Cierre de semestre' });
    req.flush(sol({ estado: 'rechazada' }));
    recargar([]);
    expect(comp.exito).toBe('Solicitud rechazada: Ana Martínez.');
    expect(comp.accion).toBeNull();
  });

  it('anular advierte que no se puede deshacer y envía el motivo', () => {
    iniciar([sol({ estado: 'aprobada' })]);
    comp.pedirMotivo('anular', comp.solicitudes[0]); refrescar();
    const dialogo = el().querySelector('[role="alertdialog"]')!.textContent!.replace(/\s+/g, ' ');
    expect(dialogo).toContain('No se puede deshacer');
    expect(dialogo).toContain('reabrirá');
    comp.motivo = 'Reintegro anticipado';
    comp.confirmarAccion();
    const req = http.expectOne(`${API}/ausencias/1/anular`);
    expect(req.request.body).toEqual({ motivo: 'Reintegro anticipado' });
    req.flush(sol({ estado: 'anulada' }));
    recargar([], 'pendiente');
    expect(comp.exito).toContain('Ausencia anulada');
  });

  it('si el servidor rechaza la acción, el panel sigue abierto con el motivo escrito', () => {
    iniciar([sol()]);
    comp.pedirMotivo('rechazar', comp.solicitudes[0]); comp.motivo = 'Cierre de semestre';
    comp.confirmarAccion();
    http.expectOne(`${API}/ausencias/1/rechazar`).flush({ detail: 'Solo se puede resolver una solicitud pendiente.' }, { status: 409, statusText: 'x' });
    expect(comp.accion).not.toBeNull();
    expect(comp.motivo).toBe('Cierre de semestre');
    expect(comp.error).toContain('Solo se puede resolver');
  });

  it('volver cierra el panel sin llamar al servidor', () => {
    iniciar([sol()]);
    comp.pedirMotivo('rechazar', comp.solicitudes[0]); comp.cancelarAccion(); refrescar();
    expect(el().querySelector('[role="alertdialog"]')).toBeNull();
  });

  // ── Licencia y citas de una ausencia aprobada ────────────────
  it('confirmar una licencia envía POST /confirmar y recarga', () => {
    iniciar([sol({ id: 4, estado: 'aprobada', tipo: 'licencia_medica', tipo_nombre: 'Licencia médica' })]);
    comp.confirmarLicencia(comp.solicitudes[0]);
    http.expectOne(`${API}/ausencias/4/confirmar`).flush({});
    recargar([]);
    expect(comp.exito).toBe('Licencia confirmada: Ana Martínez.');
  });

  it('ver las citas afectadas y cancelarlas avisa a los estudiantes', () => {
    iniciar([sol({ id: 2, estado: 'aprobada' })]);
    comp.verCitas(comp.solicitudes[0]);
    http.expectOne(`${API}/ausencias/2/citas-afectadas`).flush({ citas: [{ cita_id: 7, fecha: FUTURO, hora: '09:00', estudiante: 'Luis' }] });
    refrescar();
    expect(texto()).toContain('Citas afectadas de Ana Martínez');
    comp.cancelarCitas();
    http.expectOne(`${API}/ausencias/2/cancelar-citas`).flush({ citas_canceladas: 1 });
    recargar([]);
    expect(comp.exito).toBe('Se cancelaron 1 cita(s) y se avisó a los estudiantes.');
    expect(comp.citasDe).toBeNull();
  });

  it('sin citas afectadas no ofrece cancelar nada', () => {
    iniciar([sol({ id: 2, estado: 'aprobada' })]);
    comp.verCitas(comp.solicitudes[0]);
    http.expectOne(`${API}/ausencias/2/citas-afectadas`).flush({ citas: [] });
    refrescar();
    expect(texto()).toContain('No hay citas pendientes dentro de esa ausencia.');
    expect(Array.from(el().querySelectorAll('button')).some(b => b.textContent?.includes('Cancelar las'))).toBe(false);
  });

  // ── Registrar una falta ──────────────────────────────────────
  it('el formulario de faltas solo aparece si se pudo cargar al personal', () => {
    iniciar([], 'error');
    expect(el().querySelector('.aa-falta')).toBeNull();
  });

  it('guía lo que falta antes de registrar una falta', () => {
    iniciar([], [{ usuario_id: 5, nombre: 'Ana', especialidad: 'Medicina General' }]);
    expect(comp.problemaFalta).toBe('Elige a la persona.');
    comp.falta.usuario_id = 5;
    expect(comp.problemaFalta).toBe('Indica desde y hasta cuándo.');
    comp.falta.desde = FUTURO2; comp.falta.hasta = FUTURO;
    expect(comp.problemaFalta).toContain('anterior');
    comp.falta.hasta = FUTURO2;
    expect(comp.puedeRegistrarFalta).toBe(true);
  });

  it('ignora al personal sin cuenta de usuario (sin usuario_id)', () => {
    iniciar([], [{ usuario_id: null, nombre: 'Sin cuenta' }, { usuario_id: 5, nombre: 'Con cuenta' }]);
    expect(comp.personal.map(p => p.nombre)).toEqual(['Con cuenta']);
  });

  it('registra la falta, avisa de las citas afectadas y limpia el formulario', () => {
    iniciar([], [{ usuario_id: 5, nombre: 'Ana' }]);
    Object.assign(comp.falta, { usuario_id: 5, desde: FUTURO, hasta: FUTURO, motivo: '  No se presentó ' });
    comp.registrarFalta(); comp.registrarFalta();   // doble clic: una sola petición
    const req = http.expectOne(`${API}/ausencias/faltas`);
    expect(req.request.body).toEqual({ usuario_id: 5, desde: FUTURO, hasta: FUTURO, motivo: 'No se presentó' });
    req.flush({ ...sol({ tipo: 'falta', estado: 'aprobada' }), citas_afectadas: 2 });
    recargar([]);
    expect(comp.exito).toContain('Falta registrada.');
    expect(comp.exito).toContain('2 cita(s)');
    expect(comp.falta).toEqual({ usuario_id: '', desde: '', hasta: '', motivo: '' });
  });

  it('un error al registrar la falta no pierde lo escrito', () => {
    iniciar([], [{ usuario_id: 5, nombre: 'Ana' }]);
    Object.assign(comp.falta, { usuario_id: 5, desde: FUTURO, hasta: FUTURO });
    comp.registrarFalta();
    http.expectOne(`${API}/ausencias/faltas`).flush({ detail: 'Solo se registran faltas del personal del centro.' }, { status: 422, statusText: 'x' });
    expect(comp.error).toContain('Solo se registran faltas del personal');
    expect(comp.falta.usuario_id).toBe(5);
    expect(comp.registrandoFalta).toBe(false);
  });

  it('la pantalla no repite el título de la sección en un encabezado h1 o h2', () => {
    iniciar([sol()]);
    expect(el().querySelectorAll('h1, h2').length).toBe(0);
  });
});
