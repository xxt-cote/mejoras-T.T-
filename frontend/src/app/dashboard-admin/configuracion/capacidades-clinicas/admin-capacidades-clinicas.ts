import { ChangeDetectorRef, Component, OnInit } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { HttpClient } from '@angular/common/http';
import { environment } from '../../../config';

const API = environment.apiUrl;

export interface CapacidadCatalogo {
  valor: string; nombre: string; descripcion: string;
  grupo: 'documento' | 'registro';
  documento: 'receta' | 'justificativo' | null;
  accion: 'emitir' | 'anular' | 'reemitir' | 'registrar';
}

export interface ExcepcionPersona {
  capability: string; permitido: boolean; vence_en: string | null; motivo: string | null; vigente?: boolean;
}

export interface PersonaCapacidades {
  id: number; nombre: string; tiene_registro: boolean; capacidades: string[]; excepciones: ExcepcionPersona[];
}

export interface EspecialidadCapacidades {
  clave: string; nombre: string; profesionales: number;
  incluidas: string[];      // las trae la especialidad de fábrica (punto de partida; se pueden retirar)
  retiradas?: string[];     // de fábrica, pero retiradas por el superadmin
  capacidades: string[];    // lo que puede hacer hoy: de fábrica menos retiradas, más adicionales
  personas?: PersonaCapacidades[];
}

export interface Columna { valor: string; titulo: string; subtitulo: string; icono: string; }

interface PersonaEditable extends PersonaCapacidades {
  ex: Map<string, ExcepcionPersona>;    // excepciones vigentes que se están editando
  guardando: boolean; mensaje: string; error: string;
}

interface FilaEditable extends Omit<EspecialidadCapacidades, 'personas'> {
  seleccion: Set<string>;     // lo que está marcado ahora
  personas: PersonaEditable[];
  abierta: boolean;
  guardando: boolean; mensaje: string; error: string;
}

export type FiltroCapacidades = 'todos' | 'excepciones' | 'sin_registro';

const sinTildes = (t: string): string => t.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();

/**
 * Pestaña «Capacidades clínicas» de Configuración (solo SUPERADMIN; el backend lo exige en cada llamada).
 *
 * Cada especialidad parte con lo propio de su profesión y se puede ajustar. Dentro de cada una están las
 * personas: heredan lo de su especialidad y el superadmin puede darles o quitarles algo a una sola persona
 * (excepción, con fecha de término y motivo opcionales). Las especialidades y las personas salen solas de los
 * profesionales registrados.
 */
@Component({
  selector: 'app-admin-capacidades-clinicas',
  standalone: true,
  imports: [CommonModule, FormsModule],
  templateUrl: './admin-capacidades-clinicas.html',
  styleUrls: ['./admin-capacidades-clinicas.css']
})
export class AdminCapacidadesClinicasComponent implements OnInit {

  catalogo: CapacidadCatalogo[] = [];
  columnas: Columna[] = [];
  filas: FilaEditable[] = [];
  cargando = true;
  errorCarga = '';
  busqueda = '';
  filtro: FiltroCapacidades = 'todos';
  panelEsp: FilaEditable | null = null;
  panelPersona: PersonaEditable | null = null;

  constructor(private http: HttpClient, private cdr: ChangeDetectorRef) {}

  ngOnInit(): void { this.cargar(); }

  cargar(): void {
    this.cargando = true;
    this.errorCarga = '';
    this.http.get<{ catalogo: CapacidadCatalogo[]; especialidades: EspecialidadCapacidades[] }>(
      `${API}/admin/capacidades-clinicas`
    ).subscribe({
      next: (r) => {
        this.catalogo = r.catalogo;
        this.columnas = r.catalogo.map(c => this.aColumna(c));
        this.filas = r.especialidades.map(e => this.aFila(e));
        this.cargando = false;
        this.cdr.detectChanges();
      },
      error: (err) => {
        this.errorCarga = err?.status === 403
          ? 'Solo el superadministrador puede administrar las capacidades clínicas.'
          : 'No pudimos cargar las capacidades. Inténtalo de nuevo.';
        this.cargando = false;
        this.cdr.detectChanges();
      }
    });
  }

  private aColumna(c: CapacidadCatalogo): Columna {
    const verbo = { emitir: 'Emitir', anular: 'Anular', reemitir: 'Reemitir', registrar: 'Registrar' }[c.accion];
    const icono = { emitir: 'note_add', anular: 'block', reemitir: 'autorenew', registrar: 'medication' }[c.accion];
    if (c.grupo === 'registro') return { valor: c.valor, titulo: 'Medicamento suministrado', subtitulo: verbo, icono };
    const doc = c.documento === 'receta' ? 'Receta' : 'Justificativo';
    return { valor: c.valor, titulo: doc, subtitulo: verbo, icono };
  }

