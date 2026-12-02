import { Component, inject } from '@angular/core';
import { ActivatedRoute } from '@angular/router';

@Component({
  selector: 'app-feature-page',
  standalone: true,
  template: `
    <section class="feature-page">
      <div class="eyebrow">IIOT PLATFORM / MODULE</div>
      <h1>{{ title }}</h1>
      <p>{{ description }}</p>

      <div class="feature-placeholder">
        <div class="placeholder-symbol">↗</div>
        <h2>Module foundation created</h2>
        <p>
          This module will be implemented and connected to the Django
          backend in the next development phase.
        </p>
      </div>
    </section>
  `,
  styles: [`
    .feature-page {
      max-width: 1100px;
      margin: 0 auto;
    }

    .eyebrow {
      color: #758174;
      font-size: 10px;
      font-weight: 700;
      letter-spacing: 1.3px;
      margin-bottom: 12px;
    }

    h1 {
      font-size: 30px;
      letter-spacing: -1px;
      margin: 0;
    }

    .feature-page > p {
      color: #7b8490;
      font-size: 13px;
    }

    .feature-placeholder {
      margin-top: 32px;
      min-height: 280px;
      background: #fff;
      border: 1px solid #e7e9e5;
      border-radius: 12px;
      display: flex;
      flex-direction: column;
      align-items: center;
      justify-content: center;
      text-align: center;
      padding: 30px;
    }

    .placeholder-symbol {
      width: 46px;
      height: 46px;
      border-radius: 12px;
      background: #edf3ec;
      color: #47774e;
      display: grid;
      place-items: center;
      font-size: 24px;
    }

    h2 {
      font-size: 17px;
      margin: 18px 0 4px;
    }

    .feature-placeholder p {
      max-width: 420px;
      color: #818994;
      font-size: 13px;
      line-height: 1.7;
    }
  `],
})
export class FeaturePage {
  private readonly route = inject(ActivatedRoute);

  readonly title = this.route.snapshot.data['title'] as string;
  readonly description = this.route.snapshot.data['description'] as string;
}
