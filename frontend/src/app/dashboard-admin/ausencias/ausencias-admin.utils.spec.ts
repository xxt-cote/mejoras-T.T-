import { describe, expect, it } from 'vitest';
import {
  FormularioCierre, MAX_DIAS_CIERRE, decisionDeCitas, diasEntre, diasHabilesEntre, nombreSolicitante,
  problemaCierre, puedeAnularComoAdmin, puedeConfirmarLicencia, puedeResolver
} from './ausencias-admin.utils';

const sol: any = { id: 1, estado: 'pendiente', tipo: 'feriado_legal', confirmada: false, solicitante: { usuario_id: 5, nombre: 'Ana', especialidad: 'Nutrición' } };

describe('acciones que ofrece cada estado', () => {
  it('solo una solicitud pendiente se resuelve', () => {
    expect(puedeResolver({ estado: 'pendiente' })).toBe(true);
    for (const estado of ['aprobada', 'rechazada', 'retirada', 'anulada'] as const) expect(puedeResolver({ estado })).toBe(false);
  });
  it('solo una licencia aprobada y aún sin confirmar se confirma', () => {
    expect(puedeConfirmarLicencia({ tipo: 'licencia_medica', estado: 'aprobada', confirmada: false })).toBe(true);
    expect(puedeConfirmarLicencia({ tipo: 'licencia_medica', estado: 'aprobada', confirmada: true })).toBe(false);
    expect(puedeConfirmarLicencia({ tipo: 'licencia_medica', estado: 'pendiente', confirmada: false })).toBe(false);
    expect(puedeConfirmarLicencia({ tipo: 'feriado_legal', estado: 'aprobada', confirmada: false })).toBe(false);
  });
  it('quien resuelve anula solo lo aprobado, aunque ya haya comenzado', () => {
    expect(puedeAnularComoAdmin({ estado: 'aprobada' })).toBe(true);
    for (const estado of ['pendiente', 'rechazada', 'retirada', 'anulada'] as const) expect(puedeAnularComoAdmin({ estado })).toBe(false);
  });
});

describe('nombreSolicitante', () => {
  it('tolera nombre nulo, vacío, solo espacios o solicitante ausente', () => {
    expect(nombreSolicitante({ solicitante: { usuario_id: 1, nombre: ' Ana ', especialidad: null } })).toBe('Ana');
    for (const nombre of [null, '', '   ']) expect(nombreSolicitante({ solicitante: { usuario_id: 1, nombre, especialidad: null } })).toBe('Persona sin nombre');
    expect(nombreSolicitante({} as any)).toBe('Persona sin nombre');
  });
});

describe('decisionDeCitas (el 409 de aprobar con citas pendientes)', () => {
  const detalle = { codigo: 'citas_afectadas', mensaje: 'Hay 2 citas', citas: [{ cita_id: 1, fecha: '2026-03-09', hora: '10:00', estudiante: 'Luis' }] };
  it('reconoce el 409 con el código esperado', () => {
    const d = decisionDeCitas({ status: 409, error: { detail: detalle } }, sol);
    expect(d?.citas.length).toBe(1);
    expect(d?.mensaje).toBe('Hay 2 citas');
    expect(d?.solicitud).toBe(sol);
  });
  it('ignora cualquier otro error: otro estado, otro código, detalle de texto o cuerpo ausente', () => {
    expect(decisionDeCitas({ status: 403, error: { detail: detalle } }, sol)).toBeNull();
    expect(decisionDeCitas({ status: 409, error: { detail: { ...detalle, codigo: 'otra' } } }, sol)).toBeNull();
    expect(decisionDeCitas({ status: 409, error: { detail: 'Solo se puede resolver una solicitud pendiente.' } }, sol)).toBeNull();
    expect(decisionDeCitas({ status: 409, error: null }, sol)).toBeNull();
    expect(decisionDeCitas({ status: 409, error: { detail: null } }, sol)).toBeNull();
  });
  it('si faltan mensaje o citas usa valores seguros en vez de fallar', () => {
    const d = decisionDeCitas({ status: 409, error: { detail: { codigo: 'citas_afectadas' } } }, sol);
    expect(d?.citas).toEqual([]);
    expect(d?.mensaje).toContain('citas pendientes');
  });
});

