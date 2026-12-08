import { FechaCentroPipe } from '../shared/fecha-centro.pipe';
import { calendarioCentro, fechaCentro, instanteCentro } from '../shared/tiempo-centro';
import { coincideBusqueda, etiquetasUnicas, normalizarTexto } from '../shared/text-normalization';
import { Subscription } from 'rxjs';
import { Component, OnInit, ViewChild, ViewEncapsulation, ChangeDetectorRef } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { Router } from '@angular/router';
import { HttpClient, HttpErrorResponse, HttpParams } from '@angular/common/http';
import { environment } from '../config';
import { obtenerFeriado } from '../shared/feriados-chile';
import { ToastService } from '../shared/toast/toast.service';
import { AuthService } from '../auth.service';
import { Permission } from '../shared/auth/permission.model';
import { AdminCitasComponent } from './citas/admin-citas';
import { AdminProfesionalesComponent } from './profesionales/admin-profesionales';
import { AdminPerfilComponent } from './perfil/admin-perfil';
import { AdminHistorialComponent } from './historial/admin-historial';
import { AdminReportesComponent, ReportesTab, ResumenReportes } from './reportes/admin-reportes';
import { AdminEstudiantesComponent } from './estudiantes/admin-estudiantes';
import { AdminInicioComponent } from './inicio/admin-inicio';
import { SuperadminInicioComponent } from './superadmin-inicio/superadmin-inicio';
import { DestinoInicioInstitucional } from './superadmin-inicio/superadmin-inicio.models';
import {
  NOMBRE_ARCHIVO_ALUMNOS,
  guardarBlob,
  mensajeErrorDescarga,
  nombreArchivoCgr
} from '../shared/descarga-archivo';
import { AdminHorarioComponent, AgendaVista, AgendaMesCelda, AgendaDiaResumen } from './horario/admin-horario';
import { imprimirAgendaAislada } from './horario/agenda-impresion';
import { AdminConfiguracionComponent, ConfigTab } from './configuracion/admin-configuracion';
import { AdminAdministradoresComponent } from './administradores/admin-administradores';
import { AdminAusenciasComponent } from './ausencias/admin-ausencias';
import { AdminCierresCentroComponent } from './cierres/admin-cierres-centro';
import * as XLSX from 'xlsx';
import {
  TablaCgr,
  construirLibroXlsx,
  filasEspecialidadExcel,
  filasHistorialExcel,
  libroAXlsxBlob,
  libroCgrAlumnos,
  libroCgrAtenciones,
  libroResumenReportes,
  agregarHojaAtencionesReportes
} from './reportes/reportes-excel';


interface SlotDisponibilidadBackend {
  hora: string;
  disponible: boolean;
  motivo: string | null;
  overridable_con_sobrecupo: boolean;
  // Horario semanal por bloques APROBADO del profesional (día no
  // trabajado, fuera de sus bloques o colación). Es un bloqueo
  // estricto — no overridable con sobrecupo — y el backend lo
  // devuelve ya calculado: el frontend no reimplementa la regla.
  bloqueado_por_horario_aprobado?: boolean;
}

interface DiaDisponibilidadBackend {
  fecha: string;
  slots: SlotDisponibilidadBackend[];
}

interface RespuestaDisponibilidadRango {
  profesional_id: number;
  fecha_inicio: string;
  fecha_fin: string;
  duracion_min: number;
  dias: DiaDisponibilidadBackend[];
}

const API = environment.apiUrl;

@Component({
  selector: 'app-dashboard-admin',
  standalone: true,
  imports: [FechaCentroPipe, CommonModule, FormsModule, AdminCitasComponent, AdminProfesionalesComponent, AdminPerfilComponent, AdminHistorialComponent, AdminReportesComponent, AdminEstudiantesComponent, AdminInicioComponent, SuperadminInicioComponent, AdminHorarioComponent, AdminConfiguracionComponent, AdminAdministradoresComponent, AdminAusenciasComponent, AdminCierresCentroComponent],
  templateUrl: './dashboard-admin.html',
  styleUrl: './dashboard-admin.css',
  encapsulation: ViewEncapsulation.None
})
export class DashboardAdminComponent implements OnInit {
// Referencia al hijo para cerrar sus modales tras una operación CRUD exitosa
// (el estado de los modales vive en el hijo; el shell sigue ejecutando el HTTP).
@ViewChild(AdminProfesionalesComponent) adminProfesionalesRef?: AdminProfesionalesComponent;
// Referencia al hijo Mi Perfil: el shell la usa (Fase 3.4D) para restablecer
// el estado de edición del hijo tras un guardado exitoso, ya que ese estado
// (adminPerfilEnEdicion, fotoAdminCambiada, contraseñas) ahora vive allí.
@ViewChild(AdminPerfilComponent) adminPerfilRef?: AdminPerfilComponent;

sidebarMovilAbierta = false;

toggleSidebarMovil(): void {
  this.sidebarMovilAbierta = !this.sidebarMovilAbierta;
}
  seccionActiva = 'inicio';
  temaOscuro    = false;

  // mensajeExito / mensajeError quedan como getters/setters por compatibilidad
  // con el resto del código (decenas de lugares hacen "this.mensajeExito = '...'").
  // Al asignarles un valor, disparan automaticamente un toast -- asi no hubo
  // que reescribir cada uno de esos lugares uno por uno.
  private _mensajeExito = '';
  set mensajeExito(valor: string) { this._mensajeExito = valor; if (valor) this.toast.success(valor); }
  get mensajeExito(): string { return this._mensajeExito; }

  private _mensajeError = '';
  set mensajeError(valor: string) { this._mensajeError = valor; if (valor) this.toast.error(valor); }
  get mensajeError(): string { return this._mensajeError; }

  /**
   * Le avisa a AdminCitasComponent que una cita cambió por fuera (cancelar,
   * marcar/quitar urgente). Ese componente ya no recalcula en cada ciclo de
   * detección de cambios por rendimiento, así que necesita una señal
   * explícita — ver ngOnChanges en admin-citas.ts.
   */
  citasVersion = 0;

  /** Los títulos van en la barra superior: ninguna sección dibuja cabecera propia. */
  get seccionConCabeceraPropia(): boolean {
    return false;
  }

  get tituloSeccion(): string {
    const map: Record<string, string> = {
      inicio: 'Panel Administrativo SESAES', horario: 'Agenda / Calendario clínico',
      citas: 'Gestión de Citas', profesional: 'Gestión de Profesionales',
      estudiantes: 'Estudiantes', historial: 'Historial de Atenciones',
      reportes: 'Reportes', configuracion: 'Configuración del Sistema',
      miperfil: 'Mi Perfil', administradores: 'Administradores',
      ausencias: 'Ausencias del personal', cierres: 'Cierres del centro'
    };
    return map[this.seccionActiva] ?? 'SESAES';
  }

  /**
   * Inicio institucional (vista global de SUPERADMIN). Se decide por la
   * COMBINACIÓN de dos permisos reservados de SUPERADMIN que ningún ADMIN
   * puede recibir (roles.gestionar + auditoria.ver), nunca por el rol.
   * Fail-closed: hasPermission() es false hasta que el backend confirma
   * el contexto administrativo efectivo.
   */
  get puedeVerInicioInstitucional(): boolean {
    return this.hasPermission('roles.gestionar') && this.hasPermission('auditoria.ver');
  }

  /**
   * Selector del Inicio. Función pura de dos entradas ya existentes:
   *  · 'pendiente'     mientras el contexto administrativo se está cargando:
   *                    no se monta ni el Inicio ADMIN ni el de SUPERADMIN.
   *  · 'institucional' contexto resuelto y con permisos de SUPERADMIN.
   *  · 'operativa'     contexto resuelto sin esos permisos (ADMIN); también
   *                    si la carga del contexto falló, igual que antes.
   * No altera la lógica de carga ni el comportamiento del Inicio ADMIN.
   */
  get vistaInicio(): 'pendiente' | 'institucional' | 'operativa' {
    if (this.contextoAdministrativoCargando) return 'pendiente';
    return this.puedeVerInicioInstitucional ? 'institucional' : 'operativa';
  }

  // ── Acciones del Inicio institucional (solo SUPERADMIN) ──────────────
  // Reutilizan navegarA()/cambiarTabConfig(): mismo comportamiento y mismos
  // permisos que el sidebar. No se agregó ninguna ruta ni endpoint.
  readonly puedeIrADestinoInicioFn = (destino: DestinoInicioInstitucional): boolean =>
    destino === 'auditoria'
      ? this.puedeVerAuditoria && this.puedeAccederSeccion('configuracion')
      : this.puedeAccederSeccion(destino);

  onNavegarDesdeInicioInstitucional(destino: DestinoInicioInstitucional): void {
    if (!this.puedeIrADestinoInicioFn(destino)) {
      this.toast.error('No tienes permisos para acceder a esta sección.');
      return;
    }

    // La auditoría vive en Configuración › Seguridad.
    if (destino === 'auditoria') {
      this.navegarA('configuracion');
      this.cambiarTabConfig('seguridad');
      return;
    }

    this.navegarA(destino);
  }

  get subtituloSeccion(): string {
    if (this.seccionActiva === 'inicio' && this.puedeVerInicioInstitucional) {
      return 'Resumen general del sistema: estudiantes, profesionales, citas y actividad institucional.';
    }

    const map: Record<string, string> = {
      inicio: 'Gestiona profesionales, horarios y reservas de bienestar estudiantil.',
      horario: 'Visualización de citas, disponibilidad y resumen operativo.',
      citas: 'Revisa, prioriza y cancela las citas agendadas en el centro.',
      profesional: 'Administra el personal médico, psicólogos y especialistas del centro de salud.',
      estudiantes: 'Consulta estudiantes por nombre, RUT o carrera y revisa su ficha.',
      historial: 'Consulta las atenciones que ya ocurrieron y exporta reportes para la CGR.',
      reportes: 'Analiza el funcionamiento del servicio: demanda, cancelaciones y prioridades.',
      configuracion: 'Reglas generales del sistema: citas, horarios, usuarios y seguridad.',
      miperfil: 'Tu información personal y credenciales de acceso.',
      administradores: 'Gestiona las cuentas ADMIN y SUPERADMIN del sistema.'
    };
    return map[this.seccionActiva] ?? '';
  }

  constructor(
    private router: Router,
    private http: HttpClient,
    private cdr: ChangeDetectorRef,
    private toast: ToastService,
    private auth: AuthService
  ) {}

  hasPermission(permission: Permission): boolean {
    return this.auth.hasPermission(permission);
  }

  // ── Identidad real del shell/topbar (SA-1.1) ──────────────────
  // Fuente de verdad: AuthService / datos de sesión (nombre, foto_url,
  // rol). NUNCA ConfiguracionCentro.nombre_admin / foto_admin_url.
  // Desde SA-1.2, Mi Perfil (ver AdminPerfilComponent) también usa
  // Usuario como fuente de identidad (vía GET/PATCH /usuarios/me) y,
  // tras guardar, sincroniza esta misma sesión mediante
  // AuthService.actualizarIdentidadSesion() — por eso ambos quedan
  // consistentes sin exigir logout/login.

  get nombreUsuario(): string {
    return this.auth.getNombre() || 'Administrador/a';
  }

  get fotoUsuarioUrl(): string | null {
    return this.auth.getFotoUrl();
  }

  // Mapeo visual del rol real de la sesión. Nunca infiere el rol desde
  // permisos ni muestra el string técnico "superadmin" tal cual.
  get rolVisual(): string {
    return this.auth.getRol() === 'superadmin' ? 'Superadministrador' : 'Administrador';
  }

  // Iniciales derivadas del nombre real de la sesión.
  get inicialesUsuario(): string {
    const nombre = this.auth.getNombre();
    if (!nombre) return 'AD';

    const palabras = nombre.trim().split(/\s+/).filter(Boolean);
    if (palabras.length === 0) return 'AD';

    const primera = palabras[0][0] ?? '';
    const segunda = palabras.length > 1
      ? (palabras[1][0] ?? '')
      : (palabras[0][1] ?? '');

    const iniciales = (primera + segunda).toUpperCase();
    return iniciales || 'AD';
  }
  get puedeExportarCgr(): boolean {
    return this.hasPermission('reportes.cgr.exportar');
  }

  get puedeConfigGeneral(): boolean {
    return this.hasPermission('configuracion.gestionar');
  }

  get puedeConfigCitas(): boolean {
    return this.hasPermission('configuracion.gestionar');
  }

  get puedeConfigHorarios(): boolean {
    return this.hasPermission('agenda.gestionar');
  }

  get puedeConfigUsuarios(): boolean {
    return this.hasPermission('usuarios.gestionar');
  }

  // Capacidades clínicas por especialidad (receta, justificativo...). Mismo
  // permiso que la configuración global; el backend lo exige igual.
  get puedeConfigCapacidades(): boolean {
    return this.hasPermission('configuracion.gestionar');
  }

  get puedeVerAuditoria(): boolean {
    return this.hasPermission('auditoria.ver');
  }

  puedeAccederSeccion(seccion: string): boolean {
    switch (seccion) {
      case 'inicio':
      case 'miperfil':
        return true;
      case 'horario':
      case 'citas':
        return this.hasPermission('agenda.ver');
      case 'profesional':
        return this.hasPermission('profesionales.ver');
      case 'estudiantes':
        return this.hasPermission('usuarios.ver');
      case 'historial':
      case 'reportes':
        return this.hasPermission('reportes.ver');
      case 'configuracion':
        return (
          this.puedeConfigGeneral ||
          this.puedeConfigHorarios ||
          this.puedeConfigUsuarios ||
          this.puedeConfigCapacidades ||
          this.puedeVerAuditoria
        );
      // SA-4 — Administradores: gobernanza de cuentas ADMIN/SUPERADMIN.
      // Único permiso que abre esta sección; hoy solo SUPERADMIN lo
      // tiene por defecto (ver ROLE_DEFAULT_PERMISSIONS). No hay ruta
      // nueva ni dashboard nuevo: ADMIN y SUPERADMIN siguen compartiendo
      // /dashboard/admin y la diferencia es puramente de permiso.
      case 'administradores':
        return this.hasPermission('roles.gestionar');
      // Ausencias del personal: resolver solicitudes es una capacidad explícita (superadmin o admin
      // con `ausencias.resolver`). El cierre del centro exige agenda.gestionar; el backend además
      // pide alcance institucional y responde 403 con un mensaje claro si no lo tiene.
      case 'ausencias':
        return this.hasPermission('ausencias.resolver');
      case 'cierres':
        return this.hasPermission('agenda.gestionar');
      default:
        return false;
    }
  }

  puedeAccederTabConfig(tab: ConfigTab): boolean {
    switch (tab) {
      case 'general':
      case 'citas':
        return this.hasPermission('configuracion.gestionar');
      case 'horarios':
        return this.hasPermission('agenda.gestionar');
      case 'usuarios':
        return this.hasPermission('usuarios.gestionar');
      case 'capacidades':
        return this.puedeConfigCapacidades;
      case 'seguridad':
        return this.hasPermission('auditoria.ver');
      default:
        return false;
    }
  }

  private asegurarTabConfigPermitida(): void {
    if (this.puedeAccederTabConfig(this.configTabActiva)) return;

    const primeraPermitida: ConfigTab | undefined = (
      ['general', 'citas', 'horarios', 'usuarios', 'capacidades', 'seguridad'] as ConfigTab[]
    ).find(tab => this.puedeAccederTabConfig(tab));

    if (primeraPermitida) this.configTabActiva = primeraPermitida;
  }

  contextoAdministrativoCargando = true;
  contextoAdministrativoListo = false;

  private limpiarDatosVisiblesDeAccesoAnterior(): void {
    // Si cambia el rol/perfil durante una sesion, no dejamos datos
    // privilegiados anteriores visibles mientras llega el nuevo contexto.
    this.estadisticas = {
      reservas_hoy: 0,
      profesionales_activos: 0,
      horas_disponibles: 0,
      urgentes: 0
    };

    this.resumenDia = [];
    this.actividadReciente = [];
    this.proximasCitas = [];
    this.graficoEspecialidad = [];
    this.graficoSemana = [];

    this.profesionales = [];

    this.notificaciones = [];
    this.notifNoLeidas = 0;
    this.notifPanelAbierto = false;

    this.busquedaGlobal = '';
    this.resultadosBusquedaGlobal = {
      profesionales: [],
      estudiantes: []
    };
    this.buscandoGlobal = false;

    this.estudiantesAdmin = [];
    this.estudiantesTotal = 0;
    this.estudiantesCargando = false;
    this.fichaEstudianteSeleccionado = null;
    this.modalPerfilEstudianteAbierto = false;
    this.estudianteFichaIdActual = null;
    this.histEstudianteQ = '';

    this.historialAdmin = [];
    this.estadisticasEstudiante = null;

    // Si el contexto efectivo cambia mientras había una acción de Agenda
    // abierta, cerramos cualquier superficie de mutación antes de volver a
    // evaluar permisos. Así un modal antiguo no sobrevive a una degradación
    // de permisos durante la misma sesión.
    this.modalCitaAbierto = false;
    this.sobrecupoConfirmAbierto = false;
    this.sobrecupoPendiente = null;

    // A.2B.2: cualquier cambio de contexto invalida también la agenda
    // operacional que pudo haberse cargado con permisos/scope anteriores.
    this.citasHorario = [];
    this.invalidarDisponibilidadRango();
  }

  private cargarContextoAdministrativoEfectivo(): void {
    this.contextoAdministrativoCargando = true;
    this.contextoAdministrativoListo = false;

    this.limpiarDatosVisiblesDeAccesoAnterior();

    this.auth.cargarAccesoAdministrativo().subscribe({
      next: () => {
        this.contextoAdministrativoCargando = false;
        this.contextoAdministrativoListo = true;

        // El backend acaba de confirmar rol, perfil, permisos y alcance.
        // Si una degradacion deja la seccion actual fuera de alcance,
        // volvemos a Inicio sin intentar cargarla.
        if (!this.puedeAccederSeccion(this.seccionActiva)) {
          this.seccionActiva = 'inicio';
        }

        if (this.seccionActiva === 'configuracion') {
          this.asegurarTabConfigPermitida();
        }

        // Solo ahora se permiten requests administrativos derivados
        // de permisos.
        this.cargarDatos();
        this.cdr.detectChanges();
      },

      error: () => {
        // AuthService ya borro su snapshot antes de la request y tambien
        // ante error. Por tanto hasPermission() permanece fail-closed.
        this.contextoAdministrativoCargando = false;
        this.contextoAdministrativoListo = false;

        this.mensajeError =
          'No se pudo cargar el acceso administrativo actual.';

        this.cdr.detectChanges();
      }
    });
  }

  ngOnInit(): void {
    const temaGuardado =
      localStorage.getItem('admin_tema_oscuro');

    if (temaGuardado === 'true') {
      this.temaOscuro = true;
    }

    // Esta preparacion no consulta informacion protegida.
    this.generarSemanaActual();

    // SA-10: no ejecutar cargarDatos() antes de conocer el contexto
    // efectivo actual del backend.
    this.cargarContextoAdministrativoEfectivo();
  }

