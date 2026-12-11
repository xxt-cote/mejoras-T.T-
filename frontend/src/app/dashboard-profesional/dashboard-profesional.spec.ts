import { TestBed, ComponentFixture } from '@angular/core/testing';
import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { provideRouter } from '@angular/router';
import { vi } from 'vitest';
import { DashboardProfesionalComponent } from './dashboard-profesional';
import { AuthService } from '../auth.service';

/** Dashboard Profesional: modo claro/oscuro e iconos (la estructura no cambia). */
describe('DashboardProfesionalComponent — modo claro/oscuro e iconos', () => {
  let fixture: ComponentFixture<DashboardProfesionalComponent>;
  let c: DashboardProfesionalComponent;

  beforeEach(async () => {
    localStorage.clear();
    await TestBed.configureTestingModule({
      imports: [DashboardProfesionalComponent],
      providers: [
        provideRouter([]), provideHttpClient(), provideHttpClientTesting(),
        { provide: AuthService, useValue: { getRol: () => 'profesional', getUsuarioId: () => 7, logout: vi.fn() } }
      ]
    }).compileComponents();
    fixture = TestBed.createComponent(DashboardProfesionalComponent);
    c = fixture.componentInstance;
  });

  it('modo claro: el contenedor no lleva la clase tema-oscuro', () => {
    fixture.detectChanges();
    expect(fixture.nativeElement.querySelector('.dashboard-prof').classList).not.toContain('tema-oscuro');
  });

  it('modo oscuro: el contenedor lleva la clase tema-oscuro', () => {
    c.temaOscuro = true;
    fixture.detectChanges();
    expect(fixture.nativeElement.querySelector('.dashboard-prof').classList).toContain('tema-oscuro');
  });

  it('alternar el tema cambia el estado y lo persiste', () => {
    c.toggleTema();
    expect(c.temaOscuro).toBe(true);
    expect(localStorage.getItem('prof_tema_oscuro')).toBe('true');
    c.toggleTema();
    expect(c.temaOscuro).toBe(false);
    expect(localStorage.getItem('prof_tema_oscuro')).toBe('false');
  });

  it('los iconos son Material Symbols Outlined (sin SVG inline)', () => {
    fixture.detectChanges();
    const el = fixture.nativeElement as HTMLElement;
    expect(el.querySelectorAll('svg').length).toBe(0);
    expect(el.querySelectorAll('.material-symbols-outlined').length).toBeGreaterThan(5);
  });

  it('la agenda reutiliza la grilla del administrador en modo consulta propia', () => {
    (c as any).profesionalId = 7;
    c.seccionActiva = 'horario';
    c.horarioTab = 'agenda';
    c.perfil = {
      ...c.perfil,
      nombre: 'Dra. Propia',
      especialidad: 'Nutrición',
      estado: 'activo'
    };
    c.semanaActual = [
      { nombre: 'Lun', num: 2, fecha: '2026-11-02', esHoy: false },
      { nombre: 'Mar', num: 3, fecha: '2026-11-03', esHoy: false },
      { nombre: 'Mié', num: 4, fecha: '2026-11-04', esHoy: true },
      { nombre: 'Jue', num: 5, fecha: '2026-11-05', esHoy: false },
      { nombre: 'Vie', num: 6, fecha: '2026-11-06', esHoy: false },
      { nombre: 'Sáb', num: 7, fecha: '2026-11-07', esHoy: false },
      { nombre: 'Dom', num: 8, fecha: '2026-11-08', esHoy: false }
    ];
    c.horasGrilla = ['09:00', '09:45'];
    fixture.detectChanges();

    const agenda = fixture.nativeElement.querySelector('app-admin-horario') as HTMLElement;
    expect(agenda).toBeTruthy();
    const texto = agenda.textContent ?? '';
    expect(texto).toContain('Dra. Propia');
    expect(texto).toContain('Solo consulta');
    expect(texto).not.toContain('Nueva cita');
    expect(texto).not.toContain('Solicitar sobrecupo');
    expect(texto).not.toContain('Solicitudes de horario pendientes');
  });
});

