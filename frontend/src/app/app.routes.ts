import { Routes } from '@angular/router';
import { Overview } from './pages/overview/overview';
import { FeaturePage } from './pages/feature-page/feature-page';
import { ConfigurationPage } from './pages/configuration/configuration';
import { LoginPage } from './pages/login/login';
import { UserManagementPage } from './pages/user-management/user-management';
import { authGuard } from './services/auth.guard';

export const routes: Routes = [
  { path: '', redirectTo: 'overview', pathMatch: 'full' },
  { path: 'login', component: LoginPage },
  { path: 'overview', component: Overview, canActivate: [authGuard] },
  { path: 'configuration', component: ConfigurationPage, canActivate: [authGuard] },
  { path: 'stations', loadComponent: () => import('./pages/stations/stations').then((m) => m.StationsPage), canActivate: [authGuard] },
  {
    path: 'events', component: FeaturePage, canActivate: [authGuard],
    data: { title: 'Production Events', description: 'Review production results and historical events.' },
  },
  { path: 'users', component: UserManagementPage, canActivate: [authGuard] },
  {
    path: 'settings', component: FeaturePage, canActivate: [authGuard],
    data: { title: 'Settings', description: 'Manage platform configuration and system preferences.' },
  },
  { path: '**', redirectTo: 'overview' },
];