describe('días entre fechas', () => {
  it('cuenta ambos extremos y cruza meses, años y el 29 de febrero', () => {
    expect(diasEntre('2026-03-02', '2026-03-02')).toBe(1);
    expect(diasEntre('2026-12-30', '2027-01-02')).toBe(4);
    expect(diasEntre('2028-02-28', '2028-03-01')).toBe(3);   // 2028 es bisiesto
    expect(diasEntre('2027-02-28', '2027-03-01')).toBe(2);   // 2027 no lo es
  });
  it('días hábiles: lunes a viernes; sábado y domingo no cuentan', () => {
    expect(diasHabilesEntre('2026-03-02', '2026-03-08')).toBe(5);   // lunes a domingo
    expect(diasHabilesEntre('2026-03-07', '2026-03-08')).toBe(0);   // fin de semana
    expect(diasHabilesEntre('2026-03-06', '2026-03-09')).toBe(2);   // viernes y lunes
    expect(diasHabilesEntre('2028-02-28', '2028-03-01')).toBe(3);   // atraviesa el 29 de febrero
  });
  it('rangos vacíos, invertidos o gigantes no cuelgan ni devuelven basura', () => {
    expect(diasHabilesEntre('', '2026-03-02')).toBe(0);
    expect(diasHabilesEntre('2026-03-09', '2026-03-02')).toBe(0);
    const t0 = Date.now();
    expect(diasHabilesEntre('2026-01-01', '9999-12-31')).toBeGreaterThan(0);
    expect(Date.now() - t0).toBeLessThan(200);
  });
});

describe('problemaCierre (mismas reglas que el backend)', () => {
  const HOY = '2026-03-02';
  const ok = (extra: Partial<FormularioCierre> = {}): FormularioCierre => ({
    desde: '2026-03-09', hasta: '2026-03-13', tipo: 'receso', motivo_publico: 'Receso de invierno', motivo_interno: '', ...extra
  });
  it('un formulario completo no tiene problema', () => expect(problemaCierre(ok(), HOY)).toBe(''));
  it('pide cada dato que falta, en orden', () => {
    expect(problemaCierre(ok({ tipo: '' }), HOY)).toContain('tipo');
    expect(problemaCierre(ok({ desde: '' }), HOY)).toContain('desde');
    expect(problemaCierre(ok({ hasta: '' }), HOY)).toContain('desde');
  });
  it('rechaza fechas invertidas y pasadas, pero acepta cerrar hoy mismo', () => {
    expect(problemaCierre(ok({ hasta: '2026-03-08' }), HOY)).toContain('anterior');
    expect(problemaCierre(ok({ desde: '2026-03-01', hasta: '2026-03-05' }), HOY)).toContain('pasada');
    expect(problemaCierre(ok({ desde: HOY, hasta: HOY }), HOY)).toBe('');
  });
  it('el límite es exactamente 120 días', () => {
    const d120 = new Date(Date.UTC(2026, 2, 9) + (MAX_DIAS_CIERRE - 1) * 86_400_000).toISOString().slice(0, 10);
    const d121 = new Date(Date.UTC(2026, 2, 9) + MAX_DIAS_CIERRE * 86_400_000).toISOString().slice(0, 10);
    expect(problemaCierre(ok({ hasta: d120 }), HOY)).toBe('');
    expect(problemaCierre(ok({ hasta: d121 }), HOY)).toContain('120');
  });
  it('el motivo público necesita 5 caracteres reales, no espacios', () => {
    expect(problemaCierre(ok({ motivo_publico: '  ab  ' }), HOY)).toContain('al menos 5');
    expect(problemaCierre(ok({ motivo_publico: '     ' }), HOY)).toContain('al menos 5');
    expect(problemaCierre(ok({ motivo_publico: 'Feria' }), HOY)).toBe('');
  });
});
