import { ChangeDetectorRef, Component, OnInit } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { HttpClient, HttpErrorResponse } from '@angular/common/http';
import { environment } from '../../config';
import { ETIQUETA_ESTADO, ETIQUETA_FASE, errorLegible, faseAusencia, rangoTexto } from '../../shared/ausencias/ausencias.utils';
import { fechaCorta } from '../../shared/formato-fecha';
import { fechaCentro } from '../../shared/tiempo-centro';
import { AdjuntosAusenciaComponent } from '../../shared/ausencias/adjuntos-ausencia';
import {
  CitaAfectada, DecisionCitas, FILTROS_ESTADO, FiltroEstado, MIN_MOTIVO, SolicitudGestion,
  decisionDeCitas, nombreSolicitante, puedeAnularComoAdmin, puedeConfirmarLicencia, puedeResolver
} from './ausencias-admin.utils';

const API = environment.apiUrl;

interface PersonaDelCentro { usuario_id: number | null; nombre: string; especialidad?: string | null; }

/**
 * Ausencias del personal, lado de quien resuelve (superadmin o admin con `ausencias.resolver`).
 * El backend decide el alcance: aquí solo se muestran las solicitudes que le devuelve y se traducen
 * sus respuestas. Aprobar con citas pendientes exige una decisión explícita (cancelar o mantener).
 */
@Component({
  selector: 'app-admin-ausencias',
  standalone: true,
  imports: [CommonModule, FormsModule, AdjuntosAusenciaComponent],
  templateUrl: './admin-ausencias.html',
  styleUrls: ['./admin-ausencias.css']
})
export class AdminAusenciasComponent implements OnInit {
  // Getters y no campos: leen la constante al usarla. Copiarla al construir el componente dejaba `undefined`
  // en algunas corridas de la suite completa (el módulo de utilidades aún no estaba inicializado).
  get filtros() { return FILTROS_ESTADO; }
  get etiquetaEstado() { return ETIQUETA_ESTADO; }
  get etiquetaFase() { return ETIQUETA_FASE; }
  get minMotivo() { return MIN_MOTIVO; }

  filtro: FiltroEstado = 'pendiente';
  solicitudes: SolicitudGestion[] = [];
  cargando = true;
  errorCarga = '';

  exito = '';
  error = '';
  procesandoId: number | null = null;

  /** Rechazar o anular: pide un motivo antes de actuar. */
  accion: { tipo: 'rechazar' | 'anular'; solicitud: SolicitudGestion } | null = null;
  motivo = '';

  /** Aprobar con citas pendientes: hay que elegir qué pasa con ellas. */
  decision: DecisionCitas | null = null;

  /** Citas afectadas de una ausencia ya aprobada. */
  citasDe: { solicitud: SolicitudGestion; citas: CitaAfectada[] } | null = null;

  personal: PersonaDelCentro[] = [];
  falta = { usuario_id: '' as number | '', desde: '', hasta: '', motivo: '' };
  registrandoFalta = false;

  constructor(private http: HttpClient, private cdr: ChangeDetectorRef) {}

  ngOnInit(): void {
    this.cargar();
    // Para registrar faltas hace falta elegir a la persona; si quien resuelve no puede ver profesionales, se oculta el formulario.
    this.http.get<any[]>(`${API}/admin/profesionales`).subscribe({
      next: r => {
        this.personal = (r ?? []).filter(p => p?.usuario_id != null).map(p => ({
          usuario_id: p.usuario_id, nombre: p.nombre ?? 'Sin nombre', especialidad: p.especialidad ?? null
        }));
        this.refrescar();
      },
      error: () => { this.personal = []; }
    });
  }

  get hoy(): string { return fechaCentro(); }
  fase = (s: SolicitudGestion) => faseAusencia(s, this.hoy);
  rango = (s: SolicitudGestion) => rangoTexto(s.desde, s.hasta, fechaCorta);
  fecha = fechaCorta;
  nombre = nombreSolicitante;
  puedeResolver = puedeResolver;
  puedeConfirmarLicencia = puedeConfirmarLicencia;
  puedeAnular = puedeAnularComoAdmin;

