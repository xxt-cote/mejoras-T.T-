import { ChangeDetectorRef } from '@angular/core';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';

import { environment } from '../../config';
import { fechaCentro } from '../../shared/tiempo-centro';
import { Ausencia, TipoDisponible } from '../../shared/ausencias/ausencias.utils';
import { ProfesionalAusenciasComponent } from './profesional-ausencias';

const API = environment.apiUrl;

const TIPOS: TipoDisponible[] = [
  { tipo: 'feriado_legal', nombre: 'Feriado legal', base_legal: 'Art. 67 Código del Trabajo', unidad: 'habiles', dias: 15, requiere_respaldo: false, desde_el_hecho: false },
  { tipo: 'permiso_administrativo', nombre: 'Permiso administrativo', base_legal: 'Art. 109 Ley 18.834', unidad: 'habiles', dias: 6, requiere_respaldo: false, desde_el_hecho: false },
  { tipo: 'permiso_fallecimiento_padre_madre', nombre: 'Fallecimiento de padre o madre', base_legal: 'Art. 66 Código del Trabajo', unidad: 'habiles', dias: 4, requiere_respaldo: true, desde_el_hecho: true },
  { tipo: 'licencia_medica', nombre: 'Licencia médica', base_legal: '', unidad: 'corridos', dias: null, requiere_respaldo: true, desde_el_hecho: false }
];

function sumarDias(iso: string, dias: number): string {
  const [a, m, d] = iso.split('-').map(Number);
  const f = new Date(Date.UTC(a, m - 1, d + dias));
  return f.toISOString().slice(0, 10);
}
const HOY = fechaCentro();
const FUTURO = sumarDias(HOY, 10);
const FUTURO2 = sumarDias(HOY, 14);
const PASADO = sumarDias(HOY, -3);

function ausencia(extra: Partial<Ausencia>): Ausencia {
  return {
    id: 1, tipo: 'feriado_legal', tipo_nombre: 'Feriado legal', desde: FUTURO, hasta: FUTURO2, dias: 5, medio_dia: false,
    estado: 'pendiente', motivo: null, folio_licencia: null, advertencias: [], regimen_aplicado: null,
    fecha_solicitud: null, motivo_resolucion: null, motivo_anulacion: null, confirmada: false, ...extra
  };
}

