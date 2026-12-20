import {
  useCallback, useEffect, useRef, useState,
} from 'react';
import type { Run } from './run';

export type Gear = 'P' | 'R' | 'N' | 'D';
export type PedalKind = 'throttle' | 'brake';
export const PCTS = [0, 0.01, 0.03, 0.1, 0.2];
export const DROP_IDS = [280, 614, 599];
const TICK_MS = 50;
const KEEPALIVE_MS = 500;
const RAMP_MS = 800;
const STEP = 0.05;
const PULSE_MS = 120;
const ZERO = { throttle: 0, brake: 0 };

interface Faults {
  dropOn: boolean;
  ids: number[];
  dropP: number;
  rangeP: number;
  formatP: number;
  noise: boolean;
}

const NO_FAULTS: Faults = {
  dropOn: false, ids: [599], dropP: 0, rangeP: 0, formatP: 0, noise: false,
};

type Send = (payload: Record<string, unknown>) => void;

const quant = (v: number): number => Math.round(v / STEP) * STEP;
const hexId = (id: number): string => `0x${id.toString(16).toUpperCase()}`;
export const dropLabel = (ids: number[]): string => (ids.length === 1 ? hexId(ids[0] ?? 0) : `${ids.length}개`);

const pctText = (p: number): string => `${Math.round(p * 100)}%`;

const faultMessage = (f: Faults) => ({
  t: 'fault', drop: f.dropOn ? f.ids : [], drop_p: f.dropP, range_p: f.rangeP, format_p: f.formatP, noise: f.noise,
});
const faultKey = (f: Faults): string => JSON.stringify(faultMessage(f));

// 누르고 있는 입력(페달·키)을 모아 20Hz로 ctl을 보낸다. 바뀐 게 없어도 0.5초마다 다시 보낸다(생존 신호).
const usePedalLoop = (send: Send, enabled: boolean, gear: Gear) => {
  const [shown, setShown] = useState(ZERO);
  const pads = useRef(ZERO);
  const keys = useRef({ up: 0, down: 0 });
  const gearRef = useRef<Gear>(gear);
  const lastSent = useRef({ key: '', at: 0 });

  useEffect(() => {
    gearRef.current = gear;
  }, [gear]);

  const release = useCallback(() => {
    pads.current = ZERO;
    keys.current = { up: 0, down: 0 };
  }, []);

  useEffect(() => {
    if (!enabled) {
      release();
      return undefined;
    }
    const timer = window.setInterval(() => {
      const now = performance.now();
      const ramp = (since: number) => (since ? Math.min(1, (now - since) / RAMP_MS) : 0);
      const brake = Math.max(pads.current.brake, ramp(keys.current.down));
      const throttle = brake > 0 ? 0 : Math.max(pads.current.throttle, ramp(keys.current.up));
      const next = { throttle: quant(throttle), brake: quant(brake) };
      setShown((prev) => (prev.throttle === next.throttle && prev.brake === next.brake ? prev : next));
      const key = `${next.throttle}|${next.brake}|${gearRef.current}`;
      if (key !== lastSent.current.key || now - lastSent.current.at >= KEEPALIVE_MS) {
        lastSent.current = { key, at: now };
        send({
          t: 'ctl', throttle: next.throttle, brake: next.brake, gear: gearRef.current,
        });
      }
    }, TICK_MS);
    const handleHide = () => {
      if (document.hidden) {
        release();
      }
    };
    window.addEventListener('blur', release);
    document.addEventListener('visibilitychange', handleHide);
    return () => {
      window.clearInterval(timer);
      window.removeEventListener('blur', release);
      document.removeEventListener('visibilitychange', handleHide);
    };
  }, [enabled, send, release]);

  const setPedal = useCallback((kind: PedalKind, value: number) => {
    pads.current = { ...pads.current, [kind]: value };
  }, []);
  const setKey = useCallback((kind: 'up' | 'down', down: boolean) => {
    if (down && keys.current[kind] === 0) {
      keys.current = { ...keys.current, [kind]: performance.now() };
    } else if (!down) {
      keys.current = { ...keys.current, [kind]: 0 };
    }
  }, []);
  return {
    shown: enabled ? shown : ZERO, setPedal, setKey,
  };
};

const useFaults = (send: Send, run: Run) => {
  const [faults, setFaults] = useState<Faults>(NO_FAULTS);
  const [shotCount, setShotCount] = useState({ range: 0, format: 0 });
  const [pulse, setPulse] = useState({ range: false, format: false });
  const faultsRef = useRef<Faults>(NO_FAULTS);
  const lastSent = useRef(faultKey(NO_FAULTS));
  const pulseTimer = useRef(0);

  useEffect(() => {
    faultsRef.current = faults;
  }, [faults]);
  useEffect(() => () => window.clearTimeout(pulseTimer.current), []);

  const update = useCallback((patch: Partial<Faults>) => {
    const next = { ...faultsRef.current, ...patch };
    faultsRef.current = next;
    setFaults(next);
    // 직전에 보낸 것과 같으면 다시 보내지 않는다(같은 단계를 거듭 눌러도 한 번).
    const key = faultKey(next);
    if (key !== lastSent.current) {
      lastSent.current = key;
      send(faultMessage(next));
    }
    run.railToggle('drop', next.dropOn ? `${dropLabel(next.ids)} 끊김` : `무작위 끊김 ${pctText(next.dropP)}`, next.dropOn || next.dropP > 0);
    run.railToggle('heavy', `이상값 무작위 ${pctText(next.rangeP)}`, next.rangeP > 0);
    run.railToggle('fmt', `형식 무작위 ${pctText(next.formatP)}`, next.formatP > 0);
    run.railToggle('noise', '잡음', next.noise);
  }, [send, run]);

  const shot = useCallback((kind: 'range' | 'format') => {
    send({ t: 'shot', kind });
    run.railShot(kind);
    setShotCount((prev) => ({ ...prev, [kind]: prev[kind] + 1 }));
    setPulse((prev) => ({ ...prev, [kind]: true }));
    window.clearTimeout(pulseTimer.current);
    pulseTimer.current = window.setTimeout(() => setPulse({ range: false, format: false }), PULSE_MS);
  }, [send, run]);

  const reset = useCallback(() => {
    lastSent.current = faultKey(NO_FAULTS);
    setFaults(NO_FAULTS);
    setShotCount({ range: 0, format: 0 });
  }, []);
  return {
    faults, faultsRef, shotCount, pulse, update, shot, reset,
  };
};

export const useControls = (send: Send, enabled: boolean, run: Run, resetKey: string) => {
  const [gear, setGearState] = useState<Gear>('P');
  const [seenKey, setSeenKey] = useState(resetKey);
  const prevGear = useRef<Gear>('P');
  const gearNow = useRef<Gear>('P');
  const pedals = usePedalLoop(send, enabled, gear);
  const fault = useFaults(send, run);
  const { reset } = fault;

  // 새 주행(세션 번호가 바뀜)이면 기어와 결함 설정을 처음 값으로 돌린다.
  if (seenKey !== resetKey) {
    setSeenKey(resetKey);
    setGearState('P');
    reset();
  }
  useEffect(() => {
    gearNow.current = gear;
  }, [gear]);

  const setGear = useCallback((next: Gear) => {
    prevGear.current = gearNow.current;
    setGearState(next);
  }, []);
  const revertGear = useCallback(() => setGearState(prevGear.current), []);

  return {
    gear, ...pedals, ...fault, setGear, revertGear,
  };
};

export type Controls = ReturnType<typeof useControls>;
