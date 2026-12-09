import { Component, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { HttpClient } from '@angular/common/http';
import { AuthService } from '../../services/auth.service';
import { ActivatedRoute } from '@angular/router';
import { NotificationService } from '../../services/notification.service';
import { DashboardService, StationMaintenanceItem } from '../../services/dashboard.service';
import { firstValueFrom, interval } from 'rxjs';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';

@Component({
  selector: 'app-feature-page',
  standalone: true,
  imports: [FormsModule],
  template: `
    <section class="feature-page">
      <div class="eyebrow">IIOT PLATFORM / MODULE</div>
      <h1>{{ title }}</h1>
      <p>{{ description }}</p>

      @if (title === 'Production Events') {
        <section class="events-maintenance" aria-labelledby="station-maintenance-heading">
          <div class="events-toolbar">
            <div>
              <h2 id="station-maintenance-heading">Station maintenance</h2>
              <p>Temporarily pause station idle tracking and idle notifications during planned maintenance.</p>
            </div>
            <button type="button" class="settings-action secondary" (click)="loadMaintenance()" [disabled]="maintenanceLoading()">Refresh</button>
          </div>
          @if (maintenanceError()) { <p class="settings-error" role="alert">{{ maintenanceError() }}</p> }
          @if (maintenanceLoading() && !maintenanceStations().length) {
            <p class="settings-note">Loading configured stations…</p>
          } @else if (!maintenanceStations().length) {
            <p class="settings-note">No active stations are configured.</p>
          } @else {
            <div class="maintenance-list">
              @for (station of maintenanceStations(); track station.id) {
                <article class="maintenance-row">
                  <div class="maintenance-identity">
                    <strong>{{ station.name }}</strong>
                    <span>{{ station.plant }} / {{ station.line }} · {{ station.code }}</span>
                    @if (station.maintenance_active) {
                      <small class="maintenance-until">
                        Under maintenance since {{ station.maintenance_started_at ? formatMaintenanceTime(station.maintenance_started_at) : 'start time unavailable' }}
                      </small>
                    } @else if (station.maintenance_started_at && station.maintenance_until) {
                      <small class="maintenance-until">
                        Last maintenance: {{ formatMaintenanceTime(station.maintenance_started_at) }} – {{ formatMaintenanceTime(station.maintenance_until) }}
                      </small>
                    }
                  </div>
                  <label class="maintenance-start-control">
                    <span>Maintenance started at ({{ maintenanceTimezone() }})</span>
                    <input type="datetime-local"
                      [value]="maintenanceStartTimes()[station.id] ?? maintenanceNowLocal()"
                      [max]="maintenanceNowLocal()"
                      (change)="setMaintenanceStartTime(station.id, $any($event.target).value)"
                      [disabled]="station.maintenance_active || maintenanceBusy()[station.id]" />
                  </label>
                  <div class="maintenance-toggle">
                    <button type="button" class="maintenance-switch"
                      role="switch"
                      [attr.aria-checked]="station.maintenance_active"
                      [attr.aria-label]="station.maintenance_active ? 'Disable maintenance for ' + station.name : 'Enable maintenance for ' + station.name"
                      [class.is-active]="station.maintenance_active"
                      [disabled]="maintenanceBusy()[station.id]"
                      (click)="toggleMaintenance(station, !station.maintenance_active)">
                      <span class="maintenance-switch-thumb"></span>
                    </button>
                    <span class="maintenance-toggle-label">
                      {{ maintenanceBusy()[station.id] ? 'Saving…' : station.maintenance_active ? 'Under Maintenance' : 'Normal monitoring' }}
                    </span>
                  </div>
                </article>
              }
            </div>
          }
        </section>
      } @else if (title === 'Settings') {
        <section class="settings-card" aria-labelledby="station-notifications-title">
          <div class="settings-copy">
            <h2 id="station-notifications-title">Station push notifications</h2>
            <p>Receive an alert when a station records no PASS/FAIL result for 2 × its ideal cycle time + 30 seconds of scheduled shift time, then every 2 minutes of scheduled time until it produces again. Breaks, maintenance and time outside shifts do not count.</p>
            @if (!notifications.supported) {
              <p class="settings-note" role="status">This browser does not support Web Push notifications. Use a supported browser over localhost or HTTPS.</p>
            } @else if (notifications.enabled()) {
              <p class="settings-status" role="status">Push notifications are enabled for this browser.</p>
            } @else {
              <p class="settings-note">Push notifications are currently disabled for this browser.</p>
            }
            @if (notifications.error()) { <p class="settings-error" role="alert">{{ notifications.error() }}</p> }
          </div>
          @if (notifications.enabled()) {
            <button type="button" class="settings-action" (click)="notifications.disable()" [disabled]="notifications.busy()">
              {{ notifications.busy() ? 'Disabling…' : 'Disable push notifications' }}
            </button>
          } @else {
            <button type="button" class="settings-action" (click)="notifications.enable()" [disabled]="notifications.busy() || !notifications.supported">
              {{ notifications.busy() ? 'Enabling…' : 'Enable push notifications' }}
            </button>
          }
        </section>

        <section class="settings-card password-settings" aria-labelledby="own-password-title">
          <div class="settings-copy">
            <h2 id="own-password-title">Change your password</h2>
            <p>Update the password for your own account. Your current session will remain active.</p>
          </div>
          <form class="password-form" (ngSubmit)="changeOwnPassword()">
            <label>Current password
              <input type="password" name="currentPassword" [(ngModel)]="currentPassword" autocomplete="current-password" required>
            </label>
            <label>New password
              <input type="password" name="newPassword" [(ngModel)]="newPassword" autocomplete="new-password" required>
            </label>
            <label>Confirm new password
              <input type="password" name="confirmPassword" [(ngModel)]="confirmPassword" autocomplete="new-password" required>
            </label>
            <button class="settings-action" type="submit" [disabled]="passwordSaving">Change my password</button>
          </form>
          @if (passwordError) { <p class="settings-error" role="alert">{{ passwordError }}</p> }
          @if (passwordMessage) { <p class="settings-status" role="status">{{ passwordMessage }}</p> }
        </section>

        @if (auth.user()?.can_manage_users || auth.user()?.is_superuser) {
          <section class="settings-card password-settings" aria-labelledby="managed-password-title">
            <div class="settings-copy">
              <h2 id="managed-password-title">{{ auth.user()?.is_superuser ? 'Manage all account passwords' : 'Manage subordinate passwords' }}</h2>
              <p>{{ auth.user()?.is_superuser ? 'As Super User, you can reset any account password.' : 'You can reset passwords for users anywhere below your position in the reporting hierarchy.' }} Passwords are reset, never displayed.</p>
            </div>
            @if (managedPasswordUsers().length) {
              <form class="password-form" (ngSubmit)="resetManagedPassword()">
                <label>User account
                  <select name="managedUserId" [(ngModel)]="managedUserId" required>
                    <option [ngValue]="null">Select user</option>
                    @for (item of managedPasswordUsers(); track item.id) {
                      @if (item.id !== auth.user()?.id) {
                        <option [ngValue]="item.id">{{ item.name }} · {{ item.role_label }} · {{ item.email }}</option>
                      }
                    }
                  </select>
                </label>
                <label>New password
                  <input type="password" name="managedNewPassword" [(ngModel)]="managedNewPassword" autocomplete="new-password" required>
                </label>
                <label>Confirm new password
                  <input type="password" name="managedConfirmPassword" [(ngModel)]="managedConfirmPassword" autocomplete="new-password" required>
                </label>
                <button class="settings-action" type="submit" [disabled]="managedPasswordSaving || managedUserId === null">
                  {{ managedPasswordSaving ? 'Resetting…' : 'Reset selected user password' }}
                </button>
              </form>
              <p class="password-hint">Use a password that is not based on the user's name, username or email. Django's configured password rules are enforced.</p>
            } @else {
              <p class="settings-note">No subordinate accounts are currently available for password reset.</p>
            }
            @if (managedPasswordError) { <p class="settings-error" role="alert">{{ managedPasswordError }}</p> }
            @if (managedPasswordMessage) { <p class="settings-status" role="status">{{ managedPasswordMessage }}</p> }
          </section>
        }
      } @else {
        <div class="feature-placeholder">
          <div class="placeholder-symbol">↗</div>
          <h2>Module foundation created</h2>
          <p>
            This module will be implemented and connected to the Django
            backend in the next development phase.
          </p>
        </div>
      }
    </section>
  `,
  styles: [`
    .feature-page {
      max-width: 1100px;
      margin: 0 auto;
    }

    .eyebrow {
      color: #758174;
      font-size: 10px;
      font-weight: 700;
      letter-spacing: 1.3px;
      margin-bottom: 12px;
    }

    h1 {
      font-size: 30px;
      letter-spacing: -1px;
      margin: 0;
    }

    .feature-page > p {
      color: #7b8490;
      font-size: 13px;
    }

    .password-settings { align-items: stretch; flex-direction: column; }
    .password-form { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:12px; width:100%; }
    .password-form label { display:flex; flex-direction:column; gap:6px; color:#526253; font-size:12px; font-weight:600; }
    .password-form input,.password-form select { box-sizing:border-box; width:100%; min-width:0; height:40px; padding:0 10px; border:1px solid #dce3da; border-radius:7px; background:#fff; font:inherit; }
    .password-form button { justify-self:start; }
    .password-hint { margin:0; color:#68736b; font-size:12px; line-height:1.5; grid-column:1 / -1; }
    .settings-card {
      margin-top: 28px;
      padding: 24px;
      background: #fff;
      border: 1px solid #e7e9e5;
      border-radius: 12px;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 24px;
    }

    .settings-copy { min-width: 0; }
    .settings-copy h2 { margin: 0 0 8px; }
    .settings-copy p { margin: 0; color: #68736b; font-size: 13px; line-height: 1.6; }
    .settings-copy .settings-status { color: #237a43; margin-top: 8px; }
    .settings-copy .settings-note { margin-top: 8px; }
    .settings-copy .settings-error { color: #b42318; margin-top: 8px; }
    .settings-action {
      flex: 0 0 auto;
      border: 0;
      border-radius: 8px;
      padding: 10px 16px;
      background: #315d3a;
      color: #fff;
      font: inherit;
      font-size: 13px;
      cursor: pointer;
    }
    .settings-action:disabled { opacity: .55; cursor: not-allowed; }
    @media (max-width: 640px) {
      .settings-card { align-items: stretch; flex-direction: column; }
      .password-form { grid-template-columns:1fr; }
    }

    .events-maintenance {
      margin-top: 28px;
      background: #fff;
      border: 1px solid #e7e9e5;
      border-radius: 12px;
      padding: 22px;
    }
    .events-toolbar { display:flex; align-items:center; justify-content:space-between; gap:18px; margin-bottom:18px; }
    .events-toolbar h2 { margin:0 0 6px; }
    .events-toolbar p { margin:0; color:#68736b; font-size:13px; line-height:1.6; }
    .maintenance-list { display:flex; flex-direction:column; }
    .maintenance-row { display:grid; grid-template-columns:minmax(180px,1fr) minmax(220px,280px) auto; align-items:center; gap:20px; padding:16px 0; border-top:1px solid #edf0ec; }
    .maintenance-identity { display:flex; flex-direction:column; gap:4px; min-width:0; }
    .maintenance-identity strong { font-size:14px; }
    .maintenance-identity span,.maintenance-identity small { color:#758174; font-size:12px; }
    .maintenance-identity .maintenance-until { color:#9a6417; }
    .maintenance-start-control { display:flex; flex-direction:column; gap:5px; color:#68736b; font-size:11px; min-width:0; }
    .maintenance-start-control input { width:100%; min-width:0; box-sizing:border-box; border:1px solid #dfe5dc; border-radius:7px; padding:8px; background:#fff; color:#263329; font:inherit; }
    .maintenance-toggle { display:flex; align-items:center; justify-content:flex-start; gap:11px; min-width:180px; font-size:12px; font-weight:600; }
    .maintenance-toggle-label { color:#263329; white-space:nowrap; }
    .maintenance-switch {
      position:relative;
      display:inline-flex;
      align-items:center;
      flex:0 0 auto;
      width:44px;
      height:24px;
      padding:3px;
      border:0;
      border-radius:999px;
      background:#cbd2ca;
      cursor:pointer;
      transition:background-color .18s ease, box-shadow .18s ease;
    }
    .maintenance-switch.is-active { background:#b7791f; }
    .maintenance-switch-thumb {
      display:block;
      width:18px;
      height:18px;
      border-radius:50%;
      background:#fff;
      box-shadow:0 1px 3px rgba(25,35,25,.22);
      transform:translateX(0);
      transition:transform .18s ease;
    }
    .maintenance-switch.is-active .maintenance-switch-thumb { transform:translateX(20px); }
    .maintenance-switch:focus-visible { outline:3px solid rgba(49,93,58,.25); outline-offset:2px; }
    .maintenance-switch:disabled { opacity:.55; cursor:not-allowed; }
    .settings-action.secondary { background:#eef2ed; color:#315d3a; }
    @media (max-width:700px) {
      .maintenance-row { grid-template-columns:1fr 1fr; gap:12px; }
      .maintenance-toggle { grid-column:1 / -1; }
      .events-toolbar { align-items:flex-start; }
    }

    .feature-placeholder {
      margin-top: 32px;
      min-height: 280px;
      background: #fff;
      border: 1px solid #e7e9e5;
      border-radius: 12px;
      display: flex;
      flex-direction: column;
      align-items: center;
      justify-content: center;
      text-align: center;
      padding: 30px;
    }

    .placeholder-symbol {
      width: 46px;
      height: 46px;
      border-radius: 12px;
      background: #edf3ec;
      color: #47774e;
      display: grid;
      place-items: center;
      font-size: 24px;
    }

    h2 {
      font-size: 17px;
      margin: 18px 0 4px;
    }

    .feature-placeholder p {
      max-width: 420px;
      color: #818994;
      font-size: 13px;
      line-height: 1.7;
    }
  `],
})
export class FeaturePage {
  private readonly route = inject(ActivatedRoute);
  private readonly http = inject(HttpClient);
  protected readonly auth = inject(AuthService);
  private readonly dashboard = inject(DashboardService);
  protected readonly notifications = inject(NotificationService);
  protected readonly maintenanceStations = signal<StationMaintenanceItem[]>([]);
  protected readonly maintenanceLoading = signal(false);
  protected readonly maintenanceError = signal<string | null>(null);
  protected readonly maintenanceBusy = signal<Record<number, boolean>>({});
  protected readonly maintenanceStartTimes = signal<Record<number, string>>({});
  protected readonly maintenanceTimezone = signal("Asia/Kolkata");
  protected readonly maintenanceNowLocal = signal("");
  protected readonly managedPasswordUsers = signal<Array<{id:number;name:string;email:string;role_label:string;is_superuser:boolean}>>([]);
  protected managedUserId: number | null = null;
  protected currentPassword = '';
  protected newPassword = '';
  protected confirmPassword = '';
  protected passwordSaving = false;
  protected passwordError = '';
  protected passwordMessage = '';
  protected managedNewPassword = '';
  protected managedConfirmPassword = '';
  protected managedPasswordSaving = false;
  protected managedPasswordError = '';
  protected managedPasswordMessage = '';

  private readonly apiBase = () => `${window.location.protocol}//${window.location.hostname}:8000/api/v1`;

  readonly title = this.route.snapshot.data['title'] as string;
  readonly description = this.route.snapshot.data['description'] as string;

  constructor() {
    if (this.title === 'Settings') {
      this.notifications.refreshState().catch(() => undefined);
      if (this.auth.user()?.can_manage_users || this.auth.user()?.is_superuser) void this.loadManagedPasswordUsers();
    }
    if (this.title === 'Production Events') {
      void this.loadMaintenance();
      interval(30_000).pipe(takeUntilDestroyed()).subscribe(() => {
        void this.loadMaintenance();
      });
    }
  }


  async loadManagedPasswordUsers(): Promise<void> {
    try {
      const response = await firstValueFrom(this.http.get<any>(this.apiBase() + '/users/', { withCredentials: true }));
      this.managedPasswordUsers.set(response.password_reset_users ?? []);
    } catch (error: any) {
      this.managedPasswordError = error?.error?.detail ?? 'Could not load subordinate accounts.';
    }
  }

  async changeOwnPassword(): Promise<void> {
    this.passwordError = '';
    this.passwordMessage = '';
    if (this.newPassword !== this.confirmPassword) {
      this.passwordError = 'New password and confirmation do not match.';
      return;
    }
    this.passwordSaving = true;
    try {
      const response = await firstValueFrom(this.http.post<any>(
        this.apiBase() + '/auth/password/change/',
        { current_password: this.currentPassword, new_password: this.newPassword, confirm_password: this.confirmPassword },
        { withCredentials: true },
      ));
      this.passwordMessage = response.detail;
      this.currentPassword = '';
      this.newPassword = '';
      this.confirmPassword = '';
    } catch (error: any) {
      this.passwordError = error?.error?.detail ?? 'Could not change your password.';
    } finally {
      this.passwordSaving = false;
    }
  }

  async resetManagedPassword(): Promise<void> {
    this.managedPasswordError = '';
    this.managedPasswordMessage = '';
    if (this.managedUserId === null) return;
    if (this.managedNewPassword !== this.managedConfirmPassword) {
      this.managedPasswordError = 'New password and confirmation do not match.';
      return;
    }
    this.managedPasswordSaving = true;
    try {
      const response = await firstValueFrom(this.http.post<any>(
        this.apiBase() + '/users/' + this.managedUserId + '/password/',
        { new_password: this.managedNewPassword, confirm_password: this.managedConfirmPassword },
        { withCredentials: true },
      ));
      this.managedPasswordMessage = response.detail;
      this.managedNewPassword = '';
      this.managedConfirmPassword = '';
      this.managedUserId = null;
    } catch (error: any) {
      const detail = error?.error?.detail;
      const validationErrors = Array.isArray(error?.error?.errors) ? error.error.errors.join(' ') : '';
      this.managedPasswordError = [detail, validationErrors].filter(Boolean).join(' ')
        || 'Could not reset the selected user password. Check the password requirements and try again.';
    } finally {
      this.managedPasswordSaving = false;
    }
  }

  async loadMaintenance(): Promise<void> {
    this.maintenanceLoading.set(true);
    this.maintenanceError.set(null);
    try {
      const response = await firstValueFrom(this.dashboard.stationMaintenance());
      this.maintenanceStations.set(response.stations);
      this.maintenanceTimezone.set(response.maintenance_timezone || "Asia/Kolkata");
      this.maintenanceNowLocal.set(response.maintenance_now_local || "");
      this.maintenanceStartTimes.update((current) => {
        const next = { ...current };
        for (const station of response.stations) {
          next[station.id] ??= station.maintenance_active
            ? station.maintenance_started_at_local ?? response.maintenance_now_local
            : response.maintenance_now_local;
        }
        return next;
      });
    } catch (error) {
      this.maintenanceError.set(error instanceof Error ? error.message : 'Could not load station maintenance status.');
    } finally {
      this.maintenanceLoading.set(false);
    }
  }

  setMaintenanceStartTime(stationId: number, value: string): void {
    this.maintenanceStartTimes.update((current) => ({ ...current, [stationId]: value }));
  }

  async toggleMaintenance(station: StationMaintenanceItem, enabled: boolean): Promise<void> {
    const stationId = station.id;
    const startedAt = enabled ? this.maintenanceStartTimes()[stationId] : undefined;
    this.maintenanceBusy.update((current) => ({ ...current, [stationId]: true }));
    this.maintenanceError.set(null);
    try {
      await firstValueFrom(this.dashboard.setStationMaintenance(stationId, enabled, startedAt));
      await this.loadMaintenance();
    } catch (error) {
      this.maintenanceError.set(error instanceof Error ? error.message : 'Could not update station maintenance.');
    } finally {
      this.maintenanceBusy.update((current) => ({ ...current, [stationId]: false }));
    }
  }

  formatMaintenanceTime(value: string): string {
    return new Intl.DateTimeFormat(undefined, {
      dateStyle: 'medium',
      timeStyle: 'short',
      timeZone: this.maintenanceTimezone(),
    }).format(new Date(value));
  }
}
