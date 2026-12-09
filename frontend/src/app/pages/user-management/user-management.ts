import { Component, OnInit, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { HttpClient } from '@angular/common/http';
import { firstValueFrom } from 'rxjs';

const apiBase = () => `${window.location.protocol}//${window.location.hostname}:8000/api/v1`;

interface AccessPlant { id: number; name: string; }
interface AccessLine { id: number; name: string; plant: string; }
interface ManagedUser {
  id: number; name: string; surname: string; email: string; whatsapp_number: string;
  role: string; role_label: string; is_active: boolean; is_superuser: boolean;
  manager: string | null; plants: AccessPlant[]; lines: AccessLine[];
  plant_names: string; line_names: string;
}
interface RoleOption { code: string; name: string; }

@Component({
  selector: 'app-user-management',
  standalone: true,
  imports: [FormsModule],
  template: `
    <section class="users-page">
      <div class="eyebrow">PLATFORM / ACCESS CONTROL</div>
      <h1>User Management</h1>
      <p class="intro">Manage users within your assigned access scope. Plant Heads and Production Heads have expanded role-creation permissions; Super User accounts remain restricted.</p>

      @if (error()) { <div class="message error" role="alert">{{ error() }}</div> }
      @if (success()) { <div class="message success" role="status">{{ success() }}</div> }

      @if (canManageUsers()) {
        <section class="card">
          <h2>Create user</h2>
          @if (roleOptions().length > 1) {
            <label class="field">Role
              <select [(ngModel)]="roleCode" name="role">
                <option value="">Select role</option>
                @for (role of roleOptions(); track role.code) {
                  <option [value]="role.code">{{ role.name }}</option>
                }
              </select>
            </label>
          } @else {
            <div class="role-hint">New account role: <strong>{{ selectedRoleLabel() }}</strong></div>
          }

          <div class="form-grid">
            <label class="field">First name
              <input [(ngModel)]="name" name="name" autocomplete="given-name" required>
            </label>
            <label class="field">Last name
              <input [(ngModel)]="surname" name="surname" autocomplete="family-name" required>
            </label>
            <label class="field">WhatsApp number
              <input [(ngModel)]="whatsapp" name="whatsapp" type="tel" placeholder="+91…" required>
            </label>
            <label class="field">Email / login ID
              <input [(ngModel)]="email" name="email" type="email" autocomplete="email" required>
            </label>
          </div>

          @if (selectedRole() === 'HOD_MANAGER') {
            <div class="assignment">
              <div class="assignment-title">Inherited plant access</div>
              <p>This HOD / Manager automatically receives access to all active lines in the Production Head's assigned plant(s). No line assignment is required.</p>
            </div>
          } @else if (isPlantScopedRole(selectedRole())) {
            <div class="assignment">
              <div class="assignment-title">Assign plant(s)</div>
              <p>All active production lines in the selected plant(s) will be included.</p>
              <div class="choices">
                @for (plant of plants(); track plant.id) {
                  <label class="choice">
                    <input type="checkbox" [checked]="selectedPlants().includes(plant.id)"
                      (change)="togglePlant(plant.id, $any($event.target).checked)">
                    <span>{{ plant.name }}</span>
                  </label>
                }
              </div>
            </div>
          } @else if (selectedRole()) {
            <div class="assignment">
              <div class="assignment-title">Assign production line(s)</div>
              <p>The account can access only the selected production lines and their stations.</p>
              <div class="choices">
                @for (line of lines(); track line.id) {
                  <label class="choice">
                    <input type="checkbox" [checked]="selectedLines().includes(line.id)"
                      (change)="toggleLine(line.id, $any($event.target).checked)">
                    <span>{{ line.plant }} / {{ line.name }}</span>
                  </label>
                }
              </div>
            </div>
          }

          <button type="button" (click)="createUser()" [disabled]="saving() || !selectedRole()">
            {{ saving() ? 'Creating…' : 'Create user' }}
          </button>
        </section>
      } @else {
        <section class="card"><p class="note">Your role does not have permission to create additional users.</p></section>
      }

      @if (initialPassword()) {
        <section class="card password-card">
          <div>
            <strong>Initial password · shown once</strong>
            <p>Share this temporary password securely. The new user can change it after signing in.</p>
            <code>{{ initialPassword() }}</code>
          </div>
          <button class="secondary" type="button" (click)="copyPassword()">Copy password</button>
        </section>
      }

      <section class="card">
        <div class="list-head">
          <div>
            <h2>{{ isSuperuser() ? 'All platform users' : 'Users reporting to you' }}</h2>
            <p class="note">Only direct reports are shown to non-superusers.</p>
          </div>
          <button class="secondary" type="button" (click)="load()" [disabled]="loading()">Refresh</button>
        </div>

        @if (loading()) {
          <p class="note">Loading users…</p>
        } @else if (!users().length) {
          <p class="note">No subordinate users have been created yet.</p>
        } @else {
          <div class="table-wrap">
            <table>
              <thead><tr>
                <th>Name</th><th>Role</th><th>Email</th><th>WhatsApp</th>
                <th>Plant scope</th><th>Line scope</th><th>Manager</th><th>Status</th><th>Actions</th>
              </tr></thead>
              <tbody>
                @for (user of users(); track user.id) {
                  <tr>
                    <td>{{ user.name }} {{ user.surname }}</td>
                    <td>{{ user.role_label }}{{ user.is_superuser ? ' · Super User' : '' }}</td>
                    <td>{{ user.email }}</td>
                    <td>{{ user.whatsapp_number }}</td>
                    <td>{{ user.plant_names || '—' }}</td>
                    <td>{{ user.line_names || 'All lines in assigned plant(s)' }}</td>
                    <td>{{ user.manager || '—' }}</td>
                    <td><span class="status" [class.inactive]="!user.is_active">{{ user.is_active ? 'Active' : 'Inactive' }}</span></td>
                    <td class="actions">
                      <button class="secondary" type="button" (click)="editUser(user)">Edit</button>
                      <button class="secondary" type="button" (click)="toggleActive(user)">{{ user.is_active ? 'Deactivate' : 'Activate' }}</button>
                      @if (isSuperuser() && user.id !== currentUserId()) {
                        <button class="danger" type="button" (click)="deleteUser(user)">Delete</button>
                      }
                    </td>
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
    .users-page{max-width:1280px;margin:0 auto;color:#253329}.eyebrow{font-size:10px;font-weight:700;letter-spacing:1.2px;color:#758174;margin-bottom:10px}
    h1{font-size:30px;margin:0}.intro,.note{color:#778177;font-size:13px;line-height:1.6}.card{margin-top:22px;padding:22px;background:#fff;border:1px solid #e5e9e3;border-radius:12px}
    .card h2{font-size:17px;margin:0 0 6px}.form-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px;margin-top:18px}
    .field{display:flex;flex-direction:column;gap:6px;font-size:12px;font-weight:600}.field input,.field select{padding:10px;border:1px solid #dce3da;border-radius:7px;font:inherit;background:#fff}
    .role-hint{margin-top:14px;font-size:13px;color:#526253}.assignment{margin-top:20px}.assignment-title{font-size:13px;font-weight:700}.assignment p,.password-card p{font-size:12px;color:#778177;margin:5px 0 12px}
    .choices{display:flex;flex-wrap:wrap;gap:9px;margin:10px 0 18px}.choice{display:flex;gap:8px;align-items:center;padding:9px 12px;border:1px solid #e2e8e0;border-radius:7px;font-size:12px}
    button{border:0;border-radius:7px;background:#315d3a;color:white;padding:10px 15px;font:inherit;font-size:12px;cursor:pointer}button:disabled{opacity:.5;cursor:not-allowed}
    button.secondary{background:#eef2ed;color:#315d3a}button.danger{background:#fff0ee;color:#a33b35}
    .list-head{display:flex;justify-content:space-between;align-items:center;gap:16px}.table-wrap{overflow:auto;margin-top:15px}
    table{width:100%;border-collapse:collapse;font-size:12px}th,td{text-align:left;padding:11px 9px;border-top:1px solid #edf0ec;vertical-align:top}
    th{color:#718071;font-size:10px;text-transform:uppercase;white-space:nowrap}.actions{white-space:nowrap}.actions button{margin:2px}
    .status{color:#236b39;font-weight:700}.status.inactive{color:#a33b35}.message{padding:12px;border-radius:8px;margin-top:15px;font-size:13px}
    .error{background:#fff1f0;color:#a52820}.success{background:#edf7ef;color:#236b39}.password-card{display:flex;align-items:center;justify-content:space-between;gap:16px;flex-wrap:wrap}
    .password-card code{font-size:14px;user-select:all}.password-card p{margin-bottom:8px}.password-card button{flex-shrink:0}
    @media(max-width:700px){.form-grid{grid-template-columns:1fr}.card{padding:16px}.list-head{align-items:flex-start}.password-card{align-items:flex-start}}
  `],
})
export class UserManagementPage implements OnInit {
  private readonly http = inject(HttpClient);