  cargarDatos(): void {
    if (this.hasPermission('reportes.ver')) {
      this.cargarEstadisticas();
      this.cargarGraficoEspecialidad();
      this.cargarGraficoSemana();
      this.cargarHistorial();
    }

    if (this.hasPermission('agenda.ver')) {
      this.cargarProximasCitas();
      this.cargarResumenDia();
      this.cargarDiasCerrados();
    }

    if (this.hasPermission('agenda.gestionar')) {
      this.cargarSolicitudesHorarioAdmin();
    }

    if (this.hasPermission('profesionales.ver')) {
      this.cargarProfesionales();
    } else if (this.hasPermission('agenda.ver')) {
      this.cargarProfesionalesAgenda();
    }

    if (this.hasPermission('usuarios.gestionar')) {
      this.cargarNotificaciones();
    }

    if (this.hasPermission('auditoria.ver')) {
      this.cargarActividadReciente();
    }

    this.cargarConfiguracionCentro();
  }

  onSesionAdministrativaActualizada(): void {
    // actualizarRolSesion() invalida el snapshot anterior en AuthService.
    // Volvemos a consultar backend antes de habilitar cualquier capacidad.
    this.cargarContextoAdministrativoEfectivo();
  }

  navegarA(seccion: string): void {
  if (!this.puedeAccederSeccion(seccion)) {
    this.toast.error('No tienes permisos para acceder a esta sección.');
    return;
  }

  this.seccionActiva = seccion;
  this.mensajeExito  = '';
  this.mensajeError  = '';
  this.notifPanelAbierto = false;
  this.sidebarMovilAbierta = false;
  this.busquedaGlobal = '';
  this.resultadosBusquedaGlobal = { profesionales: [], estudiantes: [] };

  if (seccion === 'configuracion') {
    this.asegurarTabConfigPermitida();
    if (this.puedeConfigGeneral) this.cargarConfiguracionCentro();
    if (this.puedeConfigCitas) this.cargarConfiguracionCitas();
    if (this.puedeConfigHorarios) this.cargarDiasCerrados();
    if (this.puedeVerAuditoria) this.cargarAuditoria();
  }

  if (seccion === 'estudiantes' && this.hasPermission('usuarios.ver')) {
    this.cargarEstudiantes();
  }

  if (seccion === 'reportes' && this.hasPermission('reportes.ver')) {
    this.cargarEstadisticas();
    this.cargarGraficoEspecialidad();
    this.cargarGraficoSemana();
    this.cargarHistorial();
    this.cargarReportesResumen();
  }

  if (seccion === 'miperfil') this.cargarMiPerfil();
}

  // ══════════════════════════════════════
  // BÚSQUEDA GLOBAL (topbar)
  // ══════════════════════════════════════
  busquedaGlobal = '';
  resultadosBusquedaGlobal: { profesionales: any[]; estudiantes: any[] } = { profesionales: [], estudiantes: [] };
  buscandoGlobal = false;

  get hayResultadosBusquedaGlobal(): boolean {
    return this.resultadosBusquedaGlobal.profesionales.length > 0 || this.resultadosBusquedaGlobal.estudiantes.length > 0;
  }

  /** Consulta de estudiantes en curso: se cancela al escribir de nuevo para que una respuesta lenta no pise a la última. */
  private busquedaGlobalSub?: Subscription;

  buscarGlobal(): void {
    this.busquedaGlobalSub?.unsubscribe();
    this.busquedaGlobalSub = undefined;

    const q = this.busquedaGlobal.trim().toLowerCase();
    if (q.length < 2) {
      this.resultadosBusquedaGlobal = { profesionales: [], estudiantes: [] };
      this.buscandoGlobal = false;
      return;
    }
    const profs = this.hasPermission('profesionales.ver')
      ? this.profesionales.filter(p => coincideBusqueda(q, p.nombre, p.especialidad)).slice(0, 5)
      : [];

    this.resultadosBusquedaGlobal = { profesionales: profs, estudiantes: [] };

    if (!this.hasPermission('usuarios.ver')) {
      this.buscandoGlobal = false;
      return;
    }

    this.buscandoGlobal = true;
    this.busquedaGlobalSub = this.http.get<any[]>(`${API}/admin/estudiantes?q=${encodeURIComponent(q)}`).subscribe({
      next: (data) => {
        this.resultadosBusquedaGlobal = { profesionales: profs, estudiantes: (data ?? []).slice(0, 5) };
        this.buscandoGlobal = false;
        this.cdr.detectChanges();
      },
      error: () => { this.buscandoGlobal = false; this.cdr.detectChanges(); }
    });
  }

  irAProfesionalDesdeBusqueda(p: any): void {
    if (!this.hasPermission('profesionales.ver')) return;
    this.busquedaGlobal = '';
    this.resultadosBusquedaGlobal = { profesionales: [], estudiantes: [] };
    this.navegarA('profesional');
    // La búsqueda local de la tabla ahora vive en AdminProfesionalesComponent;
    // se espera al próximo tick para que el *ngIf del hijo ya lo haya creado.
    setTimeout(() => {
      if (this.adminProfesionalesRef) this.adminProfesionalesRef.busquedaProfesional = p.nombre;
    }, 0);
  }

  irAEstudianteDesdeBusqueda(e: any): void {
    if (!this.hasPermission('usuarios.ver')) return;
    this.busquedaGlobal = '';
    this.resultadosBusquedaGlobal = { profesionales: [], estudiantes: [] };
    this.navegarA('estudiantes');
    setTimeout(() => this.verPerfilEstudianteAdmin(e), 0);
  }

  cerrarSesion(): void { this.auth.logout(); this.router.navigate(['/login']); }

  toggleTema(): void {
    this.temaOscuro = !this.temaOscuro;
    localStorage.setItem('admin_tema_oscuro', String(this.temaOscuro));
  }

  minVal(a: number, b: number): number { return Math.min(a, b); }

  formatearFecha(fecha: string): string {
    if (!fecha) return '';
    const [anio, mes, dia] = fecha.split('-').map(Number);
    const meses = ['Enero','Febrero','Marzo','Abril','Mayo','Junio','Julio','Agosto','Septiembre','Octubre','Noviembre','Diciembre'];
    const diasN = ['Domingo','Lunes','Martes','Miércoles','Jueves','Viernes','Sábado'];
    const d = new Date(anio, mes-1, dia);
    return `${diasN[d.getDay()]} ${dia} de ${meses[mes-1]}`;
  }

  private convertirA24h(hora: string): string {
    if (!hora) return '';
    if (!hora.includes('AM') && !hora.includes('PM')) return hora.substring(0,5);
    const [time, period] = hora.trim().split(' ');
    let [h, m] = time.split(':').map(Number);
    if (period === 'PM' && h !== 12) h += 12;
    if (period === 'AM' && h === 12) h = 0;
    return `${String(h).padStart(2,'0')}:${String(m).padStart(2,'0')}`;
  }

  // ══════════════════════════════════════
  // NOTIFICACIONES ADMIN — selección múltiple
  // ══════════════════════════════════════

  notificaciones: any[] = [];
  notifPanelAbierto     = false;
  notifNoLeidas         = 0;

  cargarNotificaciones(): void {
    this.http.get<any[]>(`${API}/admin/notificaciones`).subscribe({
      next: (data) => {
        this.notificaciones = (data ?? []).map(n => ({ ...n, seleccionada: false }));
        this.notifNoLeidas  = this.notificaciones.filter(n => !n.leida).length;
        this.cdr.detectChanges();
      },
      error: () => {}
    });
  }

  toggleNotificaciones(): void { this.notifPanelAbierto = !this.notifPanelAbierto; }

  marcarLeida(n: any): void {
    if (n.leida) return;
    this.http.patch(`${API}/notificaciones/${n.id}/leer`, {}).subscribe({
      next: () => {
        n.leida = true;
        this.notifNoLeidas = Math.max(0, this.notifNoLeidas - 1);
        this.cdr.detectChanges();
      }
    });
  }

  marcarTodasLeidas(): void {
    const usuarioId = this.auth.getUsuarioId();
    if (usuarioId === null) return;

    this.http.patch(`${API}/notificaciones/leer-todas/${usuarioId}`, {}).subscribe({
      next: () => {
        this.notificaciones.forEach(n => n.leida = true);
        this.notifNoLeidas = 0;
        this.cdr.detectChanges();
      }
    });
  }

  get notifSeleccionadas(): any[] { return this.notificaciones.filter(n => n.seleccionada); }
  get hayNotifSeleccionadas(): boolean { return this.notifSeleccionadas.length > 0; }
  get todasNotifSeleccionadas(): boolean {
    return this.notificaciones.length > 0 && this.notificaciones.every(n => n.seleccionada);
  }

  toggleSeleccionarTodasNotif(): void {
    const nuevoValor = !this.todasNotifSeleccionadas;
    this.notificaciones.forEach(n => n.seleccionada = nuevoValor);
  }

  marcarSeleccionadasLeidas(): void {
    const seleccionadas = this.notifSeleccionadas.filter(n => !n.leida);
    if (!seleccionadas.length) return;
    seleccionadas.forEach(n => {
      this.http.patch(`${API}/notificaciones/${n.id}/leer`, {}).subscribe({
        next: () => {
          n.leida = true;
          n.seleccionada = false;
          this.notifNoLeidas = Math.max(0, this.notifNoLeidas - 1);
          this.cdr.detectChanges();
        }
      });
    });
  }

  eliminarNotificacion(n: any): void {
    this.http.delete(`${API}/notificaciones/${n.id}`).subscribe({
      next: () => {
        this.notificaciones = this.notificaciones.filter(x => x.id !== n.id);
        this.cdr.detectChanges();
      }
    });
  }

  eliminarNotifSeleccionadas(): void {
    const seleccionadas = this.notifSeleccionadas;
    if (!seleccionadas.length) return;
    if (!confirm(`¿Eliminar ${seleccionadas.length} notificación(es) seleccionada(s)?`)) return;
    seleccionadas.forEach(n => {
      this.http.delete(`${API}/notificaciones/${n.id}`).subscribe({
        next: () => {
          if (!n.leida) this.notifNoLeidas = Math.max(0, this.notifNoLeidas - 1);
          this.notificaciones = this.notificaciones.filter(x => x.id !== n.id);
          this.cdr.detectChanges();
        },
        error: (err) => { this.mensajeError = err?.error?.detail || 'No se pudo eliminar una de las notificaciones.'; setTimeout(() => this.mensajeError = '', 3000); }
      });
    });
  }

  // ══════════════════════════════════════
  // ESTADÍSTICAS
  // ══════════════════════════════════════

  estadisticas = { reservas_hoy: 0, profesionales_activos: 0, horas_disponibles: 0, urgentes: 0 };

  cargarEstadisticas(): void {
    this.http.get<any>(`${API}/admin/estadisticas`).subscribe({
      next: (data) => {
        this.estadisticas = data;
        this.cdr.detectChanges();
      },
      error: () => {}
    });
  }

  // ══════════════════════════════════════
  // DISPONIBILIDAD HOY
  // ══════════════════════════════════════

  resumenDia: any[] = [];
  actualizandoDisponibilidad = false;

  cargarResumenDia(): void {
    if (!this.hasPermission('agenda.ver')) {
      this.resumenDia = [];
      this.actualizandoDisponibilidad = false;
      return;
    }
    this.actualizandoDisponibilidad = true;
    this.http.get<any[]>(`${API}/admin/resumen-dia`).subscribe({
      next: (data) => {
        this.resumenDia = data ?? [];
        this.actualizandoDisponibilidad = false;
        this.cdr.detectChanges();
      },
      error: () => {
        this.actualizandoDisponibilidad = false;
        this.cdr.detectChanges();
      }
    });
  }


  // ══════════════════════════════════════
  // ACTIVIDAD RECIENTE
  // ══════════════════════════════════════

  actividadReciente: any[] = [];

  cargarActividadReciente(): void {
    if (!this.hasPermission('auditoria.ver')) {
      this.actividadReciente = [];
      return;
    }

    this.http.get<any[]>(`${API}/admin/auditoria`).subscribe({
      next: (data) => {
        this.actividadReciente = (data ?? []).slice(0,5).map(a => ({
          mensaje: a.accion + (a.detalle ? ': ' + a.detalle : ''),
          tiempo:  this.tiempoRelativo(a.fecha),
          tipo:    this.tipoAuditoria(a.accion)
        }));
        this.cdr.detectChanges();
      },
      error: () => { this.actividadReciente = []; }
    });
  }

  private tiempoRelativo(fechaStr: string): string {
    if (!fechaStr) return '';
    const diff = Date.now() - instanteCentro(fechaStr).getTime();
    const min  = Math.floor(diff / 60000);
    if (min < 1)  return 'Hace un momento';
    if (min < 60) return `Hace ${min} min`;
    const h = Math.floor(min / 60);
    if (h < 24)  return `Hace ${h} h`;
    return `Hace ${Math.floor(h/24)} días`;
  }

  private tipoAuditoria(accion: string): string {
    if (!accion) return 'info';
    const a = accion.toLowerCase();
    if (a.includes('cancel')) return 'cancelacion';
    if (a.includes('complet')) return 'completada';
    return 'info';
  }

  // ══════════════════════════════════════
  // PRÓXIMAS CITAS
  // ══════════════════════════════════════

  proximasCitas: any[] = [];

  cargarProximasCitas(): void {
    if (!this.hasPermission('agenda.ver')) {
      this.proximasCitas = [];
      return;
    }
    this.http.get<any[]>(`${API}/admin/proximas-citas`).subscribe({
      next: (data) => {
        this.proximasCitas = data ?? [];
        this.cdr.detectChanges();
      },
      error: () => {}
    });
  }

  marcarInasistencia(cita: any): void {
    if (!this.hasPermission('agenda.gestionar')) return;
    if (!confirm(`¿Marcar inasistencia del estudiante ${cita.estudiante}?`)) return;
    this.http.patch(`${API}/admin/citas/${cita.id}/cancelar`, { motivo: 'inasistencia' }).subscribe({
      next: () => {
        this.proximasCitas = this.proximasCitas.filter(c => c.id !== cita.id);
        const citaH = this.citasHorario.find(c => c.id === cita.id);
        if (citaH) citaH.estado = 'inasistencia';
        // La inasistencia libera el slot igual que una cancelación: se
        // recarga la agenda para que la celda no conserve el estado de
        // disponibilidad calculado cuando la cita todavía ocupaba la hora.
        this.cargarHorarioProfesional();
        this.mensajeExito = 'Inasistencia registrada.';
        setTimeout(() => this.mensajeExito = '', 3000);
        this.cdr.detectChanges();
      },
      error: () => { this.mensajeError = 'Error al registrar inasistencia.'; setTimeout(() => this.mensajeError = '', 3000); }
    });
  }

  cancelarCitaAdmin(cita: any): void {
    if (!this.hasPermission('agenda.gestionar')) return;
    if (!confirm(`¿Cancelar la cita de ${cita.estudiante}?`)) return;
    this.http.patch(`${API}/admin/citas/${cita.id}/cancelar`, { motivo: 'Cancelada por administrador' }).subscribe({
      next: () => {
        this.proximasCitas = this.proximasCitas.filter(c => c.id !== cita.id);
        // Se refleja en el mismo objeto recibido (no se reemplaza) para que
        // AdminCitasComponent, que sigue apuntando a esta misma referencia,
        // recalcule KPIs/pestañas/fila sin necesidad de recargar el listado.
        cita.estado = 'cancelada';
        // Se actualiza el estado en el mismo lugar (no se elimina), para que el panel
        // de Horario siga mostrando la cita con su estado real en vez de hacerla desaparecer.
        const citaH = this.citasHorario.find(c => c.id === cita.id);
        if (citaH) citaH.estado = 'cancelada';

        // Un sobrecupo cancelado deja de existir como reserva. La grilla
        // no puede quedarse con la disponibilidad que se calculó mientras
        // el sobrecupo ocupaba la hora: esa celda conservaría el aspecto
        // de bloque ocupado aunque ya no tenga ninguna cita (bloque
        // fantasma). Se vuelve a consultar citas + disponibilidad, la
        // misma fuente de verdad que se usa al crear una cita, para que
        // el slot recupere su estado real (disponible, colación o fuera
        // de horario) o deje de existir si la hora ya no está en la
        // grilla.
        this.cargarHorarioProfesional();

        this.mensajeExito = 'Cita cancelada. El estudiante fue notificado.';
        setTimeout(() => this.mensajeExito = '', 3000);
        // AdminCitasComponent ya no recalcula en cada ciclo de detección de
        // cambios (por rendimiento con miles de citas); este contador es la
        // única señal que le indica "una cita cambió por fuera, recalcula".
        this.citasVersion++;
        this.cdr.detectChanges();
      },
      error: () => { this.mensajeError = 'Error al cancelar cita.'; setTimeout(() => this.mensajeError = '', 3000); }
    });
  }

  // ══════════════════════════════════════
  // GRÁFICOS
  // El shell conserva datos/HTTP/exportación porque graficoEspecialidad
  // también alimenta Reportes. La renderización Chart.js vive en Inicio.
  // ══════════════════════════════════════

  graficoEspecialidad: any[] = [];
  graficoSemana: any[] = [];
  filtroGraficoMes = '';
  filtroGraficoAnio = calendarioCentro().getFullYear();
  filtroGraficoCarrera = '';

  cargarGraficoEspecialidad(): void {
    let url = `${API}/admin/graficos/especialidad?anio=${this.filtroGraficoAnio}`;
    if (this.filtroGraficoMes) {
      url += `&mes=${this.filtroGraficoMes}`;
    }
    if (this.filtroGraficoCarrera) {
      url += `&carrera=${encodeURIComponent(this.filtroGraficoCarrera)}`;
    }

    this.http.get<any[]>(url).subscribe({
      next: (data) => {
        this.graficoEspecialidad = data ?? [];
        this.cdr.detectChanges();
      },
      error: () => {}
    });
  }

  cargarGraficoSemana(): void {
    this.http.get<any[]>(`${API}/admin/graficos/semana`).subscribe({
      next: (data) => {
        this.graficoSemana = data ?? [];
        this.cdr.detectChanges();
      },
      error: () => {}
    });
  }

  exportarEspecialidadExcel(): void {
    this.exportarComoXlsx(
      filasEspecialidadExcel(this.graficoEspecialidad),
      'citas_por_especialidad',
      'Citas por especialidad'
    );
  }

  exportarSemanaExcel(): void {
    this.exportarComoXlsx(
      this.graficoSemana.map(d => ({
        Día: d.dia,
        Fecha: d.fecha,
        Cantidad: d.cantidad
      })),
      'citas_por_semana',
      'Citas por semana'
    );
  }
  // ══════════════════════════════════════
  // EXPORTACIÓN CGR
  // ══════════════════════════════════════

  // Exportaciones CGR (B2): el backend entrega los DATOS (mismas reglas de
  // siempre) en JSON; el .xlsx se arma aquí con reportes-excel. Se piden con
  // HttpClient (Bearer + manejo de 401 vía auth.interceptor) y se guardan
  // desde un Blob. NO usar window.open(): no puede enviar Authorization y el
  // backend respondería 401.
  exportarCGR2025(): void {
    this.descargarCgr(2025);
  }

