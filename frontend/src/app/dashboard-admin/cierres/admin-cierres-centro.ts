import { ChangeDetectorRef, Component, OnInit } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { HttpClient, HttpErrorResponse } from '@angular/common/http';
import { environment } from '../../config';
import { errorLegible, rangoTexto } from '../../shared/ausencias/ausencias.utils';
import { fechaCorta } from '../../shared/formato-fecha';
import { fechaCentro } from '../../shared/tiempo-centro';
import {
  CierreCentro, FormularioCierre, MAX_DIAS_CIERRE, TIPOS_CIERRE, diasHabilesEntre, problemaCierre
} from '../ausencias/ausencias-admin.utils';

const API = environment.apiUrl;

const FORMULARIO_VACIO = (): FormularioCierre => ({ desde: '', hasta: '', tipo: '', motivo_publico: '', motivo_interno: '' });

/**
 * Cierre del centro por rango de fechas (feriado, receso o mantención).
 * Cerrar cancela las citas de esos días y envía correos; reabrir avisa de nuevo. Ambas acciones piden
 * confirmación y no se deshacen: las citas canceladas no se restauran.
 * El motivo PÚBLICO viaja en los avisos; el INTERNO solo lo ve la administración.
 */
@Component({
  selector: 'app-admin-cierres-centro',
  standalone: true,
  imports: [CommonModule, FormsModule],
  templateUrl: './admin-cierres-centro.html',
  styleUrls: ['./admin-cierres-centro.css']
})
export class AdminCierresCentroComponent implements OnInit {
  // Getters y no campos: leen la constante al usarla. Copiarla al construir el componente dejaba `undefined`
  // en algunas corridas de la suite completa (el módulo de utilidades aún no estaba inicializado).
  get tipos() { return TIPOS_CIERRE; }
  get maxDias() { return MAX_DIAS_CIERRE; }

  cierres: CierreCentro[] = [];
  cargando = true;
  errorCarga = '';

  form: FormularioCierre = FORMULARIO_VACIO();
  confirmando = false;
  enviando = false;
  error = '';
  exito = '';

  reabriendo: CierreCentro | null = null;
  procesandoReapertura = false;
  errorReapertura = '';

  constructor(private http: HttpClient, private cdr: ChangeDetectorRef) {}

  ngOnInit(): void { this.cargar(); }

  get hoy(): string { return fechaCentro(); }
  fecha = fechaCorta;
  rango = (c: CierreCentro) => rangoTexto(c.desde, c.hasta, fechaCorta);
  etiquetaTipo = (t: string) => this.tipos.find(x => x.valor === t)?.nombre ?? t;

  private refrescar(): void { this.cdr.detectChanges(); }

  cargar(): void {
    this.cargando = true;
    this.errorCarga = '';
    this.http.get<CierreCentro[]>(`${API}/admin/cierres-centro`).subscribe({
      next: r => { this.cierres = r ?? []; this.cargando = false; this.refrescar(); },
      error: (e: HttpErrorResponse) => { this.errorCarga = errorLegible(e, 'cargar los cierres').mensaje; this.cargando = false; this.refrescar(); }
    });
  }

  // ── Crear ───────────────────────────────────────────────────

  get problema(): string { return problemaCierre(this.form, this.hoy); }
  get diasHabiles(): number { return diasHabilesEntre(this.form.desde, this.form.hasta); }
  get sinDiasHabiles(): boolean { return !!this.form.desde && !!this.form.hasta && this.form.hasta >= this.form.desde && this.diasHabiles === 0; }
  get puedeRevisar(): boolean { return !this.enviando && !this.problema && !this.sinDiasHabiles; }

  alCambiarDesde(): void {
    if (!this.form.hasta || this.form.hasta < this.form.desde) this.form.hasta = this.form.desde;
    this.confirmando = false;
  }

  revisar(): void {
    if (!this.puedeRevisar) return;
    this.error = '';
    this.exito = '';
    this.confirmando = true;
  }

  volverAlFormulario(): void { this.confirmando = false; }

  confirmarCierre(): void {
    if (!this.confirmando || !this.puedeRevisar) return;
    this.enviando = true;
    this.error = '';
    const f = this.form;
    const cuerpo: Record<string, unknown> = { desde: f.desde, hasta: f.hasta, tipo: f.tipo, motivo_publico: f.motivo_publico.trim() };
    if (f.motivo_interno.trim()) cuerpo['motivo_interno'] = f.motivo_interno.trim();
    this.http.post<any>(`${API}/admin/cierres-centro`, cuerpo).subscribe({
      next: r => {
        this.enviando = false;
        this.confirmando = false;
        this.form = FORMULARIO_VACIO();
        let msg = `Centro cerrado: ${r?.dias_cerrados ?? 0} día(s) hábil(es).`;
        if (r?.dias_ya_cerrados) msg += ` ${r.dias_ya_cerrados} ya estaban cerrados.`;
        msg += ` Citas canceladas: ${r?.citas_canceladas ?? 0}. Estudiantes avisados: ${r?.estudiantes_avisados ?? 0}. Los correos se envían en segundo plano; revisa el panel de correos si alguno falla.`;
        this.exito = msg;
        this.cargar();
      },
      error: (e: HttpErrorResponse) => {
        this.enviando = false;
        this.confirmando = false;
        this.error = errorLegible(e, 'cerrar el centro').mensaje;
        this.refrescar();
      }
    });
  }

  // ── Reabrir ─────────────────────────────────────────────────

  pedirReapertura(c: CierreCentro): void { this.reabriendo = c; this.errorReapertura = ''; }
  cancelarReapertura(): void { this.reabriendo = null; this.errorReapertura = ''; }

  confirmarReapertura(): void {
    if (!this.reabriendo || this.procesandoReapertura) return;
    const c = this.reabriendo;
    this.procesandoReapertura = true;
    this.errorReapertura = '';
    this.http.post<any>(`${API}/admin/cierres-centro/${c.id}/reabrir`, {}).subscribe({
      next: r => {
        this.procesandoReapertura = false;
        this.reabriendo = null;
        this.error = '';
        this.exito = `Cierre reabierto: ${r?.dias_reabiertos ?? 0} día(s). Estudiantes avisados: ${r?.estudiantes_avisados ?? 0}.`;
        this.cargar();
      },
      error: (e: HttpErrorResponse) => {
        this.procesandoReapertura = false;
        this.errorReapertura = errorLegible(e, 'reabrir el cierre').mensaje;
        this.refrescar();
      }
    });
  }

  trackPorId(_: number, c: CierreCentro): number { return c.id; }
}
