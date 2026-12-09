import { Component, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { HttpClient } from '@angular/common/http';
import { firstValueFrom } from 'rxjs';

const apiBase = () => `${window.location.protocol}//${window.location.hostname}:8000/api/v1`;

@Component({
  selector: 'app-change-password',
  standalone: true,
  imports: [FormsModule],
  template: `
    <section class="password-page">
      <div class="eyebrow">ACCOUNT / SECURITY</div>
      <h1>Change password</h1>
      <p class="intro">Update the password for your own IIoT 4.0 account. Your session will remain active.</p>
      @if (error()) { <div class="message error" role="alert">{{ error() }}</div> }
      @if (success()) { <div class="message success" role="status">{{ success() }}</div> }

      <form class="card" (ngSubmit)="submit()">
        <label>
          Current password
          <input name="currentPassword" type="password" [(ngModel)]="currentPassword"
            autocomplete="current-password" required>
        </label>
        <label>
          New password
          <input name="newPassword" type="password" [(ngModel)]="newPassword"
            autocomplete="new-password" required>
        </label>
        <label>
          Confirm new password
          <input name="confirmPassword" type="password" [(ngModel)]="confirmPassword"
            autocomplete="new-password" required>
        </label>
        <p class="hint">Your new password must satisfy the platform's password policy and cannot match your current password.</p>
        <button type="submit" [disabled]="saving()">
          {{ saving() ? 'Updating…' : 'Update password' }}
        </button>
      </form>
    </section>
  `,
  styles: [`
    .password-page{max-width:620px;margin:0 auto;color:#253329}.eyebrow{font-size:10px;font-weight:700;letter-spacing:1.2px;color:#758174;margin-bottom:10px}
    h1{font-size:30px;margin:0}.intro,.hint{color:#778177;font-size:13px;line-height:1.6}
    .card{display:grid;gap:15px;margin-top:22px;padding:24px;background:#fff;border:1px solid #e5e9e3;border-radius:12px}
    label{display:flex;flex-direction:column;gap:7px;font-size:12px;font-weight:600}
    input{height:42px;padding:0 11px;border:1px solid #dce3da;border-radius:7px;font:inherit}
    button{height:42px;border:0;border-radius:7px;background:#315d3a;color:#fff;font:inherit;font-size:13px;font-weight:700;cursor:pointer}
    button:disabled{opacity:.55;cursor:not-allowed}.hint{margin:0;font-size:12px}
    .message{padding:12px;border-radius:8px;margin-top:15px;font-size:13px}.error{background:#fff1f0;color:#a52820}.success{background:#edf7ef;color:#236b39}
  `],
})
export class ChangePasswordPage {
  private readonly http = inject(HttpClient);
  currentPassword = '';
  newPassword = '';
  confirmPassword = '';
  readonly saving = signal(false);
  readonly error = signal('');
  readonly success = signal('');

  async submit(): Promise<void> {
    this.error.set('');
    this.success.set('');
    if (!this.currentPassword || !this.newPassword || !this.confirmPassword) {
      this.error.set('Complete all three password fields.');
      return;
    }
    if (this.newPassword !== this.confirmPassword) {
      this.error.set('New password and confirmation do not match.');
      return;
    }
    this.saving.set(true);
    try {
      const response = await firstValueFrom(
        this.http.post<{ detail: string }>(
          apiBase() + '/auth/password/change/',
          {
            current_password: this.currentPassword,
            new_password: this.newPassword,
            confirm_password: this.confirmPassword,
          },
          { withCredentials: true },
        ),
      );
      this.currentPassword = '';
      this.newPassword = '';
      this.confirmPassword = '';
      this.success.set(response.detail);
    } catch (error: any) {
      this.error.set(error?.error?.detail ?? 'Could not change the password. Check the backend connection and try again.');
    } finally {
      this.saving.set(false);
    }
  }
}
