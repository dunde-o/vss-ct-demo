import { useCallback, useEffect } from 'react';
import type { KeyboardEvent as ReactKeyEvent, PointerEvent } from 'react';
import { gearAllowed } from './useControls';
import type { Controls as ControlsApi, Gear, PedalKind } from './useControls';

interface Props { api: ControlsApi; speed: number | null; gearNote: boolean }

const GEARS: Gear[] = ['P', 'R', 'N', 'D'];
const KEY_PRESS = 0.6;
const LABEL: Record<PedalKind, string> = { brake: '브레이크', throttle: '가속' };
const KEY_HINT: Record<PedalKind, string> = { brake: '↓ S', throttle: '↑ W' };

const pedalValue = (event: PointerEvent<HTMLDivElement>): number => {
  const box = event.currentTarget.getBoundingClientRect();
  const v = 10 + (1 - (event.clientY - box.top) / box.height) * 90;
  return Math.max(10, Math.min(100, Math.round(v / 5) * 5)) / 100;
};

interface PedalProps { kind: PedalKind; value: number; onPress: (kind: PedalKind, value: number) => void }

// 누르고 있는 동안만 값이 있고, 누른 높이가 세기다. 떼면 0.
const Pedal = ({ kind, value, onPress }: PedalProps) => {
  const handleDown = useCallback((event: PointerEvent<HTMLDivElement>) => {
    event.currentTarget.setPointerCapture(event.pointerId);
    onPress(kind, pedalValue(event));
  }, [kind, onPress]);
  const handleMove = useCallback((event: PointerEvent<HTMLDivElement>) => {
    if (event.currentTarget.hasPointerCapture(event.pointerId)) {
      onPress(kind, pedalValue(event));
    }
  }, [kind, onPress]);
  const handleUp = useCallback(() => onPress(kind, 0), [kind, onPress]);
  const handleKeyDown = useCallback((event: ReactKeyEvent<HTMLDivElement>) => {
    if ((event.key === ' ' || event.key === 'Enter') && !event.repeat) {
      event.preventDefault();
      onPress(kind, KEY_PRESS);
    }
  }, [kind, onPress]);
  const handleKeyUp = useCallback((event: ReactKeyEvent<HTMLDivElement>) => {
    if (event.key === ' ' || event.key === 'Enter') {
      onPress(kind, 0);
    }
  }, [kind, onPress]);
  const pct = Math.round(value * 100);
  return (
    <div
      className={`pedal ${kind === 'brake' ? 'brake' : 'accel'}`}
      role="button"
      tabIndex={0}
      aria-label={`${LABEL[kind]} 페달`}
      onPointerDown={handleDown}
      onPointerMove={handleMove}
      onPointerUp={handleUp}
      onPointerCancel={handleUp}
      onKeyDown={handleKeyDown}
      onKeyUp={handleKeyUp}
      onBlur={handleUp}
    >
      <i className="fill" style={{ height: `${pct}%` }} />
      <div className="plabel"><span>{LABEL[kind]}</span><span className="mono">{`${pct}%`}</span></div>
      <span className="pkey">{KEY_HINT[kind]}</span>
    </div>
  );
};

const KEY_UP = new Set(['ArrowUp', 'w', 'W']);
const KEY_DOWN = new Set(['ArrowDown', 's', 'S']);
const GEAR_KEYS = new Set(['p', 'r', 'n', 'd']);

const FAULT_KEYS: Record<string, (api: ControlsApi) => void> = {
  1: (api) => api.update({ dropOn: !api.faultsRef.current.dropOn }),
  2: (api) => api.shot('range'),
  3: (api) => api.update({ rangeP: api.faultsRef.current.rangeP > 0 ? 0 : 0.03 }),
  4: (api) => api.shot('format'),
  5: (api) => api.update({ noise: !api.faultsRef.current.noise }),
};

const typing = (event: KeyboardEvent): boolean => event.target instanceof HTMLElement
  && (['INPUT', 'SELECT', 'TEXTAREA'].includes(event.target.tagName) || event.target.isContentEditable);

const applyKey = (api: ControlsApi, key: string) => {
  if (KEY_UP.has(key)) {
    api.setKey('up', true);
  } else if (KEY_DOWN.has(key)) {
    api.setKey('down', true);
  } else if (GEAR_KEYS.has(key.toLowerCase())) {
    api.setGear(key.toUpperCase() as Gear);
  } else {
    FAULT_KEYS[key]?.(api);
  }
};

// 방향서 키: ↑/W 가속, ↓/S 브레이크(누르는 동안 0.8초에 걸쳐 오름), P R N D 기어, 1~5 결함 띠.
export const useHotkeys = (api: ControlsApi, enabled: boolean) => {
  useEffect(() => {
    if (!enabled) {
      return undefined;
    }
    const handleDown = (event: KeyboardEvent) => {
      if (typing(event) || event.metaKey || event.ctrlKey) {
        return;
      }
      if (event.key === 'ArrowUp' || event.key === 'ArrowDown') {
        // 조작으로 처리하는 방향키는 콘솔 스크롤로도 이어지지 않게 한다(자동 반복 입력 포함).
        event.preventDefault();
      }
      if (!event.repeat) {
        applyKey(api, event.key);
      }
    };
    const handleUp = (event: KeyboardEvent) => {
      if (KEY_UP.has(event.key)) {
        api.setKey('up', false);
      } else if (KEY_DOWN.has(event.key)) {
        api.setKey('down', false);
      }
    };
    window.addEventListener('keydown', handleDown);
    window.addEventListener('keyup', handleUp);
    return () => {
      window.removeEventListener('keydown', handleDown);
      window.removeEventListener('keyup', handleUp);
    };
  }, [enabled, api]);
};

interface GearProps { gear: Gear; current: Gear; locked: boolean; onPick: (gear: Gear) => void }

const GearKey = ({
  gear, current, locked, onPick,
}: GearProps) => {
  const handleClick = useCallback(() => onPick(gear), [gear, onPick]);
  return (
    <button
      type="button"
      className={`gear${gear === current ? ' on' : ''}${locked ? ' off' : ''}`}
      aria-pressed={gear === current}
      aria-disabled={locked}
      onClick={handleClick}
    >
      {gear}
    </button>
  );
};

// 막힌 목표 기어별 안내 문구.
const NOTES: Record<Gear, string> = {
  R: '전진 중(2 km/h 이상)에는 R로 변경할 수 없습니다',
  D: '후진 중(2 km/h 이상)에는 D로 변경할 수 없습니다',
  P: '2 km/h 미만에서만 P로 변경할 수 있습니다',
  N: '',
};

// 입력 콘솔의 조작부: 기어 4칸 + 기어 안내 한 줄 + 페달 2개.
const Controls = ({ api, speed, gearNote }: Props) => (
  <>
    <div className="gears">
      {GEARS.map((g) => (
        <GearKey key={g} gear={g} current={api.gear} locked={!gearAllowed(api.gear, g, speed)} onPick={api.setGear} />
      ))}
    </div>
    <p className="gearnote" role="status">{gearNote ? NOTES[api.noteTo] : ''}</p>
    <div className="pedals">
      <Pedal kind="brake" value={api.shown.brake} onPress={api.setPedal} />
      <Pedal kind="throttle" value={api.shown.throttle} onPress={api.setPedal} />
    </div>
  </>
);

export default Controls;
