import { describe, expect, it } from 'vitest';
import {
  errorLegible, faseAusencia, puedeAnular, puedeRetirar, rangoTexto, requiereAdministradorParaAnular
} from './ausencias.utils';

const aprobada = (desde: string, hasta: string) => ({ estado: 'aprobada' as const, desde, hasta });

describe('faseAusencia (se calcula por fechas, no se guarda)', () => {
  it('solo una ausencia aprobada tiene fase', () => {
    for (const estado of ['pendiente', 'rechazada', 'retirada', 'anulada'] as const) {
      expect(faseAusencia({ estado, desde: '2026-03-02', hasta: '2026-03-06' }, '2026-03-03')).toBeNull();
    }
  });
  it('próxima, en curso (ambos extremos incluidos) y finalizada', () => {
    const a = aprobada('2026-03-02', '2026-03-06');
    expect(faseAusencia(a, '2026-03-01')).toBe('proxima');
    expect(faseAusencia(a, '2026-03-02')).toBe('en_curso');
    expect(faseAusencia(a, '2026-03-06')).toBe('en_curso');
    expect(faseAusencia(a, '2026-03-07')).toBe('finalizada');
  });
});

describe('acciones permitidas (espejo de las reglas del backend)', () => {
  it('solo se retira una solicitud pendiente', () => {
    expect(puedeRetirar({ estado: 'pendiente' })).toBe(true);
    for (const estado of ['aprobada', 'rechazada', 'retirada', 'anulada'] as const) expect(puedeRetirar({ estado })).toBe(false);
  });
  it('el dueño anula una aprobada solo antes de que comience', () => {
    expect(puedeAnular(aprobada('2026-03-10', '2026-03-12'), '2026-03-09')).toBe(true);
    expect(puedeAnular(aprobada('2026-03-10', '2026-03-12'), '2026-03-10')).toBe(false); // ya comenzó
    expect(puedeAnular({ estado: 'pendiente', desde: '2026-03-10' }, '2026-03-01')).toBe(false);
    expect(puedeAnular({ estado: 'anulada', desde: '2026-03-10' }, '2026-03-01')).toBe(false);
  });
  it('si ya comenzó, solo la administración puede anularla', () => {
    expect(requiereAdministradorParaAnular(aprobada('2026-03-10', '2026-03-12'), '2026-03-10')).toBe(true);
    expect(requiereAdministradorParaAnular(aprobada('2026-03-10', '2026-03-12'), '2026-03-09')).toBe(false);
    expect(requiereAdministradorParaAnular({ estado: 'rechazada', desde: '2026-03-01' }, '2026-03-10')).toBe(false);
  });
});

describe('errorLegible', () => {
  it('usa el texto del backend cuando detail es un string', () => {
    expect(errorLegible({ status: 409, error: { detail: 'Ya tienes una ausencia en esas fechas.' } as any }))
      .toEqual({ mensaje: 'Ya tienes una ausencia en esas fechas.', errores: [] });
  });
  it('lista los errores de reglas cuando detail es {errores}', () => {
    const r = errorLegible({ status: 422, error: { detail: { errores: ['Excede 6 días', 'Falta la fecha del hecho'], advertencias: [] } } as any });
    expect(r.errores).toEqual(['Excede 6 días', 'Falta la fecha del hecho']);
    expect(r.mensaje).toContain('reglas');
  });
  it('mensajes por defecto: sin conexión, sin permiso y genérico', () => {
    expect(errorLegible({ status: 0, error: null }).mensaje).toContain('conectar');
    expect(errorLegible({ status: 403, error: {} as any }).mensaje).toContain('permiso');
    expect(errorLegible({ status: 500, error: undefined as any }, 'retirar la solicitud').mensaje).toBe('No se pudo retirar la solicitud. Inténtalo nuevamente.');
  });
  it('ignora detail vacío o con forma inesperada', () => {
    expect(errorLegible({ status: 500, error: { detail: '   ' } as any }).mensaje).toContain('No se pudo');
    expect(errorLegible({ status: 422, error: { detail: { errores: [] } } as any }).mensaje).toContain('No se pudo');
  });
});

describe('rangoTexto', () => {
  const f = (s: string) => `<${s}>`;
  it('un solo día o un rango', () => {
    expect(rangoTexto('2026-03-02', '2026-03-02', f)).toBe('<2026-03-02>');
    expect(rangoTexto('2026-03-02', '2026-03-06', f)).toBe('<2026-03-02> al <2026-03-06>');
  });
});
