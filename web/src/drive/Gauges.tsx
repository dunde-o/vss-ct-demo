import type { ReactNode } from 'react';
import { fmtValue } from './format';
import type { Run } from './run';
import { outOf, SILENT_S } from './run';

export type GaugeMode = 'live' | 'blank' | 'stale';

interface Props { run: Run; mode: GaugeMode; throttle: number; brake: number; gear: string; commanded: boolean }

interface CellProps {
  cls: string;
  pi: number;
  name: string;
  unit?: string;
  run: Run;
  mode: GaugeMode;
  value: ReactNode;
  op: ReactNode;
  bar?: number;
}

const BAD_FLASH_S = 2;
const OUT_SHOW_S = 2;

// 칸의 표시 상태: 표본이 없는 시간(없으면 null), 막 지나간 범위 밖 값, 마지막 값 표시 여부.
const silentSince = (run: Run, mode: GaugeMode, pi: number): number | null => {
  if (mode !== 'live' || run.ticks === 0) {
    return null;
  }
  const row = run.last[pi];
  const from = row ? row[0] : run.first;
  const quiet = run.sim - from;
  return from >= 0 && quiet > SILENT_S ? quiet : null;
};

const opOf = (run: Run, mode: GaugeMode, pi: number, op: ReactNode): ReactNode => {
  const quiet = silentSince(run, mode, pi);
  if (mode === 'blank') {
    return '';
  }
  if (quiet !== null) {
    return run.last[pi] ? <><span className="mono">{quiet.toFixed(1)}</span>초간 수신 없음</> : '수신 없음';
  }
  if (mode === 'stale') {
    return pi === 0 || pi === 2 ? '마지막 수신값' : '';
  }
  const out = run.out[pi];
  if (out && run.sim - out.t < OUT_SHOW_S) {
    return `범위 이탈 값 ${out.v.toFixed(0)}`;
  }
  return op;
};

const flashedBad = (run: Run, mode: GaugeMode, pi: number): boolean => mode !== 'blank' && pi === 0
  && run.bad.some((b) => run.sim - b[0] >= 0 && run.sim - b[0] < BAD_FLASH_S);

const classesOf = (cls: string, run: Run, mode: GaugeMode, pi: number): string => [
  'gauge', cls, silentSince(run, mode, pi) !== null ? 'silent' : '', mode === 'stale' ? 'stale' : '',
].filter(Boolean).join(' ');

const Cell = ({
  cls, pi, name, unit, run, mode, value, op, bar,
}: CellProps) => {
  const row = mode === 'blank' ? null : run.last[pi] ?? null;
  return (
    <div className={classesOf(cls, run, mode, pi)}>
      <div className="name">
        {name}
        {unit && <span className="unit">{unit}</span>}
        {pi === 4 && row && <i className={`parkbox${row[2] === true ? ' on' : ''}`} />}
        {flashedBad(run, mode, pi) && <i className="diamond" title="형식 오류 메시지" />}
      </div>
      <div className="val">{mode === 'blank' ? '--' : value}</div>
      <div className="op">{opOf(run, mode, pi, op)}</div>
      {bar !== undefined && <div className="bar"><i style={{ transform: `scaleX(${mode === 'blank' ? 0 : bar})` }} /></div>}
    </div>
  );
};

const barOf = (value: number | string | boolean | undefined, lo: number, hi: number): number => {
  if (typeof value !== 'number') {
    return 0;
  }
  return Math.min(1, Math.max(0, (value - lo) / (hi - lo)));
};

const powerLabel = (power: number | string | boolean | undefined): string => {
  if (typeof power !== 'number') {
    return '0';
  }
  if (power > 0.5) {
    return '구동';
  }
  return power < -0.5 ? '회생' : '0';
};

const hit = (pi: number, v: number | string | boolean | undefined): ReactNode => (
  outOf(pi, v) ? <span className="hit">{fmtValue(pi, v)}</span> : fmtValue(pi, v)
);

const Gauges = ({
  run, mode, throttle, brake, gear, commanded,
}: Props) => {
  const speed = run.last[0]?.[2];
  const power = run.last[2]?.[2];
  const sig = run.last[3]?.[2];
  const speedOp = brake > 0 ? `조작 브레이크 ${Math.round(brake * 100)}%` : `조작 가속 ${Math.round(throttle * 100)}%`;
  const powerOp = outOf(2, power) ? '' : powerLabel(power);
  const common = { run, mode };
  return (
    <div className="gauges">
      <Cell
        {...common}
        cls="speed"
        pi={0}
        name="Speed"
        unit="km/h"
        value={hit(0, speed)}
        op={commanded ? speedOp : ''}
        bar={barOf(typeof speed === 'number' ? Math.abs(speed) : speed, 0, 200)}
      />
      <Cell {...common} cls="power" pi={2} name="Power" unit="kW" value={hit(2, power)} op={powerOp} bar={barOf(power, -60, 180)} />
      <Cell
        {...common}
        cls="small"
        pi={3}
        name="Gear"
        value={fmtValue(3, sig)}
        op={commanded ? `조작 ${gear}` : ''}
      />
      <Cell {...common} cls="park" pi={4} name="Park" value={fmtValue(4, run.last[4]?.[2])} op="" />
      <Cell {...common} cls="unit" pi={1} name="Unit" value={fmtValue(1, run.last[1]?.[2])} op="" />
    </div>
  );
};

export default Gauges;
