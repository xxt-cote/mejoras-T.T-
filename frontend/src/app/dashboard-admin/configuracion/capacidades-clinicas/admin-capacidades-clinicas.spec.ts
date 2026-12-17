import { TestBed } from '@angular/core/testing';
import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { describe, it, expect, beforeEach } from 'vitest';

import { AdminCapacidadesClinicasComponent } from './admin-capacidades-clinicas';
import { environment } from '../../../config';

const API = `${environment.apiUrl}/admin/capacidades-clinicas`;
const CATALOGO = [
  { valor: 'emitir_receta', nombre: 'Emitir receta', descripcion: 'd', grupo: 'documento', documento: 'receta', accion: 'emitir' },
  { valor: 'anular_receta', nombre: 'Anular receta', descripcion: 'd', grupo: 'documento', documento: 'receta', accion: 'anular' },
  { valor: 'reemitir_receta', nombre: 'Reemitir receta', descripcion: 'd', grupo: 'documento', documento: 'receta', accion: 'reemitir' },
  { valor: 'registrar_medicamento_suministrado', nombre: 'Registrar medicamento suministrado', descripcion: 'd', grupo: 'registro', documento: null, accion: 'registrar' },
];
const RECETA = ['emitir_receta', 'anular_receta', 'reemitir_receta'];

const ENFERMERIA = {
  clave: 'enfermeria', nombre: 'Enfermería', profesionales: 2, incluidas: [], retiradas: [], capacidades: ['registrar_medicamento_suministrado'],
  personas: [
    { id: 11, nombre: 'Enfermera Uno', tiene_registro: true, capacidades: ['registrar_medicamento_suministrado'], excepciones: [] },
    { id: 12, nombre: 'Enfermera Dos', tiene_registro: false, capacidades: ['registrar_medicamento_suministrado', 'emitir_receta'],
      excepciones: [{ capability: 'emitir_receta', permitido: true, vence_en: null, motivo: null, vigente: true }] },
  ],
};
const MEDICINA = { clave: 'medicina general', nombre: 'Medicina General', profesionales: 1, incluidas: [...RECETA, 'registrar_medicamento_suministrado'],
  retiradas: [], capacidades: [...RECETA, 'registrar_medicamento_suministrado'],
  personas: [{ id: 21, nombre: 'Médico Uno', tiene_registro: false, capacidades: [...RECETA, 'registrar_medicamento_suministrado'], excepciones: [] }] };

function crear() {
  const fixture = TestBed.createComponent(AdminCapacidadesClinicasComponent);
  const http = TestBed.inject(HttpTestingController);
  fixture.detectChanges();
  http.expectOne(API).flush({ catalogo: CATALOGO, especialidades: [ENFERMERIA, MEDICINA] });
  fixture.detectChanges();
  return { fixture, c: fixture.componentInstance, http, el: fixture.nativeElement as HTMLElement };
}

