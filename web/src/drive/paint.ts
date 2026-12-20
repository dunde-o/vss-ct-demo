import type { Palette } from './palette';
import {
  FIXED_H, LANES, LANE_DEF, MIN_PLOT_H, PEN_W,
} from './paintBase';
import type { Ctx, PaintOptions } from './paintBase';
import {
  drawAxis, drawPen, drawRail, drawRailLabels,
} from './paintFrame';
import drawLane from './paintLane';
import type { Run } from './run';

export type { PaintOptions } from './paintBase';

export const paint = (canvas: HTMLCanvasElement, run: Run, c: Palette, o: PaintOptions) => {
  const dpr = window.devicePixelRatio || 1;
  const W = canvas.clientWidth;
  const H = canvas.clientHeight;
  if (!W || !H) {
    return;
  }
  if (canvas.width !== Math.round(W * dpr) || canvas.height !== Math.round(H * dpr)) {
    canvas.setAttribute('width', String(Math.round(W * dpr)));
    canvas.setAttribute('height', String(Math.round(H * dpr)));
  }
  const g = canvas.getContext('2d');
  if (!g) {
    return;
  }
  g.setTransform(dpr, 0, 0, dpr, 0, 0);
  g.fillStyle = c.plot;
  g.fillRect(0, 0, W, H);
  const plotW = o.pen ? W - PEN_W : W;
  const lanes: Ctx['lanes'] = {};
  // 속도·전력 칸은 캔버스 높이에 맞춰 늘고 줄며, 나머지 칸은 고정 높이다.
  const flex = Math.max(MIN_PLOT_H, (H - FIXED_H) / 2);
  let y = 0;
  LANES.forEach(([key, fixed]) => {
    const h = key === 'speed' || key === 'power' ? flex : fixed;
    lanes[key] = { y, h };
    y += h;
  });
  const span = Math.max(0.001, o.to - o.from);
  const cx: Ctx = {
    g, c, run, o, W, plotW, lanes, X: (t) => ((t - o.from) / span) * plotW,
  };
  drawRail(cx);
  LANE_DEF.forEach((def) => drawLane(cx, def));
  drawAxis(cx);
  drawPen(cx);
  drawRailLabels(cx);
};