  readonly users = signal<ManagedUser[]>([]);
  readonly lines = signal<AccessLine[]>([]);
  readonly plants = signal<AccessPlant[]>([]);
  readonly roleOptions = signal<RoleOption[]>([]);
  readonly isSuperuser = signal(false);
  readonly currentUserId = signal<number | null>(null);
  readonly canManageUsers = signal(false);
  readonly loading = signal(false);
  readonly saving = signal(false);
  readonly error = signal('');
  readonly success = signal('');
  readonly initialPassword = signal('');
  readonly selectedLines = signal<number[]>([]);
  readonly selectedPlants = signal<number[]>([]);

  name = '';
  surname = '';
  whatsapp = '';
  email = '';
  roleCode = '';

  readonly selectedRole = () => this.roleCode || (this.roleOptions().length === 1 ? this.roleOptions()[0].code : '');
  readonly selectedRoleLabel = () =>
    this.roleOptions().find((role) => role.code === this.selectedRole())?.name ?? 'Select a role';

  ngOnInit(): void { void this.load(); }

  async load(): Promise<void> {
    this.loading.set(true);
    this.error.set('');
    try {
      const response = await firstValueFrom(
        this.http.get<any>(apiBase() + '/users/', { withCredentials: true }),
      );
      this.users.set(response.users ?? []);
      this.lines.set(response.lines ?? []);
      this.plants.set(response.plants ?? []);
      this.roleOptions.set(response.role_options ?? []);
      this.isSuperuser.set(!!response.is_superuser);
      this.currentUserId.set(response.current_user_id ?? null);
      this.canManageUsers.set(!!response.can_manage_users);
      if (!this.roleOptions().some((item) => item.code === this.roleCode)) {
        this.roleCode = this.roleOptions().length === 1 ? this.roleOptions()[0].code : '';
      }
    } catch (error: any) {
      this.error.set(error?.error?.detail ?? 'Could not load user management.');
    } finally {
      this.loading.set(false);
    }
  }

