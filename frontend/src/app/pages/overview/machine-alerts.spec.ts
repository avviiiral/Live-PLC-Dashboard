import { TestBed } from '@angular/core/testing';
import { idleAlert } from '../../../testing/dashboard-fixtures';
import { MachineAlerts, newNotifications } from './machine-alerts';

describe('Machine idle notifications', () => {
  beforeEach(() => localStorage.clear());

  it('describes idle and recovery episodes', () => {
    const [idle] = newNotifications([idleAlert()], new Set(), 'Asia/Kolkata');
    expect(idle.severity).toBe('warning');
    expect(`${idle.title}: ${idle.message}`).toBe('Machine Idle Alert: Middle Testing has been idle for 15m.');
    expect(idle.details).toBe('BGLIIN / 20 Amp Manual · Tester 1 · idle since 11:30 · threshold 15m · now idle');
    const [recovered] = newNotifications([idleAlert('recovered')], new Set(), 'Asia/Kolkata');
    expect(`${recovered.title}: ${recovered.message}`).toBe('Machine Recovered: Middle Testing has resumed production.');
    expect(recovered.severity).toBe('success');
  });

  it('shows each notification once, keeps stations apart and can be dismissed', () => {
    const fixture = TestBed.createComponent(MachineAlerts);
    const toasts = () => Array.from((fixture.nativeElement as HTMLElement).querySelectorAll('.toast'));
    const show = (alerts: ReturnType<typeof idleAlert>[]) => {
      fixture.componentRef.setInput('alerts', alerts);
      fixture.detectChanges();
    };
    show([idleAlert()]);
    show([idleAlert()]); // the next dashboard refresh returns the same episode
    expect(toasts().length).toBe(1);
    expect(toasts()[0].getAttribute('role')).toBe('alert');
    show([idleAlert(), idleAlert('active', 8)]);
    expect(toasts().length).toBe(2);
    show([idleAlert('recovered')]);
    expect(toasts().length).toBe(3);
    expect(toasts()[0].textContent).toContain('Machine Recovered');
    (toasts()[0].querySelector('button') as HTMLButtonElement).click();
    fixture.detectChanges();
    expect(toasts().length).toBe(2);
  });

  it('does not repeat notifications after a page reload', () => {
    const first = TestBed.createComponent(MachineAlerts);
    first.componentRef.setInput('alerts', [idleAlert()]);
    first.detectChanges();
    const reloaded = TestBed.createComponent(MachineAlerts);
    reloaded.componentRef.setInput('alerts', [idleAlert()]);
    reloaded.detectChanges();
    expect((reloaded.nativeElement as HTMLElement).querySelectorAll('.toast').length).toBe(0);
  });
});