  exportarCGR2026(): void {
    this.descargarCgr(2026, '2026-05-31');
  }

  // Selector de año dinámico para CGR (reemplaza los botones fijos 2025/2026)
  cgrAnio     = calendarioCentro().getFullYear();
  cgrFechaFin = '';

  get cgrAniosDisponibles(): number[] {
    const actual = calendarioCentro().getFullYear();
    const anios: number[] = [];
    for (let a = actual + 1; a >= actual - 3; a--) anios.push(a);
    return anios;
  }

  exportarCGR(): void {
    this.descargarCgr(this.cgrAnio, this.cgrFechaFin);
  }

  exportarListadoAlumnos(): void {
    if (!this.puedeExportarCgr) return;

    this.http.get<TablaCgr>(`${API}/admin/exportar/alumnos/datos`).subscribe({
      next: tabla => this.guardarLibroCgr(() => libroCgrAlumnos(tabla), NOMBRE_ARCHIVO_ALUMNOS),
      error: (err: HttpErrorResponse) => this.manejarErrorDescargaCgr(err)
    });
  }

  private descargarCgr(anio: number | string, fechaFin?: string | null): void {
    if (!this.puedeExportarCgr) return;

    const params: Record<string, string | number> = { anio };
    if (fechaFin) params['fecha_fin'] = fechaFin;

    this.http.get<TablaCgr>(`${API}/admin/exportar/cgr/datos`, { params }).subscribe({
      next: tabla => this.guardarLibroCgr(() => libroCgrAtenciones(tabla), nombreArchivoCgr(anio, fechaFin)),
      error: (err: HttpErrorResponse) => this.manejarErrorDescargaCgr(err)
    });
  }

  private guardarLibroCgr(construir: () => XLSX.WorkBook, nombreArchivo: string): void {
    let archivo: Blob;
    try {
      archivo = libroAXlsxBlob(construir());
    } catch {
      // Respuesta con columnas/filas distintas al contrato: no se entrega un
      // archivo que pueda tener datos corridos.
      this.toast.error('La exportación recibió un formato inesperado. No se generó el archivo.');
      return;
    }
    guardarBlob(archivo, nombreArchivo);
  }

  private manejarErrorDescargaCgr(err: HttpErrorResponse): void {
    // 401: auth.interceptor ya cerró la sesión y redirigió al login; no se
    // duplica el aviso.
    if (err.status === 401) return;
    this.toast.error(mensajeErrorDescarga(err.status));
  }

  // ══════════════════════════════════════
  // HORARIO
  // ══════════════════════════════════════
  readonly horarioBloqueEstadoFn = (fecha: string, hora: string): string =>
    this.getBloqueEstado(fecha, hora);

  readonly horarioBloqueInfoFn = (fecha: string, hora: string): string =>
    this.getBloqueInfo(fecha, hora);

  // A.4.7A.1 — la grilla ahora consume esto en vez de horarioBloqueInfoFn
  // para poder renderizar más de una cita por celda.
  readonly horarioBloqueCitasFn = (fecha: string, hora: string): any[] =>
    this.getBloqueCitas(fecha, hora);

  // A.4.7A — affordance visual: el dominio sigue diciendo 'ocupado'
  // (getBloqueEstado no cambia), esta función solo informa si ADEMÁS
  // existe la posibilidad de un sobrecupo real sobre ese slot ocupado.
  readonly horarioBloqueSobrecupoDisponibleFn = (fecha: string, hora: string): boolean =>
    this.puedeSolicitarSobrecupo(fecha, hora);

  readonly horarioFormatearFechaFn = (fecha: string): string =>
    this.formatearFecha(fecha);

  readonly horarioEsFeriadoFn = (fecha: string | undefined): boolean =>
    this.esFeriado(fecha);

  readonly horarioNombreFeriadoFn = (fecha: string | undefined): string =>
    this.nombreFeriado(fecha);

  semanaActual:    any[]         = [];
  diaSeleccionado: string | null = null;
  filtroProfesionalId            = '';
  filtroEspecialidad             = '';
  semanaLabel                    = '';

  // ── Vista temporal de la agenda (Día / Semana / Mes) ──
  // Semana es la vista original y sigue siendo la predeterminada: su
  // estado (semanaActual, semanaLabel) no cambia. Día y Mes agregan el
  // suyo propio y todas consultan la disponibilidad real de backend con
  // el mismo endpoint de rango (una request por selección, nunca una por
  // celda).
  vistaAgenda: AgendaVista = 'semana';

  // Vista Día
  diaAgenda: any = null;
  private fechaDiaAgenda = '';
  private diaLabel = '';

  // Vista Mes
  mesCeldas: AgendaMesCelda[] = [];
  private mesInicioAgenda = '';
  private mesFinAgenda = '';
  private mesLabel = '';

  get periodoLabel(): string {
    if (this.vistaAgenda === 'dia') return this.diaLabel;
    if (this.vistaAgenda === 'mes') return this.mesLabel;
    return this.semanaLabel;
  }

  readonly horarioDiaResumenFn = (fecha: string): AgendaDiaResumen =>
    this.getResumenDia(fecha);
  modalCitaAbierto               = false;

  // Horario institucional de atención del centro, por día de la semana
  // (0 = lunes … 4 = viernes). Es el mismo rango que valida backend en
  // app/reglas_horario.py y que ya muestra la agenda del Profesional de
  // Salud: lunes a jueves 09:00–17:30 y viernes 09:00–16:30; sábado y
  // domingo no tienen atención. Antes la grilla estaba fija a 08:00–18:00,
  // un rango que ya no corresponde a la atención real del centro.
  private readonly HORARIO_INSTITUCIONAL: Record<number, [string, string]> = {
    0: ['09:00', '17:30'],
    1: ['09:00', '17:30'],
    2: ['09:00', '17:30'],
    3: ['09:00', '17:30'],
    4: ['09:00', '16:30']
  };

  // La grilla es UNA sola para toda la semana, así que abarca desde la
  // apertura más temprana hasta el cierre más tardío del horario
  // institucional. Los tramos que en un día puntual quedan fuera de su
  // jornada (p. ej. el viernes después de las 16:30) los informa backend
  // como 'fuera_de_jornada' y se pintan en gris; el admin puede forzar
  // ahí una cita igual, que queda marcada como sobrecupo.
  // La grilla de la agenda administrativa DEBE ser la misma grilla que
  // backend evalúa, o los horarios no coinciden y ningún bloque encuentra
  // su slot (todo queda 'sin-datos'). Backend construye sus candidatos con
  // generar_bloques_jornada(): desde HORA_INICIO_CENTRO (08:00) en pasos de
  // la duración del profesional (45 min por defecto). Por eso la grilla no
  // puede empezar en 09:00 con pasos de 60: con duración 45 las dos series
  // nunca se tocan (09:00/09:45/... vs 08:00/08:45/09:30/...).
  private static readonly HORA_APERTURA_GRILLA_BACKEND_MIN = 8 * 60; // 08:00
  private static readonly DURACION_MIN_POR_DEFECTO_BACKEND = 45;

  // Duración que backend reportó para el rango cargado (null antes de la
  // primera respuesta). Es la que manda: puede diferir de la del objeto
  // Profesional si el registro cambió entre ambas lecturas.
  private duracionDisponibilidadBackend: number | null = null;
  // Horas reales que devolvió backend en el rango. Si están, son la grilla
  // (así nunca se evalúa una hora que backend no haya listado).
  private horasDisponibilidadBackend: string[] = [];

  get horasGrilla(): string[] {
    const rangos = Object.values(this.HORARIO_INSTITUCIONAL);
    const aperturaInstitucional = Math.min(...rangos.map(([inicio]) => this.minutosDeHora(inicio)));
    const cierreInstitucional = Math.max(...rangos.map(([, fin]) => this.minutosDeHora(fin)));
    const dentroDelHorario = (hora: string): boolean => {
      const m = this.minutosDeHora(hora);
      return m >= aperturaInstitucional && m < cierreInstitucional;
    };

    // 1) Las horas que backend ya listó, acotadas al horario institucional.
    const desdeBackend = this.horasDisponibilidadBackend.filter(dentroDelHorario);
    if (desdeBackend.length > 0) return desdeBackend;

    // 2) Antes de la primera respuesta: misma serie que backend, avanzando
    //    desde su apertura hasta la primera hora dentro del horario
    //    institucional, para que las horas coincidan cuando lleguen.
    const prof = this.profesionales.find(p => String(p.id) === String(this.filtroProfesionalId));
    const duracionProfesional = Number(prof?.duracion_min);
    const duracion = this.duracionDisponibilidadBackend
      ?? (Number.isInteger(duracionProfesional) && duracionProfesional > 0
        ? duracionProfesional
        : DashboardAdminComponent.DURACION_MIN_POR_DEFECTO_BACKEND);

    const horas: string[] = [];
    let minutos = DashboardAdminComponent.HORA_APERTURA_GRILLA_BACKEND_MIN;
    while (minutos < aperturaInstitucional) minutos += duracion;
    while (minutos < cierreInstitucional) {
      const h = Math.floor(minutos / 60).toString().padStart(2,'0');
      const m = (minutos % 60).toString().padStart(2,'0');
      horas.push(`${h}:${m}`);
      minutos += duracion;
    }
    return horas;
  }

  private minutosDeHora(hora: string): number {
    const [h, m] = String(hora ?? '').split(':').map(Number);
    return (Number.isFinite(h) ? h : 0) * 60 + (Number.isFinite(m) ? m : 0);
  }

  // Profesional actualmente seleccionado en el filtro de Horario
  get profesionalActual(): any {
    return this.profesionales.find(p => String(p.id) === String(this.filtroProfesionalId)) ?? null;
  }

  // Si el profesional no está activo (licencia/inasistencia), su agenda entera se muestra bloqueada
  get profesionalActualBloqueado(): boolean {
    const p = this.profesionalActual;
    return !!p && p.estado && p.estado !== 'activo';
  }

  get citasHorarioAgenda(): any[] {
    return this.citasHorario;
  }

  private citasHorario: any[] = [];

  // A.2B.2 — disponibilidad de Semana. El backend es la única fuente de
  // verdad para decidir si un slot sin cita está disponible o bloqueado.
  // Se indexa por fecha+hora para lookup O(1) desde la grilla.
  private disponibilidadPorFecha: Record<string, Record<string, SlotDisponibilidadBackend>> = {};
  disponibilidadCargando = false;
  disponibilidadError = false;
  private disponibilidadRequestId = 0;

  busquedaEstudiante          = '';
  resultadosEstudiante: any[] = [];
  estudianteSeleccionado: any = null;
  buscandoEstudiante          = false;

  get profesionalesFiltrados(): any[] {
    return this.filtroEspecialidad
      ? this.profesionales.filter(p => normalizarTexto(p.especialidad) === normalizarTexto(this.filtroEspecialidad))
      : this.profesionales;
  }

  filtrarProfesionales(): void {
    this.filtroProfesionalId = '';
    this.diaSeleccionado = null;
    this.citasHorario = [];
    this.invalidarDisponibilidadRango();
  }

  private invalidarDisponibilidadRango(): number {
    this.disponibilidadRequestId += 1;
    this.disponibilidadPorFecha = {};
    // La grilla vuelve a depender del profesional seleccionado hasta que
    // llegue la próxima respuesta (ver horasGrilla).
    this.duracionDisponibilidadBackend = null;
    this.horasDisponibilidadBackend = [];
    this.disponibilidadCargando = false;
    this.disponibilidadError = false;
    return this.disponibilidadRequestId;
  }

  // Horas de la grilla tal como las listó backend, sin duplicados y en el
  // orden en que vinieron (es la primera lectura con slots: la grilla de
  // backend es la misma para todos los días del rango).
  private extraerHorasDisponibilidad(respuesta: RespuestaDisponibilidadRango): string[] {
    for (const dia of respuesta.dias ?? []) {
      const slots = Array.isArray(dia?.slots) ? dia.slots : [];
      const horas = slots
        .map(slot => String(slot?.hora ?? '').substring(0, 5))
        .filter(hora => /^\d{2}:\d{2}$/.test(hora));
      if (horas.length > 0) return Array.from(new Set(horas));
    }
    return [];
  }

  private indexarDisponibilidadRango(
    respuesta: RespuestaDisponibilidadRango
  ): Record<string, Record<string, SlotDisponibilidadBackend>> {
    const mapa: Record<string, Record<string, SlotDisponibilidadBackend>> = {};

    for (const dia of respuesta.dias ?? []) {
      const fecha = String(dia?.fecha ?? '');
      if (!fecha || !Array.isArray(dia?.slots)) continue;

      const slots: Record<string, SlotDisponibilidadBackend> = {};
      for (const slot of dia.slots) {
        const hora = String(slot?.hora ?? '').substring(0, 5);
        if (!hora) continue;
        slots[hora] = slot;
      }
      mapa[fecha] = slots;
    }

    return mapa;
  }

  private respuestaDisponibilidadCorresponde(
    respuesta: RespuestaDisponibilidadRango | null | undefined,
    profesionalId: number,
    fechaInicio: string,
    fechaFin: string
  ): respuesta is RespuestaDisponibilidadRango {
    return !!respuesta
      && Number(respuesta.profesional_id) === profesionalId
      && respuesta.fecha_inicio === fechaInicio
      && respuesta.fecha_fin === fechaFin
      && Array.isArray(respuesta.dias);
  }

  cargarHorarioProfesional(): void {
    const seleccionado = this.profesionales.find(p => Number(p.id) === Number(this.filtroProfesionalId));
    if (seleccionado) {
      this.filtroEspecialidad = this.especialidades.find(e => normalizarTexto(e) === normalizarTexto(seleccionado.especialidad)) || seleccionado.especialidad;
    }
    const requestId = this.invalidarDisponibilidadRango();
    this.citasHorario = [];

    if (!this.hasPermission('agenda.ver')) return;

    const profesionalId = Number(this.filtroProfesionalId);
    const { inicio: fechaInicio, fin: fechaFin } = this.rangoAgendaVisible();

    if (!Number.isInteger(profesionalId) || profesionalId <= 0 || !fechaInicio || !fechaFin) return;

    // Citas reales y disponibilidad se consultan una vez por selección/rango.
    // El mismo token evita que respuestas de un profesional/semana anterior
    // vuelvan a pintar la grilla después de una navegación rápida.
    this.http.get<any[]>(`${API}/agenda/profesional/${profesionalId}/citas`).subscribe({
      next: (data) => {
        if (requestId !== this.disponibilidadRequestId) return;
        this.citasHorario = data ?? [];
        this.cdr.detectChanges();
      },
      error: () => {
        if (requestId !== this.disponibilidadRequestId) return;
        this.citasHorario = [];
        this.cdr.detectChanges();
      }
    });

    this.disponibilidadCargando = true;
    const url = `${API}/agenda/profesional/${profesionalId}/disponibilidad`
      + `?fecha_inicio=${encodeURIComponent(fechaInicio)}`
      + `&fecha_fin=${encodeURIComponent(fechaFin)}`;

    this.http.get<RespuestaDisponibilidadRango>(url).subscribe({
      next: (respuesta) => {
        if (requestId !== this.disponibilidadRequestId) return;

        if (!this.respuestaDisponibilidadCorresponde(
          respuesta,
          profesionalId,
          fechaInicio,
          fechaFin
        )) {
          this.disponibilidadPorFecha = {};
          this.disponibilidadCargando = false;
          this.disponibilidadError = true;
          this.cdr.detectChanges();
          return;
        }

        this.disponibilidadPorFecha = this.indexarDisponibilidadRango(respuesta);
        // La grilla visible pasa a ser la que backend realmente evaluó.
        this.duracionDisponibilidadBackend = Number(respuesta.duracion_min) > 0
          ? Number(respuesta.duracion_min)
          : null;
        this.horasDisponibilidadBackend = this.extraerHorasDisponibilidad(respuesta);
        this.disponibilidadCargando = false;
        this.disponibilidadError = false;
        this.cdr.detectChanges();
      },
      error: () => {
        if (requestId !== this.disponibilidadRequestId) return;
        this.disponibilidadPorFecha = {};
        this.disponibilidadCargando = false;
        this.disponibilidadError = true;
        this.cdr.detectChanges();
      }
    });
  }

  generarSemanaActual(): void {
    const hoy = calendarioCentro();
    const lunes = new Date(hoy);
    lunes.setDate(hoy.getDate() - ((hoy.getDay() + 6) % 7));
    this.buildSemana(lunes);
  }

  private buildSemana(lunes: Date): void {
    const nombres = ['Lun','Mar','Mié','Jue','Vie','Sáb','Dom'];
    const hoyStr  = this.toDateStr(calendarioCentro());
    this.semanaActual = Array.from({ length: 7 }, (_, i) => {
      const d = new Date(lunes); d.setDate(lunes.getDate() + i);
      const f = this.toDateStr(d);
      return { nombre: nombres[i], num: d.getDate(), fecha: f, esHoy: f === hoyStr };
    });

    // Corrección A.2B v2, punto 1: si el día previamente seleccionado ya no
    // pertenece a la semana recién construida (navegación de semana), se
    // limpia — de lo contrario el panel contextual seguía mostrando un día
    // de la semana anterior aunque ya no fuera visible en la grilla.
    if (this.diaSeleccionado && !this.semanaActual.some(d => d.fecha === this.diaSeleccionado)) {
      this.diaSeleccionado = null;
    }

    const mesesN = ['Enero','Febrero','Marzo','Abril','Mayo','Junio','Julio','Agosto','Septiembre','Octubre','Noviembre','Diciembre'];
    // La grilla solo pinta lunes a viernes: el rótulo del período termina
    // el viernes, no el domingo.
    const inicio = this.parseDateStrLocal(this.semanaActual[0].fecha);
    const fin = this.parseDateStrLocal(this.semanaActual[4].fecha);
    const mesInicio = mesesN[inicio.getMonth()];
    const mesFin = mesesN[fin.getMonth()];

    if (inicio.getFullYear() === fin.getFullYear() && inicio.getMonth() === fin.getMonth()) {
      this.semanaLabel = `Semana ${inicio.getDate()} – ${fin.getDate()} ${mesInicio} ${inicio.getFullYear()}`;
    } else if (inicio.getFullYear() === fin.getFullYear()) {
      this.semanaLabel = `Semana ${inicio.getDate()} ${mesInicio} – ${fin.getDate()} ${mesFin} ${inicio.getFullYear()}`;
    } else {
      this.semanaLabel = `Semana ${inicio.getDate()} ${mesInicio} ${inicio.getFullYear()} – ${fin.getDate()} ${mesFin} ${fin.getFullYear()}`;
    }
  }

  private toDateStr(d: Date): string {
    return `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,'0')}-${String(d.getDate()).padStart(2,'0')}`;
  }

  // Convierte "YYYY-MM-DD" a Date usando la zona horaria LOCAL, no UTC.
  // new Date("YYYY-MM-DD") se interpreta como medianoche UTC y al convertir
  // a hora de Chile retrocede un día — por eso NUNCA se debe usar así.
  private parseDateStrLocal(fechaStr: string): Date {
    const [anio, mes, dia] = fechaStr.split('-').map(Number);
    return new Date(anio, mes - 1, dia);
  }

