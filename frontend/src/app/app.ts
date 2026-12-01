import { Component, signal } from '@angular/core';
import {
  RouterLink,
  RouterLinkActive,
  RouterOutlet
} from '@angular/router';

@Component({
  selector: 'app-root',
  standalone: true,
  imports: [RouterOutlet, RouterLink, RouterLinkActive],
  templateUrl: './app.html',
  styleUrl: './app.scss',
})
export class App {
  readonly mobileNavOpen = signal(false);

  closeNavigation(): void {
    this.mobileNavOpen.set(false);
  }

  toggleNavigation(): void {
    this.mobileNavOpen.update(value => !value);
  }
}