  private refrescar(): void { this.cdr.detectChanges(); }

  // ── Lista ───────────────────────────────────────────────────

  cambiarFiltro(valor: FiltroEstado): void {
    if (valor === this.filtro && !this.errorCarga) return;
    this.filtro = valor;
    this.cargar();
  }

  cargar(): void {
    this.cargando = true;
    this.errorCarga = '';
    const filtroEnPeticion = this.filtro;
    this.http.get<SolicitudGestion[]>(`${API}/ausencias/gestion`, { params: { estado: filtroEnPeticion } }).subscribe({
      next: r => {
        if (filtroEnPeticion !== this.filtro) return; // llegó tarde: el usuario ya cambió de filtro
        this.solicitudes = r ?? [];
        this.cargando = false;
        this.refrescar();
      },
      error: (e: HttpErrorResponse) => {
        if (filtroEnPeticion !== this.filtro) return;
        this.errorCarga = errorLegible(e, 'cargar las solicitudes').mensaje;
        this.cargando = false;
        this.refrescar();
      }
    });
  }

  private terminar(mensaje: string): void {
    this.procesandoId = null;
    this.exito = mensaje;
    this.error = '';
    this.accion = null;
    this.decision = null;
    this.citasDe = null;
    this.motivo = '';
    this.cargar();
  }

  private fallar(e: HttpErrorResponse, accion: string): void {
    this.procesandoId = null;
    this.exito = '';
    this.error = errorLegible(e, accion).mensaje;
    this.refrescar();
  }

  // ── Aprobar ─────────────────────────────────────────────────

  aprobar(s: SolicitudGestion, citas?: 'cancelar' | 'mantener'): void {
    if (this.procesandoId !== null) return;
    this.procesandoId = s.id;
    this.error = '';
    const cuerpo = citas ? { citas_afectadas: citas } : {};
    this.http.post<any>(`${API}/ausencias/${s.id}/aprobar`, cuerpo).subscribe({
      next: r => {
        const canceladas = r?.citas_canceladas ?? 0;
        const sinCancelar = r?.citas_pendientes_sin_cancelar ?? 0;
        let msg = `Ausencia aprobada: ${this.nombre(s)}.`;
        if (canceladas) msg += ` Se cancelaron ${canceladas} cita(s) y se avisó a los estudiantes.`;
        if (sinCancelar) msg += ` Quedan ${sinCancelar} cita(s) pendientes que debes reubicar.`;
        this.terminar(msg);
      },
      error: (e: HttpErrorResponse) => {
        const d = decisionDeCitas(e, s);
        if (d) { this.procesandoId = null; this.decision = d; this.error = ''; this.refrescar(); return; }
        this.fallar(e, 'aprobar la solicitud');
      }
    });
  }

  elegirCitas(opcion: 'cancelar' | 'mantener'): void {
    if (this.decision) this.aprobar(this.decision.solicitud, opcion);
  }

  volverDeDecision(): void { this.decision = null; }

  // ── Rechazar / anular ───────────────────────────────────────

  pedirMotivo(tipo: 'rechazar' | 'anular', solicitud: SolicitudGestion): void {
    this.accion = { tipo, solicitud };
    this.motivo = '';
    this.error = '';
  }

  cancelarAccion(): void { this.accion = null; this.motivo = ''; }

  get puedeConfirmarAccion(): boolean {
    return !!this.accion && this.procesandoId === null && this.motivo.trim().length >= MIN_MOTIVO;
  }