  isPlantScopedRole(role: string): boolean {
    return role === 'PLANT_HEAD' || role === 'PRODUCTION_HEAD';
  }

  toggleLine(id: number, checked: boolean): void {
    this.selectedLines.update((items) => checked ? [...items, id] : items.filter((item) => item !== id));
  }

  togglePlant(id: number, checked: boolean): void {
    this.selectedPlants.update((items) => checked ? [...items, id] : items.filter((item) => item !== id));
  }

  async createUser(): Promise<void> {
    const role = this.selectedRole();
    if (!role) return;
    this.error.set('');
    this.success.set('');
    this.initialPassword.set('');
    const assignment = this.isPlantScopedRole(role) ? this.selectedPlants() : this.selectedLines();
    if (role !== 'HOD_MANAGER' && !assignment.length) {
      this.error.set(this.isPlantScopedRole(role)
        ? 'Select at least one plant for this account.'
        : 'Select at least one production line for this account.');
      return;
    }

    this.saving.set(true);
    try {
      const payload: Record<string, unknown> = {
        role,
        name: this.name.trim(),
        surname: this.surname.trim(),
        whatsapp_number: this.whatsapp.trim(),
        email: this.email.trim(),
        ...(role === 'HOD_MANAGER'
          ? {}
          : this.isPlantScopedRole(role)
            ? { plant_ids: this.selectedPlants() }
            : { line_ids: this.selectedLines() }),
      };
      const response = await firstValueFrom(
        this.http.post<any>(apiBase() + '/users/', payload, { withCredentials: true }),
      );
      this.initialPassword.set(response.initial_password);
      this.success.set(response.detail);
      this.name = '';
      this.surname = '';
      this.whatsapp = '';
      this.email = '';
      this.selectedLines.set([]);
      this.selectedPlants.set([]);
      this.roleCode = this.roleOptions().length === 1 ? this.roleOptions()[0].code : '';
      await this.load();
    } catch (error: any) {
      this.error.set(error?.error?.detail ?? 'Could not create user.');
    } finally {
      this.saving.set(false);
    }
  }

