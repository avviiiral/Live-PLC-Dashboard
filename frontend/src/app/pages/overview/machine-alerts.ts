import { ChangeDetectionStrategy, Component, effect, input, signal } from '@angular/core';
import { MachineAlert } from '../../services/dashboard.service';
import { formatClock, formatDuration } from './format';

const SEEN_STORAGE_KEY = 'iiot.machine-alerts.seen';
const MAX_REMEMBERED = 200;
const MAX_VISIBLE = 5;
const STATE_TEXT = { RUNNING: 'running', IDLE: 'idle', UNKNOWN: 'unknown (no reliable PLC signal)' } as const;

export interface MachineNotification {
  key: string;
  severity: 'warning' | 'success';
  title: string;
  message: string;
  details: string;
  at: string;
}

/** Notifications not shown before: one when an idle episode crosses its threshold, one when it recovers. */
export function newNotifications(alerts: MachineAlert[], seen: Set<string>, timeZone: string): MachineNotification[] {
  const clock = (iso: string | null) => formatClock(iso, timeZone, false);
  return alerts
    .filter((alert) => !seen.has(`${alert.id}:${alert.status}`))
    .map((alert): MachineNotification => {
      const where = `${alert.plant.name} / ${alert.line.name} · ${alert.plc.name}`;
      const idle = formatDuration(alert.idle_seconds);
      return alert.status === 'active'
        ? {
          key: `${alert.id}:active`, severity: 'warning', at: alert.alerted_at,
          title: 'Machine Idle Alert', message: `${alert.station.name} has been idle for ${idle}.`,
          details: `${where} · idle since ${clock(alert.idle_started_at)} · threshold ${formatDuration(alert.threshold_seconds)}`
            + ` · now ${STATE_TEXT[alert.current_state]}`,
        }
        : {
          key: `${alert.id}:recovered`, severity: 'success', at: alert.recovered_at ?? alert.alerted_at,
          title: 'Machine Recovered', message: `${alert.station.name} has resumed production.`,
          details: `${where} · idle ${idle} from ${clock(alert.idle_started_at)} to ${clock(alert.recovered_at)}`,
        };
    });
}

function loadSeen(): Set<string> {
  try {
    return new Set(JSON.parse(localStorage.getItem(SEEN_STORAGE_KEY) ?? '[]'));
  } catch {
    return new Set();
  }
}

function saveSeen(seen: Set<string>): void {
  try {
    localStorage.setItem(SEEN_STORAGE_KEY, JSON.stringify([...seen].slice(-MAX_REMEMBERED)));
  } catch {
    // Storage unavailable: duplicates are still suppressed for this page session.
  }
}

/** Non-blocking, dismissible idle and recovery notifications fed by the dashboard refresh. */
@Component({
  selector: 'app-machine-alerts',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <section class="stack" aria-label="Machine notifications" aria-live="polite">
      @for (item of items(); track item.key) {
        <article class="toast" [attr.data-severity]="item.severity" [attr.role]="item.severity === 'warning' ? 'alert' : 'status'">
          <div class="body">
            <span class="severity">{{ item.severity === 'warning' ? 'Warning' : 'Recovered' }}</span>
            <strong>{{ item.title }}</strong>
            <p>{{ item.message }}</p>
            <small>{{ item.details }}</small>
            <time [attr.datetime]="item.at">{{ clock(item.at) }}</time>
          </div>
          <button type="button" (click)="dismiss(item.key)" aria-label="Dismiss notification">×</button>
        </article>
      }
    </section>
  `,
  styles: [`
    .stack { position:fixed; right:16px; bottom:16px; z-index:1000; display:grid; gap:10px; width:min(360px, calc(100vw - 32px)); }
    .toast { display:flex; gap:10px; align-items:flex-start; background:#fff; border:1px solid #dfe5dd; border-left:4px solid #d78b35;
      border-radius:10px; padding:12px 10px 12px 14px; box-shadow:0 8px 24px rgba(29,40,35,.16); color:#29352e; }
    .toast[data-severity='success'] { border-left-color:#2a9d8f; }
    .body { display:grid; gap:3px; min-width:0; flex:1; }
    .severity { font-size:10.5px; font-weight:700; letter-spacing:.06em; text-transform:uppercase; color:#a0601d; }
    [data-severity='success'] .severity { color:#1f7a6f; }
    strong { font-size:13.5px; }
    p { margin:0; font-size:13px; }
    small, time { font-size:11.5px; color:#5d685f; line-height:1.5; }
    button { flex:none; width:32px; height:32px; border:0; border-radius:6px; background:transparent; color:#5d685f; font-size:20px; cursor:pointer; }
    button:hover { background:#f3f6f1; }
    button:focus-visible { outline:2px solid #6f8f6b; outline-offset:1px; }
  `],
})
export class MachineAlerts {
  readonly alerts = input<MachineAlert[]>([]);
  readonly timeZone = input('Asia/Kolkata');
  readonly items = signal<MachineNotification[]>([]);
  private readonly seen = loadSeen();

  constructor() {
    effect(() => {
      const fresh = newNotifications(this.alerts(), this.seen, this.timeZone());
      if (!fresh.length) return;
      fresh.forEach((item) => this.seen.add(item.key));
      saveSeen(this.seen);
      this.items.update((items) => [...fresh, ...items].slice(0, MAX_VISIBLE));
    });
  }

  protected clock(iso: string): string {
    return formatClock(iso, this.timeZone());
  }

  dismiss(key: string): void {
    this.items.update((items) => items.filter((item) => item.key !== key));
  }
}
