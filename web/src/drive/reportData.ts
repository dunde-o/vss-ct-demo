import { gearLabel } from './format';
import type { Injected, VssRow } from './messages';
import { PATH_NAMES } from './messages';
import type { Run, Seg } from './run';
import { SIG } from './run';
import type { ReportData } from './useGateway';

export const KO: Record<string, string> = {
  arrival: '도착',
  range: '범위',
  interval: '간격',
  format: '형식',
};
export const END_TEXT: Record<string, string> = {
  user: '운전자 종료',
  limit: '시간 만료',
  disconnect: '연결 끊김',
  idle: '조작 없음으로 종료',
  server: '시험 서버 응답 없음',
};
const SPEED_MIN = -40;
const SPEED_MAX = 300;

export const summaryOf = (run: Run, seed: number | null): string => {
  const speeds = (run.series[0] ?? []).flatMap((r) => (typeof r[2] === 'number' && r[2] >= SPEED_MIN && r[2] <= SPEED_MAX ? [r[2]] : []));
  const gears: string[] = [];
  const parkRows = run.series[4] ?? [];
  let parkIndex = 0;
  let park: VssRow[2] | undefined;
  (run.series[3] ?? []).forEach((r) => {
    // 같은 시각까지 온 주차 잠금 값을 따라간다.
    for (let next = parkRows[parkIndex]; next !== undefined && next[0] <= r[0]; next = parkRows[parkIndex]) {
      [, , park] = next;
      parkIndex += 1;
    }
    const g = gearLabel(r[2], park);
    if (gears.at(-1) !== g) {
      gears.push(g);
    }
  });
  const parts = [`${run.sim.toFixed(1)}초`];
  if (speeds.length > 0) {
    parts.push(`최고 ${Math.round(Math.max(0, ...speeds))} km/h`);
    const back = Math.min(...speeds);
    if (back < -0.5) {
      parts.push(`후진 최고 ${Math.round(-back)} km/h`);
    }
  }
  if (gears.length > 0) {
    parts.push(`기어 ${gears.join('→')}`);
  }
  if (seed !== null) {
    parts.push(`seed ${seed}`);
  }
  return parts.join(' · ');
};

const span = (from: number, to: number): string => `${from.toFixed(1)}~${to.toFixed(1)}초`;
const hexId = (id: number): string => `0x${id.toString(16).toUpperCase()}`;
const pathName = (path: string): string => {
  const at = PATH_NAMES.indexOf(path);
  return at >= 0 ? (SIG[at] ?? path) : path;
};

// 결과지의 "주입한 결함(서버 기록)": 서버가 실제로 적용했다고 보낸 사실(report.injected)을 그대로 나열한다.
// 어느 검사의 기대가 되는지는 웹이 정하지 않는다(기대는 서버 expected만 쓴다).
export const injectedLines = (inj: Injected): string[] => {
  const lines = [
    ...inj.drop.map((d) => {
      const paths = d.paths.map(pathName).join(', ');
      return `${hexId(d.id)} 끊김 ${span(d.from, d.to)}${paths ? ` · 영향 신호 ${paths}` : ''}`;
    }),
    ...(inj.range > 0 ? [`범위 이탈 값 ${inj.range}개`] : []),
    ...inj.range_unsent.map((d) => `범위 이탈 주입 미송신 ${span(d.from, d.to)} · 속도 프레임 끊김 구간과 겹침`),
    ...(inj.format > 0 ? [`형식 오류 메시지 ${inj.format}개`] : []),
    ...inj.missing.map((p) => `${pathName(p)} 신호 누락`),
    ...(inj.noise ? ['약한 잡음 적용(판정 영향 없음)'] : []),
  ];
  return lines.length > 0 ? lines : ['없음'];
};

export const injectedRail = (inj: Injected): Seg[] => [
  ...inj.drop.map((d) => ({
    key: `drop-${d.id}-${d.from}`, label: `${hexId(d.id)} 끊김`, from: d.from, to: d.to,
  })),
];

export const detectedOf = (run: Run, name: string): string => {
  if (name === 'arrival') {
    return '종료 시 판정';
  }
  const sum = run.events.filter((e) => e.k === name).reduce((acc, e) => acc + (name === 'interval' ? 1 : e.n), 0);
  return String(sum);
};

// 서버 판정(gate)과 기대값 비교. 기대값이 없으면 비교 불가, 서버 gate와 계산이 어긋나면 결과 오류.
export type Judge = { state: 'ok'; same: number } | { state: 'incomparable' } | { state: 'error' } | { state: 'na' };

export const judgeOf = (report: ReportData): Judge => {
  const { expected } = report;
  if (report.checks.every((c) => c.verdict === 'na')) {
    return { state: 'na' };
  }
  if (!expected || report.checks.some((c) => expected[c.name] === undefined)) {
    return { state: 'incomparable' };
  }
  const same = report.checks.filter((c) => expected[c.name] === c.verdict).length;
  const gate = same === report.checks.length ? 'pass' : 'fail';
  return gate === report.gate ? { state: 'ok', same } : { state: 'error' };
};
