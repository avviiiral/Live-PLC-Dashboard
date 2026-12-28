import { Routes } from '@angular/router';
import { authGuard } from './services/auth.guard';

export const routes: Routes = [
  { path: '', redirectTo: 'overview', pathMatch: 'full' },
  {
    path: 'login',
    loadComponent: () => import('./pages/login/login').then((m) => m.LoginPage),
  },
  {
    path: 'overview/monthly-production',
    loadComponent: () => import('./pages/overview/monthly-production').then((m) => m.MonthlyProductionPage),
    canActivate: [authGuard],
  },
  {
    path: 'overview',
    loadComponent: () => import('./pages/overview/overview').then((m) => m.Overview),
    canActivate: [authGuard],
  },
  {
    path: 'configuration',
    loadComponent: () => import('./pages/configuration/configuration').then((m) => m.ConfigurationPage),
    canActivate: [authGuard],
  },
  {
    path: 'stations',
    loadComponent: () => import('./pages/stations/stations').then((m) => m.StationsPage),
    canActivate: [authGuard],
  },
  {
    path: 'events',
    loadComponent: () => import('./pages/feature-page/feature-page').then((m) => m.FeaturePage),
    canActivate: [authGuard],
    data: { title: 'Production Events', description: 'Review production results and historical events.' },
  },
  {
    path: 'users',
    loadComponent: () => import('./pages/user-management/user-management').then((m) => m.UserManagementPage),
    canActivate: [authGuard],
  },
  {
    path: 'change-password',
    loadComponent: () => import('./pages/change-password/change-password').then((m) => m.ChangePasswordPage),
    canActivate: [authGuard],
  },
  {
    path: 'notifications',
    loadComponent: () => import('./pages/email-notification-history/email-notification-history').then((m) => m.EmailNotificationHistoryPage),
    canActivate: [authGuard],
  },
  {
    path: 'settings',
    loadComponent: () => import('./pages/feature-page/feature-page').then((m) => m.FeaturePage),
    canActivate: [authGuard],
    data: { title: 'Settings', description: 'Manage platform configuration and system preferences.' },
  },
  { path: '**', redirectTo: 'overview' },
];
