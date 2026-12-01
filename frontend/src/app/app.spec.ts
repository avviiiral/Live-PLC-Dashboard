import { TestBed } from '@angular/core/testing';
import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { provideRouter } from '@angular/router';
import { App } from './app';

describe('App', () => {
  let http: HttpTestingController;

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [App],
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        provideRouter([]),
      ],
    }).compileComponents();
    http = TestBed.inject(HttpTestingController);
  });

  afterEach(() => http.verify());

  function createApp() {
    const fixture = TestBed.createComponent(App);
    fixture.detectChanges();
    const request = http.expectOne((req) => req.url.endsWith('/auth/me/'));
    request.flush({ authenticated: false, is_superuser: false });
    fixture.detectChanges();
    return fixture;
  }

  it('should create the app', () => {
    expect(createApp().componentInstance).toBeTruthy();
  });

  it('should render the IIoT platform shell', () => {
    const fixture = createApp();
    const compiled = fixture.nativeElement as HTMLElement;
    expect(compiled.querySelector('.brand-copy strong')?.textContent).toContain('IIoT');
  });
});
