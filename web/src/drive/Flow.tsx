import { Fragment } from 'react';
import { canRates, vssTotal } from './rates';
import { ID_HEX } from './run';
import type { Run } from './run';
import type { Gear } from './useControls';

interface Props { run: Run; blank: boolean; driver: boolean; throttle: number; brake: number; gear: Gear }

interface Stage { name: string; value?: string; bad?: boolean }

const pct = (v: number): string => `${Math.round(v * 100)}%`;

const inputText = (p: Props): string => {
  if (p.blank || !p.driver) {
    return '-';
  }
  return `${p.brake > 0 ? `브레이크 ${pct(p.brake)}` : `가속 ${pct(p.throttle)}`} · ${p.gear}`;
};

const canOf = (run: Run) => {
  const rates = canRates(run);
  return {
    passed: rates.reduce((sum, r) => sum + r.passed, 0),
    cut: rates.filter((r) => r.dropped > 0).map((r) => `0x${ID_HEX[r.id] ?? ''} 폐기`),
  };
};

const stagesOf = (p: Props): Stage[] => {
  const { run, blank } = p;
  const can = canOf(run);
  const found = run.events.reduce((sum, e) => sum + e.n, 0);
  const num = (value: string): string => (blank ? '-' : value);
  return [
    { name: '입력', value: inputText(p) },
    { name: '가상 차량', value: num('100Hz') },
    {
      name: 'CAN',
      value: num([`${can.passed}/s`, ...can.cut].join(' · ')),
      bad: !blank && can.cut.length > 0,
    },
    { name: 'VSS 변환', value: num(`${vssTotal(run)}/s`) },
    { name: 'Zenoh' },
    { name: '검사 4종', value: num(`감지 ${found}`), bad: !blank && found > 0 },
    { name: '출력' },
  ];
};

// 입력에서 출력까지 한 줄 요약. 최근 1초 값이고, 주행 전에는 숫자 대신 `-`.
const Flow = ({
  run, blank, driver, throttle, brake, gear,
}: Props) => (
  <div className="flow" role="group" aria-label="입력에서 출력까지의 흐름">
    {stagesOf({
      run, blank, driver, throttle, brake, gear,
    }).map((s, i) => (
      <Fragment key={s.name}>
        {i > 0 && <span className="arr" aria-hidden="true">→</span>}
        <span className={`st${s.bad ? ' bad' : ''}`}>
          <b>{s.name}</b>
          {s.value !== undefined && <span className="mono">{s.value}</span>}
        </span>
      </Fragment>
    ))}
  </div>
);

export default Flow;
