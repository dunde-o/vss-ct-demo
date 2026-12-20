import { useCallback, useId } from 'react';
import type { MouseEvent, ReactNode } from 'react';
import type { Controls } from './useControls';
import {
  DROP_IDS, dropLabel, PCTS,
} from './useControls';

interface SegProps { value: number; onPick: (p: number) => void }

// 확률 단계 칩. 켜진 단계 하나만 강조한다.
const Seg = ({ value, onPick }: SegProps) => {
  const handleClick = useCallback((event: MouseEvent<HTMLButtonElement>) => {
    onPick(Number(event.currentTarget.dataset.p));
  }, [onPick]);
  return (
    <>
      {PCTS.map((p) => (
        <button key={p} type="button" data-p={p} className={`chip${p === value ? ' on' : ''}${p === 0 ? ' zero' : ''}`} aria-pressed={p === value} onClick={handleClick}>
          {p === 0 ? '끔' : `${Math.round(p * 100)}%`}
        </button>
      ))}
    </>
  );
};

interface CardProps {
  n: string; label: string; code: string; on?: boolean; wide?: boolean; locked?: boolean; children?: ReactNode;
}

const Card = ({
  n, label, code, on = false, wide = false, locked = false, children,
}: CardProps) => {
  const titleId = useId();
  return (
    <div className={`fx${on ? ' on' : ''}${wide ? ' wide' : ''}${locked ? ' locked' : ''}`} role="group" aria-labelledby={titleId}>
      <div className="nm">
        <span id={titleId}>{label}</span>
        <span className="code">{n ? `${n} · ${code}` : code}</span>
      </div>
      {children}
    </div>
  );
};

// 확률 칩 줄: 앞에 '무작위' 라벨을 붙여 끊김·이상값·형식 카드가 같은 꼴이 되게 한다.
const Random = ({ value, onPick }: SegProps) => (
  <div className="chips">
    <span className="rl">무작위</span>
    <Seg value={value} onPick={onPick} />
  </div>
);

const times = (n: number): string => (n > 0 ? `1회 주입 ×${n}` : '1회 주입');

const DropCard = ({ api }: { api: Controls }) => {
  const { faults, update } = api;
  const toggle = useCallback(() => update({ dropOn: !faults.dropOn }), [update, faults.dropOn]);
  const pickP = useCallback((p: number) => update({ dropP: p }), [update]);
  const pickId = useCallback((event: MouseEvent<HTMLButtonElement>) => {
    const id = Number(event.currentTarget.dataset.id);
    const has = faults.ids.includes(id);
    const ids = has ? faults.ids.filter((x) => x !== id) : [...faults.ids, id];
    update({ ids: ids.length > 0 ? ids : faults.ids });
  }, [update, faults.ids]);
  return (
    <Card n="1" label="끊김" code="drop" on={faults.dropOn || faults.dropP > 0} wide>
      <div className="idrow">
        <div className="chips">
          {DROP_IDS.map((id) => (
            <button key={id} type="button" data-id={id} aria-pressed={faults.ids.includes(id)} className={`chip${faults.ids.includes(id) ? ' on' : ''}`} onClick={pickId}>
              {dropLabel([id])}
            </button>
          ))}
        </div>
        <button type="button" role="switch" aria-checked={faults.dropOn} aria-label="끊김" className={`sw${faults.dropOn ? ' on' : ''}`} onClick={toggle} />
      </div>
      <Random value={faults.dropP} onPick={pickP} />
    </Card>
  );
};

const HeavyCard = ({ api }: { api: Controls }) => {
  const { faults, update } = api;
  const pick = useCallback((p: number) => update({ rangeP: p }), [update]);
  return (
    <Card n="3" label="이상값" code="noise_heavy" on={faults.rangeP > 0} wide>
      <Random value={faults.rangeP} onPick={pick} />
    </Card>
  );
};

interface ShotProps { api: Controls; kind: 'range' | 'format' }

const RangeCard = ({ api, kind }: ShotProps) => {
  const { shot, pulse, shotCount } = api;
  const handleShot = useCallback(() => shot(kind), [shot, kind]);
  return (
    <Card n="2" label="범위 이탈" code="range" on={pulse.range}>
      <button type="button" className="shot" onClick={handleShot}>{times(shotCount.range)}</button>
      <div className="sub">1초간 999.0 주입</div>
    </Card>
  );
};

const FormatCard = ({ api, kind }: ShotProps) => {
  const {
    shot, pulse, shotCount, faults, update,
  } = api;
  const handleShot = useCallback(() => shot(kind), [shot, kind]);
  const pick = useCallback((p: number) => update({ formatP: p }), [update]);
  return (
    <Card n="4" label="형식" code="format" on={pulse.format || faults.formatP > 0}>
      <button type="button" className="shot" onClick={handleShot}>{times(shotCount.format)}</button>
      <Random value={faults.formatP} onPick={pick} />
    </Card>
  );
};

const NoiseCard = ({ api }: { api: Controls }) => {
  const { faults, update } = api;
  const toggle = useCallback(() => update({ noise: !faults.noise }), [update, faults.noise]);
  return (
    <Card n="5" label="잡음" code="noise" on={faults.noise}>
      <button type="button" role="switch" aria-checked={faults.noise} aria-label="잡음" className={`sw${faults.noise ? ' on' : ''}`} onClick={toggle} />
      <div className="sub">±0.5 · 기대 판정: 통과</div>
    </Card>
  );
};

// 결함 모듈 격자(2열). 키 1~5가 각 카드의 번호다.
const Faults = ({ api }: { api: Controls }) => (
  <div className="fxcol">
    <DropCard api={api} />
    <RangeCard api={api} kind="range" />
    <FormatCard api={api} kind="format" />
    <HeavyCard api={api} />
    <NoiseCard api={api} />
    <Card n="" label="신호 누락" code="missing" locked>
      <div className="sub">주행 시작 전에만 설정할 수 있습니다</div>
    </Card>
  </div>
);

export default Faults;
