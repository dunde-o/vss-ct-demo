import { useEffect, useState } from 'react';

// 패널이 뜬 뒤 지난 초.
export const useSeconds = (): number => {
  const [sec, setSec] = useState(0);
  useEffect(() => {
    const started = performance.now();
    const timer = window.setInterval(() => setSec(Math.floor((performance.now() - started) / 1000)), 500);
    return () => window.clearInterval(timer);
  }, []);
  return sec;
};

// 신호(n)가 늘면 ms 동안 true. 줄어드는 것(새 주행에서 카운터 초기화)은 새 신호가 아니라서 끈다.
// 상태는 렌더 중에 맞추고 타이머 콜백에서만 끈다.
export const useFlash = (n: number, ms: number): boolean => {
  const [state, setState] = useState({ seen: n, on: false });
  if (state.seen !== n) {
    setState({ seen: n, on: n > state.seen });
  }
  useEffect(() => {
    if (!state.on) {
      return undefined;
    }
    const timer = window.setTimeout(() => setState((s) => ({ ...s, on: false })), ms);
    return () => window.clearTimeout(timer);
  }, [state.on, state.seen, ms]);
  return state.on;
};

// 신호(n)가 바뀌면 seconds부터 1초씩 줄어 0이 된다.
export const useCountdown = (seconds: number, n: number): number => {
  const [state, setState] = useState({ seen: n, left: 0 });
  if (state.seen !== n) {
    setState({ seen: n, left: n > 0 ? seconds : 0 });
  }
  useEffect(() => {
    if (state.left <= 0) {
      return undefined;
    }
    const timer = window.setTimeout(() => setState((s) => ({ ...s, left: s.left - 1 })), 1000);
    return () => window.clearTimeout(timer);
  }, [state.left]);
  return state.left;
};

// 서버 쿨다운(주행이 끝난 뒤 또는 cooldown 거절 뒤 cooldown_s초)이 끝날 때까지 남은 초. 기준 시각은 performance.now().
export const useCooldown = (endedAt: number, rejectAt: number, cooldownS: number): number => {
  const ms = cooldownS * 1000;
  const until = Math.max(endedAt > 0 ? endedAt + ms : 0, rejectAt > 0 ? rejectAt + ms : 0);
  const [now, setNow] = useState(() => performance.now());
  useEffect(() => {
    if (until <= 0) {
      return undefined;
    }
    let timer = 0;
    const tick = () => {
      const t = performance.now();
      setNow(t);
      if (t >= until) {
        window.clearInterval(timer);
      }
    };
    timer = window.setInterval(tick, 250);
    const first = window.setTimeout(tick, 0);
    return () => {
      window.clearInterval(timer);
      window.clearTimeout(first);
    };
  }, [until]);
  return Math.max(0, Math.ceil((until - now) / 1000));
};
