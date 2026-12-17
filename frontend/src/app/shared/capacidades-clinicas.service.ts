import { Injectable } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { Observable, of } from 'rxjs';
import { catchError, map, shareReplay } from 'rxjs/operators';
import { environment } from '../config';

const API = environment.apiUrl;
const VIGENCIA_MS = 30_000;

/**
 * Lo que la persona logueada puede hacer clínicamente (su especialidad más sus excepciones).
 * Se guarda 30 segundos para que una lista con muchos documentos no pida lo mismo una y otra vez.
 * Si falla la consulta se asume que no puede nada (igual que el backend: fail-closed).
 */
@Injectable({ providedIn: 'root' })
export class CapacidadesClinicasService {
  private cache: { en: number; datos: Observable<Set<string>> } | null = null;

  constructor(private http: HttpClient) {}

  propias(): Observable<Set<string>> {
    const ahora = Date.now();
    if (!this.cache || ahora - this.cache.en > VIGENCIA_MS) {
      const datos = this.http.get<{ capacidades: string[] }>(`${API}/profesional/capacidades-clinicas`).pipe(
        map(r => new Set<string>(r?.capacidades ?? [])),
        catchError(() => of(new Set<string>())),
        shareReplay(1)
      );
      this.cache = { en: ahora, datos };
    }
    return this.cache.datos;
  }

  /** Olvida lo guardado (por ejemplo, tras anular o reemitir). */
  olvidar(): void { this.cache = null; }
}
