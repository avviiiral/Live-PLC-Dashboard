import { ChangeDetectionStrategy, Component, effect, input, signal } from '@angular/core';

import { ProductionInactivityAlert } from '../../services/dashboard.service';

import { formatDuration, formatClock } from './format';

const STORAGE_KEY = 'iiot.production-inactivity.seen';
const MAX_REMEMBERED = 200;

const MAX_VISIBLE = 5;

@Component({
  selector: 'app-production-inactivity-alerts',
  standalone: true,
  changeDetection: ChangeDetectionStrategy.OnPush,

  template: `
    <section class="stack" aria-label="Production inactivity notifications" aria-live="polite">
      @for (alert of items(); track alert.id) {
        <article class="toast" role="alert">
          <div class="body">
            <span class="severity">Production warning</span>

            <strong> Production Inactivity Alert </strong>

            <p>
              {{ alert.station.name }} has not recorded a production result for
              {{ format(alert.elapsed_seconds) }}.
            </p>

            <small>
              {{ alert.plant.name }} / {{ alert.line.name }} /
              {{ alert.station.name }}
            </small>

            <small>
              Last result: {{ alert.last_result }} at {{ clock(alert.last_result_at) }}
            </small>

            <small>
              Configured threshold:
              {{ format(alert.threshold_seconds) }}
            </small>
          </div>

          <button type="button" (click)="dismiss(alert.id)" aria-label="Dismiss notification">
            ×
          </button>
        </article>
      }
    </section>
  `,

  styles: [
    `
      .stack {
        position: fixed;
        right: 16px;
        bottom: 16px;
        z-index: 1000;
        display: grid;
        gap: 10px;
        width: min(360px, calc(100vw - 32px));
      }

      .toast {
        display: flex;
        gap: 10px;
        align-items: flex-start;
        background: #fff;
        border: 1px solid #dfe5dd;
        border-left: 4px solid #d78b35;
        border-radius: 10px;
        padding: 12px;
        box-shadow: 0 8px 24px rgba(29, 40, 35, 0.16);
        color: #29352e;
      }

      .body {
        display: grid;
        gap: 5px;
        min-width: 0;
        flex: 1;
      }

      .severity {
        font-size: 11px;
        font-weight: 700;
        color: #a0601d;
        text-transform: uppercase;
      }

      p {
        margin: 0;
        font-size: 13px;
      }

      small {
        font-size: 11.5px;
        color: #5d685f;
      }

      button {
        border: 0;
        background: transparent;
        cursor: pointer;
        font-size: 20px;
      }
    `,
  ],
})
export class ProductionInactivityAlerts {
  readonly alerts = input<ProductionInactivityAlert[]>([]);

  readonly items = signal<ProductionInactivityAlert[]>([]);

  private readonly seen = this.loadSeen();

  constructor() {
    effect(() => {
      const fresh = this.alerts().filter((alert) => !this.seen.has(alert.id));

      if (!fresh.length) return;

      fresh.forEach((alert) => this.seen.add(alert.id));
      this.saveSeen();
      this.items.update((items) => [...fresh, ...items].slice(0, MAX_VISIBLE));
    });
  }

  private loadSeen(): Set<string> {
    try {
      return new Set<string>(JSON.parse(localStorage.getItem(STORAGE_KEY) ?? '[]'));
    } catch {
      return new Set();
    }
  }

  private saveSeen() {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify([...this.seen].slice(-MAX_REMEMBERED)));
    } catch {
      // Local storage is optional.
    }
  }

  dismiss(id: string) {
    this.items.update((items) => items.filter((item) => item.id !== id));
  }

  format(seconds: number) {
    return formatDuration(seconds);
  }

  clock(value: string) {
    return formatClock(value, 'Asia/Kolkata');
  }
}
