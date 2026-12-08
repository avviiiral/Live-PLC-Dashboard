import { inject } from '@angular/core';
import { CanActivateFn, Router } from '@angular/router';
import { AuthService } from './auth.service';

export const authGuard: CanActivateFn = async (_route, state) => {
  const auth = inject(AuthService);
  const router = inject(Router);

  try {
    const user = await auth.refresh();
    if (user.authenticated) return true;
  } catch {
    // A missing/expired session is treated as unauthenticated.
  }

  return router.createUrlTree(['/login'], {
    queryParams: { next: state.url },
  });
};