  private aPersona(p: PersonaCapacidades): PersonaEditable {
    const ex = new Map<string, ExcepcionPersona>();
    for (const e of p.excepciones) if (e.vigente !== false) ex.set(e.capability, { ...e });
    return { ...p, ex, guardando: false, mensaje: '', error: '' };
  }

  private aFila(e: EspecialidadCapacidades, abierta = false): FilaEditable {
    return {
      ...e, seleccion: new Set(e.capacidades), abierta,
      personas: (e.personas ?? []).map(p => this.aPersona(p)),
      guardando: false, mensaje: '', error: ''
    };
  }

  // ── Especialidad ──────────────────────────────────────────────────────────

  marcada(f: FilaEditable, valor: string): boolean { return f.seleccion.has(valor); }
  deFabrica(f: FilaEditable, valor: string): boolean { return f.incluidas.includes(valor); }
  /** Venía de fábrica y está desmarcada: quedará retirada al guardar. */
  retirada(f: FilaEditable, valor: string): boolean { return this.deFabrica(f, valor) && !f.seleccion.has(valor); }

  alternar(f: FilaEditable, valor: string): void {
    if (f.seleccion.has(valor)) f.seleccion.delete(valor); else f.seleccion.add(valor);
    f.mensaje = '';
    f.error = '';
    this.panelEsp = f;
    this.panelPersona = null;
  }

  /** Hay cambios sin guardar respecto de lo que tiene el servidor. */
  modificada(f: FilaEditable): boolean {
    return f.seleccion.size !== f.capacidades.length || f.capacidades.some(c => !f.seleccion.has(c));
  }

  restablecerFabrica(f: FilaEditable): void {
    f.seleccion = new Set(f.incluidas);
    f.mensaje = '';
    f.error = '';
  }

  guardar(f: FilaEditable): void {
    if (f.guardando || !this.modificada(f)) return;
    f.guardando = true;
    f.mensaje = '';
    f.error = '';
    this.http.put<EspecialidadCapacidades>(
      `${API}/admin/capacidades-clinicas/${encodeURIComponent(f.clave)}`,
      { capacidades: [...f.seleccion] }
    ).subscribe({
      next: (r) => {
        const nueva = this.aFila(r, f.abierta);
        Object.assign(f, nueva, { mensaje: 'Cambios guardados.' });
        if (this.panelPersona && !f.personas.some(p => p.id === this.panelPersona!.id)) this.panelPersona = null;
        this.cdr.detectChanges();
      },
      error: (err) => {
        f.guardando = false;
        f.error = typeof err?.error?.detail === 'string' ? err.error.detail : 'No se pudo guardar. Inténtalo de nuevo.';
        this.cdr.detectChanges();
      }
    });
  }

  // ── Persona ───────────────────────────────────────────────────────────────

  /** Lo que la especialidad (ya guardada) le da a la persona antes de cualquier excepción. */
  hereda(f: FilaEditable, valor: string): boolean { return f.capacidades.includes(valor); }

  tieneExcepcion(p: PersonaEditable, valor: string): boolean { return p.ex.has(valor); }

  efectiva(f: FilaEditable, p: PersonaEditable, valor: string): boolean {
    const e = p.ex.get(valor);
    return e ? e.permitido : this.hereda(f, valor);
  }

  alternarPersona(f: FilaEditable, p: PersonaEditable, valor: string): void {
    const nuevo = !this.efectiva(f, p, valor);
    if (nuevo === this.hereda(f, valor)) {
      p.ex.delete(valor);                                   // vuelve a heredar
    } else {
      const previa = p.ex.get(valor);
      p.ex.set(valor, { capability: valor, permitido: nuevo, vence_en: previa?.vence_en ?? null, motivo: previa?.motivo ?? null });
    }
    p.mensaje = '';
    p.error = '';
    this.panelPersona = p;
    this.panelEsp = f;
  }

  private firma(excs: Iterable<ExcepcionPersona>): string {
    return JSON.stringify([...excs].map(e => [e.capability, e.permitido, e.vence_en || null, (e.motivo || '').trim() || null])
      .sort((a, b) => String(a[0]).localeCompare(String(b[0]))));
  }

  modificadaPersona(p: PersonaEditable): boolean {
    return this.firma(p.ex.values()) !== this.firma(p.excepciones.filter(e => e.vigente !== false));
  }

