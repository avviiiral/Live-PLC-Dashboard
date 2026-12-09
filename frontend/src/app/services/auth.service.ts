import { Injectable, inject, signal } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { firstValueFrom } from 'rxjs';

export interface CurrentUser {
  authenticated: boolean;
  id?: number;
  is_superuser: boolean;
  username?: string;
  role?: string | null;
  role_label?: string | null;
  can_manage_users?: boolean;
  can_edit_schedule?: boolean;
  can_edit_maintenance?: boolean;
}

const apiBase = () => `${window.location.protocol}//${window.location.hostname}:8000/api/v1`;

@Injectable({ providedIn: 'root' })
export class AuthService {
  private readonly http = inject(HttpClient);
  readonly user = signal<CurrentUser | null>(null);

  async refresh(): Promise<CurrentUser> {
    const user = await firstValueFrom(
      this.http.get<CurrentUser>(`${apiBase()}/auth/me/`, { withCredentials: true }),
    );
    this.user.set(user);
    return user;
  }

  async login(username: string, password: string): Promise<CurrentUser> {
    await firstValueFrom(
      this.http.get(`${apiBase()}/auth/csrf/`, { withCredentials: true }),
    );
    const user = await firstValueFrom(
      this.http.post<CurrentUser>(
        `${apiBase()}/auth/login/`,
        { username, password },
        { withCredentials: true },
      ),
    );
    this.user.set(user);
    return user;
  }

  async logout(): Promise<void> {
    await firstValueFrom(
      this.http.post(`${apiBase()}/auth/logout/`, {}, { withCredentials: true }),
    );
    this.user.set({ authenticated: false, is_superuser: false });
  }
}
