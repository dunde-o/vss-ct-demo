import { CAN_IDS, SIG } from './run';
import type { Run } from './run';

// 최근 1초(모의 시각) 집계. 흐름 띠와 CAN·VSS 창이 같은 함수를 쓴다.
export interface CanRate { id: number; passed: number; dropped: number }

export const canRates = (run: Run): CanRate[] => CAN_IDS.map((id) => {
  const hist = (run.can[id]?.hist ?? []).filter(([t]) => t > run.sim - 1);
  const dropped = hist.filter(([, action]) => action === 'd').length;
  return { id, passed: hist.length - dropped, dropped };
});

export const vssRate = (run: Run, pi: number): number => {
  const rows = run.series[pi] ?? [];
  let n = 0;
  for (let i = rows.length - 1; i >= 0 && (rows[i]?.[0] ?? 0) > run.sim - 1; i -= 1) {
    n += 1;
  }
  return n;
};

export const vssTotal = (run: Run): number => SIG.reduce((sum, _name, pi) => sum + vssRate(run, pi), 0);