describe('AdminCapacidadesClinicasComponent', () => {
  beforeEach(() => TestBed.configureTestingModule({
    imports: [AdminCapacidadesClinicasComponent],
    providers: [provideHttpClient(), provideHttpClientTesting()],
  }));

  it('arma una columna por capacidad y separa el medicamento suministrado de los documentos', () => {
    const { c, el } = crear();
    expect(c.columnas.map(x => `${x.titulo}/${x.subtitulo}`)).toEqual([
      'Receta/Emitir', 'Receta/Anular', 'Receta/Reemitir', 'Medicamento suministrado/Registrar']);
    expect(el.textContent).not.toContain('Próximamente');
    expect(el.textContent).not.toContain('Orden de examen');
    expect(el.textContent).not.toContain('Ficha odontológica');
  });

  it('muestra los totales y avisa quién no tiene N° de registro', () => {
    const { c, el } = crear();
    expect([c.totalEspecialidades, c.totalPersonas, c.totalConExcepciones, c.totalSinRegistro]).toEqual([2, 3, 1, 2]);
    expect(el.textContent).toContain('Sin N° de registro');
  });

  it('las personas aparecen al abrir la especialidad y heredan lo de ella salvo excepción', () => {
    const { fixture, c, el } = crear();
    const enf = c.filas.find(f => f.clave === 'enfermeria')!;
    expect(c.personasVisibles(enf)).toHaveLength(0);          // cerrada
    (el.querySelector('button[aria-label="Expandir Enfermería"]') as HTMLButtonElement).click();   // el clic marca la vista
    fixture.detectChanges();
    expect(c.personasVisibles(enf).map(p => p.nombre)).toEqual(['Enfermera Uno', 'Enfermera Dos']);
    expect(el.textContent).toContain('Enfermera Dos');
    expect(el.querySelector('input[aria-label="Enfermera Dos: Emitir Receta (excepción)"]')).not.toBeNull();
    const [uno, dos] = enf.personas;
    expect(c.efectiva(enf, uno, 'emitir_receta')).toBe(false);
    expect(c.efectiva(enf, dos, 'emitir_receta')).toBe(true);   // excepción
    expect(c.tieneExcepcion(dos, 'emitir_receta')).toBe(true);
    expect(c.efectiva(enf, dos, 'registrar_medicamento_suministrado')).toBe(true);   // hereda
  });

  it('marcar algo distinto de la especialidad crea una excepción y volver a lo heredado la quita', () => {
    const { c } = crear();
    const enf = c.filas.find(f => f.clave === 'enfermeria')!;
    const uno = enf.personas[0];
    expect(c.modificadaPersona(uno)).toBe(false);
    c.alternarPersona(enf, uno, 'emitir_receta');
    expect(c.tieneExcepcion(uno, 'emitir_receta')).toBe(true);
    expect(c.efectiva(enf, uno, 'emitir_receta')).toBe(true);
    expect(c.modificadaPersona(uno)).toBe(true);
    c.alternarPersona(enf, uno, 'emitir_receta');
    expect(c.tieneExcepcion(uno, 'emitir_receta')).toBe(false);
    expect(c.modificadaPersona(uno)).toBe(false);
  });

  it('guarda las excepciones de una persona con vencimiento y motivo opcionales', () => {
    const { c, http } = crear();
    const enf = c.filas.find(f => f.clave === 'enfermeria')!;
    const uno = enf.personas[0];
    c.alternarPersona(enf, uno, 'emitir_receta');
    c.excepcionesDe(uno)[0].motivo = '  Cubre al médico  ';
    c.guardarPersona(enf, uno);
    const req = http.expectOne(`${API}/profesionales/11`);
    expect(req.request.method).toBe('PUT');
    expect(req.request.body).toEqual({ excepciones: [
      { capability: 'emitir_receta', permitido: true, vence_en: null, motivo: 'Cubre al médico' }] });
    req.flush({ ...ENFERMERIA.personas[0], capacidades: ['registrar_medicamento_suministrado', 'emitir_receta'],
      excepciones: [{ capability: 'emitir_receta', permitido: true, vence_en: null, motivo: 'Cubre al médico', vigente: true }] });
    expect(uno.mensaje).toBe('Excepciones guardadas.');
    expect(c.modificadaPersona(uno)).toBe(false);
  });

  it('quitar las excepciones y guardar manda la lista vacía', () => {
    const { c, http } = crear();
    const enf = c.filas.find(f => f.clave === 'enfermeria')!;
    const dos = enf.personas[1];
    c.quitarExcepciones(dos);
    expect(c.modificadaPersona(dos)).toBe(true);
    c.guardarPersona(enf, dos);
    const req = http.expectOne(`${API}/profesionales/12`);
    expect(req.request.body).toEqual({ excepciones: [] });
    req.flush({ ...ENFERMERIA.personas[1], capacidades: ['registrar_medicamento_suministrado'], excepciones: [] });
    expect(dos.ex.size).toBe(0);
  });

  it('si el servidor rechaza una excepción, muestra el motivo y conserva lo editado', () => {
    const { c, http } = crear();
    const enf = c.filas.find(f => f.clave === 'enfermeria')!;
    const uno = enf.personas[0];
    c.alternarPersona(enf, uno, 'emitir_receta');
    c.guardarPersona(enf, uno);
    http.expectOne(`${API}/profesionales/11`).flush({ detail: 'La fecha de término no puede ser anterior a hoy.' }, { status: 400, statusText: 'Bad Request' });
    expect(uno.error).toBe('La fecha de término no puede ser anterior a hoy.');
    expect(c.tieneExcepcion(uno, 'emitir_receta')).toBe(true);
    expect(uno.guardando).toBe(false);
  });

  it('avisa que la receta diría «no informado» solo si la persona recibe receta y no tiene N° de registro', () => {
    const { c } = crear();
    const enf = c.filas.find(f => f.clave === 'enfermeria')!;
    expect(c.alertaRegistro(enf, enf.personas[0])).toBe(false);   // tiene registro y no receta
    expect(c.alertaRegistro(enf, enf.personas[1])).toBe(true);    // sin registro y con receta por excepción
    const med = c.filas.find(f => f.clave === 'medicina general')!;
    expect(c.alertaRegistro(med, med.personas[0])).toBe(true);
  });

  it('detecta cambios de la especialidad y guarda solo cuando hay algo distinto', () => {
    const { c, http } = crear();
    const f = c.filas.find(x => x.clave === 'medicina general')!;
    expect(c.modificada(f)).toBe(false);
    c.guardar(f);
    http.expectNone(`${API}/medicina%20general`);
    c.alternar(f, 'anular_receta');
    expect(c.modificada(f)).toBe(true);
    expect(c.retirada(f, 'anular_receta')).toBe(true);
    c.guardar(f);
    const req = http.expectOne(`${API}/medicina%20general`);
    expect(req.request.method).toBe('PUT');
    expect(req.request.body.capacidades.sort()).toEqual(['emitir_receta', 'reemitir_receta', 'registrar_medicamento_suministrado']);
    req.flush({ ...MEDICINA, capacidades: ['emitir_receta', 'reemitir_receta', 'registrar_medicamento_suministrado'], retiradas: ['anular_receta'] });
    expect(f.mensaje).toBe('Cambios guardados.');
    expect(c.modificada(f)).toBe(false);
  });

  it('restablecer valores de fábrica vuelve a lo que trae la especialidad', () => {
    const { c } = crear();
    const f = c.filas.find(x => x.clave === 'medicina general')!;
    c.alternar(f, 'emitir_receta'); c.alternar(f, 'anular_receta');
    c.restablecerFabrica(f);
    expect(c.modificada(f)).toBe(false);
  });

  it('busca por especialidad o por profesional y filtra por excepciones o sin registro', () => {
    const { c } = crear();
    c.busqueda = 'enfermera dos';
    expect(c.filasVisibles.map(f => f.clave)).toEqual(['enfermeria']);
    expect(c.personasVisibles(c.filasVisibles[0]).map(p => p.nombre)).toEqual(['Enfermera Dos']);
    c.busqueda = 'MEDICINA';
    expect(c.filasVisibles.map(f => f.clave)).toEqual(['medicina general']);
    c.busqueda = '';
    c.fijarFiltro('excepciones');
    expect(c.filasVisibles.map(f => f.clave)).toEqual(['enfermeria']);
    c.fijarFiltro('sin_registro');
    expect(c.filasVisibles.map(f => f.clave).sort()).toEqual(['enfermeria', 'medicina general']);
  });

  it('avisa que solo el superadministrador puede ver la pantalla si el servidor responde 403', () => {
    const fixture = TestBed.createComponent(AdminCapacidadesClinicasComponent);
    const http = TestBed.inject(HttpTestingController);
    fixture.detectChanges();
    http.expectOne(API).flush({}, { status: 403, statusText: 'Forbidden' });
    expect(fixture.componentInstance.errorCarga).toContain('superadministrador');
  });
});
