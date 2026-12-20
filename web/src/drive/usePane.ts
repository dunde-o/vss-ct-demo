import {
  useCallback, useEffect, useMemo, useState,
} from 'react';
import type { RefCallback } from 'react';
import type { PaneOpts } from './paneData';
import type { Run } from './run';

const ROW_H = 22;
const SLOW_MS = 500;
const DEFAULT_ROWS = 12;

export type PaneView = 'table' | 'flow';

// 움직임 줄이기면 창을 초당 2번만 갱신한다(null이면 평소대로).
const useSlowTick = (): number | null => {
  const [slow] = useState(() => typeof window !== 'undefined'
    && window.matchMedia('(prefers-reduced-motion: reduce)').matches);
  const [tick, setTick] = useState(0);
  useEffect(() => {
    if (!slow) {
      return undefined;
    }
    const timer = window.setInterval(() => setTick((n) => n + 1), SLOW_MS);
    return () => window.clearInterval(timer);
  }, [slow]);
  return slow ? tick : null;
};

// 창 본문에 들어가는 줄 수. 보이는 높이를 22px 줄 높이로 나눈다.
// 본문은 주행이 시작된 뒤에야 생기므로, 요소가 붙는 때(콜백 ref)에 측정과 관찰을 시작한다.
const useFitRows = (): [RefCallback<HTMLDivElement>, HTMLDivElement | null, number] => {
  const [el, setEl] = useState<HTMLDivElement | null>(null);
  const [rows, setRows] = useState(DEFAULT_ROWS);
  useEffect(() => {
    if (!el) {
      return undefined;
    }
    const measure = () => setRows(Math.max(1, Math.floor(el.clientHeight / ROW_H)));
    measure();
    const watch = new ResizeObserver(measure);
    watch.observe(el);
    return () => watch.disconnect();
  }, [el]);
  return [setEl, el, rows];
};

interface Frozen<T> { run: Run; data: T }

// 창 하나의 상태: 보기(표/흐름), 보이는 줄 수, 멈춤(멈춘 순간의 모습과 보관한 줄 전부, 새 줄 수).
export const usePane = <T extends { seq: number }>(
  build: (run: Run, o: PaneOpts) => T,
  run: Run,
  seqOf: (run: Run, view: PaneView) => number = () => 0,
) => {
  const [body, bodyEl, fit] = useFitRows();
  const [view, setViewState] = useState<PaneView>('table');
  const [frozen, setFrozen] = useState<Frozen<T> | null>(null);
  const slow = useSlowTick();
  if (frozen && frozen.run !== run) {
    setFrozen(null);
  }
  const flowOnly = view === 'flow';
  const cacheKey = slow ?? run.at;
  const live = useMemo(
    // cacheKey: 새 tick마다(움직임 줄이기면 0.5초마다) 다시 만들게 하는 키(데이터 생성 함수는 읽지 않는다).
    () => build(run, {
      rows: fit, flowOnly, all: false, cacheKey,
    }),
    [build, run, fit, flowOnly, cacheKey],
  );
  const toggle = useCallback(() => {
    setFrozen((prev) => (prev ? null : { run, data: build(run, { rows: fit, flowOnly, all: true }) }));
  }, [build, run, fit, flowOnly]);
  const data = frozen ? frozen.data : live;
  const fresh = frozen ? Math.max(0, seqOf(run, view) - frozen.data.seq) : 0;
  useEffect(() => {
    if (frozen && bodyEl) {
      bodyEl.scrollTo({ top: bodyEl.scrollHeight });
    }
  }, [frozen, bodyEl]);
  // 멈춘 동안에는 보관한 줄이 이미 정해져 있으므로 보기 전환을 막는다.
  const setView = useCallback((next: PaneView) => {
    if (!frozen) {
      setViewState(next);
    }
  }, [frozen]);
  return {
    body, data, paused: frozen !== null, view, setView, toggle, fresh,
  };
};
