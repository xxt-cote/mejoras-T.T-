// @ts-ignore  (lectura de plantillas desde disco; el proyecto no incluye @types/node)
import { readdirSync, readFileSync, statSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

/**
 * Guardia de interfaz: el encabezado superior de cada dashboard ya muestra el título de la sección
 * (topbar). Una sección NO debe repetirlo en un <h1>/<h2> propio: se veía «Historial Clínico» y
 * «Mis ausencias» dos veces seguidas. Si agregas una sección, su título entra aquí solo: se lee del
 * getter del propio dashboard.
 */

const RAIZ = 'src/app';

function archivos(dir: string, ext: string): string[] {
  return (readdirSync(dir) as string[]).flatMap(n => {
    const ruta = `${dir}/${n}`;
    return (statSync(ruta).isDirectory() ? archivos(ruta, ext) : ruta.endsWith(ext) && !ruta.endsWith('.spec.ts') ? [ruta] : []);
  });
}

const normalizar = (s: string) => s.replace(/<[^>]+>/g, ' ').replace(/\{\{[^}]*\}\}/g, ' ').replace(/\s+/g, ' ').trim().toLowerCase();

/** Títulos que declara el getter `tituloSeccion…` de un dashboard (valores entre comillas simples). */
function titulosDeSeccion(ts: string, getter: string): string[] {
  const ini = ts.indexOf(`get ${getter}(`);
  if (ini < 0) return [];
  const fin = ts.indexOf('\n  get ', ini + 10) > 0 ? ts.indexOf('\n  get ', ini + 10) : ts.indexOf('\nget ', ini + 10);
  const bloque = ts.slice(ini, fin > 0 ? fin : ini + 1500);
  return [...bloque.matchAll(/:\s*'([^']{4,60})'/g)].map(m => m[1]).filter(t => !/^inicio$/i.test(t));
}

/** Encabezados <h1>/<h2> de una plantilla que coinciden con alguno de los títulos. */
function encabezadosRepetidos(html: string, titulos: string[]): string[] {
  const t = new Set(titulos.map(normalizar));
  return [...html.matchAll(/<h([12])\b[^>]*>([\s\S]*?)<\/h\1>/gi)].map(m => normalizar(m[2])).filter(x => t.has(x));
}

const DASHBOARDS = [
  { nombre: 'profesional', dir: `${RAIZ}/dashboard-profesional`, ts: 'dashboard-profesional.ts', getter: 'tituloSeccion', minimo: 6 },
  { nombre: 'admin', dir: `${RAIZ}/dashboard-admin`, ts: 'dashboard-admin.ts', getter: 'tituloSeccion', minimo: 6 },
  { nombre: 'estudiante', dir: `${RAIZ}/dashboard-estudiante`, ts: 'dashboard-estudiante.ts', getter: 'tituloSeccionEst', minimo: 4 }
];

describe('Títulos de sección: el encabezado superior no se repite dentro de la sección', () => {
  for (const d of DASHBOARDS) {
    const ts: string = readFileSync(`${d.dir}/${d.ts}`, 'utf-8');
    const titulos = titulosDeSeccion(ts, d.getter);

    it(`${d.nombre}: se leen los títulos del getter (si falla, cambió la forma del código)`, () => {
      expect(titulos.length).toBeGreaterThanOrEqual(d.minimo);
    });

    it(`${d.nombre}: ninguna plantilla de sus secciones repite un título en un h1/h2`, () => {
      const repetidos: string[] = [];
      for (const f of archivos(d.dir, '.html')) {
        const html: string = readFileSync(f, 'utf-8');
        for (const h of encabezadosRepetidos(html, titulos)) repetidos.push(`${f.replace(RAIZ + '/', '')} → «${h}»`);
      }
      expect(repetidos).toEqual([]);
    });
  }

  // La propia guardia se prueba con casos extremos, para no dar un falso «todo bien».
  it('detecta un h2 repetido aunque tenga atributos, saltos de línea o distinta capitalización', () => {
    const html = `<div><h2 class="x"\n   style="a:b">\n  HISTORIAL   Clínico \n</h2></div>`;
    expect(encabezadosRepetidos(html, ['Historial Clínico'])).toEqual(['historial clínico']);
  });
  it('no marca textos que solo contienen el título, ni h3 de tarjetas, ni el h1 del topbar con interpolación', () => {
    expect(encabezadosRepetidos('<h2>Historial Clínico de Ana</h2>', ['Historial Clínico'])).toEqual([]);
    expect(encabezadosRepetidos('<h3>Historial Clínico</h3>', ['Historial Clínico'])).toEqual([]);
    expect(encabezadosRepetidos("<h1>{{ x ? 'a' : tituloSeccion }}</h1>", ['Historial Clínico'])).toEqual([]);
  });
  it('lee los títulos de un getter con varios mapas', () => {
    const ts = "get tituloSeccion(): string {\n const m = { a: 'Agenda', b: 'Pacientes', inicio: 'Inicio' };\n}\n  get otro() { return 'No'; }";
    expect(titulosDeSeccion(ts, 'tituloSeccion')).toEqual(['Agenda', 'Pacientes']);
  });
});
