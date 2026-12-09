import { Component, OnInit, inject, signal } from '@angular/core';
import {
  Router,
  RouterLink,
  RouterLinkActive,
  RouterOutlet
} from '@angular/router';
import { AuthService } from './services/auth.service';

@Component({
  selector: 'app-root',
  standalone: true,
  imports: [RouterOutlet, RouterLink, RouterLinkActive],
  templateUrl: './app.html',
  styleUrl: './app.scss',
})
export class App implements OnInit {
  readonly mobileNavOpen = signal(false);
  readonly auth = inject(AuthService);
  private readonly router = inject(Router);

  ngOnInit(): void {
    this.auth.refresh().catch(() => undefined);
  }

  closeNavigation(): void {
    this.mobileNavOpen.set(false);
  }

  toggleNavigation(): void {
    this.mobileNavOpen.update(value => !value);
  }

  async logout(): Promise<void> {
    try {
      await this.auth.logout();
      await this.router.navigateByUrl('/login');
    } finally {
      this.closeNavigation();
    }
  }
}
