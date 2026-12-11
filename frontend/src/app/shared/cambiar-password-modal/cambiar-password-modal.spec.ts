import { TestBed } from '@angular/core/testing';
import { beforeEach, describe, expect, it } from 'vitest';
import { CambiarPasswordModalComponent } from './cambiar-password-modal';

describe('CambiarPasswordModalComponent', () => {
  beforeEach(() => TestBed.configureTestingModule({ imports: [CambiarPasswordModalComponent] }));

  function crear() {
    const fixture = TestBed.createComponent(CambiarPasswordModalComponent);
    const c = fixture.componentInstance;
    const emitidos: { actual: string; nueva: string }[] = [];
    let cerrado = 0;
    c.confirmar.subscribe(v => emitidos.push(v));
    c.cerrar.subscribe(() => cerrado++);
    fixture.detectChanges();
    const texto = () => (fixture.nativeElement as HTMLElement).textContent ?? '';
    return { fixture, c, emitidos, texto, cerrado: () => cerrado };
  }

  /** Escribe como una persona: dispara el evento `input`, que además marca la vista para re-renderizar. */
  function escribir(fixture: ReturnType<typeof crear>['fixture'], id: string, valor: string) {
    const input = (fixture.nativeElement as HTMLElement).querySelector(`#${id}`) as HTMLInputElement;
    input.value = valor;
    input.dispatchEvent(new Event('input'));
    fixture.detectChanges();
  }

  function llenar(c: CambiarPasswordModalComponent, actual: string, nueva: string, confirmacion: string) {
    c.actual = actual; c.nueva = nueva; c.confirmacion = confirmacion;
  }

  it('muestra las seis reglas y las va marcando mientras se escribe', () => {
    const { fixture, c, texto } = crear();
    for (const regla of ['Mínimo 8 caracteres', 'Una letra mayúscula', 'Una letra minúscula', 'Un número', 'Un carácter especial', 'Sin espacios']) {
      expect(texto()).toContain(regla);
    }
    expect(c.reglas.valida).toBe(false);
    escribir(fixture, 'cpm-nueva', 'Nueva#Clave9');
    expect(c.reglas.valida).toBe(true);
    expect((fixture.nativeElement as HTMLElement).querySelectorAll('.cpm-regla.cumple').length).toBe(6);
  });

  it.each([
    ['sin contraseña actual', '', 'Nueva#Clave9', 'Nueva#Clave9', 'Ingresa tu contraseña actual.'],
    ['una nueva que no cumple las reglas', 'Actual#Clave1', 'corta', 'corta', 'no cumple todos los requisitos'],
    ['una nueva igual a la actual', 'Actual#Clave1', 'Actual#Clave1', 'Actual#Clave1', 'debe ser diferente'],
    ['una confirmación distinta', 'Actual#Clave1', 'Nueva#Clave9', 'Otra#Clave9x', 'no coinciden'],
  ])('rechaza %s sin pasar a la confirmación', (_caso, actual, nueva, conf, mensaje) => {
    const { c, emitidos } = crear();
    llenar(c, actual, nueva, conf);
    c.continuar();
    expect(c.mensajeError).toContain(mensaje);
    expect(c.confirmando).toBe(false);
    expect(emitidos).toEqual([]);
  });

  it('con datos válidos pide confirmar y solo entonces emite la contraseña actual y la nueva', () => {
    const { fixture, emitidos, texto } = crear();
    const el = fixture.nativeElement as HTMLElement;
    escribir(fixture, 'cpm-actual', 'Actual#Clave1');
    escribir(fixture, 'cpm-nueva', 'Nueva#Clave9');
    escribir(fixture, 'cpm-conf', 'Nueva#Clave9');
    (el.querySelector('.cpm-btn-primario') as HTMLButtonElement).click();
    fixture.detectChanges();
    expect(emitidos).toEqual([]);
    expect(texto()).toContain('¿Seguro que quieres cambiar tu contraseña?');
    expect(texto()).toContain('se cerrarán las demás sesiones');
    (el.querySelector('.cpm-btn-primario') as HTMLButtonElement).click();
    expect(emitidos).toEqual([{ actual: 'Actual#Clave1', nueva: 'Nueva#Clave9' }]);
  });

  it('«Volver» regresa al formulario conservando lo escrito', () => {
    const { c } = crear();
    llenar(c, 'Actual#Clave1', 'Nueva#Clave9', 'Nueva#Clave9');
    c.continuar();
    c.volver();
    expect(c.confirmando).toBe(false);
    expect(c.nueva).toBe('Nueva#Clave9');
  });

  it('si el servidor rechaza el cambio, vuelve al formulario y muestra el motivo', () => {
    const { fixture, c } = crear();
    llenar(c, 'Actual#Clave1', 'Nueva#Clave9', 'Nueva#Clave9');
    c.continuar();
    fixture.componentRef.setInput('error', 'La contraseña actual es incorrecta.');
    fixture.detectChanges();
    expect(c.confirmando).toBe(false);
    expect(c.mensajeError).toBe('La contraseña actual es incorrecta.');
  });

  it('mientras guarda no deja cerrar, volver ni enviar de nuevo', () => {
    const { fixture, c, emitidos, cerrado } = crear();
    llenar(c, 'Actual#Clave1', 'Nueva#Clave9', 'Nueva#Clave9');
    c.continuar();
    fixture.componentRef.setInput('guardando', true);
    fixture.detectChanges();
    c.cerrarModal(); c.volver(); c.enviar(); c.continuar();
    expect(cerrado()).toBe(0);
    expect(emitidos).toEqual([]);
    expect(c.confirmando).toBe(true);
    expect((fixture.nativeElement as HTMLElement).textContent).toContain('Guardando...');
  });

  it('Cancelar y la X cierran el modal', () => {
    const { c, cerrado } = crear();
    c.cerrarModal();
    expect(cerrado()).toBe(1);
  });

  it('el ojo alterna entre ocultar y mostrar cada contraseña', () => {
    const { fixture } = crear();
    const el = fixture.nativeElement as HTMLElement;
    const tipo = () => Array.from(el.querySelectorAll('input')).map(i => i.type);
    expect(tipo()).toEqual(['password', 'password', 'password']);
    (el.querySelectorAll('.cpm-ojo')[1] as HTMLButtonElement).click();
    fixture.detectChanges();
    expect(tipo()).toEqual(['password', 'text', 'password']);
  });
});
