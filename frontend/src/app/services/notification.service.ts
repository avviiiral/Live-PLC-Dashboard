import { Injectable, inject, signal } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { firstValueFrom } from 'rxjs';

const apiBase = () => `${window.location.protocol}//${window.location.hostname}:8000/api/v1`;

@Injectable({ providedIn: 'root' })
export class NotificationService {
  private readonly http = inject(HttpClient);
  readonly supported = typeof window !== 'undefined' && 'serviceWorker' in navigator && 'PushManager' in window && 'Notification' in window;
  readonly enabled = signal(false);
  readonly busy = signal(false);
  readonly error = signal<string | null>(null);

  async enable(): Promise<void> {
    if (!this.supported) { this.error.set('This browser does not support Web Push notifications.'); return; }
    this.busy.set(true); this.error.set(null);
    try {
      const permission = await Notification.requestPermission();
      if (permission !== 'granted') throw new Error('Browser notification permission was not granted.');
      const keyResponse = await firstValueFrom(this.http.get<{ public_key: string }>(`${apiBase()}/notifications/push/public-key/`, { withCredentials: true }));
      const registration = await navigator.serviceWorker.register('/sw.js');
      const applicationServerKey = this.decodeBase64Url(keyResponse.public_key);
      const subscription = await registration.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey });
      await firstValueFrom(this.http.post(`${apiBase()}/notifications/push/subscription/`, { subscription: subscription.toJSON() }, { withCredentials: true }));
      this.enabled.set(true);
    } catch (error) {
      this.error.set(error instanceof Error ? error.message : 'Could not enable push notifications.');
    } finally { this.busy.set(false); }
  }

  async disable(): Promise<void> {
    if (!this.supported) return;
    this.busy.set(true); this.error.set(null);
    try {
      const registration = await navigator.serviceWorker.getRegistration('/');
      const subscription = await registration?.pushManager.getSubscription();
      if (subscription) {
        await firstValueFrom(this.http.delete(`${apiBase()}/notifications/push/subscription/`, { body: { endpoint: subscription.endpoint }, withCredentials: true }));
        await subscription.unsubscribe();
      }
      this.enabled.set(false);
    } catch (error) { this.error.set(error instanceof Error ? error.message : 'Could not disable push notifications.'); }
    finally { this.busy.set(false); }
  }

  async refreshState(): Promise<void> {
    if (!this.supported || Notification.permission !== 'granted') { this.enabled.set(false); return; }
    const registration = await navigator.serviceWorker.getRegistration('/');
    this.enabled.set(!!(await registration?.pushManager.getSubscription()));
  }

  private decodeBase64Url(value: string): ArrayBuffer {
    const normalized = value.replace(/-/g, '+').replace(/_/g, '/');
    const raw = atob(normalized.padEnd(Math.ceil(normalized.length / 4) * 4, '='));
    const buffer = new ArrayBuffer(raw.length);
    const bytes = new Uint8Array(buffer);
    for (let index = 0; index < raw.length; index += 1) {
      bytes[index] = raw.charCodeAt(index);
    }
    return buffer;
  }
}