  semanaAnterior(): void {
    const lunes = this.parseDateStrLocal(this.semanaActual[0].fecha); lunes.setDate(lunes.getDate() - 7);
    this.buildSemana(lunes); if (this.filtroProfesionalId) this.cargarHorarioProfesional();
  }

  semanaSiguiente(): void {
    const lunes = this.parseDateStrLocal(this.semanaActual[0].fecha); lunes.setDate(lunes.getDate() + 7);
    this.buildSemana(lunes); if (this.filtroProfesionalId) this.cargarHorarioProfesional();
  }

  irAHoy(): void { this.generarSemanaActual(); if (this.filtroProfesionalId) this.cargarHorarioProfesional(); }

  // ══════════════════════════════════════
  // AGENDA — vistas Día y Mes
  // ══════════════════════════════════════
  private readonly NOMBRES_DIA_CORTO = ['Lun', 'Mar', 'Mié', 'Jue', 'Vie', 'Sáb', 'Dom'];
  private readonly NOMBRES_MES = ['Enero', 'Febrero', 'Marzo', 'Abril', 'Mayo', 'Junio', 'Julio', 'Agosto', 'Septiembre', 'Octubre', 'Noviembre', 'Diciembre'];

  // Rango de fechas [inicio, fin] (inclusive) del período visible. Es lo
  // único que se le pide a backend: un día, una semana o un mes (máximo
  // 31 días, dentro del límite del endpoint de disponibilidad).
  private rangoAgendaVisible(): { inicio: string; fin: string } {
    if (this.vistaAgenda === 'dia') {
      return { inicio: this.fechaDiaAgenda, fin: this.fechaDiaAgenda };
    }
    if (this.vistaAgenda === 'mes') {
      return { inicio: this.mesInicioAgenda, fin: this.mesFinAgenda };
    }
    // La semana interna sigue siendo de lunes a domingo: es lo que usan
    // el ancla de la vista Día y la navegación al volver a Semana. La
    // grilla oculta sábado y domingo (ver soloDiasLaborables) y el rótulo
    // del período termina el viernes, pero el rango consultado a backend
    // no cambia: esos dos días vuelven como 'fin_de_semana' y simplemente
    // no se pintan.
    return {
      inicio: String(this.semanaActual[0]?.fecha ?? ''),
      fin: String(this.semanaActual[this.semanaActual.length - 1]?.fecha ?? '')
    };
  }

  // Fecha de referencia al cambiar de vista, para no perder el contexto:
  // el día seleccionado si sigue visible; si no, hoy si está visible; si
  // no, el primer día del período.
  private fechaAnclaAgenda(): string {
    const { inicio, fin } = this.rangoAgendaVisible();
    const hoy = this.toDateStr(calendarioCentro());
    const sel = this.diaSeleccionado;
    if (sel && sel >= inicio && sel <= fin) return sel;
    if (hoy >= inicio && hoy <= fin) return hoy;
    return inicio || hoy;
  }

  private buildDia(fecha: string): void {
    const d = this.parseDateStrLocal(fecha);
    while (d.getDay() === 0 || d.getDay() === 6) d.setDate(d.getDate() + 1);
    fecha = this.toDateStr(d);
    this.fechaDiaAgenda = fecha;
    this.diaAgenda = {
      nombre: this.NOMBRES_DIA_CORTO[(d.getDay() + 6) % 7],
      num: d.getDate(),
      fecha,
      esHoy: fecha === this.toDateStr(calendarioCentro())
    };
    this.diaLabel = `${this.formatearFecha(fecha)} ${d.getFullYear()}`;
    // El panel contextual acompaña al día visible.
    this.diaSeleccionado = fecha;
  }

  private buildMes(fecha: string): void {
    const ref = this.parseDateStrLocal(fecha);
    const anio = ref.getFullYear();
    const mes = ref.getMonth();
    const primero = new Date(anio, mes, 1);
    const ultimo = new Date(anio, mes + 1, 0);
    const previos = (primero.getDay() + 6) % 7;
    const total = Math.ceil((previos + ultimo.getDate()) / 7) * 7;
    const hoy = this.toDateStr(calendarioCentro());

    this.mesInicioAgenda = this.toDateStr(primero);
    this.mesFinAgenda = this.toDateStr(ultimo);
    this.mesLabel = `${this.NOMBRES_MES[mes]} ${anio}`;
    this.mesCeldas = Array.from({ length: total }, (_, i) => {
      const d = new Date(anio, mes, 1 - previos + i);
      const f = this.toDateStr(d);
      return { fecha: f, num: d.getDate(), enMes: d.getMonth() === mes, esHoy: f === hoy };
    });

    // Igual que buildSemana: un día seleccionado fuera del mes visible se limpia.
    if (this.diaSeleccionado
      && (this.diaSeleccionado < this.mesInicioAgenda || this.diaSeleccionado > this.mesFinAgenda)) {
      this.diaSeleccionado = null;
    }
  }

  // Cambiar de vista o navegar solo re-consulta lecturas (citas y
  // disponibilidad, ambas exigen agenda.ver en backend). Sin agenda.ver
  // no hay vista parcialmente funcional: estas acciones no hacen nada.
  private puedeVerAgendaVistas(): boolean {
    return this.hasPermission('agenda.ver');
  }

  cambiarVistaAgenda(vista: AgendaVista): void {
    if (!this.puedeVerAgendaVistas()) return;
    if (vista === this.vistaAgenda) return;
    const ancla = this.fechaAnclaAgenda();
    this.vistaAgenda = vista;

    if (vista === 'dia') {
      this.buildDia(ancla);
    } else if (vista === 'mes') {
      this.buildMes(ancla);
    } else {
      const lunes = this.parseDateStrLocal(ancla);
      lunes.setDate(lunes.getDate() - ((lunes.getDay() + 6) % 7));
      this.buildSemana(lunes);
    }

    if (this.filtroProfesionalId) this.cargarHorarioProfesional();
  }

  // Desde la vista Mes: abrir el día pedido en la vista Día.
  abrirDiaAgenda(fecha: string): void {
    if (!fecha || !this.puedeVerAgendaVistas()) return;
    this.vistaAgenda = 'dia';
    this.buildDia(fecha);
    if (this.filtroProfesionalId) this.cargarHorarioProfesional();
  }

  private desplazarAgenda(sentido: 1 | -1): void {
    if (!this.puedeVerAgendaVistas()) return;
    if (this.vistaAgenda === 'dia') {
      const d = this.parseDateStrLocal(this.fechaDiaAgenda);
      do { d.setDate(d.getDate() + sentido); } while (d.getDay() === 0 || d.getDay() === 6);
      this.buildDia(this.toDateStr(d));
    } else if (this.vistaAgenda === 'mes') {
      const d = this.parseDateStrLocal(this.mesInicioAgenda);
      this.buildMes(this.toDateStr(new Date(d.getFullYear(), d.getMonth() + sentido, 1)));
    } else {
      if (sentido < 0) this.semanaAnterior(); else this.semanaSiguiente();
      return;
    }
    if (this.filtroProfesionalId) this.cargarHorarioProfesional();
  }

  agendaAnterior(): void { this.desplazarAgenda(-1); }
  agendaSiguiente(): void { this.desplazarAgenda(1); }

  agendaHoy(): void {
    if (!this.puedeVerAgendaVistas()) return;
    if (this.vistaAgenda === 'dia') {
      this.buildDia(this.toDateStr(calendarioCentro()));
    } else if (this.vistaAgenda === 'mes') {
      this.buildMes(this.toDateStr(calendarioCentro()));
    } else {
      this.irAHoy();
      return;
    }
    if (this.filtroProfesionalId) this.cargarHorarioProfesional();
  }

  // Resumen de un día para la vista Mes. Las citas se resuelven con
  // buscarCitasEnBloque() —la misma función que alimenta la grilla de
  // Semana/Día, con su filtro de estados operativos y su orden— para no
  // duplicar la regla ni volver a resolver un horario con una sola cita
  // (A.4.7A.1). La disponibilidad es la que YA calculó backend: no se
  // aplican reglas propias, y un día sin slots nunca se presenta como
  // disponible.
  getResumenDia(fecha: string): AgendaDiaResumen {
    const horas = Array.from(new Set(
      this.citasHorario
        .filter(c => c.fecha === fecha)
        .map(c => this.convertirA24h(c.hora))
        .filter(hora => !!hora)
    ));
    const porHorario = horas.map(hora => this.buscarCitasEnBloque(fecha, hora));
    const citas = porHorario.flat();
    const slots = Object.values(this.disponibilidadPorFecha[fecha] ?? {});

    return {
      citas: citas.length,
      sobrecupos: citas.filter(c => !!c.sobrecupo).length,
      urgencias: citas.filter(c => !!c.urgente).length,
      multicitaHorarios: porHorario.filter(lista => lista.length > 1).length,
      disponibles: slots.filter(slot => slot.disponible).length,
      estado: this.estadoDisponibilidadDia(slots)
    };
  }

  // Solo lee los slots que entregó el endpoint de disponibilidad (misma
  // fuente y mismos motivos que claseVisualParaMotivo() en Semana). Sin
  // slots no se infiere nada: 'sin-datos'.
  private estadoDisponibilidadDia(
    slots: SlotDisponibilidadBackend[]
  ): AgendaDiaResumen['estado'] {
    if (slots.length === 0) return 'sin-datos';
    if (slots.some(slot => slot.disponible)) return 'con-cupos';

    // Día completo fuera del horario semanal aprobado del profesional
    // (no trabaja ese día): se informa como agenda bloqueada, no como
    // "sin cupos" — es una decisión del acuerdo aprobado, no ocupación.
    if (slots.every(slot => slot.bloqueado_por_horario_aprobado === true)) return 'bloqueado';

    const motivos = slots.map(slot => slot.motivo);
    const todos = (...permitidos: string[]): boolean =>
      motivos.every(m => m !== null && permitidos.includes(m));

    if (todos('dia_cerrado', 'fin_de_semana')) return 'cerrado';
    if (todos('profesional_inactivo', 'profesional_ausente')) return 'bloqueado';
    if (todos('fecha_pasada', 'hora_pasada')) return 'pasado';
    // Un motivo desconocido o ausente no permite afirmar nada sobre el día.
    if (!todos(
      'dia_cerrado', 'fin_de_semana', 'en_colacion', 'fuera_de_jornada', 'slot_ocupado',
      'profesional_inactivo', 'profesional_ausente', 'fecha_pasada', 'hora_pasada', 'hora_fuera_de_grilla'
    )) return 'sin-datos';
    return 'sin-cupos';
  }

  // A.4.7A.1 — orden determinista de presentación dentro de un mismo
  // bloque (no depende del orden en que backend entregue el arreglo).
  // Regla explícita, documentada, y aplicada SIEMPRE — nunca inferida
  // de la posición de llegada:
  //   1) urgente primero — es la prioridad clínica más alta; ya era el
  //      estado de mayor prioridad visual en getBloqueEstado() para un
  //      único slot (ver arriba), y se mantiene consistente al listar
  //      varias citas del mismo bloque.
  //   2) normal (ni urgente ni sobrecupo) a continuación.
  //   3) sobrecupo al final — es la cita añadida POR SOBRE la capacidad
  //      normal del slot, por eso se lista después de lo que ya ocupaba
  //      el cupo original.
  // urgente y sobrecupo son mutuamente excluyentes por regla de negocio
  // ya existente (mostrarToggleUrgente / crearCitaDesdeHorario), así
  // que 1) y 3) nunca compiten por la misma cita.
  // Desempate (dos citas del mismo rango, p. ej. dos normales en el
  // mismo slot — caso ya soportado por backend): por id ascendente: es
  // un valor estable e independiente del orden de llegada del arreglo.
  // Si faltara id, por nombre de estudiante — nunca por posición.
  private rangoOrdenCita(c: any): number {
    if (c?.urgente)   return 0;
    if (c?.sobrecupo) return 2;
    return 1;
  }

  private compararCitasBloque(a: any, b: any): number {
    const diffRango = this.rangoOrdenCita(a) - this.rangoOrdenCita(b);
    if (diffRango !== 0) return diffRango;

    const idA = Number(a?.id);
    const idB = Number(b?.id);
    if (Number.isFinite(idA) && Number.isFinite(idB) && idA !== idB) {
      return idA - idB;
    }
    return String(a?.estudiante ?? '').localeCompare(String(b?.estudiante ?? ''));
  }

  // A.4.7A.1 — antes este helper usaba Array.find() y devolvía solo la
  // PRIMERA cita que calzara con fecha+hora. Con soporte de sobrecupo
  // real (A.4.4), un mismo slot puede tener legítimamente más de una
  // cita operativa (p. ej. una normal + una sobrecupo forzada encima).
  // find() descartaba silenciosamente todo lo que no fuera la primera,
  // por lo que la grilla semanal solo pintaba una de las dos aunque el
  // panel contextual (que sí usa filter() sobre citasHorario) mostrara
  // ambas correctamente. filter() es ahora la única fuente de verdad
  // para "qué hay en este bloque", igual que ya lo era para el panel;
  // el .sort() aplica el orden determinista de arriba, así que el
  // resultado NUNCA depende del orden en que backend entregó el
  // arreglo original.
  private buscarCitasEnBloque(fecha: string, hora: string): any[] {
    return this.citasHorario
      .filter(c => {
        if (c.fecha !== fecha) return false;
        if (c.estado === 'cancelada' || c.estado === 'inasistencia') return false;
        return this.convertirA24h(c.hora) === hora.substring(0,5);
      })
      .sort((a, b) => this.compararCitasBloque(a, b));
  }

  esDiaCerrado(fecha: string): boolean {
    return this.diasCerrados.some(d => d.fecha === fecha);
  }

  private buscarDisponibilidadEnBloque(
    fecha: string,
    hora: string
  ): SlotDisponibilidadBackend | null {
    return this.disponibilidadPorFecha[fecha]?.[hora.substring(0, 5)] ?? null;
  }

  // Horario semanal APROBADO por bloques = bloqueo estricto. Solo lee el
  // flag que ya calcula backend (listar_disponibilidad_rango); no
  // reimplementa aquí la regla de bloques/colación. Una hora fuera de la
  // grilla no tiene slot que consultar: ese caso lo rechaza backend con
  // 400 + motivo, que el modal muestra tal cual.
  private horaBloqueadaPorHorarioAprobado(fecha: string, hora: string): boolean {
    if (!fecha) return false;
    const h = this.normalizarHoraHHMM(hora);
    if (!h) return false;
    return this.disponibilidadPorFecha[fecha]?.[h]?.bloqueado_por_horario_aprobado === true;
  }

  // "9:00" / "09:00" / "09:00 hrs" -> "09:00". Devuelve '' si no es una
  // hora interpretable (el backend valida el formato real).
  private normalizarHoraHHMM(hora: string): string {
    const match = String(hora ?? '').trim().match(/^(\d{1,2}):(\d{2})/);
    if (!match) return '';
    const hh = Number(match[1]);
    const mm = Number(match[2]);
    if (hh > 23 || mm > 59) return '';
    return `${String(hh).padStart(2, '0')}:${String(mm).padStart(2, '0')}`;
  }

  private claseVisualParaMotivo(slot: SlotDisponibilidadBackend): string {
    if (slot.disponible) return 'disponible';

    // Horario semanal APROBADO por bloques: día no trabajado, fuera de
    // sus bloques o colación. Tiene estado visual propio para que las 3
    // agendas lo distingan de la jornada simple (que sí admite
    // sobrecupo). El flag ya viene calculado por backend.
    if (slot.bloqueado_por_horario_aprobado === true) {
      // La colación aprobada se distingue (mismo bloqueo estricto, tono
      // propio) para que el admin sepa POR QUÉ ese tramo no es agendable.
      return slot.motivo === 'en_colacion' ? 'colacion-aprobada' : 'bloqueado-horario';
    }

    switch (slot.motivo) {
      case 'dia_cerrado':
      case 'fin_de_semana':
        return 'cerrado-centro';
      case 'en_colacion':
        return 'colacion';
      case 'fuera_de_jornada':
        return 'fuera-horario';
      case 'slot_ocupado':
        return 'ocupado';
      case 'profesional_inactivo':
      case 'profesional_ausente':
      case 'fecha_pasada':
      case 'hora_pasada':
      case 'hora_fuera_de_grilla':
        return 'bloqueado';
      default:
        // Motivo desconocido o respuesta incompleta: no inferir disponibilidad.
        return 'sin-datos';
    }
  }

  getBloqueEstado(fecha: string, hora: string): string {
    // Una cita operacional real tiene prioridad visual. Así, si las dos
    // lecturas llegan en distinto orden, nunca se oculta una reserva real
    // detrás de un estado de disponibilidad.
    //
    // A.4.7A.1 — con más de una cita en el mismo bloque, la prioridad
    // (urgente > sobrecupo > ocupado) se evalúa sobre TODAS las citas,
    // no solo sobre la primera: si cualquiera de ellas es urgente o
    // sobrecupo, el bloque debe reflejarlo aunque la otra cita sea una
    // reserva normal.
    const citas = this.buscarCitasEnBloque(fecha, hora);
    if (citas.length > 0) {
      if (citas.some(c => c.urgente))   return 'urgente';
      if (citas.some(c => c.sobrecupo)) return 'sobrecupo';
      return 'ocupado';
    }

    const slot = this.buscarDisponibilidadEnBloque(fecha, hora);
    if (!slot) return 'sin-datos';

    return this.claseVisualParaMotivo(slot);
  }

  // A.4.7A.1 — fuente de verdad para el CONTENIDO del bloque (no solo su
  // color/estado). Reemplaza el uso de getBloqueInfo() en la grilla:
  // expone el arreglo completo de citas del slot para que la plantilla
  // pinte una línea por cada una, en vez de una sola cadena que solo
  // podía representar a la primera cita encontrada.
  getBloqueCitas(fecha: string, hora: string): any[] {
    return this.buscarCitasEnBloque(fecha, hora);
  }

  // Se mantiene por compatibilidad (otros consumidores/tests pueden
  // seguir llamándolo para obtener un resumen en texto plano), pero ya
  // no es lo que alimenta la grilla semanal: ahora concatena TODAS las
  // citas del bloque en vez de reportar solo la primera.
  getBloqueInfo(fecha: string, hora: string): string {
    const citas = this.buscarCitasEnBloque(fecha, hora);
    if (citas.length > 0) {
      return citas
        .map(c => c.sobrecupo ? `${c.estudiante} (Sobrecupo)` : c.estudiante)
        .join(' · ');
    }

    const slot = this.buscarDisponibilidadEnBloque(fecha, hora);
    if (slot?.motivo === 'en_colacion') return 'Colación';
    return '';
  }

  get citasDiaSeleccionado(): any[] {
    if (!this.diaSeleccionado) return [];
    return this.citasHorario.filter(c => c.fecha === this.diaSeleccionado);
  }

