export const f2 = (n: number): string => n.toFixed(2);

export const clock = (t: number): string => `${String(Math.floor(t / 60)).padStart(2, '0')}:${
  (t % 60).toFixed(1).padStart(4, '0')}`;

export const GEAR_LABEL: Record<string, string> = { 1: 'D', 0: 'P', '-1': 'R' };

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
