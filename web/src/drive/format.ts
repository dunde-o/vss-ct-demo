import type { VssRow } from './messages';

export const f2 = (n: number): string => n.toFixed(2);

export const clock = (t: number): string => `${String(Math.floor(t / 60)).padStart(2, '0')}:${
  (t % 60).toFixed(1).padStart(4, '0')}`;

const MOVING_GEAR: Record<string, string> = { 1: 'D', '-1': 'R' };

// VSS 표준에서 CurrentGear 0은 중립이다. P와 N은 함께 오는 IsParkLockEngaged로 구분한다.
export const gearLabel = (gear: VssRow[2] | undefined, park: VssRow[2] | undefined): string => {
  if (gear === 0) {
    return park === true ? 'P' : 'N';
  }
  return MOVING_GEAR[String(gear)] ?? '?';
};

// 신호 값을 화면 문자열로. Power는 부호를 항상 붙이고, Speed는 소수 한 자리.
export const fmtValue = (pi: number, v: number | string | boolean | undefined): string => {
  if (v === undefined) {
    return '--';
  }
  if (pi === 2 && typeof v === 'number') {
    return `${v >= 0 ? '+' : ''}${v.toFixed(1)}`;
  }
  if (pi === 0 && typeof v === 'number') {
    return v.toFixed(1);
  }
  return String(v);
};
