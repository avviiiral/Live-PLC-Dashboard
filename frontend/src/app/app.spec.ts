import { TestBed } from '@angular/core/testing';
import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { provideRouter } from '@angular/router';
import { App } from './app';

describe('App authentication shell', () => {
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

  async function createApp(authenticated: boolean) {
    const fixture = TestBed.createComponent(App);
    fixture.detectChanges();
    const request = http.expectOne((req) => req.url.endsWith('/auth/me/'));
    request.flush({
      authenticated,
      is_superuser: authenticated,
      username: authenticated ? 'admin' : undefined,
    });
    await fixture.whenStable();
    fixture.detectChanges();
    return fixture;
  }

  it('should create the app', async () => {
    expect((await createApp(false)).componentInstance).toBeTruthy();
  });

  it('should not render the platform shell before authentication', async () => {
    const fixture = await createApp(false);
    const compiled = fixture.nativeElement as HTMLElement;
    expect(compiled.querySelector('.app-shell')).toBeNull();
    expect(compiled.querySelector('.brand-copy strong')).toBeNull();
  });

  it('should render the IIoT platform shell after authentication', async () => {
    const fixture = await createApp(true);
    const compiled = fixture.nativeElement as HTMLElement;
    expect(compiled.querySelector('.brand-copy strong')?.textContent).toContain('IIoT');
    expect(compiled.querySelector('.user-context strong')?.textContent).toContain('admin');
  });
});
