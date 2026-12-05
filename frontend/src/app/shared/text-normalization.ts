/**
 * Normaliza texto para búsquedas de UI: ignora espacios extremos,
 * mayúsculas/minúsculas y diacríticos (tildes).
 */
export function normalizarTexto(value: unknown): string {
  return String(value ?? '')
    .trim()
    .toLowerCase()
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .replace(/\s+/g, ' ');
}


/** Quita puntos, guion y espacios: 12.345.678-K → 12345678k. */
function compactarRut(value: unknown): string {
  return String(value ?? '').toLowerCase().replace(/[.\-\s]/g, '');
}

/** Una consulta «de RUT» son solo dígitos con separadores y, a lo más, una K final. */
const CONSULTA_DE_RUT = /^\d+k?$/;

/**
 * Devuelve true cuando la consulta normalizada aparece en cualquiera de los
 * valores indicados. Una consulta vacía no filtra resultados.
 *
 * Si la consulta parece un RUT («12345678», «12.345.678-9», «9876543k») también se compara sin
 * puntos ni guion, de modo que se encuentre aunque se escriba con otro formato que el guardado.
 * Una consulta con letras ("ana 12") sigue buscando solo como texto.
 */
export function coincideBusqueda(consulta: unknown, ...valores: unknown[]): boolean {
  const q = normalizarTexto(consulta);
  if (!q) return true;

  const qRut = compactarRut(q);
  const buscaRut = /^[\d.\-\sk]+$/.test(q) && CONSULTA_DE_RUT.test(qRut);

  return valores.some(valor =>
    normalizarTexto(valor).includes(q) || (buscaRut && compactarRut(valor).includes(qRut))
  );
}

/** Una etiqueta por clave normalizada; conserva la primera grafía visible. */
export function etiquetasUnicas(valores: unknown[]): string[] {
  const etiquetas = new Map<string, string>();
  for (const valor of valores) {
    const etiqueta = String(valor ?? '').trim().replace(/\s+/g, ' ');
    const clave = normalizarTexto(etiqueta);
    if (clave && !etiquetas.has(clave)) etiquetas.set(clave, etiqueta);
  }
  return [...etiquetas.values()];
}
