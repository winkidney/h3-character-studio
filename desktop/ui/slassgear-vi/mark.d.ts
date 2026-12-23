// Generated from slassgear-vi-motion-lab by tools/export-app.mjs. Do not edit by hand.
export type UnitId = '00' | '01' | '02' | '03' | '04' | '05' | '06';
export interface Unit {
  id: UnitId;
  name: string;
  zh: string;
  /** Signal colour. */
  c: string;
  en: { role: string; hull: string; core: string; lore: string };
}
/** The unit this product is. */
export const UNIT: UnitId;
export const UNITS: readonly Unit[];
/** Cartridge as SVG markup; compact is the version for 24 to 40 px. */
export function logo(id: UnitId, options: { size: number; compact: boolean }): string;
/** Seven-row pixel wordmark as SVG markup; one cell is `scale` pixels. */
export function word(id: UnitId, scale: number): string;
/** This unit's loading animation as SVG markup; it is 1.1 times as tall as wide. */
export function loading(options: { size: number; error: boolean }): string;
