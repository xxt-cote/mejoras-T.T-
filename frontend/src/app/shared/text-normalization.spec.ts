import { describe, expect, it } from 'vitest';

import { coincideBusqueda, normalizarTexto } from './text-normalization';

describe('text-normalization', () => {
  it('normaliza tildes, mayúsculas y espacios repetidos', () => {
    expect(normalizarTexto('  José   PÉREZ  ')).toBe('jose perez');
  });

  it('busca sobre varios campos ya normalizados', () => {
    expect(coincideBusqueda('jose perez', 'José Pérez', 'Psicología')).toBe(true);
    expect(coincideBusqueda('psicologia', 'José Pérez', 'Psicología')).toBe(true);
    expect(coincideBusqueda('odontologia', 'José Pérez', 'Psicología')).toBe(false);
  });

  it('una consulta vacía no filtra', () => {
    expect(coincideBusqueda('   ', 'Cualquier valor')).toBe(true);
  });
});

describe('coincideBusqueda — RUT y casos extremos', () => {
  const RUT = '12.345.678-9';

  it('encuentra un RUT guardado con puntos y guion aunque se escriba de otra forma', () => {
    for (const q of ['12345678', '12.345.678', '123456789', '12345678-9', '12.345.678-9', ' 12345678-9 ', '2345678']) {
      expect(coincideBusqueda(q, 'María Pérez', RUT), q).toBe(true);
    }
  });

  it('encuentra un RUT guardado sin formato aunque se escriba con puntos', () => {
    expect(coincideBusqueda('12.345.678-9', 'María', '123456789')).toBe(true);
    expect(coincideBusqueda('12345678', 'María', '12345678-9')).toBe(true);
  });

  it('el dígito verificador K se encuentra en mayúscula o minúscula', () => {
    expect(coincideBusqueda('9876543k', 'José', '9.876.543-K')).toBe(true);
    expect(coincideBusqueda('9.876.543-K', 'José', '9876543-k')).toBe(true);
  });

  it('un RUT distinto o un dígito de más no coincide', () => {
    expect(coincideBusqueda('12345679', 'María', RUT)).toBe(false);
    expect(coincideBusqueda('123456789012', 'María', RUT)).toBe(false);
  });

  it('un solo dígito se busca igual que cualquier texto', () => {
    expect(coincideBusqueda('9', 'Ana', '11.111.111-1')).toBe(false);
    expect(coincideBusqueda('9', 'Ana', RUT)).toBe(true);
  });

  it('los números de un nombre o teléfono no se confunden con RUT cuando la consulta tiene letras', () => {
    expect(coincideBusqueda('ana 12', 'Ana', RUT)).toBe(false);
    expect(coincideBusqueda('ana', 'Ana', RUT)).toBe(true);
  });

  it('tolera null, undefined, números, objetos y valores vacíos sin lanzar', () => {
    expect(coincideBusqueda('ana', null, undefined, 42, {}, '', 'Ana')).toBe(true);
    expect(coincideBusqueda('ana', null, undefined)).toBe(false);
    expect(coincideBusqueda(null, 'x')).toBe(true);
    expect(coincideBusqueda(undefined, 'x')).toBe(true);
    expect(coincideBusqueda(12345678, RUT)).toBe(true);
  });

  it('los caracteres especiales de expresiones regulares y SQL se buscan como texto', () => {
    expect(coincideBusqueda('(', 'Ana (UTEM)')).toBe(true);
    expect(coincideBusqueda('.*', 'Ana')).toBe(false);
    expect(coincideBusqueda('[a-z]', 'Ana')).toBe(false);
    expect(coincideBusqueda("o'brien", "Ana O'Brien")).toBe(true);
    expect(coincideBusqueda('%', '100%')).toBe(true);
    expect(coincideBusqueda('%', 'Ana')).toBe(false);
  });

  it('no se cuelga con una consulta gigante', () => {
    const t0 = Date.now();
    expect(coincideBusqueda('a'.repeat(100_000), 'Ana')).toBe(false);
    expect(Date.now() - t0).toBeLessThan(500);
  });

  it('ñ y tildes: núñez ↔ nunez en ambos sentidos', () => {
    expect(coincideBusqueda('nunez', 'María Núñez')).toBe(true);
    expect(coincideBusqueda('NÚÑEZ', 'maria nunez')).toBe(true);
  });
});
