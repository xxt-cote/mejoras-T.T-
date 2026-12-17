import { ChangeDetectorRef, Component, EventEmitter, Input, OnInit, Output } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { HttpClient } from '@angular/common/http';
import { environment } from '../../config';
import { guardarBlob, mensajeErrorDescarga } from '../descarga-archivo';
import { CapacidadesClinicasService } from '../capacidades-clinicas.service';

const API = environment.apiUrl;

export interface DocumentoResumen {
  id: number;
  tipo: string;
  nombre_tipo: string;
  folio: string;
  estado: 'vigente' | 'anulado' | string;
  reemplaza_folio?: string | null;   // si es una reemisión: folio del documento anulado al que reemplaza
}

/**
 * Documentos clínicos emitidos en una atención (receta y justificativo).
 *
 * Lo usan el estudiante (solo descarga) y el profesional (descarga, anulación con
 * motivo y reemisión). El profesional ve «Anular» y «Reemitir» solo si su especialidad
 * (o una excepción propia) se lo permite; el backend lo vuelve a exigir. El PDF se pide con HttpClient —no con un enlace— porque el
 * endpoint exige sesión y el interceptor adjunta el Bearer.
 */
@Component({
  selector: 'app-documentos-cita',
  standalone: true,
  imports: [CommonModule, FormsModule],
  templateUrl: './documentos-cita.html',
  styleUrls: ['./documentos-cita.css']
})
export class DocumentosCitaComponent implements OnInit {

  @Input() documentos: DocumentoResumen[] = [];
  /** El profesional emisor puede anular; el estudiante solo descarga. */
  @Input() modoProfesional = false;
  /** Se emite tras anular, para que el padre recargue sus datos. */
  @Output() cambio = new EventEmitter<void>();
  /** El profesional pide emitir un documento en reemplazo de uno anulado. */
  @Output() reemitir = new EventEmitter<DocumentoResumen>();

  /** Lo que el profesional puede hacer; null mientras carga (no se ofrece nada hasta saberlo). */
  capacidades: Set<string> | null = null;

  descargando: number | null = null;
  anulando: DocumentoResumen | null = null;
  motivo = '';
  enviando = false;
  error = '';

  constructor(private http: HttpClient, private cdr: ChangeDetectorRef, private caps: CapacidadesClinicasService) {}

  ngOnInit(): void {
    if (!this.modoProfesional) return;
    this.caps.propias().subscribe(c => { this.capacidades = c; this.cdr.detectChanges(); });
  }

  puedeAnular(d: DocumentoResumen): boolean {
    return d.estado !== 'anulado' && !!this.capacidades?.has(`anular_${d.tipo}`);
  }

  /** Solo el anulado más reciente de su tipo, y mientras no haya otro vigente del mismo tipo. */
  puedeReemitir(d: DocumentoResumen): boolean {
    if (d.estado !== 'anulado' || !this.capacidades?.has(`reemitir_${d.tipo}`)) return false;
    const mismos = this.documentos.filter(x => x.tipo === d.tipo);
    return !mismos.some(x => x.estado !== 'anulado') && mismos.every(x => x.id <= d.id);
  }

  descargar(d: DocumentoResumen): void {
    if (this.descargando !== null) return;
    this.error = '';
    this.descargando = d.id;
    this.http.get(`${API}/documentos/${d.id}/pdf`, { responseType: 'blob' }).subscribe({
      next: (blob) => {
        guardarBlob(blob, `${d.folio}.pdf`);
        this.descargando = null;
        this.cdr.detectChanges();
      },
      error: (err) => {
        this.error = mensajeErrorDescarga(err?.status);
        this.descargando = null;
        this.cdr.detectChanges();
      }
    });
  }

  pedirAnulacion(d: DocumentoResumen): void {
    this.anulando = d;
    this.motivo = '';
    this.error = '';
  }

  cancelarAnulacion(): void { this.anulando = null; this.motivo = ''; }

  get motivoValido(): boolean { return this.motivo.trim().length >= 3; }

  confirmarAnulacion(): void {
    const d = this.anulando;
    if (!d || !this.motivoValido || this.enviando) return;
    this.enviando = true;
    this.error = '';
    this.http.post(`${API}/documentos/${d.id}/anular`, { motivo: this.motivo.trim() }).subscribe({
      next: () => {
        d.estado = 'anulado';
        this.enviando = false;
        this.anulando = null;
        this.cambio.emit();
        this.cdr.detectChanges();
      },
      error: (err) => {
        this.error = typeof err?.error?.detail === 'string' ? err.error.detail : 'No se pudo anular el documento. Inténtalo de nuevo.';
        this.enviando = false;
        this.cdr.detectChanges();
      }
    });
  }
}