  confirmarAccion(): void {
    if (!this.accion || !this.puedeConfirmarAccion) return;
    const { tipo, solicitud } = this.accion;
    this.procesandoId = solicitud.id;
    this.http.post(`${API}/ausencias/${solicitud.id}/${tipo}`, { motivo: this.motivo.trim() }).subscribe({
      next: () => this.terminar(tipo === 'rechazar'
        ? `Solicitud rechazada: ${this.nombre(solicitud)}.`
        : `Ausencia anulada: ${this.nombre(solicitud)}. Su agenda se reabre desde esa fecha.`),
      error: (e: HttpErrorResponse) => this.fallar(e, tipo === 'rechazar' ? 'rechazar la solicitud' : 'anular la ausencia')
    });
  }

  // ── Licencia ────────────────────────────────────────────────

  confirmarLicencia(s: SolicitudGestion): void {
    if (this.procesandoId !== null) return;
    this.procesandoId = s.id;
    this.http.post(`${API}/ausencias/${s.id}/confirmar`, {}).subscribe({
      next: () => this.terminar(`Licencia confirmada: ${this.nombre(s)}.`),
      error: (e: HttpErrorResponse) => this.fallar(e, 'confirmar la licencia')
    });
  }

  // ── Citas afectadas de una ausencia ya aprobada ─────────────

  verCitas(s: SolicitudGestion): void {
    this.error = '';
    this.http.get<{ citas: CitaAfectada[] }>(`${API}/ausencias/${s.id}/citas-afectadas`).subscribe({
      next: r => { this.citasDe = { solicitud: s, citas: r?.citas ?? [] }; this.refrescar(); },
      error: (e: HttpErrorResponse) => this.fallar(e, 'ver las citas afectadas')
    });
  }

  cerrarCitas(): void { this.citasDe = null; }

  cancelarCitas(): void {
    if (!this.citasDe || this.procesandoId !== null) return;
    const s = this.citasDe.solicitud;
    this.procesandoId = s.id;
    this.http.post<{ citas_canceladas: number }>(`${API}/ausencias/${s.id}/cancelar-citas`, {}).subscribe({
      next: r => this.terminar(`Se cancelaron ${r?.citas_canceladas ?? 0} cita(s) y se avisó a los estudiantes.`),
      error: (e: HttpErrorResponse) => this.fallar(e, 'cancelar las citas')
    });
  }

  // ── Registrar una falta ─────────────────────────────────────

  get problemaFalta(): string {
    const f = this.falta;
    if (f.usuario_id === '') return 'Elige a la persona.';
    if (!f.desde || !f.hasta) return 'Indica desde y hasta cuándo.';
    if (f.hasta < f.desde) return 'La fecha de término no puede ser anterior a la de inicio.';
    return '';
  }
  get puedeRegistrarFalta(): boolean { return !this.registrandoFalta && !this.problemaFalta; }

  alCambiarDesdeFalta(): void {
    if (!this.falta.hasta || this.falta.hasta < this.falta.desde) this.falta.hasta = this.falta.desde;
  }

  registrarFalta(): void {
    if (!this.puedeRegistrarFalta) return;
    this.registrandoFalta = true;
    this.error = '';
    const f = this.falta;
    const cuerpo: Record<string, unknown> = { usuario_id: f.usuario_id, desde: f.desde, hasta: f.hasta };
    if (f.motivo.trim()) cuerpo['motivo'] = f.motivo.trim();
    this.http.post<any>(`${API}/ausencias/faltas`, cuerpo).subscribe({
      next: r => {
        this.registrandoFalta = false;
        this.falta = { usuario_id: '', desde: '', hasta: '', motivo: '' };
        const n = r?.citas_afectadas ?? 0;
        this.terminar('Falta registrada.' + (n ? ` Hay ${n} cita(s) pendientes en esas fechas: puedes cancelarlas desde la solicitud.` : ''));
      },
      error: (e: HttpErrorResponse) => { this.registrandoFalta = false; this.fallar(e, 'registrar la falta'); }
    });
  }

  trackPorId(_: number, s: SolicitudGestion): number { return s.id; }
}
