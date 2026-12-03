import { DestroyRef, ElementRef, WritableSignal, afterNextRender } from '@angular/core';

export const CHART_HEIGHT = 236;

/** Track an element's content width so SVG geometry is drawn at real pixel size. */
export function trackWidth(
  host: ElementRef<HTMLElement>, destroyRef: DestroyRef, width: WritableSignal<number>,
): void {
  afterNextRender(() => {
    const element = host.nativeElement;
    const measure = () => {
      const measured = Math.floor(element.getBoundingClientRect().width);
      if (measured > 0 && measured !== width()) width.set(measured);
    };
    measure();
    if (typeof ResizeObserver === 'undefined') return;
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    destroyRef.onDestroy(() => observer.disconnect());
  });
}

/** Column path with a rounded data end (top) and a square baseline end. */
export function columnPath(x: number, top: number, width: number, bottom: number, radius: number): string {
  const height = bottom - top;
  if (height <= 0 || width <= 0) return '';
  const r = Math.max(0, Math.min(radius, width / 2, height));
  return `M${x},${bottom}V${top + r}A${r},${r} 0 0 1 ${x + r},${top}H${x + width - r}`
    + `A${r},${r} 0 0 1 ${x + width},${top + r}V${bottom}Z`;
}

/** Horizontal bar path rounded at the data end (right), square at the baseline (left). */
export function barPath(left: number, y: number, length: number, thickness: number, radius: number): string {
  if (length <= 0 || thickness <= 0) return '';
  const r = Math.max(0, Math.min(radius, thickness / 2, length));
  return `M${left},${y}H${left + length - r}A${r},${r} 0 0 1 ${left + length},${y + r}`
    + `V${y + thickness - r}A${r},${r} 0 0 1 ${left + length - r},${y + thickness}H${left}Z`;
}

export function clamp(value: number, min: number, max: number): number {
  return Math.min(max, Math.max(min, value));
}
