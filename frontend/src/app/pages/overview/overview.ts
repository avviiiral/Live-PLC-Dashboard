import { Component } from '@angular/core';

@Component({
  selector: 'app-overview',
  standalone: true,
  template: `
    <section class="page-heading">
      <div>
        <div class="eyebrow">PLANT MONITORING / BGLIIN</div>
        <h1>Production Overview</h1>
        <p class="page-description">
          Monitor your production infrastructure and station configuration.
        </p>
      </div>

      <div class="preview-label">
        <span></span>
        PREVIEW DATA
      </div>
    </section>

    <section class="context-banner">
      <div class="context-icon">i</div>
      <div>
        <strong>Development environment</strong>
        <p>
          The dashboard currently uses configured project information.
          Live production metrics will appear after API integration.
        </p>
      </div>
    </section>

    <section class="section-block">
      <div class="section-heading">
        <div>
          <h2>Infrastructure summary</h2>
          <p>Configured assets in the active plant</p>
        </div>
        <span class="section-meta">BGLIIN</span>
      </div>

      <div class="metric-grid">

        <article class="metric-card">
          <div class="metric-top">
            <span class="metric-label">Plants</span>
            <span class="metric-icon plant-icon">⌂</span>
          </div>
          <div class="metric-value">01</div>
          <div class="metric-caption">Configured plant</div>
        </article>

        <article class="metric-card">
          <div class="metric-top">
            <span class="metric-label">Production lines</span>
            <span class="metric-icon line-icon">▤</span>
          </div>
          <div class="metric-value">01</div>
          <div class="metric-caption">Configured production line</div>
        </article>

        <article class="metric-card">
          <div class="metric-top">
            <span class="metric-label">Stations</span>
            <span class="metric-icon station-icon">▦</span>
          </div>
          <div class="metric-value">01</div>
          <div class="metric-caption">Configured station</div>
        </article>

        <article class="metric-card">
          <div class="metric-top">
            <span class="metric-label">PLC devices</span>
            <span class="metric-icon plc-icon">⌘</span>
          </div>
          <div class="metric-value">02</div>
          <div class="metric-caption">Configured PLC devices</div>
        </article>

      </div>
    </section>

    <section class="section-block">
      <div class="section-heading">
        <div>
          <h2>Production infrastructure</h2>
          <p>Plant → Line → Station → PLC devices</p>
        </div>
        <button class="text-action">View configuration ↗</button>
      </div>

      <div class="table-container">
        <table>
          <thead>
            <tr>
              <th>PRODUCTION LINE</th>
              <th>STATION</th>
              <th>PLC DEVICES</th>
              <th>COLLECTOR MODE</th>
              <th>DATA SOURCE</th>
            </tr>
          </thead>

          <tbody>
            <tr>
              <td>
                <div class="table-primary">20 Amp Manual</div>
                <div class="table-secondary">20-AMP-MANUAL</div>
              </td>
              <td>
                <div class="table-primary">Middle Testing</div>
                <div class="table-secondary">MIDDLE-TESTING</div>
              </td>
              <td>
                <span class="device-count">02 devices</span>
              </td>
              <td>
                <span class="mode-badge">
                  <span></span>
                  MOCK
                </span>
              </td>
              <td>
                <span class="source-label">Local simulation</span>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <section class="bottom-grid">

      <article class="information-card">
        <div class="card-heading">
          <div>
            <h2>PLC configuration</h2>
            <p>Devices registered for Middle Testing</p>
          </div>
          <span class="count-tag">02</span>
        </div>

        <div class="device-row">
          <div class="device-symbol">PLC</div>
          <div class="device-details">
            <strong>PLC 1 · EtherLink1</strong>
            <small>Siemens S7 · 192.168.0.1</small>
          </div>
          <span class="device-state">SIMULATED</span>
        </div>

        <div class="device-row">
          <div class="device-symbol">PLC</div>
          <div class="device-details">
            <strong>PLC 2 · EtherLink2</strong>
            <small>Siemens S7 · 192.168.0.5</small>
          </div>
          <span class="device-state">SIMULATED</span>
        </div>
      </article>

      <article class="information-card activity-card">
        <div class="card-heading">
          <div>
            <h2>Production activity</h2>
            <p>Latest production events</p>
          </div>
        </div>

        <div class="empty-state">
          <div class="empty-icon">◷</div>
          <strong>No production events to display</strong>
          <p>
            Production events will appear here when the collector
            records PASS or FAIL results.
          </p>
        </div>
      </article>

    </section>
  `,
  styleUrl: './overview.scss',
})
export class Overview {}
