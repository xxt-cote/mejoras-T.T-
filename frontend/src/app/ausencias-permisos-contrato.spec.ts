import { describe, expect, it, vi } from 'vitest';
import { of } from 'rxjs';
import { HttpClient } from '@angular/common/http';
import { AuthService } from './auth.service';
import { ROLE_DEFAULT_PERMISSIONS, isPermission } from './shared/auth/permission.model';

/**
 * Contrato con el backend (ausencias del personal). Igual que FE-A1 con agenda.sobrecupo: si el
 * backend entrega un permiso que el catálogo del frontend no conoce, normalizarContexto…
 * rechaza el contexto COMPLETO y el menú del superadmin queda reducido a Inicio y Mi perfil.
 */
describe('Permisos de ausencias — contrato frontend/backend', () => {
  it('el catálogo conoce ausencias.resolver y ausencias.solicitar_propias', () => {
    expect(isPermission('ausencias.resolver')).toBe(true);
    expect(isPermission('ausencias.solicitar_propias')).toBe(true);
  });

  it('el profesional recibe por defecto ausencias.solicitar_propias (espejo del backend)', () => {
    expect(ROLE_DEFAULT_PERMISSIONS.profesional).toContain('ausencias.solicitar_propias');
    expect(ROLE_DEFAULT_PERMISSIONS.estudiante).not.toContain('ausencias.solicitar_propias');
  });

  it('un contexto administrativo con ausencias.resolver NO se rechaza y conserva TODOS sus permisos', () => {
    const http = {
      get: vi.fn(() => of({
        rol: 'superadmin', perfil: null,
        permisos: ['agenda.ver', 'agenda.gestionar', 'ausencias.resolver', 'reportes.ver'],
        alcance: { tipo: 'institucional', especialidades: [] }
      }))
    } as unknown as HttpClient;
    const auth = new AuthService(http);
    sessionStorage.setItem('rol', 'superadmin');
    let error: unknown = null;
    auth.cargarAccesoAdministrativo().subscribe({ error: e => { error = e; } });
    expect(error).toBeNull();
    expect(auth.hasPermission('ausencias.resolver')).toBe(true);
    expect(auth.hasPermission('agenda.ver')).toBe(true);   // antes de la corrección esto quedaba en false
    expect(auth.hasPermission('reportes.ver')).toBe(true);
    sessionStorage.clear();
  });
});
