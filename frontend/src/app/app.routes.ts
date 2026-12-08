import { Routes } from '@angular/router';
import { Overview } from './pages/overview/overview';
import { FeaturePage } from './pages/feature-page/feature-page';
import { ConfigurationPage } from './pages/configuration/configuration';
import { LoginPage } from './pages/login/login';
import { UserManagementPage } from './pages/user-management/user-management';

export const routes: Routes = [
  { path: '', redirectTo: 'overview', pathMatch: 'full' },
  { path: 'overview', component: Overview },
  {
    path: 'configuration',
    component: ConfigurationPage,
  },
  { path: 'login', component: LoginPage },
  { path: 'stations', loadComponent: () => import('./pages/stations/stations').then((m) => m.StationsPage) },
  {
    path: 'events', component: FeaturePage,
    data: { title: 'Production Events', description: 'Review production results and historical events.' },
  },
  {
    path: 'users', component: FeaturePage,
    data: { title: 'User Management', description: 'Manage users, roles and production-line permissions.' },
  },
  {
    path: 'settings', component: FeaturePage,
    data: { title: 'Settings', description: 'Manage platform configuration and system preferences.' },
  },
  { path: '**', redirectTo: 'overview' },
];
