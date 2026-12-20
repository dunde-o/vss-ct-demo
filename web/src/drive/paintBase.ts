import type { Palette } from './palette';
import type { Run, Seg } from './run';

// 스트립 차트·신호 기록 그림. React 밖에서 canvas에 직접 그린다.
// rail: 위 띠에 그릴 결함 구간(실시간은 내가 누른 것, 결과지는 서버가 넣은 것).
export interface PaintOptions {
  from: number; to: number; pen: boolean; blank: boolean; noRail: boolean; now: number; rail: Seg[];
}

export const OUT_SPEED = 300;
export const OUT_SPEED_LO = -40;
export const LANES: [string, number][] = [
  ['rail', 8], ['speed', 96], ['power', 96], ['gear', 28], ['park', 20], ['unit', 20], ['axis', 20],
];
export const PEN_W = 8;
export const FIXED_H = LANES.reduce((sum, [key, h]) => (key === 'speed' || key === 'power' ? sum : sum + h), 0);
export const MIN_PLOT_H = 30;
export const LANE_DEF: { key: string; pi: number; lo: number; hi: number; label: string }[] = [
  {
    key: 'speed', pi: 0, lo: -30, hi: 200, label: 'Speed km/h',
  },
  {
    key: 'power', pi: 2, lo: -60, hi: 180, label: 'Power kW',
  },
  {
    key: 'gear', pi: 3, lo: -1, hi: 1, label: 'Gear',
  },
  {
    key: 'park', pi: 4, lo: 0, hi: 1, label: 'Park',
  },
  {
    key: 'unit', pi: 1, lo: 0, hi: 1, label: 'Unit',
  },
];

export interface Ctx {
  g: CanvasRenderingContext2D;
  c: Palette;
  run: Run;
  o: PaintOptions;
  W: number;
  plotW: number;
  lanes: Record<string, { y: number; h: number }>;
  X: (t: number) => number;
}

export type LaneDef = typeof LANE_DEF[number];
