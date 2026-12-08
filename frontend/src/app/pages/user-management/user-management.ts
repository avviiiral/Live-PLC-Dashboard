import { Component, OnInit, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { HttpClient } from '@angular/common/http';
import { firstValueFrom } from 'rxjs';

const apiBase = () => `${window.location.protocol}//${window.location.hostname}:8000/api/v1`;
interface ManagedUser { id:number; name:string; surname:string; email:string; whatsapp_number:string; role:string; role_label:string; is_active:boolean; is_superuser:boolean; manager:string|null; lines:{id:number;name:string;plant:string}[]; line_names:string; }
@Component({
 selector:'app-user-management', standalone:true, imports:[FormsModule],
 template:`
 <section class="users-page">
  <div class="eyebrow">PLATFORM / ACCESS CONTROL</div><h1>User Management</h1>
  <p class="intro">Create and manage users within your reporting hierarchy. Each manager can create users at the next level only.</p>
  @if(error()){<div class="error" role="alert">{{error()}}</div>}
  @if(success()){<div class="success" role="status">{{success()}}</div>}
  @if(isSuperuser() || nextRole()){
   <section class="card"><h2>{{isSuperuser() ? "Create user" : "Add " + nextRoleLabel()}}</h2>@if(isSuperuser()){<label>Role<select [(ngModel)]="roleCode" name="role"><option value="">Select role</option>@for(role of roles();track role.code){<option [value]="role.code">{{role.name}}</option>}</select></label>}
    <div class="form-grid">
     <label>Name<input [(ngModel)]="name" name="name" autocomplete="given-name"></label>
     <label>Surname<input [(ngModel)]="surname" name="surname" autocomplete="family-name"></label>
     <label>WhatsApp Number<input [(ngModel)]="whatsapp" name="whatsapp" type="tel" placeholder="+91…"></label>
     <label>Email ID<input [(ngModel)]="email" name="email" type="email" autocomplete="email"></label>
    </div>
    @if((isSuperuser() ? roleCode : nextRole()) === 'LINE_HEAD'){
    <label class="line-label">Assign production line(s)</label>
    <div class="line-list">@for(line of lines();track line.id){<label class="line-option"><input type="checkbox" [checked]="selectedLines().includes(line.id)" (change)="toggleLine(line.id,$any($event.target).checked)"><span>{{line.plant}} / {{line.name}}</span></label>}</div>
    }
    <button type="button" (click)="createUser()" [disabled]="saving()">{{saving()?'Creating…':'Create user'}}</button>
   </section>
  } @else {<p class="note">Your account cannot create users at a lower hierarchy level.</p>}
  @if(initialPassword()){<section class="card password"><strong>Initial password — shown once</strong><code>{{initialPassword()}}</code><button type="button" class="secondary" (click)="copyPassword()">Copy password</button><small>Share this password securely with the new user.</small></section>}
  <section class="card"><div class="list-head"><h2>{{isSuperuser() ? 'All platform users' : 'Users under your management'}}</h2><button class="secondary" type="button" (click)="load()">Refresh</button></div>
   @if(loading()){<p class="note">Loading users…</p>} @else if(!users().length){<p class="note">No subordinate users have been created yet.</p>} @else {
    <div class="table-wrap"><table><thead><tr><th>Name</th><th>Role</th><th>Email</th><th>WhatsApp</th><th>Assigned lines</th><th>Status</th><th></th></tr></thead><tbody>
    @for(user of users();track user.id){<tr><td>{{user.name}} {{user.surname}}</td><td>{{user.role_label}}{{user.is_superuser?' · Superuser':''}}</td><td>{{user.email}}</td><td>{{user.whatsapp_number}}</td><td>{{user.line_names}}</td><td>{{user.is_active?'Active':'Inactive'}}</td><td><button class="secondary" type="button" (click)="editUser(user)">Edit</button> <button class="secondary" type="button" (click)="toggleActive(user)" >{{user.is_active?'Deactivate':'Activate'}}</button>@if(isSuperuser() && user.id !== currentUserId()){<button class="secondary" type="button" (click)="deleteUser(user)">Delete</button>}</td></tr>}
    </tbody></table></div>
   }
  </section>
 </section>`,
 styles:[`
 .users-page{max-width:1120px;margin:0 auto;color:#253329}.eyebrow{font-size:10px;font-weight:700;letter-spacing:1.2px;color:#758174;margin-bottom:10px}h1{font-size:30px;margin:0}.intro,.note{color:#778177;font-size:13px;line-height:1.6}.card{margin-top:22px;padding:22px;background:#fff;border:1px solid #e5e9e3;border-radius:12px}.card h2{font-size:17px;margin:0 0 18px}.form-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px}.form-grid label,.line-label{display:flex;flex-direction:column;gap:6px;font-size:12px;font-weight:600}.form-grid input{padding:10px;border:1px solid #dce3da;border-radius:7px;font:inherit}.line-label{margin-top:18px}.line-list{display:flex;flex-wrap:wrap;gap:10px;margin:10px 0 18px}.line-option{display:flex;gap:8px;align-items:center;padding:9px 12px;border:1px solid #e2e8e0;border-radius:7px;font-size:12px}.users-page button{border:0;border-radius:7px;background:#315d3a;color:white;padding:10px 15px;font:inherit;font-size:12px;cursor:pointer}.users-page button:disabled{opacity:.5}.users-page button.secondary{background:#eef2ed;color:#315d3a}.list-head{display:flex;justify-content:space-between;align-items:center}.table-wrap{overflow:auto}table{width:100%;border-collapse:collapse;font-size:12px}th,td{text-align:left;padding:11px 9px;border-top:1px solid #edf0ec;white-space:nowrap}th{color:#718071;font-size:10px;text-transform:uppercase}.error,.success{padding:12px;border-radius:8px;margin-top:15px;font-size:13px}.error{background:#fff1f0;color:#a52820}.success{background:#edf7ef;color:#236b39}.password{display:flex;align-items:center;gap:14px;flex-wrap:wrap}.password code{font-size:14px;user-select:all}.password small{width:100%;color:#778177}@media(max-width:650px){.form-grid{grid-template-columns:1fr}.card{padding:16px}}`
 ]
})
export class UserManagementPage implements OnInit {
 private http=inject(HttpClient);
 readonly users=signal<ManagedUser[]>([]); readonly lines=signal<{id:number;name:string;plant:string}[]>([]); readonly roles=signal<{code:string;name:string}[]>([]); readonly isSuperuser=signal(false); readonly currentUserId=signal<number|null>(null);
 readonly nextRole=signal<string|null>(null); readonly nextRoleLabel=signal(''); readonly loading=signal(false); readonly saving=signal(false);
 readonly error=signal(''); readonly success=signal(''); readonly initialPassword=signal('');
 name=''; surname=''; whatsapp=''; email=''; roleCode=''; readonly selectedLines=signal<number[]>([]);
 async ngOnInit(){await this.load();}
 async load(){this.loading.set(true);this.error.set('');try{const r=await firstValueFrom(this.http.get<any>(apiBase()+'/users/',{withCredentials:true}));this.users.set(r.users);this.lines.set(r.lines);this.roles.set(r.roles||[]);this.isSuperuser.set(!!r.is_superuser);this.currentUserId.set(r.current_user_id ?? null);this.nextRole.set(r.next_role);this.nextRoleLabel.set(r.next_role_label||'');}catch(e:any){this.error.set(e?.error?.detail||'Could not load user management.');}finally{this.loading.set(false);}}
 toggleLine(id:number,checked:boolean){this.selectedLines.update(v=>checked?[...v,id]:v.filter(x=>x!==id));}
 async createUser(){this.error.set('');this.success.set('');this.initialPassword.set('');this.saving.set(true);try{const payload:any={name:this.name,surname:this.surname,whatsapp_number:this.whatsapp,email:this.email,line_ids:this.selectedLines()};if(this.isSuperuser())payload.role=this.roleCode;if((this.isSuperuser()?this.roleCode:this.nextRole())!=='LINE_HEAD')payload.line_ids=[];const r=await firstValueFrom(this.http.post<any>(apiBase()+'/users/',payload,{withCredentials:true}));this.initialPassword.set(r.initial_password);this.success.set(r.detail);this.name='';this.surname='';this.whatsapp='';this.email='';this.roleCode='';this.selectedLines.set([]);await this.load();}catch(e:any){this.error.set(e?.error?.detail||'Could not create user.');}finally{this.saving.set(false);}}
 async editUser(user:ManagedUser){const name=window.prompt("Name",user.name);if(name===null)return;const surname=window.prompt("Surname",user.surname);if(surname===null)return;const whatsapp=window.prompt("WhatsApp number",user.whatsapp_number);if(whatsapp===null)return;const email=window.prompt("Email ID",user.email);if(email===null)return;const payload:any={name,surname,whatsapp_number:whatsapp,email};if(this.isSuperuser()){const role=window.prompt("Role code: "+this.roles().map(r=>r.code).join(", "),user.role);if(role===null)return;payload.role=role;if(role==='LINE_HEAD'){const ids=window.prompt("Assigned production line IDs, comma separated",user.lines.map(l=>l.id).join(","));if(ids===null)return;payload.line_ids=ids.trim()?ids.split(",").map(v=>Number(v.trim())):[];}else{payload.line_ids=[];}}try{await firstValueFrom(this.http.patch(apiBase()+"/users/"+user.id+"/",payload,{withCredentials:true}));this.success.set("User details updated.");await this.load();}catch(e:any){this.error.set(e?.error?.detail||"Could not update user.");}}
 async deleteUser(user:ManagedUser){if(!window.confirm('Permanently delete this user account? This cannot be undone.'))return;try{await firstValueFrom(this.http.delete(apiBase()+'/users/'+user.id+'/',{withCredentials:true}));this.success.set('User deleted.');await this.load();}catch(e:any){this.error.set(e?.error?.detail||'Could not delete user.');}}
 async toggleActive(user:ManagedUser){try{await firstValueFrom(this.http.patch(apiBase()+'/users/'+user.id+'/',{is_active:!user.is_active},{withCredentials:true}));await this.load();}catch(e:any){this.error.set((e as any)?.error?.detail||'Could not update user.');}}
 async copyPassword(){const p=this.initialPassword();if(p)await navigator.clipboard.writeText(p);}
}
