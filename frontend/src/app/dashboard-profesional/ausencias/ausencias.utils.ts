import { HttpErrorResponse } from '@angular/common/http';

export type EstadoAusencia = 'pendiente' | 'aprobada' | 'rechazada' | 'retirada' | 'anulada';
export type FaseAusencia = 'proxima' | 'en_curso' | 'finalizada';

export interface TipoDisponible {
  tipo: string;
  nombre: string;
  base_legal: string;
  unidad: string;
  dias: number | null;
  requiere_respaldo: boolean;
  desde_el_hecho: boolean;
}

export interface Ausencia {
  id: number;
  tipo: string;
  tipo_nombre: string;
  desde: string;
  hasta: string;
  dias: number;
  medio_dia: boolean;
  estado: EstadoAusencia;
  motivo: string | null;
  folio_licencia: string | null;
  advertencias: string[];
  regimen_aplicado: string | null;
  fecha_solicitud: string | null;
  motivo_resolucion: string | null;
  motivo_anulacion: string | null;
  confirmada: boolean;
  citas_afectadas?: number;
}

export const TIPO_LICENCIA = 'licencia_medica';
export const TIPO_PERMISO_ADMINISTRATIVO = 'permiso_administrativo';
export const MIN_MOTIVO_ANULACION = 5;
export const MIN_FOLIO_LICENCIA = 4;

export const ETIQUETA_ESTADO: Record<EstadoAusencia, string> = {
  pendiente: 'Pendiente',
  aprobada: 'Aprobada',
  rechazada: 'Rechazada',
  retirada: 'Retirada',
  anulada: 'Anulada'
};

export const ETIQUETA_FASE: Record<FaseAusencia, string> = {
  proxima: 'Próxima',
  en_curso: 'En curso',
  finalizada: 'Finalizada'
};

/** Si la ausencia está próxima, en curso o finalizada se CALCULA por las fechas: no se guarda. */
export function faseAusencia(a: Pick<Ausencia, 'estado' | 'desde' | 'hasta'>, hoy: string): FaseAusencia | null {
  if (a.estado !== 'aprobada') return null;
  if (hoy < a.desde) return 'proxima';
  if (hoy > a.hasta) return 'finalizada';
  return 'en_curso';
}

/** Una solicitud pendiente se puede retirar. Nada se borra: queda como «Retirada». */
export function puedeRetirar(a: Pick<Ausencia, 'estado'>): boolean {
  return a.estado === 'pendiente';
}

/** Igual que el backend: el dueño solo anula una ausencia aprobada que aún no comienza. */
export function puedeAnular(a: Pick<Ausencia, 'estado' | 'desde'>, hoy: string): boolean {
  return a.estado === 'aprobada' && a.desde > hoy;
}

/** Aprobada, ya comenzó y no terminó: solo quien administra el centro puede anularla. */
export function requiereAdministradorParaAnular(a: Pick<Ausencia, 'estado' | 'desde'>, hoy: string): boolean {
  return a.estado === 'aprobada' && a.desde <= hoy;
}

export function rangoTexto(desde: string, hasta: string, fmt: (iso: string) => string): string {
  return desde === hasta ? fmt(desde) : `${fmt(desde)} al ${fmt(hasta)}`;
}

export interface ErrorLegible {
  mensaje: string;
  /** Errores de validación del backend (límites legales, fechas, etc.), uno por línea. */
  errores: string[];
}

/** Traduce la respuesta del backend: `detail` puede ser texto o {errores, advertencias}. */
export function errorLegible(err: Pick<HttpErrorResponse, 'status' | 'error'>, accion = 'completar la acción'): ErrorLegible {
  const detalle = err?.error?.detail;
  if (typeof detalle === 'string' && detalle.trim()) return { mensaje: detalle, errores: [] };
  if (detalle && Array.isArray(detalle.errores) && detalle.errores.length) {
    return { mensaje: 'La solicitud no cumple las reglas:', errores: detalle.errores.map(String) };
  }
  if (err?.status === 0) return { mensaje: 'No se pudo conectar con el servidor. Revisa tu conexión.', errores: [] };
  if (err?.status === 403) return { mensaje: 'No tienes permiso para realizar esta acción.', errores: [] };
  return { mensaje: `No se pudo ${accion}. Inténtalo nuevamente.`, errores: [] };
}
