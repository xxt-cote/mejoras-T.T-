import { ChangeDetectorRef } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { HttpClient, provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { Router, provideRouter } from '@angular/router';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { AuthService } from '../auth.service';
import { ToastService } from '../shared/toast/toast.service';
import { AdminAdministradoresComponent } from './administradores/admin-administradores';
import { AdminConfiguracionComponent } from './configuracion/admin-configuracion';
import { DashboardAdminComponent } from './dashboard-admin';

/**
 * Filtros de las pantallas de administración. Tres comparaban con toLowerCase().includes():
 * «nunez» no encontraba «Núñez» y el RUT debía escribirse con el mismo formato guardado.
 */

const adm = (extra: object) => ({ id: 1, nombre: 'Admin', correo: 'a@utem.cl', telefono: null, foto_url: null, rol: 'admin', activo: true, ...extra });

describe('Configuración → listas de usuarios: búsqueda local', () => {
  function componente() {
    TestBed.configureTestingModule({ imports: [AdminConfiguracionComponent] });
    return TestBed.createComponent(AdminConfiguracionComponent).componentInstance;
  }

  it('profesionales: tildes, mayúsculas y RUT en cualquier formato', () => {
    const c = componente();
    c.usuariosProfesionales = [
      { nombre: 'María Núñez', rut: '12.345.678-9', estado: 'activo' },
      { nombre: 'José Pérez', rut: '9876543-K', estado: 'activo' },
      { nombre: null, rut: null }
    ];
    for (const q of ['nunez', 'NÚÑEZ', '  nunez ', '12345678', '12.345.678-9', '123456789']) {
      c.usuariosBusqueda = q;
      expect(c.profesionalesFiltrados.map(p => p.nombre), q).toEqual(['María Núñez']);
    }
    c.usuariosBusqueda = '9876543k';
    expect(c.profesionalesFiltrados.map(p => p.nombre)).toEqual(['José Pérez']);
  });

  it('administradores: busca por nombre, RUT o correo sin distinguir tildes, y soporta campos nulos', () => {
    const c = componente();
    c.usuariosAdministradores = [adm({ id: 1, nombre: 'Ñandú Pérez', correo: 'nandu@utem.cl', rut: '1.111.111-1' }), adm({ id: 2, nombre: null, correo: null, rut: null })];
    for (const q of ['nandu', 'PÉREZ', 'NANDU@UTEM', '11111111']) {
      c.usuariosBusqueda = q;
      expect(c.administradoresFiltrados.map(a => a.id), q).toEqual([1]);
    }
    c.usuariosBusqueda = '';
    expect(c.administradoresFiltrados.length).toBe(2);
  });

  it('consulta con comodines o regex no filtra por ellos', () => {
    const c = componente();
    c.usuariosProfesionales = [{ nombre: 'Ana', rut: '1-9', estado: 'activo' }];
    for (const q of ['.*', '%', '[a-z]', '(']) { c.usuariosBusqueda = q; expect(c.profesionalesFiltrados.length, q).toBe(0); }
  });
});

describe('Administradores: filtro de texto', () => {
  it('ignora tildes y mayúsculas, y no se rompe con nombre o correo nulos', () => {
    TestBed.configureTestingModule({ imports: [AdminAdministradoresComponent], providers: [provideHttpClient(), provideHttpClientTesting()] });
    const c = TestBed.createComponent(AdminAdministradoresComponent).componentInstance;
    c.administradores = [adm({ id: 1, nombre: 'Ñandú Pérez' }), adm({ id: 2, nombre: null, correo: 'otro@utem.cl' })] as any;
    for (const q of ['nandu', 'PÉREZ', ' perez ']) { c.filtroTexto = q; expect(c.administradoresFiltrados.map(a => a.id), q).toEqual([1]); }
    c.filtroTexto = 'OTRO@';
    expect(c.administradoresFiltrados.map(a => a.id)).toEqual([2]);
    c.filtroTexto = '.*';
    expect(c.administradoresFiltrados.length).toBe(0);
  });
});

describe('Búsqueda global del admin (topbar)', () => {
  let http: HttpTestingController;
  /** Coincide con GET …/admin/estudiantes?q=… sin depender de si la URL lleva el texto o HttpParams. */
  const esBusqueda = (q?: string) => (r: { urlWithParams: string }) => {
    const u = new URL(r.urlWithParams, 'http://x');
    return u.pathname.endsWith('/admin/estudiantes') && (q === undefined || u.searchParams.get('q') === q);
  };

  function shell(permisos: string[] = ['profesionales.ver', 'usuarios.ver']) {
    const authStub = {
      getNombre: vi.fn(() => 'S'), getFotoUrl: vi.fn(() => null), getRol: vi.fn(() => 'superadmin'),
      hasPermission: vi.fn((p: string) => permisos.includes(p)), getUsuarioId: vi.fn(() => null)
    } as unknown as AuthService;
    const toast = { success: vi.fn(), error: vi.fn() } as unknown as ToastService;
    return new DashboardAdminComponent(
      TestBed.inject(Router), TestBed.inject(HttpClient),
      { detectChanges: vi.fn(), markForCheck: vi.fn() } as unknown as ChangeDetectorRef, toast, authStub
    );
  }

  beforeEach(() => {
    sessionStorage.clear();
    TestBed.configureTestingModule({ providers: [provideHttpClient(), provideHttpClientTesting(), provideRouter([])] });
    http = TestBed.inject(HttpTestingController);
    vi.spyOn(TestBed.inject(Router), 'navigate').mockResolvedValue(true);
  });

  it('encuentra profesionales sin distinguir tildes ni mayúsculas, y por especialidad', () => {
    const c = shell(['profesionales.ver']);
    c.profesionales = [{ nombre: 'María Núñez', especialidad: 'Nutrición' }, { nombre: 'Juan', especialidad: 'Kinesiología' }, { nombre: null, especialidad: null }];
    c.busquedaGlobal = 'NUNEZ'; c.buscarGlobal();
    expect(c.resultadosBusquedaGlobal.profesionales.map((p: any) => p.nombre)).toEqual(['María Núñez']);
    c.busquedaGlobal = 'kinesiologia'; c.buscarGlobal();
    expect(c.resultadosBusquedaGlobal.profesionales.map((p: any) => p.nombre)).toEqual(['Juan']);
  });

  it('con menos de 2 caracteres limpia los resultados y no consulta al servidor', () => {
    const c = shell();
    c.resultadosBusquedaGlobal = { profesionales: [{ nombre: 'x' }], estudiantes: [{ nombre: 'y' }] };
    c.busquedaGlobal = ' a '; c.buscarGlobal();
    expect(c.resultadosBusquedaGlobal).toEqual({ profesionales: [], estudiantes: [] });
    http.expectNone(() => true);
  });

  it('sin el permiso usuarios.ver no pide estudiantes', () => {
    const c = shell(['profesionales.ver']);
    c.busquedaGlobal = 'ana'; c.buscarGlobal();
    http.expectNone(() => true);
    expect(c.buscandoGlobal).toBe(false);
  });

  it('una respuesta lenta de una búsqueda anterior NO pisa a la más reciente', () => {
    const c = shell(['usuarios.ver']);
    c.busquedaGlobal = 'ana'; c.buscarGlobal();
    const primera = http.expectOne(esBusqueda('ana'));
    c.busquedaGlobal = 'anabel'; c.buscarGlobal();
    const segunda = http.expectOne(esBusqueda('anabel'));
    segunda.flush([{ id: 2, nombre: 'Anabel' }]);
    expect(c.resultadosBusquedaGlobal.estudiantes.map((e: any) => e.nombre)).toEqual(['Anabel']);
    if (!primera.cancelled) primera.flush([{ id: 1, nombre: 'Ana' }, { id: 3, nombre: 'Anastasia' }]); // llega tarde
    expect(c.resultadosBusquedaGlobal.estudiantes.map((e: any) => e.nombre)).toEqual(['Anabel']);
    expect(c.buscandoGlobal).toBe(false);
  });

  it('si el usuario borra el texto mientras hay una consulta en curso, su respuesta no reaparece', () => {
    const c = shell(['usuarios.ver']);
    c.busquedaGlobal = 'ana'; c.buscarGlobal();
    const req = http.expectOne(esBusqueda());
    c.busquedaGlobal = ''; c.buscarGlobal();
    if (!req.cancelled) req.flush([{ id: 1, nombre: 'Ana' }]);
    expect(c.resultadosBusquedaGlobal).toEqual({ profesionales: [], estudiantes: [] });
    expect(c.buscandoGlobal).toBe(false);
  });

  it('un error del servidor deja de mostrar «buscando» y no lanza', () => {
    const c = shell(['usuarios.ver']);
    c.busquedaGlobal = 'ana'; c.buscarGlobal();
    expect(c.buscandoGlobal).toBe(true);
    http.expectOne(esBusqueda()).flush('x', { status: 500, statusText: 'x' });
    expect(c.buscandoGlobal).toBe(false);
  });

  it('el texto viaja codificado en la URL (sin romper la consulta con & ni #)', () => {
    const c = shell(['usuarios.ver']);
    c.busquedaGlobal = 'a&b#c d'; c.buscarGlobal();
    const req = http.expectOne(esBusqueda());
    expect(new URL(req.request.urlWithParams, 'http://x').searchParams.get('q')).toBe('a&b#c d');
    req.flush([]);
  });
});
