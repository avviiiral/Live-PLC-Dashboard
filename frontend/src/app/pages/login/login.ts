import { Component, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ActivatedRoute, Router } from '@angular/router';
import { AuthService } from '../../services/auth.service';

@Component({
  selector: 'app-login',
  standalone: true,
  imports: [FormsModule],
  template: `
    <section class="login-card">
      <div class="eyebrow">IIoT 4.0 · ADMINISTRATION</div>
      <h1>Sign in</h1>
      <p>Use your Django superuser account to manage PLC configuration.</p>
      <form (ngSubmit)="submit()">
        <label for="username">Username</label>
        <input id="username" name="username" [(ngModel)]="username" autocomplete="username" required>
        <label for="password">Password</label>
        <input id="password" name="password" type="password" [(ngModel)]="password" autocomplete="current-password" required>
        @if (error()) { <div class="error">{{ error() }}</div> }
        <button type="submit" [disabled]="busy()">{{ busy() ? 'Signing in…' : 'Sign in' }}</button>
      </form>
    </section>
  `,
  styles: [`
    :host { display:grid; place-items:center; min-height:55vh; }
    .login-card { width:min(100%, 430px); background:#fff; border:1px solid #e5e9e4; border-radius:14px; padding:30px; box-shadow:0 12px 35px #1c2b2010; }
    .eyebrow { color:#71816f; font-size:10px; font-weight:700; letter-spacing:1.2px; }
    h1 { margin:12px 0 6px; font-size:27px; } p { color:#748078; font-size:13px; margin:0 0 24px; }
    form { display:grid; gap:9px; } label { font-size:12px; font-weight:600; margin-top:8px; }
    input { height:42px; border:1px solid #dce2dc; border-radius:7px; padding:0 11px; }
    button { margin-top:12px; height:43px; border:0; border-radius:7px; background:#263b2e; color:#fff; font-weight:700; }
    button:disabled { opacity:.6; cursor:wait; } .error { color:#a33b35; font-size:12px; }
  `],
})
export class LoginPage {
  private readonly auth = inject(AuthService);
  private readonly router = inject(Router);
  private readonly route = inject(ActivatedRoute);
  username = '';
  password = '';
  readonly busy = signal(false);
  readonly error = signal('');

  /** Only same-application paths are accepted as a post-login destination. */
  private nextUrl(): string {
    const next = this.route.snapshot.queryParamMap.get('next') ?? '';
    return /^\/(?!\/)[\w\-/?=&.]*$/.test(next) ? next : '/configuration';
  }

  async submit() {
    this.busy.set(true);
    this.error.set('');
    try {
      const user = await this.auth.login(this.username, this.password);
      if (!user.is_superuser) {
        await this.auth.logout();
        this.error.set('This configuration console requires a superuser account.');
        return;
      }
      await this.router.navigateByUrl(this.nextUrl());
    } catch (error: any) {
      this.error.set(error?.error?.detail ?? 'Sign-in failed. Check the backend and credentials.');
    } finally {
      this.busy.set(false);
    }
  }
}
