import { describe, expect, it } from 'vitest';
import { ADJUNTO_MAX_BYTES, puedeAdjuntar, problemaArchivo, tamanoLegible } from './adjuntos.utils';

describe('puedeAdjuntar', () => {
  it('solo admite solicitudes pendientes o aprobadas', () => {
    expect(puedeAdjuntar('pendiente')).toBe(true);
    expect(puedeAdjuntar('aprobada')).toBe(true);
    for (const e of ['rechazada', 'retirada', 'anulada']) expect(puedeAdjuntar(e)).toBe(false);
  });
});

describe('problemaArchivo', () => {
  const ok = { name: 'respaldo.pdf', size: 1000 };
  it('acepta PDF, JPG y PNG dentro del tamaño', () => {
    for (const name of ['a.pdf', 'a.PNG', 'a.jpg', 'a.JPEG']) expect(problemaArchivo({ name, size: 10 }, 0)).toBeNull();
  });
  it('rechaza otras extensiones', () => {
    for (const name of ['a.exe', 'a.svg', 'a.html', 'a.docx', 'sin-extension']) expect(problemaArchivo({ name, size: 10 }, 0)).toContain('PDF, JPG o PNG');
  });
  it('rechaza vacío y demasiado grande', () => {
    expect(problemaArchivo({ name: 'a.pdf', size: 0 }, 0)).toContain('vacío');
    expect(problemaArchivo({ name: 'a.pdf', size: ADJUNTO_MAX_BYTES + 1 }, 0)).toContain('2 MB');
    expect(problemaArchivo({ name: 'a.pdf', size: ADJUNTO_MAX_BYTES }, 0)).toBeNull();
  });
  it('rechaza al llegar al máximo de documentos activos', () => {
    expect(problemaArchivo(ok, 2)).toBeNull();
    expect(problemaArchivo(ok, 3)).toContain('Máximo 3');
  });
});

describe('tamanoLegible', () => {
  it('formatea bytes, KB y MB', () => {
    expect(tamanoLegible(500)).toBe('500 B');
    expect(tamanoLegible(2048)).toBe('2 KB');
    expect(tamanoLegible(1.5 * 1024 * 1024)).toBe('1,5 MB');
  });
});