describe('Profesional — Mis ausencias', () => {
  let fixture: ComponentFixture<ProfesionalAusenciasComponent>;
  let comp: ProfesionalAusenciasComponent;
  let http: HttpTestingController;
  const el = () => fixture.nativeElement as HTMLElement;
  // Angular 22: los componentes no se revisan solos al cambiar su estado desde fuera (en la app lo
  // hace el evento del usuario); el test fuerza el refresco igual que lo haría un clic.
  const refrescar = () => fixture.componentRef.injector.get(ChangeDetectorRef).detectChanges();
  const texto = () => (el().textContent ?? '').replace(/\s+/g, ' ');

  function iniciar(ausencias: Ausencia[] = [], aviso: string | null = null) {
    fixture = TestBed.createComponent(ProfesionalAusenciasComponent);
    comp = fixture.componentInstance;
    fixture.detectChanges();
    http.expectOne(`${API}/ausencias/tipos`).flush({ regimen: null, aviso, tipos: TIPOS });
    http.expectOne(`${API}/ausencias/mias`).flush(ausencias);
    fixture.detectChanges();
  }
  function recargar(ausencias: Ausencia[] = []) {
    http.expectOne(`${API}/ausencias/tipos`).flush({ regimen: null, aviso: null, tipos: TIPOS });
    http.expectOne(`${API}/ausencias/mias`).flush(ausencias);
    fixture.detectChanges();
  }

  beforeEach(() => {
    TestBed.configureTestingModule({ imports: [ProfesionalAusenciasComponent], providers: [provideHttpClient(), provideHttpClientTesting()] });
    http = TestBed.inject(HttpTestingController);
  });
  afterEach(() => http.verify());

  // ── Carga ────────────────────────────────────────────────────
  it('carga los tipos y el historial, y muestra el aviso de régimen sin definir', () => {
    iniciar([ausencia({})], 'El régimen laboral no está definido');
    expect(comp.tipos.length).toBe(4);
    expect(texto()).toContain('El régimen laboral no está definido');
    expect(el().querySelectorAll('.au-item').length).toBe(1);
  });

  it('sin ausencias muestra el estado vacío', () => {
    iniciar([]);
    expect(texto()).toContain('Aún no tienes ausencias registradas.');
  });

  it('si falla la carga, lo dice con claridad', () => {
    fixture = TestBed.createComponent(ProfesionalAusenciasComponent);
    fixture.detectChanges();
    http.expectOne(`${API}/ausencias/tipos`).flush({}, { status: 500, statusText: 'x' });
    http.expectOne(`${API}/ausencias/mias`).flush({}, { status: 500, statusText: 'x' });
    fixture.detectChanges();
    expect(el().querySelector('[role="alert"]')?.textContent).toContain('No se pudo');
  });

  // ── Formulario ───────────────────────────────────────────────
  it('guía lo que falta antes de enviar', () => {
    iniciar();
    expect(comp.problemaFormulario).toBe('Elige el tipo de ausencia.');
    comp.form.tipo = 'feriado_legal';
    expect(comp.problemaFormulario).toBe('Indica desde y hasta cuándo.');
    comp.form.desde = FUTURO2; comp.form.hasta = FUTURO;
    expect(comp.problemaFormulario).toContain('anterior');
    comp.form.hasta = FUTURO2;
    expect(comp.problemaFormulario).toBe('');
    expect(comp.puedeEnviar).toBe(true);
  });

  it('un permiso por fallecimiento exige la fecha del hecho', () => {
    iniciar();
    comp.form.tipo = 'permiso_fallecimiento_padre_madre'; comp.form.desde = FUTURO; comp.form.hasta = FUTURO2;
    expect(comp.problemaFormulario).toContain('fecha del hecho');
    comp.form.fecha_del_hecho = PASADO;
    expect(comp.problemaFormulario).toBe('');
  });

  it('una licencia exige folio', () => {
    iniciar();
    comp.form.tipo = 'licencia_medica'; comp.form.desde = HOY; comp.form.hasta = HOY;
    expect(comp.problemaFormulario).toContain('folio');
    comp.form.folio_licencia = '  12 ';
    expect(comp.problemaFormulario).toContain('folio');
    comp.form.folio_licencia = 'LM-123456';
    expect(comp.problemaFormulario).toBe('');
  });

  it('medio día solo existe en permiso administrativo y fija hasta = desde', () => {
    iniciar();
    comp.form.tipo = 'feriado_legal'; comp.alCambiarTipo();
    expect(comp.permiteMedioDia).toBe(false);
    comp.form.tipo = 'permiso_administrativo'; comp.alCambiarTipo();
    comp.form.desde = FUTURO; comp.form.hasta = FUTURO2; comp.form.medio_dia = true; comp.alCambiarMedioDia();
    expect(comp.form.hasta).toBe(FUTURO);
    comp.form.tipo = 'feriado_legal'; comp.alCambiarTipo();
    expect(comp.form.medio_dia).toBe(false);
  });

  it('al elegir «desde» el término nunca queda antes del inicio', () => {
    iniciar();
    comp.form.desde = FUTURO; comp.alCambiarDesde();
    expect(comp.form.hasta).toBe(FUTURO);
    comp.form.desde = FUTURO2; comp.alCambiarDesde();
    expect(comp.form.hasta).toBe(FUTURO2);
  });

  // ── Envío ────────────────────────────────────────────────────
  it('envía una solicitud, avisa que quedó pendiente y recarga el historial', () => {
    iniciar();
    Object.assign(comp.form, { tipo: 'feriado_legal', desde: FUTURO, hasta: FUTURO2 });
    comp.enviar();
    const req = http.expectOne(`${API}/ausencias`);
    expect(req.request.method).toBe('POST');
    expect(req.request.body).toEqual({ tipo: 'feriado_legal', desde: FUTURO, hasta: FUTURO2 }); // sin campos vacíos
    req.flush(ausencia({ advertencias: ['Régimen sin definir'] }));
    recargar([ausencia({})]);
    expect(comp.exito).toContain('pendiente de resolución');
    expect(comp.avisosExito).toEqual(['Régimen sin definir']);
    expect(comp.form.tipo).toBe('');
    expect(texto()).toContain('Solicitud enviada');
  });

  it('envía el comentario solo si lo escribió', () => {
    iniciar();
    Object.assign(comp.form, { tipo: 'feriado_legal', desde: FUTURO, hasta: FUTURO2, motivo: '  Viaje familiar ' });
    comp.enviar();
    const req = http.expectOne(`${API}/ausencias`);
    expect(req.request.body.motivo).toBe('Viaje familiar');
    req.flush(ausencia({})); recargar();
  });

  it('una licencia viaja con folio y JAMÁS con motivo, aunque quede texto en el campo', () => {
    iniciar();
    Object.assign(comp.form, { tipo: 'licencia_medica', desde: HOY, hasta: HOY, folio_licencia: ' LM-998877 ', motivo: 'Diagnóstico privado' });
    comp.enviar();
    const req = http.expectOne(`${API}/ausencias`);
    expect(req.request.body).toEqual({ tipo: 'licencia_medica', desde: HOY, hasta: HOY, folio_licencia: 'LM-998877' });
    expect(JSON.stringify(req.request.body)).not.toContain('Diagnóstico');
    req.flush(ausencia({ tipo: 'licencia_medica', estado: 'aprobada', citas_afectadas: 2 })); recargar();
    expect(comp.exito).toContain('agenda quedó bloqueada');
    expect(comp.avisosExito.join(' ')).toContain('2 cita(s)');
  });

  it('medio día se envía con medio_dia: true', () => {
    iniciar();
    Object.assign(comp.form, { tipo: 'permiso_administrativo', desde: FUTURO, hasta: FUTURO, medio_dia: true });
    comp.enviar();
    const req = http.expectOne(`${API}/ausencias`);
    expect(req.request.body.medio_dia).toBe(true);
    req.flush(ausencia({ medio_dia: true })); recargar();
  });

  it('no envía si el formulario está incompleto ni dos veces seguidas', () => {
    iniciar();
    comp.enviar();
    http.expectNone(`${API}/ausencias`);
    Object.assign(comp.form, { tipo: 'feriado_legal', desde: FUTURO, hasta: FUTURO2 });
    comp.enviar(); comp.enviar();
    const req = http.expectOne(`${API}/ausencias`);
    req.flush(ausencia({})); recargar();
  });

  it('muestra una por una las reglas que incumple la solicitud (422)', () => {
    iniciar();
    Object.assign(comp.form, { tipo: 'permiso_administrativo', desde: FUTURO, hasta: FUTURO2 });
    comp.enviar();
    http.expectOne(`${API}/ausencias`).flush({ detail: { errores: ['Máximo 6 días hábiles al año', 'Otro error'], advertencias: [] } }, { status: 422, statusText: 'x' });
    fixture.detectChanges();
    const items = Array.from(el().querySelectorAll('.au-lista-errores li')).map(li => li.textContent?.trim());
    expect(items).toEqual(['Máximo 6 días hábiles al año', 'Otro error']);
    expect(comp.enviando).toBe(false);
    expect(comp.form.tipo).toBe('permiso_administrativo'); // no pierde lo escrito
  });

  it('un solapamiento (409) muestra el texto del servidor', () => {
    iniciar();
    Object.assign(comp.form, { tipo: 'feriado_legal', desde: FUTURO, hasta: FUTURO2 });
    comp.enviar();
    http.expectOne(`${API}/ausencias`).flush({ detail: 'Ya tienes una ausencia pendiente o aprobada en esas fechas.' }, { status: 409, statusText: 'x' });
    fixture.detectChanges();
    expect(texto()).toContain('Ya tienes una ausencia pendiente o aprobada');
  });

  // ── Lo que se ve y qué botones ofrece ───────────────────────
  it('pendiente: ofrece retirar; aprobada futura: ofrece anular; ya iniciada: remite a la administración', () => {
    iniciar([
      ausencia({ id: 1, estado: 'pendiente' }),
      ausencia({ id: 2, estado: 'aprobada' }),
      ausencia({ id: 3, estado: 'aprobada', desde: PASADO, hasta: FUTURO }),
      ausencia({ id: 4, estado: 'rechazada', motivo_resolucion: 'Cierre de semestre' }),
      ausencia({ id: 5, estado: 'anulada', motivo_anulacion: 'Cambio de planes' })
    ]);
    const items = Array.from(el().querySelectorAll('.au-item'));
    const botones = (i: number) => Array.from(items[i].querySelectorAll('button')).map(b => b.textContent?.trim());
    expect(botones(0)).toEqual(['Retirar solicitud']);
    expect(botones(1)).toEqual(['Anular']);
    expect(botones(2)).toEqual([]);
    expect(items[2].textContent).toContain('contacta a quien administra el centro');
    expect(items[2].textContent).toContain('En curso');
    expect(items[1].textContent).toContain('Próxima');
    expect(botones(3)).toEqual([]); expect(botones(4)).toEqual([]);
    expect(items[3].textContent).toContain('Motivo del rechazo: Cierre de semestre');
    expect(items[4].textContent).toContain('Motivo de la anulación: Cambio de planes');
  });

  it('una licencia aprobada indica si la administración ya la confirmó', () => {
    iniciar([ausencia({ id: 1, tipo: 'licencia_medica', tipo_nombre: 'Licencia médica', estado: 'aprobada', folio_licencia: 'LM-1234', confirmada: false })]);
    expect(texto()).toContain('Folio LM-1234');
    expect(texto()).toContain('Pendiente de confirmación');
  });

  // ── Retirar / anular ─────────────────────────────────────────
  it('retirar pide confirmación y luego envía POST /retirar', () => {
    const a = ausencia({ id: 7, estado: 'pendiente' });
    iniciar([a]);
    comp.pedirConfirmacion(a, 'retirar'); refrescar();
    expect(el().querySelector('[role="alertdialog"]')?.textContent).toContain('Quedará registrada como «Retirada»');
    comp.confirmarAccion();
    const req = http.expectOne(`${API}/ausencias/7/retirar`);
    expect(req.request.method).toBe('POST');
    req.flush(ausencia({ id: 7, estado: 'retirada' })); recargar([ausencia({ id: 7, estado: 'retirada' })]);
    expect(comp.accion).toBeNull();
    expect(comp.exito).toBe('Solicitud retirada.');
  });

  it('anular advierte que no se puede deshacer y exige un motivo de al menos 5 caracteres', () => {
    const a = ausencia({ id: 8, estado: 'aprobada' });
    iniciar([a]);
    comp.pedirConfirmacion(a, 'anular'); refrescar();
    const dialogo = el().querySelector('[role="alertdialog"]')!.textContent!.replace(/\s+/g, ' ');
    expect(dialogo).toContain('no se puede deshacer');
    expect(dialogo).toContain('Tu agenda se reabrirá desde esa fecha');
    expect(comp.puedeConfirmarAccion).toBe(false);
    comp.motivoAnulacion = 'ya';
    expect(comp.puedeConfirmarAccion).toBe(false);
    comp.confirmarAccion();
    http.expectNone(`${API}/ausencias/8/anular`);
    comp.motivoAnulacion = '  Cambio de planes ';
    expect(comp.puedeConfirmarAccion).toBe(true);
    comp.confirmarAccion();
    const req = http.expectOne(`${API}/ausencias/8/anular`);
    expect(req.request.body).toEqual({ motivo: 'Cambio de planes' });
    req.flush(ausencia({ id: 8, estado: 'anulada' })); recargar([ausencia({ id: 8, estado: 'anulada' })]);
    expect(comp.exito).toContain('Ausencia anulada');
    expect(comp.accion).toBeNull();
  });

  it('si anular falla (ya comenzó), muestra el motivo y deja la confirmación abierta', () => {
    const a = ausencia({ id: 9, estado: 'aprobada' });
    iniciar([a]);
    comp.pedirConfirmacion(a, 'anular'); comp.motivoAnulacion = 'Cambio de planes'; comp.confirmarAccion();
    http.expectOne(`${API}/ausencias/9/anular`).flush({ detail: 'La ausencia ya comenzó: solicita a quien administra el centro el reintegro o la anulación.' }, { status: 409, statusText: 'x' });
    fixture.detectChanges();
    expect(comp.accion).not.toBeNull();
    expect(texto()).toContain('La ausencia ya comenzó');
    expect(comp.procesandoAccion).toBe(false);
  });

  it('volver cierra la confirmación sin llamar al servidor', () => {
    const a = ausencia({ id: 10, estado: 'pendiente' });
    iniciar([a]);
    comp.pedirConfirmacion(a, 'retirar'); comp.cancelarAccion(); refrescar();
    expect(el().querySelector('[role="alertdialog"]')).toBeNull();
  });

  it('la licencia explica que no se escribe diagnóstico', () => {
    iniciar();
    comp.form.tipo = 'licencia_medica'; refrescar();
    expect(texto()).toContain('No escribas diagnóstico ni motivo');
    expect(el().querySelector('textarea[name="motivo"]')).toBeNull(); // ni siquiera hay dónde escribirlo
  });
});
