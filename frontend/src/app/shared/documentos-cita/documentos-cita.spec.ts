import { TestBed } from '@angular/core/testing';
import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { describe, it, expect, beforeEach } from 'vitest';

import { DocumentosCitaComponent, DocumentoResumen } from './documentos-cita';
import { environment } from '../../config';
import { CapacidadesClinicasService } from '../capacidades-clinicas.service';

const API = environment.apiUrl;
const docs = (): DocumentoResumen[] => [
  { id: 1, tipo: 'receta', nombre_tipo: 'Receta médica', folio: 'SES-AAAA-BBBB-CCCC', estado: 'vigente' },
  { id: 2, tipo: 'justificativo', nombre_tipo: 'Justificativo médico', folio: 'SES-DDDD-EEEE-FFFF', estado: 'anulado' },
];

const TODAS = ['anular_receta', 'anular_justificativo', 'reemitir_receta', 'reemitir_justificativo'];

function crear(modoProfesional: boolean, capacidades: string[] = TODAS, documentos: DocumentoResumen[] = docs()) {
  TestBed.inject(CapacidadesClinicasService).olvidar();   // cada caso parte sin lo guardado
  const fixture = TestBed.createComponent(DocumentosCitaComponent);
  fixture.componentInstance.documentos = documentos;
  fixture.componentInstance.modoProfesional = modoProfesional;
  fixture.detectChanges();
  const http = TestBed.inject(HttpTestingController);
  if (modoProfesional) {
    http.expectOne(`${API}/profesional/capacidades-clinicas`).flush({ capacidades });
    fixture.detectChanges();
  }
  return { fixture, c: fixture.componentInstance, http, el: fixture.nativeElement as HTMLElement };
}

describe('DocumentosCitaComponent', () => {
  beforeEach(() => TestBed.configureTestingModule({
    imports: [DocumentosCitaComponent],
    providers: [provideHttpClient(), provideHttpClientTesting()],
  }));

  it('el estudiante ve sus documentos, el folio y cuál está anulado, sin opción de anular', () => {
    const { el } = crear(false);
    expect(el.textContent).toContain('Receta médica');
    expect(el.textContent).toContain('SES-AAAA-BBBB-CCCC');
    expect(el.querySelectorAll('.dc-etiqueta')).toHaveLength(1);
    expect(el.textContent).not.toContain('Anular documento');
    expect(el.querySelectorAll('.dc-btn-peligro')).toHaveLength(0);
  });

  it('el profesional puede anular solo lo que sigue vigente', () => {
    const { el } = crear(true);
    expect(el.querySelectorAll('.dc-btn-peligro')).toHaveLength(1);
  });

  it('descarga el PDF con una petición autenticada (no con un enlace)', () => {
    const { c, http } = crear(false);
    c.descargar(c.documentos[0]);
    const req = http.expectOne(`${API}/documentos/1/pdf`);
    expect(req.request.method).toBe('GET');
    expect(req.request.responseType).toBe('blob');
  });

  it('un error de descarga muestra un mensaje claro', () => {
    const { c, http } = crear(false);
    c.descargar(c.documentos[0]);
    http.expectOne(`${API}/documentos/1/pdf`).flush(new Blob(), { status: 403, statusText: 'Forbidden' });
    expect(c.error).toContain('No tienes permisos');
    expect(c.descargando).toBeNull();
  });

  it('anular exige un motivo, llama al backend y avisa al padre', () => {
    const { c, http } = crear(true);
    let avisos = 0;
    c.cambio.subscribe(() => avisos++);

    c.pedirAnulacion(c.documentos[0]);
    c.motivo = 'ab';
    expect(c.motivoValido).toBe(false);
    c.confirmarAnulacion();
    http.expectNone(`${API}/documentos/1/anular`);

    c.motivo = '  error de dosis ';
    c.confirmarAnulacion();
    const req = http.expectOne(`${API}/documentos/1/anular`);
    expect(req.request.body).toEqual({ motivo: 'error de dosis' });
    req.flush({ message: 'Documento anulado', estado: 'anulado' });

    expect(c.documentos[0].estado).toBe('anulado');
    expect(c.anulando).toBeNull();
    expect(avisos).toBe(1);
  });

  it('si el servidor rechaza la anulación, muestra el motivo', () => {
    const { c, http } = crear(true);
    c.pedirAnulacion(c.documentos[0]);
    c.motivo = 'error de dosis';
    c.confirmarAnulacion();
    http.expectOne(`${API}/documentos/1/anular`).flush({ detail: 'El documento ya está anulado.' }, { status: 409, statusText: 'Conflict' });
    expect(c.error).toBe('El documento ya está anulado.');
    expect(c.documentos[0].estado).toBe('vigente');
  });

  it('el profesional solo ve «Anular» si tiene la capacidad de anular ese tipo de documento', () => {
    expect(crear(true, []).el.querySelectorAll('.dc-btn-peligro')).toHaveLength(0);
    expect(crear(true, ['anular_justificativo']).el.querySelectorAll('.dc-btn-peligro')).toHaveLength(0);   // el vigente es una receta
    expect(crear(true, ['anular_receta']).el.querySelectorAll('.dc-btn-peligro')).toHaveLength(1);
  });

  it('ofrece «Reemitir» en el anulado más reciente solo con la capacidad de reemitir ese tipo', () => {
    const { el, c } = crear(true);
    const botones = Array.from(el.querySelectorAll('.dc-btn')).filter(b => b.textContent?.trim() === 'Reemitir');
    expect(botones).toHaveLength(1);                         // el justificativo anulado; la receta sigue vigente
    let pedido: DocumentoResumen | null = null;
    c.reemitir.subscribe(d => pedido = d);
    (botones[0] as HTMLButtonElement).click();
    expect(pedido!.id).toBe(2);
    expect(Array.from(crear(true, ['reemitir_receta']).el.querySelectorAll('.dc-btn')).some(b => b.textContent?.trim() === 'Reemitir')).toBe(false);
  });

  it('no ofrece reemitir si ya hay uno vigente del mismo tipo, y muestra a cuál reemplaza', () => {
    const lista: DocumentoResumen[] = [
      { id: 1, tipo: 'receta', nombre_tipo: 'Receta médica', folio: 'SES-AAAA-BBBB-CCCC', estado: 'anulado' },
      { id: 3, tipo: 'receta', nombre_tipo: 'Receta médica', folio: 'SES-GGGG-HHHH-IIII', estado: 'vigente', reemplaza_folio: 'SES-AAAA-BBBB-CCCC' },
    ];
    const { el } = crear(true, TODAS, lista);
    expect(Array.from(el.querySelectorAll('.dc-btn')).some(b => b.textContent?.trim() === 'Reemitir')).toBe(false);
    expect(el.textContent).toContain('reemplaza al folio SES-AAAA-BBBB-CCCC');
  });

  it('el estudiante nunca ve «Reemitir» ni consulta capacidades', () => {
    const { el, http } = crear(false);
    http.expectNone(`${API}/profesional/capacidades-clinicas`);
    expect(Array.from(el.querySelectorAll('.dc-btn')).some(b => b.textContent?.trim() === 'Reemitir')).toBe(false);
  });
});
