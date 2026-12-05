import { HttpErrorResponse } from '@angular/common/http';
import { Ausencia, TIPO_LICENCIA } from '../../shared/ausencias/ausencias.utils';

export type FiltroEstado = 'pendiente' | 'aprobada' | 'rechazada' | 'todas';

export const FILTROS_ESTADO: { valor: FiltroEstado; nombre: string }[] = [
  { valor: 'pendiente', nombre: 'Pendientes' },
  { valor: 'aprobada', nombre: 'Aprobadas' },
  { valor: 'rechazada', nombre: 'Rechazadas' },
  { valor: 'todas', nombre: 'Todas' }
];

export interface Solicitante {
  usuario_id: number;
  nombre: string | null;
  especialidad: string | null;
}

export interface SolicitudGestion extends Ausencia {
  solicitante: Solicitante;
}

export interface CitaAfectada {
  cita_id: number;
  fecha: string;
  hora: string;
  estudiante: string;
}

/** El backend detiene la aprobación (409) y entrega las citas para que quien resuelve decida. */
export interface DecisionCitas {
  solicitud: SolicitudGestion;
  mensaje: string;
  citas: CitaAfectada[];
}

export const MIN_MOTIVO = 5;

export function puedeResolver(s: Pick<SolicitudGestion, 'estado'>): boolean {
  return s.estado === 'pendiente';
}

/** Una licencia ya vigente que la administración aún no confirmó. */
export function puedeConfirmarLicencia(s: Pick<SolicitudGestion, 'tipo' | 'estado' | 'confirmada'>): boolean {
  return s.tipo === TIPO_LICENCIA && s.estado === 'aprobada' && !s.confirmada;
}

/** Quien resuelve puede anular una aprobada en cualquier momento (el dueño solo antes de que comience). */
export function puedeAnularComoAdmin(s: Pick<SolicitudGestion, 'estado'>): boolean {
  return s.estado === 'aprobada';
}

export function nombreSolicitante(s: Pick<SolicitudGestion, 'solicitante'>): string {
  return s.solicitante?.nombre?.trim() || 'Persona sin nombre';
}

/** Si el 409 de aprobar es «hay citas afectadas», devuelve lo que hay que mostrar; si no, null. */
export function decisionDeCitas(
  err: Pick<HttpErrorResponse, 'status' | 'error'>, solicitud: SolicitudGestion
): DecisionCitas | null {
  const d = err?.error?.detail;
  if (err?.status !== 409 || !d || typeof d !== 'object' || d.codigo !== 'citas_afectadas') return null;
  return {
    solicitud,
    mensaje: typeof d.mensaje === 'string' ? d.mensaje : 'El profesional tiene citas pendientes en esas fechas.',
    citas: Array.isArray(d.citas) ? d.citas : []
  };
}

// ── Cierre del centro por rango ──────────────────────────────

export type TipoCierre = 'feriado' | 'receso' | 'mantencion';

export const TIPOS_CIERRE: { valor: TipoCierre; nombre: string }[] = [
  { valor: 'feriado', nombre: 'Feriado' },
  { valor: 'receso', nombre: 'Receso' },
  { valor: 'mantencion', nombre: 'Mantención' }
];

export const MAX_DIAS_CIERRE = 120;

export interface CierreCentro {
  id: number;
  desde: string;
  hasta: string;
  tipo: TipoCierre;
  motivo_publico: string;
  motivo_interno: string | null;
  estado: 'vigente' | 'reabierto';
}

export interface FormularioCierre {
  desde: string;
  hasta: string;
  tipo: TipoCierre | '';
  motivo_publico: string;
  motivo_interno: string;
}

export function diasEntre(desde: string, hasta: string): number {
  const a = Date.parse(`${desde}T00:00:00Z`);
  const b = Date.parse(`${hasta}T00:00:00Z`);
  return Math.round((b - a) / 86_400_000) + 1;
}

/** Lo que falta o está mal en el formulario de cierre; '' si puede enviarse. Misma regla que el backend. */
export function problemaCierre(f: FormularioCierre, hoy: string): string {
  if (!f.tipo) return 'Elige el tipo de cierre.';
  if (!f.desde || !f.hasta) return 'Indica desde y hasta cuándo.';
  if (f.hasta < f.desde) return 'La fecha de término no puede ser anterior a la de inicio.';
  if (f.desde < hoy) return 'No se puede cerrar el centro en una fecha pasada.';
  if (diasEntre(f.desde, f.hasta) > MAX_DIAS_CIERRE) return `El cierre no puede superar ${MAX_DIAS_CIERRE} días.`;
  if (f.motivo_publico.trim().length < MIN_MOTIVO) return `El motivo para estudiantes y profesionales necesita al menos ${MIN_MOTIVO} caracteres.`;
  return '';
}

/** Lunes a viernes entre dos fechas ISO (ambas incluidas). Igual que el backend: sábados y domingos no se cierran. */
export function diasHabilesEntre(desde: string, hasta: string): number {
  if (!desde || !hasta || hasta < desde) return 0;
  const total = Math.min(diasEntre(desde, hasta), 4000);
  const inicio = Date.parse(`${desde}T00:00:00Z`);
  let n = 0;
  for (let i = 0; i < total; i++) {
    const dia = new Date(inicio + i * 86_400_000).getUTCDay();
    if (dia !== 0 && dia !== 6) n++;
  }
  return n;
}
