import { ChangeDetectorRef } from '@angular/core';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';

import { environment } from '../../config';
import { fechaCentro } from '../../shared/tiempo-centro';
import { AdminCierresCentroComponent } from './admin-cierres-centro';

const API = environment.apiUrl;
const HOY = fechaCentro();
const sumar = (iso: string, d: number) => new Date(Date.parse(`${iso}T00:00:00Z`) + d * 86_400_000).toISOString().slice(0, 10);
/** Un lunes futuro, para que el rango lunes–viernes tenga 5 días hábiles sin depender del día de hoy. */
function proximoLunes(): string {
  let d = sumar(HOY, 7);
  while (new Date(`${d}T00:00:00Z`).getUTCDay() !== 1) d = sumar(d, 1);
  return d;
}
const LUNES = proximoLunes();
const VIERNES = sumar(LUNES, 4);
const SABADO = sumar(LUNES, 5);
const DOMINGO = sumar(LUNES, 6);

const cierre = (extra: any = {}) => ({ id: 1, desde: LUNES, hasta: VIERNES, tipo: 'receso', motivo_publico: 'Receso de invierno', motivo_interno: null, estado: 'vigente', ...extra });

describe('Admin — Cierres del centro', () => {
  let fixture: ComponentFixture<AdminCierresCentroComponent>;
  let comp: AdminCierresCentroComponent;
  let http: HttpTestingController;
  const el = () => fixture.nativeElement as HTMLElement;
  const texto = () => (el().textContent ?? '').replace(/\s+/g, ' ');
  const refrescar = () => fixture.componentRef.injector.get(ChangeDetectorRef).detectChanges();

  function iniciar(cierres: any[] = []) {
    fixture = TestBed.createComponent(AdminCierresCentroComponent);
    comp = fixture.componentInstance;
    fixture.detectChanges();
    http.expectOne(`${API}/admin/cierres-centro`).flush(cierres);
    fixture.detectChanges();
  }
  function recargar(cierres: any[] = []) {
    http.expectOne(`${API}/admin/cierres-centro`).flush(cierres);
    fixture.detectChanges();
  }
  const llenar = (extra: any = {}) => Object.assign(comp.form, { tipo: 'receso', desde: LUNES, hasta: VIERNES, motivo_publico: 'Receso de invierno', ...extra });

  beforeEach(() => {
    TestBed.configureTestingModule({ imports: [AdminCierresCentroComponent], providers: [provideHttpClient(), provideHttpClientTesting()] });
    http = TestBed.inject(HttpTestingController);
  });
  afterEach(() => http.verify());

  // ── Lista ────────────────────────────────────────────────────
  it('muestra los cierres con su estado y la nota interna solo en la lista', () => {
    iniciar([cierre({ motivo_interno: 'Fumigación' }), cierre({ id: 2, estado: 'reabierto', tipo: 'mantencion' })]);
    const items = Array.from(el().querySelectorAll('.cc-item')).map(i => i.textContent!.replace(/\s+/g, ' '));
    expect(items[0]).toContain('Receso');
    expect(items[0]).toContain('Vigente');
    expect(items[0]).toContain('Nota interna: Fumigación');
    expect(items[1]).toContain('Mantención');
    expect(items[1]).toContain('Reabierto');
    expect(Array.from(el().querySelectorAll('.cc-item')[0].querySelectorAll('button')).map(b => b.textContent?.trim())).toEqual(['Reabrir']);
    expect(el().querySelectorAll('.cc-item')[1].querySelectorAll('button').length).toBe(0);
  });

  it('sin cierres muestra el estado vacío; un error de carga se muestra', () => {
    iniciar([]);
    expect(texto()).toContain('Aún no hay cierres registrados.');
  });

  it('si falla la carga lo dice y no queda «Cargando…»', () => {
    fixture = TestBed.createComponent(AdminCierresCentroComponent);
    fixture.detectChanges();
    http.expectOne(`${API}/admin/cierres-centro`).flush({}, { status: 500, statusText: 'x' });
    fixture.detectChanges();
    expect(el().querySelector('[role="alert"]')?.textContent).toContain('No se pudo cargar los cierres');
    expect(texto()).not.toContain('Cargando');
  });

  // ── Formulario ───────────────────────────────────────────────
  it('guía lo que falta y no deja revisar un formulario incompleto', () => {
    iniciar();
    expect(comp.puedeRevisar).toBe(false);
    comp.form.tipo = 'receso';
    expect(comp.problema).toContain('desde');
    llenar({ motivo_publico: 'ab' });
    expect(comp.problema).toContain('al menos 5');
    expect(comp.puedeRevisar).toBe(false);
    comp.revisar();
    expect(comp.confirmando).toBe(false);
  });

  it('un rango que solo tiene sábado y domingo se avisa y no se puede cerrar', () => {
    iniciar();
    llenar({ desde: SABADO, hasta: DOMINGO });
    refrescar();
    expect(comp.diasHabiles).toBe(0);
    expect(comp.sinDiasHabiles).toBe(true);
    expect(comp.puedeRevisar).toBe(false);
    expect(texto()).toContain('solo incluye sábados y domingos');
  });

  it('cuenta solo los días hábiles del rango', () => {
    iniciar();
    llenar({ hasta: DOMINGO });
    refrescar();
    expect(comp.diasHabiles).toBe(5);
    expect(texto()).toContain('Se cerrarán 5 día(s) hábil(es)');
  });

  it('no permite cerrar en el pasado ni más de 120 días', () => {
    iniciar();
    llenar({ desde: sumar(HOY, -2), hasta: HOY });
    expect(comp.problema).toContain('pasada');
    llenar({ desde: LUNES, hasta: sumar(LUNES, 120) });
    expect(comp.problema).toContain('120');
  });

  it('al elegir «desde» el término nunca queda antes del inicio y se vuelve al formulario', () => {
    iniciar();
    comp.confirmando = true;
    comp.form.desde = VIERNES; comp.alCambiarDesde();
    expect(comp.form.hasta).toBe(VIERNES);
    expect(comp.confirmando).toBe(false);
  });

  // ── Confirmación y cierre ────────────────────────────────────
  it('antes de cerrar pide confirmar y advierte que se cancelan citas y se envían correos', () => {
    iniciar();
    llenar(); comp.revisar(); refrescar();
    const dialogo = el().querySelector('[role="alertdialog"]')!.textContent!.replace(/\s+/g, ' ');
    expect(dialogo).toContain('Se cancelarán todas las citas pendientes de esos días');
    expect(dialogo).toContain('las citas canceladas no se restauran');
    expect(dialogo).toContain('Receso de invierno');
    expect(el().querySelector('form')).toBeNull();   // el formulario se oculta mientras se confirma
  });

  it('volver de la confirmación no llama al servidor', () => {
    iniciar();
    llenar(); comp.revisar(); comp.volverAlFormulario();
    http.expectNone(`${API}/admin/cierres-centro`);
    expect(comp.confirmando).toBe(false);
    expect(comp.form.motivo_publico).toBe('Receso de invierno');   // conserva lo escrito
  });

  it('confirmar envía el cierre sin la nota interna vacía y con los textos recortados', () => {
    iniciar();
    llenar({ motivo_publico: '  Receso de invierno  ', motivo_interno: '   ' });
    comp.revisar(); comp.confirmarCierre();
    const req = http.expectOne(r => r.method === 'POST' && r.url === `${API}/admin/cierres-centro`);
    expect(req.request.body).toEqual({ desde: LUNES, hasta: VIERNES, tipo: 'receso', motivo_publico: 'Receso de invierno' });
    req.flush({ ...cierre(), dias_cerrados: 5, dias_ya_cerrados: 0, citas_canceladas: 3, estudiantes_avisados: 2 });
    recargar([cierre()]);
    expect(comp.exito).toContain('Centro cerrado: 5 día(s) hábil(es).');
    expect(comp.exito).toContain('Citas canceladas: 3');
    expect(comp.exito).toContain('Estudiantes avisados: 2');
    expect(comp.form.motivo_publico).toBe('');
    expect(comp.confirmando).toBe(false);
  });

  it('la nota interna viaja cuando existe', () => {
    iniciar();
    llenar({ motivo_interno: ' Fumigación ' });
    comp.revisar(); comp.confirmarCierre();
    const req = http.expectOne(r => r.method === 'POST');
    expect(req.request.body.motivo_interno).toBe('Fumigación');
    req.flush({ ...cierre(), dias_cerrados: 5, dias_ya_cerrados: 0, citas_canceladas: 0, estudiantes_avisados: 0 }); recargar([]);
  });

  it('informa cuántos días ya estaban cerrados', () => {
    iniciar();
    llenar(); comp.revisar(); comp.confirmarCierre();
    http.expectOne(r => r.method === 'POST').flush({ ...cierre(), dias_cerrados: 4, dias_ya_cerrados: 1, citas_canceladas: 0, estudiantes_avisados: 0 });
    recargar([]);
    expect(comp.exito).toContain('1 ya estaban cerrados');
  });

  it('un doble clic en «Sí, cerrar» no envía el cierre dos veces', () => {
    iniciar();
    llenar(); comp.revisar(); comp.confirmarCierre(); comp.confirmarCierre();
    http.expectOne(r => r.method === 'POST').flush({ ...cierre(), dias_cerrados: 5, dias_ya_cerrados: 0, citas_canceladas: 0, estudiantes_avisados: 0 });
    recargar([]);
  });

  it('sin alcance institucional el servidor responde 403 y se muestra su mensaje, volviendo al formulario', () => {
    iniciar();
    llenar(); comp.revisar(); comp.confirmarCierre();
    http.expectOne(r => r.method === 'POST').flush({ detail: 'Esta operación requiere alcance administrativo institucional.' }, { status: 403, statusText: 'x' });
    refrescar();
    expect(texto()).toContain('requiere alcance administrativo institucional');
    expect(comp.confirmando).toBe(false);
    expect(comp.enviando).toBe(false);
    expect(comp.form.motivo_publico).toBe('Receso de invierno');   // no pierde lo escrito
  });

  it('un error de red al cerrar se explica', () => {
    iniciar();
    llenar(); comp.revisar(); comp.confirmarCierre();
    http.expectOne(r => r.method === 'POST').error(new ProgressEvent('error'));
    expect(comp.error).toContain('No se pudo conectar');
  });

  // ── Reabrir ──────────────────────────────────────────────────
  it('reabrir pide confirmación y advierte que las citas no se restauran', () => {
    iniciar([cierre()]);
    comp.pedirReapertura(comp.cierres[0]); refrescar();
    const dialogo = el().querySelector('[role="alertdialog"]')!.textContent!.replace(/\s+/g, ' ');
    expect(dialogo).toContain('Las citas canceladas no se restauran');
    expect(dialogo).toContain('solo los días que aún no pasan');
  });

  it('confirmar la reapertura envía POST /reabrir y recarga', () => {
    iniciar([cierre()]);
    comp.pedirReapertura(comp.cierres[0]); comp.confirmarReapertura(); comp.confirmarReapertura();
    const req = http.expectOne(`${API}/admin/cierres-centro/1/reabrir`);
    expect(req.request.method).toBe('POST');
    req.flush({ ...cierre({ estado: 'reabierto' }), dias_reabiertos: 5, estudiantes_avisados: 2 });
    recargar([cierre({ estado: 'reabierto' })]);
    expect(comp.exito).toBe('Cierre reabierto: 5 día(s). Estudiantes avisados: 2.');
    expect(comp.reabriendo).toBeNull();
  });

  it('si reabrir falla (ya estaba reabierto) el panel sigue abierto con el motivo', () => {
    iniciar([cierre()]);
    comp.pedirReapertura(comp.cierres[0]); comp.confirmarReapertura();
    http.expectOne(`${API}/admin/cierres-centro/1/reabrir`).flush({ detail: 'Ese cierre ya fue reabierto.' }, { status: 409, statusText: 'x' });
    refrescar();
    expect(comp.reabriendo).not.toBeNull();
    expect(texto()).toContain('Ese cierre ya fue reabierto.');
    expect(comp.procesandoReapertura).toBe(false);
  });

  it('volver cierra la reapertura sin llamar al servidor', () => {
    iniciar([cierre()]);
    comp.pedirReapertura(comp.cierres[0]); comp.cancelarReapertura();
    expect(comp.reabriendo).toBeNull();
  });

  it('la pantalla no repite el título de la sección en un encabezado h1 o h2', () => {
    iniciar([cierre()]);
    expect(el().querySelectorAll('h1, h2').length).toBe(0);
  });
});
