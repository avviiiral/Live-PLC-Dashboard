import { DatePipe } from '@angular/common';
import { Component, OnInit, inject, signal } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { firstValueFrom } from 'rxjs';

type DeliveryStatus = 'PENDING' | 'SENT' | 'FAILED';

interface EmailNotificationRecord {
  id: string;
  type: 'station_idle' | 'plc_disconnection';
  created_at: string;
  sent_at: string | null;
  delivery_status: DeliveryStatus;
  recipient: string | null;
  escalation_level: number | null;
  plant: string;
  line: string;
  station: string;
  station_id: string;
  plc?: string;
  plc_id?: string;
  detail: string;
  error_message: string;
}

interface EmailNotificationHistoryResponse {
  count: number;
  results: EmailNotificationRecord[];
  recipient_addresses_visible: boolean;
}

const apiBase = () => `${window.location.protocol}//${window.location.hostname}:8000/api/v1`;

@Component({
  selector: 'app-email-notification-history',
  standalone: true,
  imports: [DatePipe],
  template: `
    <section class="notifications-page">
      <div class="eyebrow">PLATFORM / SYSTEM ACTIVITY</div>
      <div class="page-heading">
        <div>
          <h1>Email notification history</h1>
          <p>Review station idle escalations and PLC communication alerts within your assigned access scope.</p>
        </div>
        <button type="button" class="refresh" (click)="load()" [disabled]="loading()">
          {{ loading() ? 'Refreshing…' : 'Refresh' }}
        </button>
      </div>

      @if (error()) {
        <div class="message error" role="alert">{{ error() }}</div>
      }

      <section class="summary">
        <div><span>Records returned</span><strong>{{ records().length }}</strong></div>
        <div><span>Sent</span><strong>{{ countStatus('SENT') }}</strong></div>
        <div><span>Failed</span><strong>{{ countStatus('FAILED') }}</strong></div>
        <div><span>Pending / retry</span><strong>{{ countStatus('PENDING') }}</strong></div>
      </section>

      <section class="history-card">
        <div class="history-header">
          <div><h2>Recent deliveries</h2><p>Showing up to 100 latest recipient delivery records.</p></div>
          <span class="scope-note">{{ recipientAddressesVisible() ? 'Super User view' : 'Scoped view · recipient addresses hidden' }}</span>
        </div>

        @if (loading() && !records().length) {
          <div class="empty">Loading notification history…</div>
        } @else if (!records().length) {
          <div class="empty">No email notification records are available in your scope.</div>
        } @else {
          <div class="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>Notification</th>
                  <th>Plant / line</th>
                  <th>Station / PLC</th>
                  <th>Level</th>
                  <th>Recipient</th>
                  <th>Delivery</th>
                  <th>Created</th>
                  <th>Sent</th>
                  <th>Details</th>
                </tr>
              </thead>
              <tbody>
                @for (record of records(); track record.id) {
                  <tr>
                    <td>
                      <strong>{{ record.type === 'station_idle' ? 'Station idle' : 'PLC disconnection' }}</strong>
                      <small>{{ record.detail }}</small>
                    </td>
                    <td>{{ record.plant }}<small>{{ record.line }}</small></td>
                    <td>
                      {{ record.station }}<small>{{ record.station_id }}</small>
                      @if (record.plc) { <small>{{ record.plc }} · {{ record.plc_id }}</small> }
                    </td>
                    <td>{{ record.escalation_level ? record.escalation_level + ' / 4' : '—' }}</td>
                    <td>{{ record.recipient || 'Restricted' }}</td>
                    <td><span class="status" [class.sent]="record.delivery_status === 'SENT'"
                      [class.failed]="record.delivery_status === 'FAILED'">{{ record.delivery_status }}</span></td>
                    <td>{{ record.created_at | date:'dd MMM yyyy, HH:mm:ss' }}</td>
                    <td>{{ record.sent_at ? (record.sent_at | date:'dd MMM yyyy, HH:mm:ss') : '—' }}</td>
                    <td class="error-detail">{{ record.error_message || '—' }}</td>
                  </tr>
                }
              </tbody>
            </table>
          </div>
        }
      </section>
    </section>
  `,
  styles: [`
    .notifications-page{max-width:1440px;margin:0 auto;color:#253329}
    .eyebrow{font-size:10px;font-weight:700;letter-spacing:1.2px;color:#758174;margin-bottom:10px}
    .page-heading{display:flex;justify-content:space-between;align-items:flex-start;gap:18px}
    h1{font-size:30px;margin:0}.page-heading p,.history-header p{font-size:13px;color:#778177;line-height:1.6;margin:7px 0 0}
    button{border:0;border-radius:7px;background:#315d3a;color:white;padding:10px 15px;font:inherit;font-size:12px;cursor:pointer}
    button:disabled{opacity:.55;cursor:not-allowed}.refresh{flex-shrink:0}
    .summary{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px;margin:22px 0}
    .summary>div{background:#fff;border:1px solid #e5e9e3;border-radius:10px;padding:15px 17px}
    .summary span{display:block;color:#778177;font-size:11px}.summary strong{display:block;font-size:23px;margin-top:5px;font-variant-numeric:tabular-nums}
    .history-card{background:#fff;border:1px solid #e5e9e3;border-radius:12px;padding:20px}
    .history-header{display:flex;justify-content:space-between;align-items:flex-start;gap:15px;margin-bottom:14px}
    h2{font-size:17px;margin:0}.scope-note{font-size:11px;color:#687968;background:#f3f6f2;border-radius:20px;padding:7px 10px}
    .table-scroll{overflow:auto}table{width:100%;border-collapse:collapse;font-size:12px;min-width:1050px}
    th,td{text-align:left;padding:12px 10px;border-top:1px solid #edf0ec;vertical-align:top}
    th{color:#718071;font-size:10px;text-transform:uppercase;white-space:nowrap}
    td strong{display:block;font-size:12px}td small{display:block;color:#778177;font-size:11px;margin-top:4px}
    .status{display:inline-block;padding:5px 8px;border-radius:6px;background:#f0f1ef;color:#5e685e;font-size:10px;font-weight:700}
    .status.sent{background:#edf7ef;color:#236b39}.status.failed{background:#fff1f0;color:#a52820}
    .error-detail{color:#a33b35;max-width:240px;overflow-wrap:anywhere}
    .empty{padding:35px;text-align:center;color:#778177;font-size:13px}
    .message{padding:12px;border-radius:8px;margin-top:15px;font-size:13px}.error{background:#fff1f0;color:#a52820}
    @media(max-width:700px){.page-heading,.history-header{flex-direction:column}.summary{grid-template-columns:repeat(2,minmax(0,1fr))}.history-card{padding:14px}}
  `],
})
export class EmailNotificationHistoryPage implements OnInit {
  private readonly http = inject(HttpClient);

  readonly records = signal<EmailNotificationRecord[]>([]);
  readonly recipientAddressesVisible = signal(false);
  readonly loading = signal(false);
  readonly error = signal('');

  ngOnInit(): void {
    void this.load();
  }

  async load(): Promise<void> {
    this.loading.set(true);
    this.error.set('');
    try {
      const response = await firstValueFrom(
        this.http.get<EmailNotificationHistoryResponse>(
          `${apiBase()}/notifications/email/history/`,
          { withCredentials: true },
        ),
      );
      this.records.set(response.results);
      this.recipientAddressesVisible.set(response.recipient_addresses_visible);
    } catch {
      this.error.set('Unable to load email notification history. Check that your account has an assigned access scope and the backend is running.');
    } finally {
      this.loading.set(false);
    }
  }

  countStatus(status: DeliveryStatus): number {
    return this.records().filter((record) => record.delivery_status === status).length;
  }
}
