import { ChangeDetectorRef, Component, OnInit } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { HttpClient, HttpErrorResponse } from '@angular/common/http';
import { environment } from '../../config';
import { fechaCorta } from '../../shared/formato-fecha';
import { fechaCentro } from '../../shared/tiempo-centro';
import { AdjuntosAusenciaComponent } from '../../shared/ausencias/adjuntos-ausencia';
import {
  Ausencia, ETIQUETA_ESTADO, ETIQUETA_FASE, MIN_FOLIO_LICENCIA, MIN_MOTIVO_ANULACION,
  TIPO_LICENCIA, TIPO_PERMISO_ADMINISTRATIVO, TipoDisponible, errorLegible, faseAusencia,
  puedeAnular, puedeRetirar, rangoTexto, requiereAdministradorParaAnular
} from '../../shared/ausencias/ausencias.utils';

const API = environment.apiUrl;

interface FormularioAusencia {
  tipo: string;
  desde: string;
  hasta: string;
  medio_dia: boolean;
  fecha_del_hecho: string;
  folio_licencia: string;
  motivo: string;
}

const FORMULARIO_VACIO = (): FormularioAusencia => ({
  tipo: '', desde: '', hasta: '', medio_dia: false, fecha_del_hecho: '', folio_licencia: '', motivo: ''
});

/**
 * «Mis ausencias» del profesional: pide vacaciones o permisos, registra una licencia médica y ve el
 * estado de cada una. Las reglas (límites legales, solapamientos, quién resuelve) las decide el
 * backend; aquí solo se guía el formulario y se traducen sus respuestas.
 *
 * Nada se borra: una solicitud pendiente se «retira» y una aprobada que aún no comienza se «anula»
 * (con motivo). Si ya comenzó, solo quien administra el centro puede anularla.
 */
@Component({
  selector: 'app-profesional-ausencias',
  standalone: true,
  imports: [CommonModule, FormsModule, AdjuntosAusenciaComponent],
  templateUrl: './profesional-ausencias.html',
  styleUrls: ['./profesional-ausencias.css']
})
export class ProfesionalAusenciasComponent implements OnInit {
  readonly etiquetaEstado = ETIQUETA_ESTADO;
  readonly etiquetaFase = ETIQUETA_FASE;
  readonly minMotivo = MIN_MOTIVO_ANULACION;

  tipos: TipoDisponible[] = [];
  avisoRegimen: string | null = null;
  ausencias: Ausencia[] = [];
  cargando = true;
  errorCarga = '';

  form: FormularioAusencia = FORMULARIO_VACIO();
  enviando = false;
  errorEnvio = '';
  erroresReglas: string[] = [];
  exito = '';
  avisosExito: string[] = [];

  /** Acción pendiente de confirmación (retirar o anular), con su advertencia visible. */
  accion: { ausencia: Ausencia; tipo: 'retirar' | 'anular' } | null = null;
  motivoAnulacion = '';
  procesandoAccion = false;
  errorAccion = '';

  constructor(private http: HttpClient, private cdr: ChangeDetectorRef) {}

  ngOnInit(): void {
    this.cargar();
  }

  get hoy(): string {
    return fechaCentro();
  }

  fecha = fechaCorta;
  rango = (a: Ausencia) => rangoTexto(a.desde, a.hasta, fechaCorta);
  fase = (a: Ausencia) => faseAusencia(a, this.hoy);
  puedeRetirar = puedeRetirar;
  puedeAnular = (a: Ausencia) => puedeAnular(a, this.hoy);
  soloAdministradorAnula = (a: Ausencia) => requiereAdministradorParaAnular(a, this.hoy);

  // ── Carga ───────────────────────────────────────────────────

  cargar(): void {
    this.cargando = true;
    this.errorCarga = '';
    let pendientes = 2;
    const listo = () => { if (--pendientes === 0) { this.cargando = false; this.cdr.detectChanges(); } };

    this.http.get<{ tipos: TipoDisponible[]; aviso: string | null }>(`${API}/ausencias/tipos`).subscribe({
      next: r => { this.tipos = r.tipos ?? []; this.avisoRegimen = r.aviso ?? null; listo(); },
      error: e => { this.errorCarga = errorLegible(e, 'cargar los tipos de ausencia').mensaje; listo(); }
    });
    this.http.get<Ausencia[]>(`${API}/ausencias/mias`).subscribe({
      next: r => { this.ausencias = r ?? []; listo(); },
      error: e => { this.errorCarga = errorLegible(e, 'cargar tus ausencias').mensaje; listo(); }
    });
  }

  // ── Formulario ──────────────────────────────────────────────

  get tipoElegido(): TipoDisponible | undefined {
    return this.tipos.find(t => t.tipo === this.form.tipo);
  }
  get esLicencia(): boolean { return this.form.tipo === TIPO_LICENCIA; }
  get permiteMedioDia(): boolean { return this.form.tipo === TIPO_PERMISO_ADMINISTRATIVO; }
  get pideFechaDelHecho(): boolean { return !!this.tipoElegido?.desde_el_hecho; }

