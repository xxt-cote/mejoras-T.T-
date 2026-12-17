import { ChangeDetectorRef, Component, Input } from '@angular/core';
import { CommonModule } from '@angular/common';
import { HttpClient, HttpErrorResponse } from '@angular/common/http';
import { environment } from '../../config';
import { guardarBlob } from '../descarga-archivo';
import {
  ADJUNTO_ACCEPT, AdjuntoAusencia, problemaArchivo, puedeAdjuntar, tamanoLegible
} from './adjuntos.utils';
import { errorLegible } from './ausencias.utils';

const API = environment.apiUrl;

/**
 * Documentos OPCIONALES de una solicitud de ausencia (respaldo, formulario, comprobante).
 * Nada depende de que existan. El profesional dueño o quien resuelve (con alcance) puede subir,
 * descargar y borrar; «editar» es subir el nuevo y borrar el anterior. El backend decide los permisos.
 * La lista se carga solo al abrir el bloque, para no pedir una por cada solicitud del historial.
 */
@Component({
  selector: 'app-adjuntos-ausencia',
  standalone: true,
  imports: [CommonModule],
  template: `
    <details class="adj" (toggle)="alAbrir($event)">
      <summary>Documentos (opcional)<span *ngIf="cargado && items.length"> · {{ items.length }}</span></summary>

      <p class="adj-aviso" *ngIf="tipo === 'licencia_medica'">
        Una licencia médica puede incluir el diagnóstico. Si puedes, sube solo el comprobante o volante de reposo sin diagnóstico.
      </p>
      <p class="adj-msg" *ngIf="cargando">Cargando…</p>
      <p class="adj-msg adj-error" *ngIf="error" role="alert">{{ error }}</p>
      <p class="adj-msg" *ngIf="cargado && !items.length && !error">Sin documentos. No es obligatorio adjuntar nada.</p>

      <ul class="adj-lista" *ngIf="items.length">
        <li *ngFor="let a of items; trackBy: trackPorId">
          <span class="adj-nombre">{{ a.nombre }}</span>
          <span class="adj-meta">{{ tamano(a.tamano) }}</span>
          <button type="button" class="adj-btn" (click)="descargar(a)" [disabled]="ocupado">Descargar</button>
          <ng-container *ngIf="confirmando !== a.id; else confirma">
            <button type="button" class="adj-btn" (click)="confirmando = a.id" [disabled]="ocupado">Borrar</button>
          </ng-container>
          <ng-template #confirma>
            <button type="button" class="adj-btn adj-peligro" (click)="borrar(a)" [disabled]="ocupado">Sí, borrar</button>
            <button type="button" class="adj-btn" (click)="confirmando = null">Cancelar</button>
          </ng-template>
        </li>
      </ul>

      <label class="adj-subir" *ngIf="admiteSubida && items.length < maxActivos">
        <span>{{ ocupado ? 'Subiendo…' : 'Subir documento (PDF, JPG o PNG, hasta 2 MB)' }}</span>
        <input type="file" [accept]="accept" (change)="subir($event)" [disabled]="ocupado" />
      </label>
      <p class="adj-msg" *ngIf="!admiteSubida">Esta solicitud ya no admite nuevos documentos.</p>
    </details>
  `,
  styles: [`
    .adj { margin-top: 10px; font-size: 13px; }
    .adj summary { cursor: pointer; font-weight: 600; color: var(--prof-text-2, #5c706d); }
    .adj-aviso, .adj-msg { font-size: 12px; margin: 8px 0 0; color: var(--prof-muted, #6f827e); }
    .adj-aviso { background: var(--prof-surface, #edf6f3); border-radius: 8px; padding: 8px 10px; color: var(--prof-text-body, #2f4a45); }
    .adj-error { color: var(--prof-danger, #c0453a); }
    .adj-lista { list-style: none; margin: 8px 0 0; padding: 0; display: flex; flex-direction: column; gap: 6px; }
    .adj-lista li { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
    .adj-nombre { font-weight: 600; word-break: break-word; }
    .adj-meta { color: var(--prof-muted, #6f827e); font-size: 12px; }
    .adj-btn { background: var(--prof-field, #f8faf9); border: 1.5px solid var(--prof-border, #dce5e2); color: var(--prof-text-2, #5c706d); border-radius: 8px; padding: 4px 10px; font-size: 12px; font-weight: 600; cursor: pointer; font-family: inherit; }
    .adj-peligro { background: var(--prof-danger, #c0453a); border-color: var(--prof-danger, #c0453a); color: #fff; }
    .adj-btn:disabled { opacity: .5; cursor: not-allowed; }
    .adj-btn:focus-visible, .adj input:focus-visible { outline: 2px solid var(--prof-primary, #5e857d); outline-offset: 2px; }
    .adj-subir { display: flex; flex-direction: column; gap: 4px; margin-top: 10px; font-weight: 600; color: var(--prof-text-2, #5c706d); }
  `]
})
export class AdjuntosAusenciaComponent {
  @Input({ required: true }) solicitudId!: number;
  @Input() estado = 'pendiente';
  @Input() tipo = '';

