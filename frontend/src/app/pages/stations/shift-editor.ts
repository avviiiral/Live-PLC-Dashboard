import { Component, input, output } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ShiftConfig } from '../../services/configuration.service';
import { WEEKDAYS, newShift } from './schedule';

/** Edits a list of shifts and their breaks in place; emits `changed` after every edit. */
@Component({
  selector: 'app-shift-editor',
  standalone: true,
  imports: [FormsModule],
  templateUrl: './shift-editor.html',
  styleUrl: './shift-editor.scss',
})
export class ShiftEditor {
  readonly shifts = input.required<ShiftConfig[]>();
  readonly changed = output<void>();
  readonly readOnly = input(false);
  protected readonly weekdays = WEEKDAYS;

  addShift() {
    if (this.readOnly()) return;
    this.shifts().push(newShift(this.shifts()));
    this.changed.emit();
  }

  removeShift(index: number) {
    if (this.readOnly()) return;
    const shift = this.shifts()[index];
    const breaks = shift.breaks.length ? ` and its ${shift.breaks.length} break(s)` : '';
    if (!window.confirm(`Delete ${shift.name || 'this shift'}${breaks}? The change applies when you save.`)) return;
    this.shifts().splice(index, 1);
    this.changed.emit();
  }

  toggleDay(shift: ShiftConfig, day: number) {
    if (this.readOnly()) return;
    shift.working_days = shift.working_days.includes(day)
      ? shift.working_days.filter((item) => item !== day)
      : [...shift.working_days, day].sort((a, b) => a - b);
    this.changed.emit();
  }

  addBreak(shift: ShiftConfig) {
    if (this.readOnly()) return;
    shift.breaks.push({ name: `Break ${shift.breaks.length + 1}`, start_time: '', end_time: '', is_enabled: true });
    this.changed.emit();
  }

  removeBreak(shift: ShiftConfig, index: number) {
    if (this.readOnly()) return;
    shift.breaks.splice(index, 1);
    this.changed.emit();
  }

  overnight(shift: ShiftConfig): boolean {
    return !!shift.start_time && !!shift.end_time && shift.end_time <= shift.start_time;
  }
}
