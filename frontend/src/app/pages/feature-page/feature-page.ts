import { Component, inject } from '@angular/core';
import { ActivatedRoute } from '@angular/router';
import { NotificationService } from '../../services/notification.service';

@Component({
  selector: 'app-feature-page',
  standalone: true,
  template: `
    <section class="feature-page">
      <div class="eyebrow">IIOT PLATFORM / MODULE</div>
      <h1>{{ title }}</h1>
      <p>{{ description }}</p>

      @if (title === 'Settings') {
        <section class="settings-card" aria-labelledby="station-notifications-title">
          <div class="settings-copy">
            <h2 id="station-notifications-title">Station push notifications</h2>
            <p>Receive an alert when a station remains IDLE for more than 2 minutes, then every 2 minutes until it is LIVE.</p>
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
  protected readonly notifications = inject(NotificationService);

  readonly title = this.route.snapshot.data['title'] as string;
  readonly description = this.route.snapshot.data['description'] as string;

  constructor() {
    if (this.title === 'Settings') {
      this.notifications.refreshState().catch(() => undefined);
    }
  }
}