  readonly accept = ADJUNTO_ACCEPT;
  readonly maxActivos = 3;
  items: AdjuntoAusencia[] = [];
  cargando = false;
  cargado = false;
  ocupado = false;
  error = '';
  confirmando: number | null = null;

  constructor(private http: HttpClient, private cdr: ChangeDetectorRef) {}

  get admiteSubida(): boolean { return puedeAdjuntar(this.estado); }
  tamano = tamanoLegible;
  trackPorId = (_: number, a: AdjuntoAusencia) => a.id;
  private get base(): string { return `${API}/ausencias/${this.solicitudId}/adjuntos`; }

  alAbrir(ev: Event): void {
    if ((ev.target as HTMLDetailsElement).open && !this.cargado) this.cargar();
  }

  cargar(): void {
    this.cargando = true;
    this.error = '';
    this.http.get<AdjuntoAusencia[]>(this.base).subscribe({
      next: (r) => { this.items = r; this.cargado = true; this.cargando = false; this.cdr.markForCheck(); },
      error: (e: HttpErrorResponse) => { this.error = errorLegible(e, 'cargar los documentos').mensaje; this.cargando = false; this.cdr.markForCheck(); }
    });
  }

  subir(ev: Event): void {
    const input = ev.target as HTMLInputElement;
    const archivo = input.files?.[0];
    if (!archivo) return;
    const problema = problemaArchivo(archivo, this.items.length);
    if (problema) { this.error = problema; input.value = ''; return; }
    this.error = '';
    this.ocupado = true;
    const datos = new FormData();
    datos.append('archivo', archivo, archivo.name);
    this.http.post<AdjuntoAusencia>(this.base, datos).subscribe({
      next: (a) => { this.items = [...this.items, a]; this.ocupado = false; input.value = ''; this.cdr.markForCheck(); },
      error: (e: HttpErrorResponse) => { this.error = errorLegible(e, 'subir el documento').mensaje; this.ocupado = false; input.value = ''; this.cdr.markForCheck(); }
    });
  }

  descargar(a: AdjuntoAusencia): void {
    this.ocupado = true;
    this.error = '';
    this.http.get(`${this.base}/${a.id}`, { responseType: 'blob' }).subscribe({
      next: (blob) => { guardarBlob(blob, a.nombre); this.ocupado = false; this.cdr.markForCheck(); },
      error: (e: HttpErrorResponse) => { this.error = errorLegible(e, 'descargar el documento').mensaje; this.ocupado = false; this.cdr.markForCheck(); }
    });
  }

  borrar(a: AdjuntoAusencia): void {
    this.ocupado = true;
    this.error = '';
    this.http.delete(`${this.base}/${a.id}`).subscribe({
      next: () => { this.items = this.items.filter((x) => x.id !== a.id); this.confirmando = null; this.ocupado = false; this.cdr.markForCheck(); },
      error: (e: HttpErrorResponse) => { this.error = errorLegible(e, 'borrar el documento').mensaje; this.confirmando = null; this.ocupado = false; this.cdr.markForCheck(); }
    });
  }
}
