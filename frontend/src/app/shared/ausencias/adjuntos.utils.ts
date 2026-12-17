/** Reglas del adjunto OPCIONAL de una ausencia. El backend es la autoridad: esto solo evita viajes inútiles. */

export const ADJUNTO_MAX_BYTES = 2 * 1024 * 1024;
export const ADJUNTO_MAX_ACTIVOS = 3;
export const ADJUNTO_ACCEPT = 'application/pdf,image/png,image/jpeg,.pdf,.png,.jpg,.jpeg';
export const ESTADOS_QUE_ADMITEN_ADJUNTO = ['pendiente', 'aprobada'] as const;

export interface AdjuntoAusencia {
  id: number;
  nombre: string;
  tipo_mime: string;
  tamano: number;
  sha256: string;
  subido_por_id: number;
  subido_en: string | null;
  aviso?: string;
}

const EXTENSIONES = /\.(pdf|png|jpe?g)$/i;

export function puedeAdjuntar(estado: string): boolean {
  return (ESTADOS_QUE_ADMITEN_ADJUNTO as readonly string[]).includes(estado);
}

/** Mensaje de error si el archivo no sirve; null si puede enviarse. */
export function problemaArchivo(archivo: { name: string; size: number }, activos: number): string | null {
  if (activos >= ADJUNTO_MAX_ACTIVOS) return `Máximo ${ADJUNTO_MAX_ACTIVOS} documentos por solicitud: borra uno para subir otro.`;
  if (!archivo.size) return 'El archivo está vacío.';
  if (archivo.size > ADJUNTO_MAX_BYTES) return `El archivo supera el máximo de ${ADJUNTO_MAX_BYTES / (1024 * 1024)} MB.`;
  if (!EXTENSIONES.test(archivo.name)) return 'Solo se admiten archivos PDF, JPG o PNG.';
  return null;
}

export function tamanoLegible(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1).replace('.', ',')} MB`;
}