  // A.4.7A v2 — helper GENÉRICO de capacidad de sobrecupo, unificado para
  // los tres conflictos overridables reales (slot_ocupado, en_colacion,
  // fuera_de_jornada). El backend (evaluar_politica_sobrecupo, reglas
  // E/F) exige agenda.gestionar + agenda.sobrecupo para CUALQUIERA de
  // los tres, no solo para slot_ocupado — la v1 solo lo exigía para el
  // caso nuevo, dejando colación/fuera de jornada gateados solo por
  // agenda.gestionar en el resto de las capas.
  //
  // Para 'ocupado' en particular: el dominio de getBloqueEstado() sigue
  // devolviendo 'ocupado' cuando hay una Cita real (prioridad ya
  // existente, sin cambios) — por eso esta función consulta POR
  // SEPARADO disponibilidadPorFecha, para no perder el motivo/
  // overridable_con_sobrecupo que el early-return de Cita ocultaría si
  // se mirara solo getBloqueEstado().
  //
  // No duplica reglas de backend: solo lee overridable_con_sobrecupo
  // (ya calculado por backend) y verifica que el motivo real coincida
  // con el estado visual que el usuario está viendo, para no ofrecer
  // sobrecupo sobre un conflicto distinto del que se muestra en pantalla.
  puedeSolicitarSobrecupo(fecha: string, hora: string): boolean {
    if (!this.hasPermission('agenda.gestionar')) return false;
    if (!this.hasPermission('agenda.sobrecupo')) return false;

    const estado = this.getBloqueEstado(fecha, hora);
    // 'bloqueado-horario' y 'colacion-aprobada' (horario semanal
    // aprobado) nunca son sobrecupables: son bloqueos absolutos de
    // backend para todos los roles. Aunque ya caen fuera de la lista
    // permitida, se dejan explícitos para documentar la regla.
    if (estado === 'bloqueado-horario' || estado === 'colacion-aprobada') return false;
    if (estado !== 'ocupado' && estado !== 'colacion' && estado !== 'fuera-horario') return false;

    const slot = this.buscarDisponibilidadEnBloque(fecha, hora);
    if (!slot || slot.overridable_con_sobrecupo !== true) return false;

    if (estado === 'ocupado')       return slot.motivo === 'slot_ocupado';
    if (estado === 'colacion')      return slot.motivo === 'en_colacion';
    /* fuera-horario */             return slot.motivo === 'fuera_de_jornada';
  }

  // ══════════════════════════════════════
  // SOBRECUPO — forzar una cita fuera del horario habitual del profesional
  // ══════════════════════════════════════
  sobrecupoConfirmAbierto = false;
  sobrecupoPendiente: { fecha: string; hora: string; mensaje: string } | null = null;

  clickBloque(fecha: string, hora: string): void {
    const estado = this.getBloqueEstado(fecha, hora);

    // Corrección A.2B v2, punto 2: el panel contextual debe reflejar el día
    // en que se hizo clic aunque el bloque no sea agendable — por ejemplo
    // una cita histórica, un día cerrado o un slot ya pasado. Solo se omite
    // cuando ni siquiera hay datos de disponibilidad todavía ('sin-datos').
    if (estado !== 'sin-datos') {
      this.diaSeleccionado = fecha;
    }

    // 'bloqueado-horario' / 'colacion-aprobada': el profesional no
    // trabaja ese día, esa hora o está en su colación según su horario
    // semanal aprobado. Se selecciona el día (para el panel
    // contextual) pero NUNCA se abre el formulario de nueva cita ni el
    // flujo de sobrecupo — el bloqueo es estricto.
    if (
      estado === 'sin-datos' || estado === 'bloqueado' ||
      estado === 'cerrado-centro' || estado === 'bloqueado-horario' ||
      estado === 'colacion-aprobada'
    ) return;

    // Un usuario con agenda.ver puede seleccionar
    // el dia, pero no abrir citas ni sobrecupos.
    if (!this.hasPermission('agenda.gestionar')) return;

    if (estado === 'disponible') {
      this.abrirModalNuevaCitaConFechaHora(fecha, hora, false);
    } else if (estado === 'colacion' || estado === 'fuera-horario') {
      // A.4.7A v2 — capa 2: ahora exige TAMBIÉN agenda.sobrecupo (antes
      // solo miraba overridable_con_sobrecupo, dejando pasar a cualquier
      // cuenta con agenda.gestionar).
      if (!this.puedeSolicitarSobrecupo(fecha, hora)) return;

      // A.4.7A v3 — el mensaje completo se arma acá (única fuente de
      // verdad), en vez de concatenar "fuera de {{motivoTexto}} ..." en
      // el template: esa construcción funcionaba para estos dos casos
      // pero no era generalizable a slot_ocupado sin producir una frase
      // gramaticalmente incorrecta (ver caso 'ocupado' más abajo).
      const profesionalNombre = this.profesionalActual?.nombre ?? 'el profesional';
      const fechaFormateada = this.formatearFecha(fecha);
      const mensaje = estado === 'colacion'
        ? `Estás agendando a las ${hora} del ${fechaFormateada}, durante la hora de colación de ${profesionalNombre}. Esta cita quedará marcada como sobrecupo. ¿Confirmas?`
        : `Estás agendando a las ${hora} del ${fechaFormateada}, fuera del horario habitual de ${profesionalNombre}. Esta cita quedará marcada como sobrecupo. ¿Confirmas?`;

      this.sobrecupoPendiente = { fecha, hora, mensaje };
      this.sobrecupoConfirmAbierto = true;
    } else if (estado === 'ocupado') {
      // A.4.7A — sobrecupo real sobre un slot ya ocupado (A.4.4). Capa 2
      // de la defensa en profundidad: puedeSolicitarSobrecupo() ya
      // exige agenda.gestionar + agenda.sobrecupo + que backend siga
      // informando ese slot como overridable en este mismo instante.
      if (!this.puedeSolicitarSobrecupo(fecha, hora)) return;

      // A.4.7A v3 — para slot_ocupado la oración "fuera de un cupo ya
      // ocupado en la agenda de X" no es correcta ni neutral: acá NO
      // hay un horario "fuera de jornada", hay ocupación dentro de la
      // jornada normal. Mensaje propio, sin afirmar cardinalidad (no se
      // dice "una cita", "un cupo" ni "dos citas" — el contrato del
      // frontend no expone conteo, eso lo decide backend en A.4.4).
      const fechaFormateada = this.formatearFecha(fecha);
      const mensaje = `A las ${hora} del ${fechaFormateada}: este horario ya presenta ocupación. `
        + 'Puedes agendar un sobrecupo directamente. La cita original conservará su horario. '
        + '¿Confirmas?';

      this.sobrecupoPendiente = { fecha, hora, mensaje };
      this.sobrecupoConfirmAbierto = true;
    }
  }

  cancelarSobrecupo(): void {
    this.sobrecupoConfirmAbierto = false;
    this.sobrecupoPendiente = null;
  }

  confirmarSobrecupo(): void {
    // A.4.7A — capa 3: agenda.sobrecupo es exigido por
    // evaluar_politica_sobrecupo() (backend) para CUALQUIER sobrecupo
    // efectivo, no solo el de slot ocupado — colación y fuera de
    // jornada también lo requieren desde A.4.3. Antes de este cambio
    // solo se validaba agenda.gestionar acá, dejando que una cuenta con
    // agenda.gestionar pero sin agenda.sobrecupo llegara hasta el modal
    // de cita para recién enterarse por un 403 del backend.
    if (!this.hasPermission('agenda.gestionar') || !this.hasPermission('agenda.sobrecupo')) {
      this.cancelarSobrecupo();
      return;
    }
    if (!this.sobrecupoPendiente) return;
    const { fecha, hora } = this.sobrecupoPendiente;
    this.sobrecupoConfirmAbierto = false;
    this.sobrecupoPendiente = null;
    this.abrirModalNuevaCitaConFechaHora(fecha, hora, true);
  }

  // Corrección A.2B v2, punto 3: una fecha histórica (ya pasada) nunca debe
  // abrir "Nueva cita" — ni siquiera si diaSeleccionado quedó apuntando a
  // ella (p. ej. el botón de la barra de herramientas usa diaSeleccionado
  // directamente, sin pasar por clickBloque()).
  private esFechaPasada(fecha: string): boolean {
    if (!fecha) return false;
    return fecha < this.toDateStr(calendarioCentro());
  }

  abrirModalSobrecupo(): void {
    if (!this.filtroProfesionalId || !this.hasPermission('agenda.gestionar') || !this.hasPermission('agenda.sobrecupo')) return;
    this.abrirModalNuevaCitaConFechaHora(this.diaSeleccionado ?? '', '', true);
  }

  abrirModalNuevaCita(): void { this.abrirModalNuevaCitaConFechaHora(this.diaSeleccionado ?? '', '', false); }

  abrirModalNuevaCitaConFechaHora(fecha: string, hora: string, esSobrecupo: boolean = false): void {
    if (!this.hasPermission('agenda.gestionar')) return;
    // A.4.7A — capa 3b: si el flujo que abre este modal ya es de
    // sobrecupo (viene de confirmarSobrecupo()), re-verificar acá
    // también agenda.sobrecupo. Redundante con confirmarSobrecupo() por
    // diseño (defensa en profundidad, no un único punto de fallo).
    if (esSobrecupo && !this.hasPermission('agenda.sobrecupo')) return;
    if (this.profesionalActualBloqueado) return;
    if (this.esFechaPasada(fecha)) return;
    // Horario semanal aprobado (bloqueo estricto): una hora concreta
    // marcada por backend como bloqueada nunca abre el modal, venga el
    // flujo de clickBloque(), de confirmarSobrecupo() o de cualquier
    // llamada directa. El modal de la barra de herramientas abre con
    // hora '' — ahí no hay slot que evaluar y la validación queda en
    // crearCitaDesdeHorario() + backend.
    if (hora && this.horaBloqueadaPorHorarioAprobado(fecha, hora)) return;
    this.nuevaCita = {
      fecha, hora, estudiante_id: null, profesional_id: Number(this.filtroProfesionalId),
      observaciones: '', urgente: false, sobrecupo: esSobrecupo,
      // A.4.1/A.4.7A — motivo HUMANO del sobrecupo, campo separado de
      // observaciones (que es el motivo clínico de la consulta). Se
      // reinicia en cada apertura para que un motivo anterior nunca
      // quede reutilizado por accidente.
      sobrecupo_motivo: ''
    };
    this.busquedaEstudiante     = '';
    this.resultadosEstudiante   = [];
    this.estudianteSeleccionado = null;
    this.modalCitaAbierto       = true;
  }

  cerrarModalCita(): void {
    this.modalCitaAbierto = false;
    this.busquedaEstudiante = '';
    this.resultadosEstudiante = [];
    this.estudianteSeleccionado = null;
    // A.4.7A — limpiar el motivo de sobrecupo al cancelar, para que no
    // sobreviva a la próxima apertura del modal (defensa adicional a la
    // que ya hace abrirModalNuevaCitaConFechaHora al reconstruir
    // nuevaCita completo).
    this.nuevaCita.sobrecupo_motivo = '';
  }

  nuevaCita: any = {
    fecha: '', hora: '', estudiante_id: null, profesional_id: null,
    observaciones: '', urgente: false, sobrecupo: false, sobrecupo_motivo: ''
  };

  // A.4.7A v2 — punto 2: urgencia (A.4.5) y sobrecupo son flujos
  // separados; el toggle "¿Es urgente?" se oculta por completo mientras
  // la cita en curso es un sobrecupo, para que no sea posible activarlo
  // desde la UI (la defensa real está en crearCitaDesdeHorario(), esto
  // es solo la capa de presentación).
  get mostrarToggleUrgente(): boolean {
    return !this.nuevaCita.sobrecupo;
  }

  buscarEstudiante(): void {
    const q = this.busquedaEstudiante.trim();
    if (q.length < 2) { this.resultadosEstudiante = []; return; }
    this.buscandoEstudiante = true;
    this.http.get<any[]>(`${API}/admin/estudiantes?q=${encodeURIComponent(q)}`).subscribe({
      next: (data) => {
        this.resultadosEstudiante = data ?? [];
        this.buscandoEstudiante = false;
        this.cdr.detectChanges();
      },
      error: () => { this.resultadosEstudiante = []; this.buscandoEstudiante = false; this.cdr.detectChanges(); }
    });
  }

  seleccionarEstudiante(est: any): void {
    this.estudianteSeleccionado  = est;
    this.nuevaCita.estudiante_id = est.id;
    this.busquedaEstudiante      = est.nombre + ' — ' + est.rut;
    this.resultadosEstudiante    = [];
  }

  // La clasificación sigue la disponibilidad del servidor, también al editar
  // manualmente fecha/hora. Backend vuelve a evaluarla dentro del lock.
  actualizarTipoNuevaCita(): void {
    if (this.nuevaCita.urgente) return;
    const slot = this.buscarDisponibilidadEnBloque(this.nuevaCita.fecha, this.nuevaCita.hora);
    if (!slot) return;
    if (slot.disponible) {
      this.nuevaCita.sobrecupo = false;
      this.nuevaCita.sobrecupo_motivo = '';
    } else if (slot.motivo === 'slot_ocupado' && slot.overridable_con_sobrecupo
        && this.hasPermission('agenda.gestionar') && this.hasPermission('agenda.sobrecupo')) {
      this.nuevaCita.sobrecupo = true;
    }
  }

  creandoCita = false;

  crearCitaDesdeHorario(): void {
    if (!this.hasPermission('agenda.gestionar')) return;
    if (this.creandoCita) return; // evita doble envío por doble clic
    this.actualizarTipoNuevaCita();
    if (!this.nuevaCita.estudiante_id) {
      this.mensajeError = 'Debes seleccionar un estudiante.';
      setTimeout(() => this.mensajeError = '', 3000); return;
    }

    // A.4.7A v2 — punto 2: urgencia (A.4.5, todavía pendiente) y
    // sobrecupo son flujos separados y NO deben combinarse. El toggle
    // "¿Es urgente?" ya se oculta en el modal cuando sobrecupo=true
    // (mostrarToggleUrgente), pero esto es la defensa en profundidad:
    // si de cualquier forma nuevaCita quedara con ambos en true, no se
    // manda ninguna request (ni a /citas ni a /admin/citas/urgente).
    if (this.nuevaCita.sobrecupo && this.nuevaCita.urgente) {
      this.mensajeError = 'Urgencia y sobrecupo todavía se gestionan por flujos separados.';
      setTimeout(() => this.mensajeError = '', 3000);
      return;
    }

    // A.4.7A — capa 4 (última, justo antes del POST): agenda.gestionar +
    // agenda.sobrecupo + motivo se vuelven a exigir acá mismo, sin
    // confiar en que las capas anteriores (render/clickBloque/
    // confirmarSobrecupo) no hayan sido saltadas — p. ej. si algo
    // externo pusiera nuevaCita.sobrecupo=true directamente. Backend
    // sigue siendo la autoridad final; esto es solo para no mandar una
    // request que el backend rechazaría, y dar el mensaje de validación
    // localmente.
    let sobrecupoMotivoNormalizado: string | null = null;
    if (this.nuevaCita.sobrecupo) {
      // A.4.7A v3 — esta capa debe ser AUTOSUFICIENTE: comprueba ambos
      // permisos explícitamente acá mismo, sin depender de que el
      // guard de agenda.gestionar del inicio de la función siga
      // existiendo o mantenga su posición actual. Si falta cualquiera
      // de los dos, no se manda la request y se muestra el mismo
      // mensaje de autorización.
      if (!this.hasPermission('agenda.gestionar') || !this.hasPermission('agenda.sobrecupo')) {
        this.mensajeError = 'No cuentas con el permiso de sobrecupo (agenda.sobrecupo) para autorizar esta hora.';
        setTimeout(() => this.mensajeError = '', 3000);
        return;
      }
      const motivo = String(this.nuevaCita.sobrecupo_motivo ?? '').trim();
      if (!motivo) {
        this.mensajeError = 'Debes indicar el motivo del sobrecupo.';
        setTimeout(() => this.mensajeError = '', 3000);
        return;
      }
      sobrecupoMotivoNormalizado = motivo;
    }

    // Horario semanal APROBADO por bloques — bloqueo estricto, capa 5
    // (última antes del POST): cubre el caso de la hora escrita a mano en
    // el modal, que no pasó por clickBloque(). Si backend ya marcó ese
    // slot como bloqueado (día no trabajado, fuera de los bloques o
    // colación), no se manda ninguna request — ni con sobrecupo, porque
    // el backend también lo rechazaría con 400. Una hora fuera de la
    // grilla no tiene slot: la valida backend y su detail se muestra.
    if (this.horaBloqueadaPorHorarioAprobado(this.nuevaCita.fecha, this.nuevaCita.hora)) {
      this.mensajeError =
        'Ese horario está bloqueado por el horario semanal aprobado del profesional ' +
        '(día no trabajado, fuera de sus bloques o colación). No se puede agendar ni con sobrecupo.';
      setTimeout(() => this.mensajeError = '', 4000);
      return;
    }

    this.creandoCita = true;
    const endpoint = this.nuevaCita.urgente ? `${API}/admin/citas/urgente` : `${API}/citas`;
    const payload: any = {
      estudiante_id: this.nuevaCita.estudiante_id, profesional_id: this.nuevaCita.profesional_id,
      fecha: this.nuevaCita.fecha, hora: this.nuevaCita.hora,
      observaciones: this.nuevaCita.observaciones, urgente: this.nuevaCita.urgente,
      sobrecupo: this.nuevaCita.sobrecupo || false
    };
    // Campo separado de observaciones (motivo clínico) — nunca se
    // reutiliza uno por otro. Para cita normal se omite por completo
    // (ni null ni string vacío), siguiendo el estilo real ya usado en
    // este payload (el resto de campos opcionales tampoco se envían
    // "apagados").
    if (this.nuevaCita.sobrecupo && sobrecupoMotivoNormalizado) {
      payload.sobrecupo_motivo = sobrecupoMotivoNormalizado;
    }

    // A.4.7A v2 — punto 1: el mensaje de 409 depende de si ESTA cita es
    // sobrecupo o no. Se calcula acá (antes del subscribe) porque
    // cerrarModalCita()/next del éxito no tocan nuevaCita.sobrecupo,
    // pero por claridad se fija el valor exacto que corresponde a esta
    // request en particular, sin depender del estado del componente en
    // el momento en que llega la respuesta.
    const esSobrecupo = this.nuevaCita.sobrecupo === true;

    this.http.post<any>(endpoint, payload).subscribe({
      next: (cita) => {
        this.cerrarModalCita(); this.cargarHorarioProfesional();
        this.mensajeExito = cita?.sobrecupo
          ? 'Sobrecupo agendado. La cita original conserva su horario.'
          : 'Cita creada correctamente.';
        setTimeout(() => this.mensajeExito = '', 3000);
        this.creandoCita = false;
        this.cdr.detectChanges();
      },
      error: (err) => {
        this.creandoCita = false;
        const status = err?.status;
        const detail = err?.error?.detail;

        // A.4.7A — mapeo de error explícito (400/403/409). El 409
        // SIEMPRE usa un mensaje UX estable propio, sin importar qué
        // traiga el detail del backend: no forma parte del contrato
        // público afirmar cuántas citas existen ya en ese slot. La
        // palabra "sobrecupo" solo aparece si ESTA cita era realmente
        // un sobrecupo — una cita normal que pierde la carrera A.3 no
        // tiene nada que ver con sobrecupo y no debe mencionarlo. Para
        // 400/403, el detail del backend YA es texto pensado para
        // mostrarse (ver _mapear_denegacion_sobrecupo) — se usa tal
        // cual cuando es un string seguro; si no lo es (objeto,
        // ausente), se cae a un mensaje genérico y nunca se renderiza
        // "[object Object]".
        if (status === 409) {
          this.mensajeError = esSobrecupo
            ? 'El horario cambió y ya no admite este sobrecupo. La agenda se actualizará.'
            : 'El horario cambió y ya no está disponible. La agenda se actualizará.';
        } else if (typeof detail === 'string' && detail.trim()) {
          this.mensajeError = detail;
        } else if (status === 403) {
          this.mensajeError = 'No cuentas con autorización para realizar esta acción.';
        } else {
          this.mensajeError = 'No se pudo crear la cita.';
        }
        setTimeout(() => this.mensajeError = '', 3000);

        // Si alguien más tomó esa hora (o agotó el cupo de sobrecupo)
        // justo antes, refrescamos la grilla para que la celda ya no
        // aparezca con una capacidad que ya no existe — la grilla local
        // nunca es la fuente de verdad, siempre se vuelve a consultar
        // backend. Esto aplica igual para una cita normal (A.3) que
        // para un sobrecupo.
        if (status === 409) {
          this.cerrarModalCita();
          this.cargarHorarioProfesional();
        }
        this.cdr.detectChanges();
      }
    });
  }

