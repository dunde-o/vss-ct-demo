import { useEffect, useRef } from 'react';
import { readPalette } from './palette';
import { paint } from './paint';
import type { PaintOptions } from './paint';
import type { Run, Seg } from './run';

interface Props {
  run: Run; kind: 'live' | 'result'; blank?: boolean; noRail?: boolean; span?: number; rail?: Seg[];
}

const LIVE_SPAN_S = 30;
const SLICE_S = 0.12;
const RESULT_RAIL: Seg[] = [];
const MIN_GAP_MS = 50;

const frameOptions = (p: Required<Omit<Props, 'kind'>> & { kind: Props['kind'] }, now: number): PaintOptions => {
  const { run } = p;
  if (p.kind === 'result') {
    return {
      from: 0, to: p.span, pen: false, blank: p.blank, noRail: p.noRail, now: p.span, rail: p.rail,
    };
  }
  const t = run.at > 0 ? run.sim + Math.min(SLICE_S, Math.max(0, (now - run.at) / 1000)) : run.sim;
  return {
    from: t - LIVE_SPAN_S, to: t, pen: true, blank: p.blank, noRail: p.noRail, now: t, rail: run.rail,
  };
};

// 그림이 바뀔 이유가 없으면 다시 그리지 않는 키: tick 사이 보간 위치, 결함 띠·감지 개수.
const drawKey = (run: Run, now: number): string => {
  const slice = Math.min(SLICE_S, Math.max(0, (now - run.at) / 1000));
  return `${run.at}|${slice.toFixed(3)}|${run.rail.length}|${run.events.length}|${run.gaps.length}|${run.shots.range}|${run.shots.format}`;
};

// 스트립 차트(실시간) 또는 신호 기록(결과지). 실시간은 tick 사이를 선형 보간해 종이가 흐르게 하고, 멈춘 동안은 그리지 않는다.
// 움직임 줄이기면 0.5초마다 그린다.
const Chart = ({
  run, kind, blank = false, noRail = false, span = 60, rail = RESULT_RAIL,
}: Props) => {
  const ref = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const canvas = ref.current;
    if (!canvas) {
      return undefined;
    }
    const palette = readPalette();
    const params = {
      run, kind, blank, noRail, span, rail,
    };
    const draw = () => paint(canvas, run, palette, frameOptions(params, performance.now()));
    draw();
    const resize = new ResizeObserver(draw);
    resize.observe(canvas);
    if (kind === 'result') {
      return () => resize.disconnect();
    }
    let lastKey = '';
    let lastAt = 0;
    const drawIfChanged = (minGap: number) => {
      const now = performance.now();
      const key = drawKey(run, now);
      if (key !== lastKey && now - lastAt >= minGap) {
        lastKey = key;
        lastAt = now;
        draw();
      }
    };
    if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
      const timer = window.setInterval(() => drawIfChanged(0), 500);
      return () => {
        window.clearInterval(timer);
        resize.disconnect();
      };
    }
    let raf = 0;
    const loop = () => {
      drawIfChanged(MIN_GAP_MS);
      raf = window.requestAnimationFrame(loop);
    };
    raf = window.requestAnimationFrame(loop);
    return () => {
      window.cancelAnimationFrame(raf);
      resize.disconnect();
    };
  }, [run, kind, blank, noRail, span, rail]);
  return <canvas ref={ref} />;
};

export default Chart;