/** Cambio de contraseña: mismo modal que el dashboard de Estudiante, sin formulario en línea. */
describe('DashboardProfesionalComponent — cambio de contraseña con el modal compartido', () => {
  let fixture: ComponentFixture<DashboardProfesionalComponent>;
  let c: DashboardProfesionalComponent;
  let http: HttpTestingController;

  beforeEach(async () => {
    localStorage.clear();
    sessionStorage.clear();
    await TestBed.configureTestingModule({
      imports: [DashboardProfesionalComponent],
      providers: [
        provideRouter([]), provideHttpClient(), provideHttpClientTesting(),
        { provide: AuthService, useValue: { getRol: () => 'profesional', getUsuarioId: () => 7, logout: vi.fn() } }
      ]
    }).compileComponents();
    fixture = TestBed.createComponent(DashboardProfesionalComponent);
    c = fixture.componentInstance;
    http = TestBed.inject(HttpTestingController);
    (c as any).profesionalId = 5;
  });

  it('abrir el modal limpia el error anterior y cerrarlo lo oculta', () => {
    c.errorPassword = 'error viejo';
    c.abrirModalPassword();
    expect(c.modalPasswordAbierto).toBe(true);
    expect(c.errorPassword).toBe('');
    c.cerrarModalPassword();
    expect(c.modalPasswordAbierto).toBe(false);
  });

  it('cambiar la contraseña envía el PATCH, cierra el modal y guarda el token renovado', () => {
    sessionStorage.setItem('access_token', 'token-viejo');
    c.abrirModalPassword();
    c.cambiarPassword({ actual: 'Actual#Clave1', nueva: 'Nueva#Clave9' });
    expect(c.guardandoPassword).toBe(true);

    const req = http.expectOne(r => r.url.endsWith('/cambiar-password'));
    expect(req.request.method).toBe('PATCH');
    expect(req.request.body).toEqual({ contrasena_actual: 'Actual#Clave1', contrasena_nueva: 'Nueva#Clave9' });
    req.flush({ message: 'Contraseña actualizada correctamente', access_token: 'token-renovado' });

    expect(c.guardandoPassword).toBe(false);
    expect(c.modalPasswordAbierto).toBe(false);
    expect(c.mensajeExito).toBe('Contraseña actualizada correctamente.');
    expect(sessionStorage.getItem('access_token')).toBe('token-renovado');
  });

  it('si el servidor rechaza la contraseña, el modal sigue abierto con el motivo y el token no cambia', () => {
    sessionStorage.setItem('access_token', 'token-viejo');
    c.abrirModalPassword();
    c.cambiarPassword({ actual: 'mala', nueva: 'Nueva#Clave9' });
    http.expectOne(r => r.url.endsWith('/cambiar-password'))
      .flush({ detail: 'La contraseña actual es incorrecta.' }, { status: 400, statusText: 'Bad Request' });

    expect(c.modalPasswordAbierto).toBe(true);
    expect(c.guardandoPassword).toBe(false);
    expect(c.errorPassword).toBe('La contraseña actual es incorrecta.');
    expect(sessionStorage.getItem('access_token')).toBe('token-viejo');
  });

  it('un segundo envío mientras se guarda no repite el PATCH', () => {
    c.cambiarPassword({ actual: 'Actual#Clave1', nueva: 'Nueva#Clave9' });
    c.cambiarPassword({ actual: 'Actual#Clave1', nueva: 'Nueva#Clave9' });
    expect(http.match(r => r.url.endsWith('/cambiar-password')).length).toBe(1);
  });

  it('Mi perfil ya no trae el formulario en línea: ofrece «Cambiar contraseña» que abre el modal', () => {
    c.seccionActiva = 'perfil';
    fixture.detectChanges();
    const el = fixture.nativeElement as HTMLElement;
    expect(el.querySelector('.password-wrap-prof')).toBeNull();
    const boton = Array.from(el.querySelectorAll('button')).find(b => (b.textContent ?? '').includes('Cambiar contraseña')) as HTMLButtonElement;
    expect(boton).toBeTruthy();
    boton.click();
    fixture.detectChanges();
    expect(c.modalPasswordAbierto).toBe(true);
    expect(el.querySelector('app-cambiar-password-modal')).not.toBeNull();
  });
});