  // Imprime únicamente el calendario de la agenda (Día, Semana o Mes según
  // la vista activa), no el dashboard completo. Sin un calendario en
  // pantalla no hay nada que imprimir: nunca se cae a window.print() de la
  // página entera.
  imprimirAgenda(): void {
    if (!this.puedeVerAgendaVistas()) return;
    const host = document.querySelector('app-admin-horario');
    const tarjeta = host?.querySelector('.agenda-calendar-card') as HTMLElement | null;
    const profesional = this.profesionalActual;

    if (!tarjeta || !profesional) {
      this.mensajeError = 'Selecciona un profesional para imprimir su agenda.';
      setTimeout(() => this.mensajeError = '', 3000);
      return;
    }

    const nombresVista: Record<AgendaVista, string> = { dia: 'Día', semana: 'Semana', mes: 'Mes' };
    const especialidad = profesional.especialidad ? ` — ${profesional.especialidad}` : '';

    try {
      imprimirAgendaAislada({
        tarjeta,
        leyenda: host?.querySelector('.agenda-legend') as HTMLElement | null,
        profesional: `${profesional.nombre}${especialidad}`,
        vistaNombre: nombresVista[this.vistaAgenda],
        periodo: this.periodoLabel,
        orientacion: this.vistaAgenda === 'dia' ? 'portrait' : 'landscape'
      });
    } catch {
      this.mensajeError = 'No se pudo preparar la impresión de la agenda.';
      setTimeout(() => this.mensajeError = '', 3000);
    }
  }
 // ══════════════════════════════════════
  // SOLICITUDES DE HORARIO (colación y jornada)
  // ══════════════════════════════════════

  solicitudesHorarioAdmin: any[] = [];

  cargarSolicitudesHorarioAdmin(): void {
    if (!this.hasPermission('agenda.gestionar')) {
      this.solicitudesHorarioAdmin = [];
      return;
    }
    this.http.get<any[]>(`${API}/admin/solicitudes-horario?estado=pendiente`).subscribe({
      next: (data) => {
        this.solicitudesHorarioAdmin = data ?? [];
        this.cdr.detectChanges();
      },
      error: () => {}
    });
  }

  aprobarSolicitudHorario(s: any): void {
    if (!this.hasPermission('agenda.gestionar')) return;
    this.http.patch(`${API}/admin/solicitudes-horario/${s.id}/aprobar`, {}).subscribe({
      next: () => {
        this.solicitudesHorarioAdmin = this.solicitudesHorarioAdmin.filter(x => x.id !== s.id);
        this.cargarProfesionales();
        if (this.filtroProfesionalId) this.cargarHorarioProfesional();
        this.mensajeExito = `Solicitud de ${s.profesional_nombre} aprobada.`;
        setTimeout(() => this.mensajeExito = '', 3000);
        this.cdr.detectChanges();
      },
      error: (err) => {
        this.mensajeError = err?.error?.detail || 'No se pudo aprobar la solicitud.';
        setTimeout(() => this.mensajeError = '', 3000);
      }
    });
  }

  rechazarSolicitudHorario(s: any): void {
    if (!this.hasPermission('agenda.gestionar')) return;
    const motivo = prompt('Motivo del rechazo (opcional):') || '';
    this.http.patch(`${API}/admin/solicitudes-horario/${s.id}/rechazar`, { motivo }).subscribe({
      next: () => {
        this.solicitudesHorarioAdmin = this.solicitudesHorarioAdmin.filter(x => x.id !== s.id);
        this.mensajeExito = `Solicitud de ${s.profesional_nombre} rechazada.`;
        setTimeout(() => this.mensajeExito = '', 3000);
        this.cdr.detectChanges();
      },
      error: (err) => {
        this.mensajeError = err?.error?.detail || 'No se pudo rechazar la solicitud.';
        setTimeout(() => this.mensajeError = '', 3000);
      }
    });
  }
  // ══════════════════════════════════════
  // PROFESIONALES
  // ══════════════════════════════════════

  // profesionales[] sigue viviendo aquí: es la ÚNICA fuente de verdad,
  // compartida además por Inicio, Horario y Configuración (Fase 3.4A/3.4C).
  profesionales: any[] = [];

  // Especialidades dinámicas desde el backend (usadas también en Horario,
  // Historial y Reportes, no exclusivas de Gestión de Profesionales).
  get especialidades(): string[] {
    const fromProfs = this.profesionales.map(p => p.especialidad).filter(Boolean);
    const base = ['Medicina General','Psicología','Kinesiología','Odontología','Nutrición','Oftalmología','Psicopedagogía'];
    return etiquetasUnicas([...base, ...fromProfs]);
  }

  get profesionalesActivos(): number { return this.profesionales.filter(p => p.estado === 'activo').length; }
  get profesionalesConIncidencia(): number { return this.profesionales.filter(p => ['enfermo','inasistencia','licencia'].includes(p.estado)).length; }

  cargarProfesionales(): void {
    if (!this.hasPermission('profesionales.ver')) {
      this.profesionales = [];
      return;
    }

    this.http.get<any[]>(`${API}/admin/profesionales`).subscribe({
      next: (data) => {
        this.profesionales = data ?? [];
        this.cdr.detectChanges();
      },
      error: () => { this.profesionales = []; }
    });
  }

  private cargarProfesionalesAgenda(): void {
    if (!this.hasPermission('agenda.ver')) {
      this.profesionales = [];
      return;
    }

    this.http.get<any[]>(`${API}/agenda/profesionales`).subscribe({
      next: (data) => {
        this.profesionales = data ?? [];
        this.cdr.detectChanges();
      },
      error: () => { this.profesionales = []; }
    });
  }

  // ══════════════════════════════════════
  // Handlers de los @Output de AdminProfesionalesComponent (Fase 3.4C).
  // El hijo NO ejecuta HTTP: solo emite la intención. El shell sigue siendo
  // quien llama al backend y actualiza profesionales[] (única fuente usada
  // también por Inicio/Horario/Configuración).
  // ══════════════════════════════════════

  onCrearProfesional(payload: any): void {
    if (!this.hasPermission('profesionales.gestionar')) return;
    this.http.post(`${API}/admin/profesionales`, payload).subscribe({
      next: () => {
        this.adminProfesionalesRef?.cerrarModal();
        this.cargarProfesionales();
        this.mensajeExito = 'Profesional creado con la contraseña indicada.';
        setTimeout(() => this.mensajeExito = '', 5000);
        this.cdr.detectChanges();
      },
      error: (err) => { this.mensajeError = err?.error?.detail || 'No se pudo crear el profesional.'; setTimeout(() => this.mensajeError = '', 3000); }
    });
  }

  onCambiarEstadoProfesional(payload: { profesional: any; nuevoEstado: string; motivo: string }): void {
    if (!this.hasPermission('profesionales.gestionar')) return;
    const cancelarCitas = ['licencia','inasistencia'].includes(payload.nuevoEstado)
      ? confirm('¿Cancelar las citas de hoy y notificar estudiantes?') : false;
    this.http.patch(`${API}/admin/profesionales/${payload.profesional.id}/estado`, {
      estado: payload.nuevoEstado, motivo: payload.motivo || '',
      cancelar_citas: cancelarCitas
    }).subscribe({
      next: () => {
        this.adminProfesionalesRef?.cerrarModalAcciones();
        this.cargarProfesionales();
        this.mensajeExito = 'Estado actualizado.'; setTimeout(() => this.mensajeExito = '', 3000);
        this.cdr.detectChanges();
      },
      error: () => { this.mensajeError = 'No se pudo actualizar el estado.'; setTimeout(() => this.mensajeError = '', 3000); }
    });
  }

  onCambiarContactoProfesional(payload: { profesional: any; correo: string; rut: string; registro: string }): void {
    if (!this.hasPermission('profesionales.gestionar')) return;
    this.http.patch(API + '/admin/profesionales/' + payload.profesional.id, { correo: payload.correo, rut: payload.rut, registro_profesional: payload.registro }).subscribe({
      next: () => {
        this.adminProfesionalesRef?.cerrarModalAcciones();
        this.cargarProfesionales();
        this.mensajeExito = 'Correo institucional, RUT y N° de registro actualizados.';
        this.cdr.detectChanges();
      },
      error: err => { this.mensajeError = err?.error?.detail || 'No se pudieron actualizar los datos de contacto.'; this.cdr.detectChanges(); }
    });
  }

  onCambiarDuracionProfesional(payload: { profesional: any; duracionMin: number }): void {
    if (!this.hasPermission('profesionales.gestionar')) return;
    this.http.patch(`${API}/admin/profesionales/${payload.profesional.id}`, { duracion_min: payload.duracionMin }).subscribe({
      next: () => {
        this.cargarProfesionales();
        this.mensajeExito = `Duración actualizada a ${payload.duracionMin} min.`; setTimeout(() => this.mensajeExito = '', 3000);
        this.cdr.detectChanges();
      },
      error: () => { this.mensajeError = 'No se pudo actualizar la duración.'; setTimeout(() => this.mensajeError = '', 3000); }
    });
  }

  /**
   * tratamiento: null se envía explícito en el body (no se omite el campo)
   * para que el backend distinga "limpiar tratamiento" de "no tocarlo".
   */
  onCambiarTratamientoProfesional(payload: { profesional: any; tratamiento: string | null }): void {
    if (!this.hasPermission('profesionales.gestionar')) return;
    this.http.patch(`${API}/admin/profesionales/${payload.profesional.id}`, { tratamiento: payload.tratamiento }).subscribe({
      next: () => {
        this.cargarProfesionales();
        this.cargarResumenDia();
        this.mensajeExito = 'Prefijo actualizado.'; setTimeout(() => this.mensajeExito = '', 3000);
        this.cdr.detectChanges();
      },
      error: () => { this.mensajeError = 'No se pudo actualizar el prefijo.'; setTimeout(() => this.mensajeError = '', 3000); }
    });
  }

  /**
   * color: null se envía explícito en el body (no se omite el campo) para
   * que el backend distinga "quitar color" de "no tocarlo". Recarga
   * también resumenDia porque Disponibilidad Hoy en Inicio usa
   * color_identificador (vía nombreConTratamiento/badge) y debe quedar
   * sincronizado de inmediato.
   */
  onCambiarColorIdentificador(payload: { profesional: any; color: string | null }): void {
    if (!this.hasPermission('profesionales.gestionar')) return;
    this.http.patch(`${API}/admin/profesionales/${payload.profesional.id}`, { color_identificador: payload.color }).subscribe({
      next: () => {
        this.cargarProfesionales();
        this.cargarResumenDia();
        this.mensajeExito = 'Color identificador actualizado.'; setTimeout(() => this.mensajeExito = '', 3000);
        this.cdr.detectChanges();
      },
      error: () => { this.mensajeError = 'No se pudo actualizar el color.'; setTimeout(() => this.mensajeError = '', 3000); }
    });
  }

  /**
   * Baja lógica, no hard-delete: el backend (DELETE /profesionales/{id})
   * desactiva al profesional y preserva su historial/auditoría en vez de
   * eliminarlo físicamente (ver corrección de baja lógica de profesional).
   */
  onEliminarProfesional(p: any): void {
    if (!this.hasPermission('profesionales.gestionar')) return;
    if (!confirm(`¿Dar de baja a ${p.nombre}? Dejará de recibir nuevas reservas.`)) return;
    if (!confirm('Se cancelarán TODAS sus citas pendientes y se notificará a los estudiantes. ¿Confirmar?')) return;
    this.http.delete(`${API}/admin/profesionales/${p.id}`).subscribe({
      next: () => {
        this.adminProfesionalesRef?.cerrarModalAcciones();
        this.cargarProfesionales();
        this.mensajeExito = 'Profesional dado de baja.'; setTimeout(() => this.mensajeExito = '', 3000);
        this.cdr.detectChanges();
      },
      error: () => { this.mensajeError = 'No se pudo dar de baja al profesional.'; setTimeout(() => this.mensajeError = '', 3000); }
    });
  }

  // Restaura exactamente el feedback de validación que existía antes de la
  // extracción (Corrección previa a aprobación, Fase 3.4C): el hijo solo
  // valida y emite el mensaje; el shell sigue siendo dueño de mensajeError/toast.
  onErrorValidacionProfesional(mensaje: string): void {
    this.mensajeError = mensaje;
    setTimeout(() => this.mensajeError = '', 3000);
  }

  // ══════════════════════════════════════
  // HISTORIAL
  // ══════════════════════════════════════

  // ═══ CITAS ═══
  // El listado, filtros, paginación y carga de datos de esta sección viven
  // ahora en AdminCitasComponent (Fase 3.4B). Lo que permanece aquí son las
  // acciones compartidas con otras secciones del shell (Inicio, Horario,
  // Historial), comunicadas por AdminCitasComponent mediante Outputs.

  marcarPrioridadCita(cita: any, urgente: boolean): void {
    if (!this.hasPermission('agenda.gestionar')) return;
    this.http.patch<any>(`${API}/admin/citas/${cita.id}/prioridad`, { urgente }).subscribe({
      next: (res) => {
        cita.urgente = res.urgente;
        this.toast.success(urgente ? 'Cita marcada como urgente' : 'Se quitó la prioridad urgente');
        // Misma señal que en cancelarCitaAdmin: le avisa a AdminCitasComponent
        // que debe recalcular (ver comentario en cancelarCitaAdmin).
        this.citasVersion++;
        this.cdr.detectChanges();
      },
      error: () => this.toast.error('No se pudo cambiar la prioridad de la cita')
    });
  }

  // ═══ ESTUDIANTES (listado + ficha con historial) ═══
  estudiantesAdmin:      any[] = [];
  estudiantesTotal             = 0;
  estudiantesPagina            = 1;
  estudiantesPorPagina          = 20;
  estudiantesFiltroQ           = '';
  estudiantesFiltroCarrera     = '';
  estudiantesCargando           = false;

  modalPerfilEstudianteAbierto  = false;
  perfilEstudianteCargando      = false;
  fichaEstudianteSeleccionado: any   = null;

  cargarEstudiantes(): void {
    if (!this.hasPermission('usuarios.ver')) {
      this.estudiantesAdmin = [];
      this.estudiantesTotal = 0;
      this.estudiantesCargando = false;
      return;
    }
    this.estudiantesCargando = true;
    let url = `${API}/admin/estudiantes/listado?pagina=${this.estudiantesPagina}&por_pagina=${this.estudiantesPorPagina}&`;
    if (this.estudiantesFiltroQ)       url += `q=${encodeURIComponent(this.estudiantesFiltroQ)}&`;
    if (this.estudiantesFiltroCarrera) url += `carrera=${encodeURIComponent(this.estudiantesFiltroCarrera)}&`;
    this.http.get<any>(url).subscribe({
      next: (res) => {
        this.estudiantesAdmin = res?.estudiantes ?? [];
        this.estudiantesTotal = res?.total ?? 0;
        this.estudiantesCargando = false;
        this.cdr.detectChanges();
      },
      error: () => { this.estudiantesCargando = false; }
    });
  }

  buscarEstudiantesAdmin(): void { this.estudiantesPagina = 1; this.cargarEstudiantes(); }

  limpiarFiltrosEstudiantes(): void {
    this.estudiantesFiltroQ = ''; this.estudiantesFiltroCarrera = ''; this.estudiantesPagina = 1;
    this.cargarEstudiantes();
  }


  irAPaginaEstudiantes(pagina: number): void {
    this.estudiantesPagina = pagina;
    this.cargarEstudiantes();
  }

  verPerfilEstudianteAdmin(est: any): void {
    if (!this.hasPermission('usuarios.ver')) return;
    this.modalPerfilEstudianteAbierto = true;
    this.perfilEstudianteCargando = true;
    this.fichaEstudianteSeleccionado = null;
    this.histEstudianteQ = '';
    this.estudianteFichaIdActual = est.id;
    this.cargarFichaEstudiante(est.id, 1);
  }

  /**
   * Estudiante actualmente abierto en "Ficha del estudiante", para
   * poder recargar el historial (búsqueda/paginación) sin volver a
   * pasar el objeto completo cada vez.
   */
  estudianteFichaIdActual: number | null = null;
  histEstudianteQ = '';

  private cargarFichaEstudiante(estudianteId: number, pagina: number): void {
    this.perfilEstudianteCargando = this.fichaEstudianteSeleccionado === null;
    let params = new HttpParams()
      .set('page', pagina)
      .set('page_size', 5);
    if (this.histEstudianteQ) {
      params = params.set('q', this.histEstudianteQ);
    }
    this.http.get<any>(`${API}/admin/estudiantes/${estudianteId}/perfil`, { params }).subscribe({
      next: (data) => { this.fichaEstudianteSeleccionado = data; this.perfilEstudianteCargando = false; this.cdr.detectChanges(); },
      error: () => { this.perfilEstudianteCargando = false; this.toast.error('No se pudo cargar la ficha del estudiante'); }
    });
  }

  buscarHistorialEstudiante(): void {
    if (!this.estudianteFichaIdActual) return;
    this.cargarFichaEstudiante(this.estudianteFichaIdActual, 1);
  }

  cambiarPaginaHistorialEstudiante(pagina: number): void {
    if (!this.estudianteFichaIdActual || pagina < 1) return;
    this.cargarFichaEstudiante(this.estudianteFichaIdActual, pagina);
  }

  modalDetalleCitaEstudianteAbierto = false;
  citaDetalleEstudiante: any = null;

  verDetalleCitaEstudiante(cita: any): void {
    this.citaDetalleEstudiante = cita;
    this.modalDetalleCitaEstudianteAbierto = true;
  }

  cerrarDetalleCitaEstudiante(): void {
    this.modalDetalleCitaEstudianteAbierto = false;
    this.citaDetalleEstudiante = null;
  }

