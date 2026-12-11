import { Component, EventEmitter, Input, OnChanges, Output, SimpleChanges } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { PasswordChecklist, evaluarPassword } from '../password-validation';

/**
 * Modal «Cambiar contraseña» con el mismo diseño y las mismas reglas que el del dashboard de Estudiante
 * (reglas en vivo, ojo para mostrar la clave y un paso de confirmación). Solo valida y pide confirmar: quien
 * lo usa hace el PATCH y vuelve a poner `guardando`/`error`.
 *
 *   <app-cambiar-password-modal *ngIf="abierto" [guardando]="guardando" [error]="error"
 *       (cerrar)="abierto = false" (confirmar)="enviar($event)"></app-cambiar-password-modal>
 */
@Component({
  selector: 'app-cambiar-password-modal',
  standalone: true,
  imports: [CommonModule, FormsModule],
  templateUrl: './cambiar-password-modal.html',
  styleUrl: './cambiar-password-modal.css',
})
export class CambiarPasswordModalComponent implements OnChanges {
  @Input() guardando = false;
  /** Error devuelto por el servidor (por ejemplo, «contraseña actual incorrecta»). */
  @Input() error = '';
  @Output() cerrar = new EventEmitter<void>();
  @Output() confirmar = new EventEmitter<{ actual: string; nueva: string }>();

  actual = '';
  nueva = '';
  confirmacion = '';
  verActual = false;
  verNueva = false;
  verConfirmacion = false;
  errorLocal = '';
  confirmando = false;

  get reglas(): PasswordChecklist { return evaluarPassword(this.nueva); }
  get mensajeError(): string { return this.errorLocal || this.error; }

  ngOnChanges(cambios: SimpleChanges): void {
    // Si el servidor rechaza el cambio, se vuelve al formulario para que se vea el motivo.
    if (cambios['error'] && this.error) this.confirmando = false;
  }

  cerrarModal(): void {
    if (!this.guardando) this.cerrar.emit();
  }

  continuar(): void {
    if (this.guardando) return;
    if (!this.actual) { this.errorLocal = 'Ingresa tu contraseña actual.'; return; }
    if (!this.reglas.valida) { this.errorLocal = 'La nueva contraseña no cumple todos los requisitos de seguridad.'; return; }
    if (this.nueva === this.actual) { this.errorLocal = 'La nueva contraseña debe ser diferente a la contraseña actual.'; return; }
    if (this.nueva !== this.confirmacion) { this.errorLocal = 'Las contraseñas nuevas no coinciden.'; return; }
    this.errorLocal = '';
    this.confirmando = true;
  }

  volver(): void {
    if (!this.guardando) this.confirmando = false;
  }

  enviar(): void {
    if (this.guardando) return;
    this.confirmar.emit({ actual: this.actual, nueva: this.nueva });
  }
}