  alCambiarTipo(): void {
    if (!this.permiteMedioDia) this.form.medio_dia = false;
    if (!this.pideFechaDelHecho) this.form.fecha_del_hecho = '';
    if (!this.esLicencia) this.form.folio_licencia = '';
    this.limpiarMensajes();
  }

  alCambiarMedioDia(): void {
    if (this.form.medio_dia && this.form.desde) this.form.hasta = this.form.desde;
  }

  alCambiarDesde(): void {
    if (this.form.medio_dia || !this.form.hasta || this.form.hasta < this.form.desde) this.form.hasta = this.form.desde;
  }

  /** Mensaje de lo que falta o está mal, o '' si el formulario puede enviarse. */
  get problemaFormulario(): string {
    const f = this.form;
    if (!f.tipo) return 'Elige el tipo de ausencia.';
    if (!f.desde || !f.hasta) return 'Indica desde y hasta cuándo.';
    if (f.hasta < f.desde) return 'La fecha de término no puede ser anterior a la de inicio.';
    if (this.pideFechaDelHecho && !f.fecha_del_hecho) return 'Indica la fecha del hecho que origina el permiso.';
    if (this.esLicencia && f.folio_licencia.trim().length < MIN_FOLIO_LICENCIA) {
      return `Indica el folio de tu licencia (mínimo ${MIN_FOLIO_LICENCIA} caracteres).`;
    }
    return '';
  }
  get puedeEnviar(): boolean { return !this.enviando && !this.problemaFormulario; }

  enviar(): void {
    if (!this.puedeEnviar) return;
    this.limpiarMensajes();
    this.enviando = true;
    const f = this.form;
    const cuerpo: Record<string, unknown> = { tipo: f.tipo, desde: f.desde, hasta: f.hasta };
    if (f.medio_dia) cuerpo['medio_dia'] = true;
    if (f.fecha_del_hecho) cuerpo['fecha_del_hecho'] = f.fecha_del_hecho;
    if (this.esLicencia) cuerpo['folio_licencia'] = f.folio_licencia.trim(); // jamás diagnóstico ni motivo
    else if (f.motivo.trim()) cuerpo['motivo'] = f.motivo.trim();

    this.http.post<Ausencia>(`${API}/ausencias`, cuerpo).subscribe({
      next: r => {
        this.enviando = false;
        this.exito = r.estado === 'aprobada'
          ? 'Licencia registrada. Tu agenda quedó bloqueada en esas fechas.'
          : 'Solicitud enviada. Quedó pendiente de resolución.';
        this.avisosExito = [...(r.advertencias ?? [])];
        if (r.citas_afectadas) {
          this.avisosExito.push(`Tienes ${r.citas_afectadas} cita(s) en esas fechas. Quien administra el centro las gestionará y avisará a los estudiantes.`);
        }
        this.form = FORMULARIO_VACIO();
        this.cargar();
      },
      error: (e: HttpErrorResponse) => {
        this.enviando = false;
        const le = errorLegible(e, 'enviar la solicitud');
        this.errorEnvio = le.mensaje;
        this.erroresReglas = le.errores;
        this.cdr.detectChanges();
      }
    });
  }

  // ── Retirar / anular ────────────────────────────────────────

  pedirConfirmacion(ausencia: Ausencia, tipo: 'retirar' | 'anular'): void {
    this.accion = { ausencia, tipo };
    this.motivoAnulacion = '';
    this.errorAccion = '';
  }

  cancelarAccion(): void {
    this.accion = null;
    this.motivoAnulacion = '';
    this.errorAccion = '';
  }

  get puedeConfirmarAccion(): boolean {
    if (!this.accion || this.procesandoAccion) return false;
    return this.accion.tipo === 'retirar' || this.motivoAnulacion.trim().length >= MIN_MOTIVO_ANULACION;
  }

  confirmarAccion(): void {
    if (!this.accion || !this.puedeConfirmarAccion) return;
    const { ausencia, tipo } = this.accion;
    this.procesandoAccion = true;
    this.errorAccion = '';
    const url = `${API}/ausencias/${ausencia.id}/${tipo}`;
    const cuerpo = tipo === 'anular' ? { motivo: this.motivoAnulacion.trim() } : {};
    this.http.post<Ausencia>(url, cuerpo).subscribe({
      next: () => {
        this.procesandoAccion = false;
        this.exito = tipo === 'retirar'
          ? 'Solicitud retirada.'
          : 'Ausencia anulada. Tu agenda se reabre desde esa fecha.';
        this.avisosExito = [];
        this.cancelarAccion();
        this.cargar();
      },
      error: (e: HttpErrorResponse) => {
        this.procesandoAccion = false;
        this.errorAccion = errorLegible(e, tipo === 'retirar' ? 'retirar la solicitud' : 'anular la ausencia').mensaje;
        this.cdr.detectChanges();
      }
    });
  }

  private limpiarMensajes(): void {
    this.errorEnvio = '';
    this.erroresReglas = [];
    this.exito = '';
    this.avisosExito = [];
  }

  trackPorId(_: number, a: Ausencia): number { return a.id; }
}