  cancelarCitaDesdeFichaEstudiante(cita: any): void {
    if (!this.hasPermission('agenda.gestionar')) return;
    if (cita?.estado !== 'pendiente') return;
    if (!confirm(`¿Cancelar la cita del ${cita.fecha} con ${cita.profesional}?`)) return;
    this.http.patch(`${API}/admin/citas/${cita.id}/cancelar`, { motivo: 'Cancelada por administrador' }).subscribe({
      next: () => {
        cita.estado = 'cancelada';
        this.cerrarDetalleCitaEstudiante();
        if (this.estudianteFichaIdActual) {
          this.cargarFichaEstudiante(this.estudianteFichaIdActual, this.fichaEstudianteSeleccionado?.historial_pagina || 1);
        }
        // Misma razón que en cancelarCitaAdmin(): si la cita cancelada era
        // un sobrecupo, la grilla debe descartar la disponibilidad que se
        // calculó con él para no dejar un bloque ocupado sin cita.
        this.cargarHorarioProfesional();
        this.mensajeExito = 'Cita cancelada. El estudiante fue notificado.';
        setTimeout(() => this.mensajeExito = '', 3000);
        this.cdr.detectChanges();
      },
      error: () => { this.mensajeError = 'Error al cancelar cita.'; setTimeout(() => this.mensajeError = '', 3000); }
    });
  }

  cerrarModalPerfilEstudiante(): void {
    this.modalPerfilEstudianteAbierto = false;
    this.fichaEstudianteSeleccionado = null;
    this.estudianteFichaIdActual = null;
    this.histEstudianteQ = '';
  }

  historialAdmin:      any[] = [];
  histFiltroEstudiante       = '';
  histFiltroDesde            = '';
  histFiltroHasta            = '';
  histFiltroEspecialidad     = '';
  histFiltroEstado           = '';
  histFiltroCarrera          = '';
  estadisticasEstudiante: any = null;

  // Modal de detalle de cita (botón del ojo en la tabla de historial)
  modalDetalleCitaAbierto = false;
  citaDetalle: any = null;

  verDetalleCita(h: any): void {
    this.citaDetalle = h;
    this.modalDetalleCitaAbierto = true;
  }

  cerrarModalDetalleCita(): void {
    this.modalDetalleCitaAbierto = false;
    this.citaDetalle = null;
  }

  cargarHistorial(): void {
    let url = `${API}/admin/historial?`;
    if (this.histFiltroEstudiante)   url += `estudiante=${encodeURIComponent(this.histFiltroEstudiante)}&`;
    if (this.histFiltroDesde)        url += `fecha_inicio=${this.histFiltroDesde}&`;
    if (this.histFiltroHasta)        url += `fecha_fin=${this.histFiltroHasta}&`;
    if (this.histFiltroEspecialidad) url += `especialidad=${encodeURIComponent(this.histFiltroEspecialidad)}&`;
    if (this.histFiltroEstado)       url += `estado=${this.histFiltroEstado}&`;
    if (this.histFiltroCarrera)      url += `carrera=${encodeURIComponent(this.histFiltroCarrera)}&`;
    this.http.get<any[]>(url).subscribe({
      next: (data) => {
        this.historialAdmin = data ?? [];
        if (this.histFiltroEstudiante.trim()) this.calcularEstadisticasEstudiante(this.historialAdmin);
        else this.estadisticasEstudiante = null;
        this.cdr.detectChanges();
      },
      error: () => {}
    });
  }

  calcularEstadisticasEstudiante(citas: any[]): void {
    if (!citas.length) { this.estadisticasEstudiante = null; return; }
    this.estadisticasEstudiante = {
      nombre: citas[0]?.estudiante ?? this.histFiltroEstudiante,
      total: citas.length,
      completadas:   citas.filter(c => c.estado === 'completada').length,
      canceladas:    citas.filter(c => c.estado === 'cancelada').length,
      inasistencias: citas.filter(c => c.estado === 'inasistencia').length
    };
  }


  limpiarFiltrosHistorial(): void {
    this.histFiltroEstudiante = ''; this.histFiltroDesde = ''; this.histFiltroHasta = '';
    this.histFiltroEspecialidad = ''; this.histFiltroEstado = ''; this.histFiltroCarrera = '';
    this.estadisticasEstudiante = null; this.cargarHistorial();
  }

  // Con HttpClient (el interceptor adjunta el Bearer) y guardado desde un Blob: window.open() no
  // puede enviar Authorization y el backend respondía 401.
  descargarPdf(citaId: number): void {
    this.http.get(`${API}/citas/${citaId}/pdf`, { responseType: 'blob' }).subscribe({
      next: blob => guardarBlob(blob, `atencion_${citaId}.pdf`),
      error: (err: HttpErrorResponse) => this.manejarErrorDescargaCgr(err)
    });
  }
  exportarHistorialPdf(): void { alert('Exportar PDF: pendiente.'); }

  // Exporta EXACTAMENTE lo que muestra Historial tras "Aplicar filtros"
  // (this.historialAdmin ya viene filtrado por el backend). Ahora genera un
  // .xlsx real con estados legibles y fecha/hora en columnas separadas; antes
  // era texto tabulado con extensión .xls (tildes dañadas al abrir en Excel).
  exportarHistorialExcel(): void {
    this.exportarComoXlsx(
      filasHistorialExcel(this.historialAdmin),
      'historial_citas',
      'Historial de citas'
    );
  }

  // ══════════════════════════════════════
  // REPORTES (Vista general y siguientes — GET /admin/reportes/resumen)
  // ══════════════════════════════════════
  // Única fuente de verdad de KPIs/gráficos/tabla: el backend
  // (_construir_resumen_reportes). Angular NO recalcula nada, solo
  // presenta lo que llega. Los 6 filtros (fecha/especialidad/carrera/
  // profesional/estado/prioridad) requieren backend — por eso solo se
  // aplican al presionar "Aplicar filtros", nunca en cada tecla. Cambiar
  // de pestaña es 100% local (admin-reportes.ts decide qué mostrar del
  // mismo `reportesResumen` ya cargado) y no dispara ninguna petición.

  reportesResumen: ResumenReportes | null = null;
  reportesCargando = false;
  reportesError: string | null = null;
  reportesTabActiva: ReportesTab = 'general';

  reportesFiltroFechaInicio = '';
  reportesFiltroFechaFin = '';
  reportesFiltroEspecialidad = '';
  reportesFiltroCarrera = '';
  reportesFiltroProfesionalId: number | '' = '';
  reportesFiltroEstado = '';
  reportesFiltroPrioridad = '';

  get listaProfesionalesReportes(): { id: number; nombre: string }[] {
    return this.profesionales.map(p => ({ id: p.id, nombre: p.nombre }));
  }

  cargarReportesResumen(): void {
    if (!this.hasPermission('reportes.ver')) return;

    this.reportesCargando = true;
    this.reportesError = null;

    const params: Record<string, string | number> = {};
    if (this.reportesFiltroFechaInicio) params['fecha_inicio'] = this.reportesFiltroFechaInicio;
    if (this.reportesFiltroFechaFin) params['fecha_fin'] = this.reportesFiltroFechaFin;
    if (this.reportesFiltroEspecialidad) params['especialidad'] = this.reportesFiltroEspecialidad;
    if (this.reportesFiltroCarrera) params['carrera'] = this.reportesFiltroCarrera;
    if (this.reportesFiltroProfesionalId) params['profesional_id'] = this.reportesFiltroProfesionalId;
    if (this.reportesFiltroEstado) params['estado'] = this.reportesFiltroEstado;
    if (this.reportesFiltroPrioridad) params['prioridad'] = this.reportesFiltroPrioridad;

    this.http.get<ResumenReportes>(`${API}/admin/reportes/resumen`, { params }).subscribe({
      next: (data) => {
        this.reportesResumen = data;
        this.reportesCargando = false;
        this.cdr.detectChanges();
      },
      error: (err: HttpErrorResponse) => {
        // Se conserva el resumen anterior en pantalla (no se limpia a null):
        // un error de red no debe borrar lo último que sí se vio bien.
        this.reportesCargando = false;
        this.reportesError = err.status === 401
          ? null // auth.interceptor ya redirige al login
          : 'Error al cargar el reporte.';
        this.cdr.detectChanges();
      }
    });
  }

  aplicarFiltrosReportes(): void {
    this.cargarReportesResumen();
  }

  limpiarFiltrosReportes(): void {
    this.reportesFiltroFechaInicio = '';
    this.reportesFiltroFechaFin = '';
    this.reportesFiltroEspecialidad = '';
    this.reportesFiltroCarrera = '';
    this.reportesFiltroProfesionalId = '';
    this.reportesFiltroEstado = '';
    this.reportesFiltroPrioridad = '';
    this.cargarReportesResumen();
  }

  // Excel: EXACTAMENTE lo que la pantalla muestra tras "Aplicar filtros".
  // Hoja "KPIs" + desgloses = this.reportesResumen ya cargado (mismos
  // números que ven los KPIs/gráficos, nunca recalculados en Angular).
  // Hoja "Atenciones filtradas" = /admin/historial con LOS MISMOS filtros
  // (fecha/especialidad/carrera/profesional) + estado forzado a
  // "completada" (cita != atención) — se reutiliza el endpoint existente
  // en vez de crear uno nuevo, y no queda acotada a las 10 filas de
  // "últimas atenciones" del resumen.
  exportarReportesExcel(): void {
    if (!this.reportesResumen) return;

    const libro = libroResumenReportes(this.reportesResumen);

    let url = `${API}/admin/historial?estado=completada&`;
    if (this.reportesFiltroFechaInicio) url += `fecha_inicio=${this.reportesFiltroFechaInicio}&`;
    if (this.reportesFiltroFechaFin) url += `fecha_fin=${this.reportesFiltroFechaFin}&`;
    if (this.reportesFiltroEspecialidad) url += `especialidad=${encodeURIComponent(this.reportesFiltroEspecialidad)}&`;
    if (this.reportesFiltroCarrera) url += `carrera=${encodeURIComponent(this.reportesFiltroCarrera)}&`;

    this.http.get<any[]>(url).subscribe({
      next: (atenciones) => {
        let filtradas = atenciones ?? [];
        // "prioridad" (urgente) no es parámetro de /admin/historial: se
        // aplica aquí sobre el resultado ya filtrado por backend, igual
        // que hace la tabla "últimas atenciones" del resumen.
        if (this.reportesFiltroPrioridad === 'urgente') filtradas = filtradas.filter(a => a.urgente);
        if (this.reportesFiltroPrioridad === 'no_urgente') filtradas = filtradas.filter(a => !a.urgente);
        agregarHojaAtencionesReportes(libro, filtradas);
        guardarBlob(libroAXlsxBlob(libro), 'reportes_sesaes.xlsx');
      },
      error: () => {
        // El detalle de atenciones no llegó: se entrega igual el Excel con
        // los KPIs/gráficos (datos reales, ya en pantalla) más una hoja de
        // atenciones vacía, en vez de no entregar nada.
        agregarHojaAtencionesReportes(libro, []);
        guardarBlob(libroAXlsxBlob(libro), 'reportes_sesaes.xlsx');
        this.toast.error('No se pudo obtener el detalle de atenciones; se exportaron igual los KPIs.');
      }
    });
  }

  // PDF real: descarga el binario que arma el backend (fpdf2) desde
  // GET /admin/reportes/resumen/pdf, con los mismos filtros y el mismo
  // cálculo que el JSON — nunca se genera un PDF en Angular.
  exportarReportesPdf(): void {
    const params: Record<string, string | number> = {};
    if (this.reportesFiltroFechaInicio) params['fecha_inicio'] = this.reportesFiltroFechaInicio;
    if (this.reportesFiltroFechaFin) params['fecha_fin'] = this.reportesFiltroFechaFin;
    if (this.reportesFiltroEspecialidad) params['especialidad'] = this.reportesFiltroEspecialidad;
    if (this.reportesFiltroCarrera) params['carrera'] = this.reportesFiltroCarrera;
    if (this.reportesFiltroProfesionalId) params['profesional_id'] = this.reportesFiltroProfesionalId;
    if (this.reportesFiltroEstado) params['estado'] = this.reportesFiltroEstado;
    if (this.reportesFiltroPrioridad) params['prioridad'] = this.reportesFiltroPrioridad;

    this.http.get(`${API}/admin/reportes/resumen/pdf`, { params, responseType: 'blob' }).subscribe({
      next: (blob) => guardarBlob(blob, 'reporte_sesaes.pdf'),
      error: (err: HttpErrorResponse) => this.manejarErrorDescargaCgr(err)
    });
  }

  // ══════════════════════════════════════
  // CONFIGURACIÓN
  // ══════════════════════════════════════

  configCentro: any = {
    nombre_centro: 'SESAES', direccion: 'José Pedro Alessandri 1200, Ñuñoa',
    telefono: '', correo_contacto: '', horario_atencion: 'Lunes a Viernes 08:00–18:00',
    nombre_admin: 'Admin SESAES', foto_admin_url: null
  };

  // ══════════════════════════════════════
  // CONFIGURACIÓN → tabs (General / Citas / Horarios / Usuarios y roles / Seguridad)
  // ══════════════════════════════════════
  configTabActiva: ConfigTab = 'general';

  cambiarTabConfig(tab: ConfigTab): void {
    if (!this.puedeAccederTabConfig(tab)) {
      this.toast.error('No tienes permisos para acceder a esta opción.');
      return;
    }

    this.configTabActiva = tab;

    if (tab === 'general') this.cargarConfiguracionCentro();
    if (tab === 'citas') this.cargarConfiguracionCitas();
    if (tab === 'horarios') this.cargarDiasCerrados();
    if (tab === 'usuarios') this.cargarUsuariosYRoles();
    if (tab === 'seguridad') this.cargarAuditoria();
  }

  // ══════════════════════════════════════
  // USUARIOS Y ROLES (dentro de Configuración — NO es Reportes)
  // ══════════════════════════════════════
  // 3 fuentes reales, cada una con su propio contrato (no existe ni se crea
  // un endpoint único "todos los usuarios"):
  //   - Estudiantes: /admin/estudiantes/listado — paginado y con búsqueda
  //     real en backend (puede haber cientos; nunca se cargan todos).
  //   - Profesionales: ya están en memoria (this.profesionales, cargados
  //     globalmente al iniciar sesión) — lista acotada, filtro 100% local.
  //   - Administradores: /usuarios/administradores — también acotada,
  //     filtro local. Requiere `roles.gestionar` (más estricto que
  //     `usuarios.gestionar`, que es lo que abre esta pestaña), por eso se
  //     pide aparte y se oculta si el usuario no tiene ese permiso.
  usuariosSubTab: 'estudiantes' | 'profesionales' | 'administradores' = 'estudiantes';
  usuariosBusqueda = '';
  usuariosFiltroRol = '';
  usuariosFiltroEstado = '';

  usuariosEstudiantes: any[] = [];
  usuariosEstudiantesTotal = 0;
  usuariosEstudiantesPagina = 1;
  readonly usuariosEstudiantesPorPagina = 8;
  usuariosEstudiantesCargando = false;

  usuariosAdministradores: any[] = [];

  get puedeVerAdministradoresUsuarios(): boolean {
    return this.hasPermission('roles.gestionar');
  }

  cargarUsuariosYRoles(): void {
    this.usuariosEstudiantesPagina = 1;
    this.buscarUsuariosEstudiantes();
    if (this.puedeVerAdministradoresUsuarios && this.usuariosAdministradores.length === 0) {
      this.http.get<any[]>(`${API}/usuarios/administradores`).subscribe({
        next: (data) => { this.usuariosAdministradores = data ?? []; this.cdr.detectChanges(); },
        error: () => {}
      });
    }
  }

  // Única llamada con costo de red real de esta pantalla: se dispara al
  // entrar a la pestaña, al paginar, y al presionar "Buscar" — nunca en
  // cada tecla (igual que Historial/Reportes).
  buscarUsuariosEstudiantes(): void {
    this.usuariosEstudiantesCargando = true;
    const params: Record<string, string | number> = {
      pagina: this.usuariosEstudiantesPagina,
      por_pagina: this.usuariosEstudiantesPorPagina
    };
    if (this.usuariosBusqueda.trim()) params['q'] = this.usuariosBusqueda.trim();

    this.http.get<{ total: number; estudiantes: any[] }>(`${API}/admin/estudiantes/listado`, { params }).subscribe({
      next: (data) => {
        this.usuariosEstudiantes = data?.estudiantes ?? [];
        this.usuariosEstudiantesTotal = data?.total ?? 0;
        this.usuariosEstudiantesCargando = false;
        this.cdr.detectChanges();
      },
      error: () => {
        this.usuariosEstudiantesCargando = false;
        this.cdr.detectChanges();
      }
    });
  }

  cambiarPaginaUsuariosEstudiantes(pagina: number): void {
    if (pagina < 1) return;
    this.usuariosEstudiantesPagina = pagina;
    this.buscarUsuariosEstudiantes();
  }

  get totalPaginasUsuariosEstudiantes(): number {
    return Math.max(1, Math.ceil(this.usuariosEstudiantesTotal / this.usuariosEstudiantesPorPagina));
  }

  // Panel lateral "Perfil" (imagen 2). Información general y Rol y permisos
  // son datos reales ya disponibles. Horarios y jornada muestra únicamente
  // SOLICITUDES de horario aprobadas (jornada/colación) — SESAES no
  // registra marcaje real de entrada/salida, así que nunca se etiqueta
  // como "registro de jornada", para no sugerir un dato que no existe.
  usuarioSeleccionado: any = null;
  usuarioSeleccionadoTipo: 'estudiante' | 'profesional' | 'administrador' | null = null;
  perfilTabActiva: 'general' | 'horarios' | 'permisos' = 'general';
  perfilHorarios: any[] = [];
  perfilHorariosCargando = false;

  seleccionarUsuarioPerfil(usuario: any, tipo: 'estudiante' | 'profesional' | 'administrador'): void {
    this.usuarioSeleccionado = usuario;
    this.usuarioSeleccionadoTipo = tipo;
    this.perfilTabActiva = 'general';
    this.perfilHorarios = [];

    if (tipo === 'profesional' && this.hasPermission('agenda.gestionar')) {
      this.perfilHorariosCargando = true;
      this.http.get<any[]>(`${API}/admin/solicitudes-horario?estado=aprobado`).subscribe({
        next: (data) => {
          this.perfilHorarios = (data ?? []).filter(s => s.profesional_id === usuario.id);
          this.perfilHorariosCargando = false;
          this.cdr.detectChanges();
        },
        error: () => { this.perfilHorariosCargando = false; this.cdr.detectChanges(); }
      });
    }
  }

  cambiarPerfilTab(tab: 'general' | 'horarios' | 'permisos'): void {
    this.perfilTabActiva = tab;
  }

  cerrarPerfilUsuario(): void {
    this.usuarioSeleccionado = null;
    this.usuarioSeleccionadoTipo = null;
  }

  // Reglas de citas (endpoint ya existente en backend: /admin/configuracion)
  configCitas: any = {
    duracion_turno_min: 20, agendamiento_por_pacientes: true,
    cancelacion_instantanea: false, sobreturnos_habilitados: true, cupos_por_turno: 4
  };
  guardandoConfigCitas = false;

