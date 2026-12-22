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
interface PasswordResetUser { id: number; name: string; email: string; role_label: string; is_superuser: boolean; }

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

      @if (resettingUser()) {
        <div class="modal-backdrop" role="presentation" (click)="closeResetModal()">
          <section class="edit-modal reset-modal" role="dialog" aria-modal="true" aria-labelledby="reset-password-title" (click)="$event.stopPropagation()">
            <div class="modal-head">
              <div><div class="eyebrow">SUPER USER ACTION</div><h2 id="reset-password-title">Reset user password</h2>
                <p class="note">Set a new password for {{ resettingUser()?.name }} ({{ resettingUser()?.email }}).</p></div>
              <button class="icon-close" type="button" aria-label="Close" (click)="closeResetModal()">×</button>
            </div>
            <label class="field">New password
              <input [(ngModel)]="resetPassword" name="resetPassword" type="password" autocomplete="new-password">
            </label>
            <label class="field reset-confirm">Confirm new password
              <input [(ngModel)]="confirmResetPassword" name="confirmResetPassword" type="password" autocomplete="new-password">
            </label>
            @if (resetError()) { <div class="message error" role="alert">{{ resetError() }}</div> }
            <div class="modal-actions">
              <button class="secondary" type="button" (click)="closeResetModal()" [disabled]="savingReset()">Cancel</button>
              <button type="button" (click)="resetUserPassword()" [disabled]="savingReset()">
                {{ savingReset() ? 'Resetting…' : 'Reset password' }}
              </button>
            </div>
          </section>
        </div>
      }

      @if (editingUser()) {
        <div class="modal-backdrop" role="presentation" (click)="closeEditModal()">
          <section class="edit-modal" role="dialog" aria-modal="true" aria-labelledby="edit-user-title" (click)="$event.stopPropagation()">
            <div class="modal-head">
              <div><div class="eyebrow">USER MANAGEMENT</div><h2 id="edit-user-title">Edit user</h2>
                <p class="note">Update account details and permitted access assignments.</p></div>
              <button class="icon-close" type="button" aria-label="Close" (click)="closeEditModal()">×</button>
            </div>
            <div class="form-grid">
              <label class="field">First name
                <input [(ngModel)]="editForm.name" name="editName" autocomplete="given-name">
              </label>
              <label class="field">Last name
                <input [(ngModel)]="editForm.surname" name="editSurname" autocomplete="family-name">
              </label>
              <label class="field">WhatsApp number
                <input [(ngModel)]="editForm.whatsapp_number" name="editWhatsapp" type="tel">
              </label>
              <label class="field">Email / login ID
                <input [(ngModel)]="editForm.email" name="editEmail" type="email" autocomplete="email">
              </label>
            </div>
            @if (isSuperuser()) {
              <label class="field modal-role">Role
                <select [(ngModel)]="editForm.role" name="editRole">
                  @for (role of roleOptions(); track role.code) {
                    <option [value]="role.code">{{ role.name }}</option>
                  }
                </select>
              </label>
              @if (editForm.role === 'HOD_MANAGER') {
                <div class="assignment">
                  <div class="assignment-title">Inherited plant access</div>
                  <p>HOD / Manager inherits all active lines in the manager's assigned plant scope.</p>
                </div>
              } @else if (isPlantScopedRole(editForm.role)) {
                <div class="assignment">
                  <div class="assignment-title">Assign plant(s)</div>
                  <div class="choices">
                    @for (plant of plants(); track plant.id) {
                      <label class="choice"><input type="checkbox" [checked]="editForm.plant_ids.includes(plant.id)"
                        (change)="toggleEditPlant(plant.id, $any($event.target).checked)"><span>{{ plant.name }}</span></label>
                    }
                  </div>
                </div>
              } @else {
                <div class="assignment">
                  <div class="assignment-title">Assign production line(s)</div>
                  <div class="choices">
                    @for (line of lines(); track line.id) {
                      <label class="choice"><input type="checkbox" [checked]="editForm.line_ids.includes(line.id)"
                        (change)="toggleEditLine(line.id, $any($event.target).checked)"><span>{{ line.plant }} / {{ line.name }}</span></label>
                    }
                  </div>
                </div>
              }
            }
            @if (editError()) { <div class="message error" role="alert">{{ editError() }}</div> }
            <div class="modal-actions">
              <button class="secondary" type="button" (click)="closeEditModal()" [disabled]="savingEdit()">Cancel</button>
              <button type="button" (click)="saveEditUser()" [disabled]="savingEdit()">
                {{ savingEdit() ? 'Saving…' : 'Save changes' }}
              </button>
            </div>
          </section>
        </div>
      }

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

      @if (isSuperuser()) {
        <section class="card">
          <div class="list-head"><div><h2>Password administration</h2><p class="note">Reset passwords for any account, including users without a production role.</p></div></div>
          @if (!passwordResetUsers().length) { <p class="note">No accounts available.</p> } @else {
            <div class="table-wrap">
              <table>
                <thead><tr><th>Name</th><th>Email / login</th><th>Role</th><th>Action</th></tr></thead>
                <tbody>
                  @for (account of passwordResetUsers(); track account.id) {
                    <tr>
                      <td>{{ account.name }}</td><td>{{ account.email }}</td><td>{{ account.role_label }}</td>
                      <td class="actions"><button class="secondary" type="button" (click)="openResetModal(account)">Reset password</button></td>
                    </tr>
                  }
                </tbody>
              </table>
            </div>
          }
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
    .modal-backdrop{position:fixed;inset:0;z-index:1000;background:rgba(15,24,18,.58);display:flex;align-items:center;justify-content:center;padding:20px;overflow:auto}
    .edit-modal{width:min(720px,100%);max-height:calc(100vh - 40px);overflow:auto;background:#fff;border:1px solid #e4e9e2;border-radius:16px;padding:26px;box-shadow:0 24px 80px rgba(0,0,0,.24);color:#253329}
    .modal-head{display:flex;justify-content:space-between;align-items:flex-start;gap:18px;margin-bottom:20px}.modal-head h2{font-size:22px;margin:0}.modal-head .eyebrow{margin-bottom:7px}
    .icon-close{width:34px;height:34px;padding:0;border-radius:50%;background:#eef2ed;color:#425444;font-size:22px;line-height:1}
    .reset-confirm{margin-top:14px}.modal-role{margin-top:18px}.modal-actions{display:flex;justify-content:flex-end;gap:10px;margin-top:24px;padding-top:18px;border-top:1px solid #edf0ec}
    .edit-modal .assignment{padding-top:4px}.edit-modal .choices{max-height:160px;overflow:auto}
    @media(max-width:700px){.form-grid{grid-template-columns:1fr}.card{padding:16px}.list-head{align-items:flex-start}.password-card{align-items:flex-start}}
  `],
})
export class UserManagementPage implements OnInit {
  private readonly http = inject(HttpClient);

  readonly users = signal<ManagedUser[]>([]);
  readonly passwordResetUsers = signal<PasswordResetUser[]>([]);
  readonly resettingUser = signal<PasswordResetUser | null>(null);
  readonly resetError = signal('');
  readonly savingReset = signal(false);
  resetPassword = '';
  confirmResetPassword = '';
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
  readonly editingUser = signal<ManagedUser | null>(null);
  readonly editError = signal('');
  readonly savingEdit = signal(false);
  editForm: { name: string; surname: string; whatsapp_number: string; email: string; role: string; plant_ids: number[]; line_ids: number[] } =
    { name: '', surname: '', whatsapp_number: '', email: '', role: '', plant_ids: [], line_ids: [] };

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
      this.passwordResetUsers.set(response.password_reset_users ?? []);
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

  editUser(user: ManagedUser): void {
    this.editError.set('');
    this.editForm = {
      name: user.name,
      surname: user.surname,
      whatsapp_number: user.whatsapp_number,
      email: user.email,
      role: user.role,
      plant_ids: user.plants.map((plant) => plant.id),
      line_ids: user.lines.map((line) => line.id),
    };
    this.editingUser.set(user);
  }

  closeEditModal(): void {
    if (this.savingEdit()) return;
    this.editingUser.set(null);
    this.editError.set('');
  }

  toggleEditPlant(id: number, checked: boolean): void {
    this.editForm.plant_ids = checked
      ? [...this.editForm.plant_ids, id]
      : this.editForm.plant_ids.filter((item) => item !== id);
  }

  toggleEditLine(id: number, checked: boolean): void {
    this.editForm.line_ids = checked
      ? [...this.editForm.line_ids, id]
      : this.editForm.line_ids.filter((item) => item !== id);
  }

  async saveEditUser(): Promise<void> {
    const user = this.editingUser();
    if (!user || this.savingEdit()) return;
    this.editError.set('');
    const name = this.editForm.name.trim();
    const surname = this.editForm.surname.trim();
    const whatsapp = this.editForm.whatsapp_number.trim();
    const email = this.editForm.email.trim();
    if (!name || !surname || !whatsapp || !email) {
      this.editError.set('First name, last name, WhatsApp number and email are required.');
      return;
    }
    if (this.isSuperuser() && this.editForm.role !== 'HOD_MANAGER') {
      const assignments = this.isPlantScopedRole(this.editForm.role)
        ? this.editForm.plant_ids : this.editForm.line_ids;
      if (!assignments.length) {
        this.editError.set(this.isPlantScopedRole(this.editForm.role)
          ? 'Select at least one plant for this role.'
          : 'Select at least one production line for this role.');
        return;
      }
    }

    const payload: Record<string, unknown> = {
      name, surname, whatsapp_number: whatsapp, email,
    };
    if (this.isSuperuser()) {
      payload['role'] = this.editForm.role;
      if (this.editForm.role === 'HOD_MANAGER') {
        payload['plant_ids'] = [];
        payload['line_ids'] = [];
      } else if (this.isPlantScopedRole(this.editForm.role)) {
        payload['plant_ids'] = this.editForm.plant_ids;
        payload['line_ids'] = [];
      } else {
        payload['line_ids'] = this.editForm.line_ids;
        payload['plant_ids'] = [];
      }
    }

    this.savingEdit.set(true);
    try {
      await firstValueFrom(
        this.http.patch(apiBase() + '/users/' + user.id + '/', payload, { withCredentials: true }),
      );
      this.editingUser.set(null);
      this.success.set('User details updated.');
      await this.load();
    } catch (error: any) {
      this.editError.set(error?.error?.detail ?? 'Could not update user.');
    } finally {
      this.savingEdit.set(false);
    }
  }

  openResetModal(user: PasswordResetUser): void {
    if (!this.isSuperuser()) return;
    this.resetPassword = '';
    this.confirmResetPassword = '';
    this.resetError.set('');
    this.resettingUser.set(user);
  }

  closeResetModal(): void {
    if (this.savingReset()) return;
    this.resettingUser.set(null);
    this.resetPassword = '';
    this.confirmResetPassword = '';
    this.resetError.set('');
  }

  async resetUserPassword(): Promise<void> {
    const user = this.resettingUser();
    if (!user || !this.isSuperuser() || this.savingReset()) return;
    this.resetError.set('');
    if (!this.resetPassword || !this.confirmResetPassword) {
      this.resetError.set('Enter and confirm the new password.');
      return;
    }
    if (this.resetPassword !== this.confirmResetPassword) {
      this.resetError.set('New password and confirmation do not match.');
      return;
    }
    this.savingReset.set(true);
    try {
      const response = await firstValueFrom(this.http.post<any>(
        apiBase() + '/users/' + user.id + '/password/',
        { new_password: this.resetPassword, confirm_password: this.confirmResetPassword },
        { withCredentials: true },
      ));
      this.resettingUser.set(null);
      this.resetPassword = '';
      this.confirmResetPassword = '';
      this.success.set(response.detail ?? `Password reset successfully for ${user.email}.`);
    } catch (error: any) {
      this.resetError.set(error?.error?.detail ?? 'Could not reset this user password.');
    } finally {
      this.savingReset.set(false);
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
