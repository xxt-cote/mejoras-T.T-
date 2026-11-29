import { ChangeDetectorRef } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { HttpClient, provideHttpClient, withInterceptors } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { Router, provideRouter } from '@angular/router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { authInterceptor } from '../auth.interceptor';
import { AuthService } from '../auth.service';
import { environment } from '../config';
import { ToastService } from '../shared/toast/toast.service';
import { DashboardAdminComponent } from './dashboard-admin';

/**
 * El PDF de una cita se pide con HttpClient (así el interceptor adjunta el Bearer) y se guarda
 * desde un Blob. Antes usaba window.open(): sin la cabecera Authorization el backend respondía
 * 401 y el admin veía una pestaña con un error en vez del documento.
 */

const URL_PDF = (id: number) => `${environment.apiUrl}/citas/${id}/pdf`;

describe('Shell admin — descarga del PDF de una cita', () => {
  let http: HttpTestingController;
  let toast: { success: ReturnType<typeof vi.fn>; error: ReturnType<typeof vi.fn> };
  let descargas: { nombre: string }[];

  function crearShell() {
    const authStub = {
      getNombre: vi.fn(() => 'Sofía'), getFotoUrl: vi.fn(() => null), getRol: vi.fn(() => 'superadmin'),
      hasPermission: vi.fn(() => true), getUsuarioId: vi.fn(() => null)
    } as unknown as AuthService;
    return new DashboardAdminComponent(
      TestBed.inject(Router), TestBed.inject(HttpClient),
      { detectChanges: vi.fn(), markForCheck: vi.fn() } as unknown as ChangeDetectorRef,
      toast as unknown as ToastService, authStub
    );
  }

  beforeEach(() => {
    sessionStorage.clear();
    sessionStorage.setItem('access_token', 'TOKEN-REAL-123');
    sessionStorage.setItem('rol', 'superadmin');
    TestBed.configureTestingModule({
      providers: [provideHttpClient(withInterceptors([authInterceptor])), provideHttpClientTesting(), provideRouter([])]
    });
    http = TestBed.inject(HttpTestingController);
    vi.spyOn(TestBed.inject(Router), 'navigate').mockResolvedValue(true);
    toast = { success: vi.fn(), error: vi.fn() };
    (URL as any).createObjectURL = vi.fn(() => 'blob:mock');
    (URL as any).revokeObjectURL = vi.fn();
    descargas = [];
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
      descargas.push({ nombre: this.download });
    });
  });

  afterEach(() => { vi.restoreAllMocks(); sessionStorage.clear(); });

  it('pide el PDF con el Bearer real y como Blob, sin abrir ninguna URL', () => {
    const abrir = vi.spyOn(window, 'open');
    crearShell().descargarPdf(42);
    const req = http.expectOne(URL_PDF(42));
    expect(req.request.method).toBe('GET');
    expect(req.request.headers.get('Authorization')).toBe('Bearer TOKEN-REAL-123');
    expect(req.request.responseType).toBe('blob');
    expect(abrir).not.toHaveBeenCalled();
    req.flush(new Blob(['%PDF-1.4'], { type: 'application/pdf' }));
  });

  it('guarda el archivo con un nombre legible', () => {
    crearShell().descargarPdf(42);
    http.expectOne(URL_PDF(42)).flush(new Blob(['%PDF-1.4'], { type: 'application/pdf' }));
    expect(descargas).toEqual([{ nombre: 'atencion_42.pdf' }]);
  });

  it('403 y fallo de red avisan con un mensaje claro y no guardan nada', () => {
    const shell = crearShell();
    shell.descargarPdf(7);
    http.expectOne(URL_PDF(7)).flush(new Blob(['no']), { status: 403, statusText: 'Forbidden' });
    shell.descargarPdf(8);
    http.expectOne(URL_PDF(8)).error(new ProgressEvent('error'));
    expect(toast.error).toHaveBeenNthCalledWith(1, 'No tienes permisos para descargar este archivo.');
    expect(toast.error).toHaveBeenNthCalledWith(2, 'No se pudo conectar con el servidor. Revisa tu conexión.');
    expect(descargas).toEqual([]);
  });

  it('401 no duplica el aviso: el interceptor ya cerró la sesión', () => {
    crearShell().descargarPdf(9);
    http.expectOne(URL_PDF(9)).flush(new Blob(['x']), { status: 401, statusText: 'Unauthorized' });
    expect(toast.error).not.toHaveBeenCalled();
  });
});