  cargarConfiguracionCitas(): void {
    if (!this.hasPermission('configuracion.gestionar')) return;

    this.http.get<any>(`${API}/admin/configuracion`).subscribe({
      next: (data) => { this.configCitas = data ?? this.configCitas; this.cdr.detectChanges(); },
      error: () => {}
    });
  }

  guardarConfiguracionCitas(): void {
    if (!this.hasPermission('configuracion.gestionar')) return;

    this.guardandoConfigCitas = true;
    this.http.patch(`${API}/admin/configuracion`, {
      duracion_turno_min: Number(this.configCitas.duracion_turno_min),
      agendamiento_por_pacientes: this.configCitas.agendamiento_por_pacientes,
      cancelacion_instantanea: this.configCitas.cancelacion_instantanea,
      sobreturnos_habilitados: this.configCitas.sobreturnos_habilitados,
      cupos_por_turno: Number(this.configCitas.cupos_por_turno)
    }).subscribe({
      next: () => {
        this.guardandoConfigCitas = false;
        this.mensajeExito = 'Reglas de citas guardadas.'; setTimeout(() => this.mensajeExito = '', 3000);
        this.cdr.detectChanges();
      },
      error: () => {
        this.guardandoConfigCitas = false;
        this.mensajeError = 'No se pudo guardar la configuración de citas.'; setTimeout(() => this.mensajeError = '', 3000);
        this.cdr.detectChanges();
      }
    });
  }

  // Usuarios y roles (informativo — lista real de profesionales + admin actual)
  get usuariosDelSistema(): any[] {
    const admin = [{ nombre: this.configCentro.nombre_admin || 'Admin SESAES', rol: 'Administrador', estado: 'activo' }];
    const profs = this.profesionales.map(p => ({ nombre: p.nombre, rol: 'Profesional — ' + p.especialidad, estado: p.estado }));
    return [...admin, ...profs];
  }

  guardandoConfig         = false;

  // Edición de Información del Centro: campos bloqueados hasta presionar "Editar"
  centroEnEdicion      = false;
  configCentroOriginal: any = {};

  habilitarEdicionCentro(): void { this.centroEnEdicion = true; }

  cancelarEdicionCentro(): void {
    this.centroEnEdicion = false;
    this.configCentro.nombre_centro    = this.configCentroOriginal.nombre_centro;
    this.configCentro.telefono         = this.configCentroOriginal.telefono;
    this.configCentro.direccion        = this.configCentroOriginal.direccion;
    this.configCentro.correo_contacto  = this.configCentroOriginal.correo_contacto;
    this.configCentro.horario_atencion = this.configCentroOriginal.horario_atencion;
  }

  get centroModificado(): boolean {
    const o = this.configCentroOriginal;
    return this.configCentro.nombre_centro    !== o.nombre_centro
        || this.configCentro.telefono         !== o.telefono
        || this.configCentro.direccion        !== o.direccion
        || this.configCentro.correo_contacto  !== o.correo_contacto
        || this.configCentro.horario_atencion !== o.horario_atencion;
  }

  cargarConfiguracionCentro(): void {
    this.http.get<any>(`${API}/configuracion-centro`).subscribe({
      next: (data) => {
        this.configCentro = data ?? this.configCentro;
        this.configCentroOriginal = {
          nombre_centro: this.configCentro.nombre_centro, telefono: this.configCentro.telefono,
          direccion: this.configCentro.direccion, correo_contacto: this.configCentro.correo_contacto,
          horario_atencion: this.configCentro.horario_atencion
        };
        this.cdr.detectChanges();
      },
      error: () => {}
    });
  }

  guardarInfoCentro(): void {
    if (!this.puedeConfigGeneral) return;
    if (!this.centroModificado) return;
    this.guardandoConfig = true;
    this.http.patch(`${API}/configuracion-centro`, {
      nombre_centro: this.configCentro.nombre_centro, direccion: this.configCentro.direccion,
      telefono: this.configCentro.telefono, correo_contacto: this.configCentro.correo_contacto,
      horario_atencion: this.configCentro.horario_atencion
    }).subscribe({
      next: () => {
        this.guardandoConfig = false;
        this.centroEnEdicion = false;
        this.configCentroOriginal = {
          nombre_centro: this.configCentro.nombre_centro, telefono: this.configCentro.telefono,
          direccion: this.configCentro.direccion, correo_contacto: this.configCentro.correo_contacto,
          horario_atencion: this.configCentro.horario_atencion
        };
        this.mensajeExito = 'Información del centro guardada.'; setTimeout(() => this.mensajeExito = '', 3000);
        this.cdr.detectChanges();
      },
      error: () => { this.guardandoConfig = false; this.mensajeError = 'No se pudo guardar.'; setTimeout(() => this.mensajeError = '', 3000); this.cdr.detectChanges(); }
    });
  }

  // ══════════════════════════════════════
  // MI PERFIL (SA-1.2) — identidad real del Usuario autenticado.
  // Independiente de ConfiguracionCentro: fuente de verdad es
  // GET/PATCH /usuarios/me. AdminPerfilComponent NO ejecuta HTTP: solo
  // emite la intención; el shell dispara los PATCH y, tras éxito,
  // actualiza también la sesión de AuthService (nombre/foto) para que
  // el topbar (SA-1.1) refleje el cambio sin exigir logout/login.
  //
  // cargandoPerfil/perfilCargado: mientras el GET inicial no responde,
  // AdminPerfilComponent no debe permitir editar/guardar un objeto
  // vacío como si fueran datos reales del usuario (ver @Input
  // perfilCargado en admin-perfil.ts).
  // ══════════════════════════════════════
  usuarioPerfil: any = {};
  cargandoPerfil = false;
  perfilCargado  = false;

  cargarMiPerfil(): void {
    this.cargandoPerfil = true;
    this.perfilCargado  = false;
    this.http.get<any>(`${API}/usuarios/me`).subscribe({
      next: (data) => {
        this.usuarioPerfil = data;
        this.cargandoPerfil = false;
        this.perfilCargado  = true;
        this.cdr.detectChanges();
      },
      error: () => {
        this.cargandoPerfil = false;
        this.perfilCargado  = false;
        this.mensajeError = 'No se pudo cargar tu perfil.'; setTimeout(() => this.mensajeError = '', 3000);
        this.cdr.detectChanges();
      }
    });
  }

  // Handler del @Output de AdminPerfilComponent.
  //
  // Flujo determinista (corrige el bug de la entrega anterior, que
  // disparaba PATCH /usuarios/me ANTES de validar que las contraseñas
  // nuevas coincidieran):
  //   A. Valida localmente ANTES de cualquier PATCH.
  //      A.1. Si CUALQUIERA de los tres campos de contraseña viene con
  //           contenido, se considera que se intenta cambiar la
  //           contraseña: en ese caso deben venir LOS TRES. Si falta
  //           alguno, no se envía ningún PATCH (ni perfil ni
  //           contraseña).
  //      A.2. Solo con los tres presentes se valida que
  //           contrasena_nueva === contrasena_conf. Si no coinciden,
  //           tampoco se envía ningún PATCH.
  //   B. PATCH /usuarios/me.
  //   C. Solo si (B) tuvo éxito: sincroniza la sesión de AuthService.
  //   D. Solo si además se pidió cambio de contraseña: PATCH
  //      /configuracion-centro/cambiar-password, SIEMPRE después de
  //      que (B) confirmó éxito — nunca en paralelo, nunca si (B) falló.
  // Los 4 casos de mensaje (perfil solo / perfil+password OK /
  // perfil OK+password falla / perfil falla) se distinguen
  // explícitamente: nunca se afirma "Perfil y contraseña actualizados"
  // si una de las dos partes falló.
  onGuardarPerfilAdmin(payload: {
    nombre: string;
    telefono: string;
    foto_url?: string;
    contrasena_actual: string;
    contrasena_nueva: string;
    contrasena_conf: string;
  }): void {
    // A. Validación local — antes de tocar la red.
    // A.1. Cualquier campo de contraseña con contenido => se exigen los tres.
    const seSolicitaCambioPassword = !!payload.contrasena_actual || !!payload.contrasena_nueva || !!payload.contrasena_conf;
    if (seSolicitaCambioPassword) {
      const estanLosTresCampos = !!payload.contrasena_actual && !!payload.contrasena_nueva && !!payload.contrasena_conf;
      if (!estanLosTresCampos) {
        this.mensajeError = 'Completa todos los campos de contraseña.'; setTimeout(() => this.mensajeError = '', 3000);
        return;
      }
      // A.2. Los tres campos están presentes: recién aquí tiene sentido
      // comparar nueva vs. confirmación.
      if (payload.contrasena_nueva !== payload.contrasena_conf) {
        this.mensajeError = 'Las contraseñas nuevas no coinciden.'; setTimeout(() => this.mensajeError = '', 3000);
        return;
      }
    }

    const payloadUsuario: any = { nombre: payload.nombre, telefono: payload.telefono };
    if (payload.foto_url) payloadUsuario.foto_url = payload.foto_url;

    // B. PATCH /usuarios/me. (C) y (D) dependen de su resultado.
    this.http.patch<any>(`${API}/usuarios/me`, payloadUsuario).subscribe({
      next: (usuarioActualizado) => {
        this.usuarioPerfil = usuarioActualizado;

        // C. Perfil guardado con éxito: sincroniza el topbar (SA-1.1)
        // de inmediato, sin exigir logout/login. Correo y rol no se
        // tocan: no son editables desde Mi Perfil en esta fase.
        this.auth.actualizarIdentidadSesion({
          nombre: usuarioActualizado.nombre,
          foto_url: usuarioActualizado.foto_url
        });
        this.cdr.detectChanges();

        if (payload.contrasena_nueva) {
          // D. Cambio de contraseña solicitado: se dispara recién ahora,
          // nunca antes ni en paralelo con (B).
          this.http.patch(`${API}/configuracion-centro/cambiar-password`, {
            contrasena_actual: payload.contrasena_actual, contrasena_nueva: payload.contrasena_nueva
          }).subscribe({
            next: () => {
              // Caso: perfil OK + contraseña OK.
              this.mensajeExito = 'Perfil y contraseña actualizados correctamente.';
              this.adminPerfilRef?.finalizarEdicion(true);
              setTimeout(() => this.mensajeExito = '', 3000);
              this.cdr.detectChanges();
            },
            error: (err) => {
              // Caso: perfil OK + contraseña falla. Nunca se informa
              // como si ambos hubieran fallado o ambos tenido éxito:
              // el perfil YA se guardó, la contraseña NO cambió.
              this.mensajeExito = '';
              this.mensajeError = 'Perfil actualizado, pero la contraseña no se pudo cambiar: '
                + (err?.error?.detail || 'contraseña actual incorrecta.');
              this.adminPerfilRef?.finalizarEdicion(false);
              setTimeout(() => this.mensajeError = '', 4000);
              this.cdr.detectChanges();
            }
          });
        } else {
          // Caso: solo perfil, sin cambio de contraseña.
          this.adminPerfilRef?.finalizarEdicion(false);
          this.mensajeExito = 'Perfil actualizado correctamente.'; setTimeout(() => this.mensajeExito = '', 3000);
          this.cdr.detectChanges();
        }
      },
      error: () => {
        // Caso: el perfil falla -> nunca se intenta el cambio de
        // contraseña, aunque se hubiera solicitado.
        this.mensajeError = 'No se pudo actualizar el perfil.'; setTimeout(() => this.mensajeError = '', 3000);
        this.cdr.detectChanges();
      }
    });
  }

  esFeriado(fecha: string | undefined): boolean {
    return !!fecha && !!obtenerFeriado(fecha);
  }

  nombreFeriado(fecha: string | undefined): string {
    if (!fecha) return '';
    const f = obtenerFeriado(fecha);
    return f ? `Feriado: ${f.nombre}` : '';
  }

  // ══════════════════════════════════════
  // AUDITORÍA — selección múltiple
  // ══════════════════════════════════════

  auditoria: any[]  = [];
  auditFiltroDesde  = '';
  auditFiltroHasta  = '';
  cargandoAuditoria = false;

  // ══════════════════════════════════════
  // DÍAS CERRADOS (centro sin atención)
  // ══════════════════════════════════════
  diasCerrados: any[] = [];
  nuevoDiaCerrado: { fecha: string; motivo: string } = { fecha: '', motivo: '' };
  creandoDiaCerrado = false;
  modalCitasDiaCerradoAbierto = false;
  diaCerradoSeleccionado: any = null;
  citasDiaCerradoSeleccionado: any[] = [];
  cargandoCitasDiaCerrado = false;

  get hoyISO(): string { return fechaCentro(); }

  cargarDiasCerrados(): void {
    if (!this.hasPermission('agenda.ver')) {
      this.diasCerrados = [];
      return;
    }
    this.http.get<any[]>(`${API}/admin/dias-cerrados`).subscribe({
      next: (data) => { this.diasCerrados = data ?? []; this.cdr.detectChanges(); },
      error: () => { this.diasCerrados = []; this.cdr.detectChanges(); }
    });
  }

  crearDiaCerrado(): void {
    if (!this.hasPermission('agenda.gestionar')) return;
    if (!this.nuevoDiaCerrado.fecha || !this.nuevoDiaCerrado.motivo || this.creandoDiaCerrado) return;
    this.creandoDiaCerrado = true;
    this.http.post<any>(`${API}/admin/dias-cerrados`, this.nuevoDiaCerrado).subscribe({
      next: (res) => {
        this.creandoDiaCerrado = false;
        this.nuevoDiaCerrado = { fecha: '', motivo: '' };
        this.mensajeExito = `Día cerrado correctamente. ${res.citas_canceladas} cita(s) cancelada(s) y notificada(s).`;
        setTimeout(() => this.mensajeExito = '', 5000);
        this.cargarDiasCerrados();
        this.cdr.detectChanges();
      },
      error: (err) => {
        this.creandoDiaCerrado = false;
        this.mensajeError = err?.error?.detail || 'No se pudo cerrar el día.';
        setTimeout(() => this.mensajeError = '', 4000);
        this.cdr.detectChanges();
      }
    });
  }

  verCitasDiaCerrado(dia: any): void {
    if (!this.hasPermission('agenda.ver')) return;
    this.diaCerradoSeleccionado = dia;
    this.modalCitasDiaCerradoAbierto = true;
    this.cargandoCitasDiaCerrado = true;
    this.citasDiaCerradoSeleccionado = [];
    this.http.get<any[]>(`${API}/admin/dias-cerrados/${dia.id}/citas`).subscribe({
      next: (data) => {
        this.citasDiaCerradoSeleccionado = data ?? [];
        this.cargandoCitasDiaCerrado = false;
        this.cdr.detectChanges();
      },
      error: () => { this.cargandoCitasDiaCerrado = false; this.cdr.detectChanges(); }
    });
  }

  reabrirDiaCerrado(dia: any): void {
    if (!this.hasPermission('agenda.gestionar')) return;
    if (!confirm(`¿Reabrir el ${dia.fecha}? Las citas que ya se cancelaron NO se restauran automáticamente.`)) return;
    this.http.delete(`${API}/admin/dias-cerrados/${dia.id}`).subscribe({
      next: () => {
        this.mensajeExito = 'Día reabierto correctamente.';
        setTimeout(() => this.mensajeExito = '', 3000);
        this.cargarDiasCerrados();
        this.cdr.detectChanges();
      },
      error: (err) => {
        this.mensajeError = err?.error?.detail || 'No se pudo reabrir el día.';
        setTimeout(() => this.mensajeError = '', 3000);
        this.cdr.detectChanges();
      }
    });
  }

  cargarAuditoria(): void {
    if (!this.hasPermission('auditoria.ver')) {
      this.auditoria = [];
      this.cargandoAuditoria = false;
      return;
    }

    this.cargandoAuditoria = true;
    let url = `${API}/admin/auditoria?`;
    if (this.auditFiltroDesde) url += `fecha_inicio=${this.auditFiltroDesde}&`;
    if (this.auditFiltroHasta) url += `fecha_fin=${this.auditFiltroHasta}&`;
    this.http.get<any[]>(url).subscribe({
      next: (data) => {
        this.auditoria = data ?? [];
        this.cargandoAuditoria = false;
        this.cdr.detectChanges();
      },
      error: () => { this.auditoria = []; this.cargandoAuditoria = false; this.cdr.detectChanges(); }
    });
  }

  // SA-5: la auditoría es append-only. Se retiraron eliminarAuditoria(),
  // auditoriaSeleccionada, hayAuditoriaSeleccionada,
  // todaAuditoriaSeleccionada, toggleSeleccionarTodaAuditoria() y
  // eliminarAuditoriaSeleccionada() — ya no existe ningún borrado ni
  // selección de registros de auditoría en el dashboard.

  exportarAuditoriaExcel(): void {
    if (!this.hasPermission('auditoria.ver')) return;

    this.exportarComoExcel(this.auditoria.map(a => ({
      'Fecha/Hora': a.fecha, Acción: a.accion, Detalle: a.detalle,
      Entidad: a.entidad, 'ID Entidad': a.entidad_id
    })), 'auditoria');
  }

  exportarAuditoriaPdf(): void { alert('Exportar PDF de auditoría: pendiente.'); }

  // ══════════════════════════════════════
  // UTILIDADES
  // ══════════════════════════════════════

  private exportarComoExcel(datos: any[], nombreArchivo: string): void {
    // NOTA (iteración Admin Inicio): este método genera un .xls que en
    // realidad es texto TSV, lo que hace que Excel muestre "posible
    // pérdida de datos" y rompa tildes/ñ (sin BOM/encoding real). Usado
    // hoy solo por exportarAuditoriaExcel() — Inicio ya migró a
    // exportarComoXlsx() (.xlsx real vía SheetJS). Pendiente migrar
    // Auditoría en su propia fase para no tocar ese módulo ahora.
    if (!datos.length) { alert('No hay datos para exportar.'); return; }
    const headers = Object.keys(datos[0]);
    const filas   = datos.map(fila => headers.map(h => fila[h] ?? '').join('\t'));
    const contenido = [headers.join('\t'), ...filas].join('\n');
    const blob = new Blob([contenido], { type: 'text/tab-separated-values;charset=utf-8;' });
    const url  = URL.createObjectURL(blob);
    const a    = document.createElement('a');
    a.href = url; a.download = `${nombreArchivo}_${fechaCentro()}.xls`;
    a.click(); URL.revokeObjectURL(url);
  }

  /**
   * Genera un .xlsx real (formato binario/XML de Excel, no TSV disfrazado)
   * vía SheetJS. Preserva tildes/ñ correctamente porque el formato .xlsx
   * es UTF-8 nativo — no depende de BOM ni de que Excel adivine el encoding.
   */
  private exportarComoXlsx(datos: any[], nombreArchivo: string, nombreHoja: string): void {
    if (!datos.length) { alert('No hay datos para exportar.'); return; }
    const libro = construirLibroXlsx(datos, nombreHoja);
    XLSX.writeFile(libro, `${nombreArchivo}_${fechaCentro()}.xlsx`);
  }
}
