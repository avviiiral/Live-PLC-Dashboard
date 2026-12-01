import { HttpInterceptorFn } from '@angular/common/http';

export const csrfTokenInterceptor: HttpInterceptorFn = (request, next) => {
  if (typeof document === 'undefined' || !['POST', 'PUT', 'PATCH', 'DELETE'].includes(request.method)) {
    return next(request);
  }
  const apiOrigin = `${window.location.protocol}//${window.location.hostname}:8000`;
  let requestOrigin = '';
  try {
    requestOrigin = new URL(request.url, window.location.origin).origin;
  } catch {
    return next(request);
  }
  if (requestOrigin !== apiOrigin) return next(request);

  const cookie = document.cookie.split(';').map(value => value.trim())
    .find(value => value.startsWith('csrftoken='));
  if (!cookie) return next(request);
  const token = decodeURIComponent(cookie.slice('csrftoken='.length));
  return next(request.clone({ setHeaders: { 'X-CSRFToken': token } }));
};
