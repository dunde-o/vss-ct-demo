import {
  useCallback, useEffect, useLayoutEffect, useRef, useState,
} from 'react';
import { SILENT_S, type Run } from './run';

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

const GEAR_LOCK_KMH = 2;
// 거부 알림은 같은 조합을 0.5초에 한 번만 오므로, 그 사이 같은 요청은 화면에서 막는다.
const REJECT_HOLD_MS = 600;

// server/provider/vehicle.py의 변속 규칙과 같게(속도는 전진 양수·후진 음수): N은 언제든,
// R은 속도 < 2, D는 속도 > -2, P는 -2 < 속도 < 2일 때만 허용한다. 속도를 모르면(null) 화면에서 막지 않는다.
export const gearAllowed = (from: Gear, to: Gear, kmh: number | null): boolean => {
  if (from === to || to === 'N' || kmh === null) {
    return true;
  }
  if (to === 'R') {
    return kmh < GEAR_LOCK_KMH;
  }
  return kmh > -GEAR_LOCK_KMH && (to === 'D' || kmh < GEAR_LOCK_KMH);
};

// 속도를 믿을 수 있을 때만 값을 돌려준다(0.3초 넘게 끊겼거나 -40~300 밖·비유한 값이면 null). null이면 화면에서 막지 않고 서버 판정을 따른다.
export const knownSpeed = (run: Run): number | null => {
  const row = run.last[0];
  const v = row?.[2];
  if (!row || typeof v !== 'number' || !Number.isFinite(v) || v < -40 || v > 300
    || Math.round((run.sim - row[0]) * 1000) > Math.round(SILENT_S * 1000)) {
    return null;
  }
  return v;
};

const quant = (v: number): number => Math.round(v / STEP) * STEP;
const hexId = (id: number): string => `0x${id.toString(16).toUpperCase()}`;
export const dropLabel = (ids: number[]): string => (ids.length === 1 ? hexId(ids[0] ?? 0) : `${ids.length}개`);

const pctText = (p: number): string => `${Math.round(p * 100)}%`;

const faultMessage = (f: Faults) => ({
  t: 'fault', drop: f.dropOn ? f.ids : [], drop_p: f.dropP, range_p: f.rangeP, format_p: f.formatP, noise: f.noise,
});
const faultKey = (f: Faults): string => JSON.stringify(faultMessage(f));

// 누르고 있는 입력(페달·키)을 모아 20Hz로 ctl을 보낸다. 바뀐 게 없어도 0.5초마다 다시 보낸다(생존 신호).
const usePedalLoop = (send: Send, enabled: boolean, gearRef: { current: Gear }) => {
  const [shown, setShown] = useState(ZERO);
  const pads = useRef(ZERO);
  const keys = useRef({ up: 0, down: 0 });
  const lastSent = useRef({ key: '', at: 0 });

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
  }, [enabled, send, release, gearRef]);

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
  const gearRef = useRef<Gear>('P');
  const lastReject = useRef<{ from: Gear; to: Gear; at: number } | null>(null);
  const pedals = usePedalLoop(send, enabled, gearRef);
  const fault = useFaults(send, run);
  const { reset } = fault;

  // 새 주행(세션 번호가 바뀜)이면 기어와 결함 설정을 처음 값으로 돌린다.
  if (seenKey !== resetKey) {
    setSeenKey(resetKey);
    setGearState('P');
    reset();
  }
  useLayoutEffect(() => {
    gearRef.current = 'P';
    lastReject.current = null;
  }, [resetKey]);

  const [blockN, setBlockN] = useState(0);
  // 마지막으로 막힌(화면 또는 서버 거부) 목표 기어. 안내 문구를 고르는 데 쓴다.
  const [noteTo, setNoteTo] = useState<Gear>('R');
  // 같은 기어 재요청은 아무것도 바꾸지 않는다. 속도를 알 때 막힌 변속은 기어를 바꾸지 않고 안내만 띄운다.
  const setGear = useCallback((next: Gear) => {
    const cur = gearRef.current;
    if (next === cur) {
      return;
    }
    const kmh = knownSpeed(run);
    const rej = lastReject.current;
    if (kmh === null && rej && cur === rej.from && next === rej.to && performance.now() - rej.at < REJECT_HOLD_MS) {
      setNoteTo(next);
      setBlockN((n) => n + 1);
      return;
    }
    if (kmh !== null && !gearAllowed(cur, next, kmh)) {
      setNoteTo(next);
      setBlockN((n) => n + 1);
      return;
    }
    gearRef.current = next;
    setGearState(next);
  }, [run]);
  // 서버가 변속을 거부하면, 보낸 기어가 거부된 기어(to)와 같을 때만 화면 기어와 송신용 기어를 차량의 실제 기어(from)로 되돌린다.
  const revertGear = useCallback((from: Gear, to: Gear) => {
    lastReject.current = { from, to, at: performance.now() };
    setNoteTo(to);
    if (gearRef.current !== to) {
      return;
    }
    gearRef.current = from;
    setGearState(from);
  }, []);

  return {
    gear, ...pedals, ...fault, setGear, revertGear, blockN, noteTo,
  };
};

export type Controls = ReturnType<typeof useControls>;