  excepcionesDe(p: PersonaEditable): ExcepcionPersona[] { return [...p.ex.values()]; }
  cantidadExcepciones(p: PersonaEditable): number { return p.ex.size; }
  vencidas(p: PersonaEditable): number { return p.excepciones.filter(e => e.vigente === false).length; }

  /** El documento de receta dice «no informado» si la persona recibe receta y no tiene N° de registro. */
  alertaRegistro(f: FilaEditable, p: PersonaEditable): boolean {
    return !p.tiene_registro && (this.efectiva(f, p, 'emitir_receta') || this.efectiva(f, p, 'reemitir_receta'));
  }

  nombreCapacidad(valor: string): string {
    const c = this.catalogo.find(x => x.valor === valor);
    return c ? c.nombre : valor;
  }

  quitarExcepciones(p: PersonaEditable): void {
    p.ex.clear();
    p.mensaje = '';
    p.error = '';
  }

  guardarPersona(f: FilaEditable, p: PersonaEditable): void {
    if (p.guardando || !this.modificadaPersona(p)) return;
    p.guardando = true;
    p.mensaje = '';
    p.error = '';
    const excepciones = [...p.ex.values()].map(e => ({
      capability: e.capability, permitido: e.permitido,
      vence_en: e.vence_en || null, motivo: (e.motivo || '').trim() || null
    }));
    this.http.put<PersonaCapacidades>(
      `${API}/admin/capacidades-clinicas/profesionales/${p.id}`, { excepciones }
    ).subscribe({
      next: (r) => {
        const nueva = this.aPersona(r);
        Object.assign(p, nueva, { mensaje: 'Excepciones guardadas.' });
        this.cdr.detectChanges();
      },
      error: (err) => {
        p.guardando = false;
        p.error = typeof err?.error?.detail === 'string' ? err.error.detail : 'No se pudo guardar. Inténtalo de nuevo.';
        this.cdr.detectChanges();
      }
    });
  }

  // ── Selección, búsqueda y filtros ─────────────────────────────────────────

  alternarAbierta(f: FilaEditable): void { f.abierta = !f.abierta; }

  elegirEspecialidad(f: FilaEditable): void { this.panelEsp = f; this.panelPersona = null; }

  elegirPersona(f: FilaEditable, p: PersonaEditable): void { this.panelEsp = f; this.panelPersona = p; }

  fijarFiltro(f: FiltroCapacidades): void { this.filtro = f; }

  private coincide(texto: string): boolean {
    const q = sinTildes(this.busqueda.trim());
    return !q || sinTildes(texto).includes(q);
  }

  private personaVisible(f: FilaEditable, p: PersonaEditable): boolean {
    if (this.filtro === 'excepciones' && p.ex.size === 0) return false;
    if (this.filtro === 'sin_registro' && p.tiene_registro) return false;
    return !this.busqueda.trim() || this.coincide(p.nombre) || this.coincide(f.nombre);
  }

  /** Especialidades que se muestran con los filtros actuales. */
  get filasVisibles(): FilaEditable[] {
    return this.filas.filter(f => {
      const personas = f.personas.filter(p => this.personaVisible(f, p));
      if (this.filtro !== 'todos') return personas.length > 0;
      return !this.busqueda.trim() || this.coincide(f.nombre) || personas.length > 0;
    });
  }

  /** Personas que se muestran bajo una especialidad abierta (o cuando hay búsqueda o filtro). */
  personasVisibles(f: FilaEditable): PersonaEditable[] {
    const forzada = this.filtro !== 'todos' || !!this.busqueda.trim();
    if (!f.abierta && !forzada) return [];
    return f.personas.filter(p => this.personaVisible(f, p));
  }

  get totalEspecialidades(): number { return this.filas.length; }
  get totalPersonas(): number { return this.filas.reduce((n, f) => n + f.personas.length, 0); }
  get totalConExcepciones(): number { return this.filas.reduce((n, f) => n + f.personas.filter(p => p.ex.size > 0).length, 0); }
  get totalSinRegistro(): number { return this.filas.reduce((n, f) => n + f.personas.filter(p => !p.tiene_registro).length, 0); }
  get pendientes(): number {
    return this.filas.reduce((n, f) => n + (this.modificada(f) ? 1 : 0) + f.personas.filter(p => this.modificadaPersona(p)).length, 0);
  }

  trackPorClave = (_: number, f: FilaEditable) => f.clave;
  trackPorId = (_: number, p: PersonaEditable) => p.id;
}