  async editUser(user: ManagedUser): Promise<void> {
    const name = window.prompt('First name', user.name);
    if (name === null) return;
    const surname = window.prompt('Last name', user.surname);
    if (surname === null) return;
    const whatsapp = window.prompt('WhatsApp number', user.whatsapp_number);
    if (whatsapp === null) return;
    const email = window.prompt('Email / login ID', user.email);
    if (email === null) return;

    const payload: Record<string, unknown> = {
      name: name.trim(), surname: surname.trim(), whatsapp_number: whatsapp.trim(), email: email.trim(),
    };
    if (this.isSuperuser()) {
      const role = window.prompt(
        'Role code: ' + ['PLANT_HEAD', 'PRODUCTION_HEAD', 'HOD_MANAGER', 'LINE_HEAD', 'MAINTENANCE'].join(', '),
        user.role,
      );
      if (role === null) return;
      payload['role'] = role.trim();
      if (role.trim() === 'HOD_MANAGER') {
        // HOD / Manager inherits its parent's plant scope automatically.
      } else if (this.isPlantScopedRole(role.trim())) {
        const currentIds = user.plants.map((plant) => plant.id);
        const ids = window.prompt('Assigned plant IDs, comma separated', currentIds.join(','));
        if (ids === null) return;
        payload['plant_ids'] = ids.trim() ? ids.split(',').map((value) => Number(value.trim())) : [];
        payload['line_ids'] = [];
      } else {
        const currentIds = user.lines.map((line) => line.id);
        const ids = window.prompt('Assigned production line IDs, comma separated', currentIds.join(','));
        if (ids === null) return;
        payload['line_ids'] = ids.trim() ? ids.split(',').map((value) => Number(value.trim())) : [];
        payload['plant_ids'] = [];
      }
    }
    try {
      await firstValueFrom(
        this.http.patch(apiBase() + '/users/' + user.id + '/', payload, { withCredentials: true }),
      );
      this.success.set('User details updated.');
      await this.load();
    } catch (error: any) {
      this.error.set(error?.error?.detail ?? 'Could not update user.');
    }
  }

  async toggleActive(user: ManagedUser): Promise<void> {
    try {
      await firstValueFrom(
        this.http.patch(apiBase() + '/users/' + user.id + '/', { is_active: !user.is_active }, { withCredentials: true }),
      );
      this.success.set(user.is_active ? 'User deactivated.' : 'User activated.');
      await this.load();
    } catch (error: any) {
      this.error.set(error?.error?.detail ?? 'Could not update user status.');
    }
  }

  async deleteUser(user: ManagedUser): Promise<void> {
    if (!window.confirm('Permanently delete this user account? This cannot be undone.')) return;
    try {
      await firstValueFrom(
        this.http.delete(apiBase() + '/users/' + user.id + '/', { withCredentials: true }),
      );
      this.success.set('User deleted.');
      await this.load();
    } catch (error: any) {
      this.error.set(error?.error?.detail ?? 'Could not delete user.');
    }
  }

  async copyPassword(): Promise<void> {
    const password = this.initialPassword();
    if (!password) return;
    try {
      await navigator.clipboard.writeText(password);
      this.success.set('Initial password copied.');
    } catch {
      this.error.set('Clipboard access was blocked. Select and copy the password manually.');
    }
  }
}
