import type { Ctx } from './paintBase';
import { OUT_SPEED } from './paintBase';

export const drawRail = (cx: Ctx) => {
  const { g, c, o } = cx;
  const { rail } = cx.lanes;
  if (!rail) {
    return;
  }
  g.fillStyle = '#EEF1F4';
  g.fillRect(0, rail.y, cx.W, rail.h);
  if (o.blank || o.noRail) {
    return;
  }
  const placed: [number, number][] = [];
  g.font = `500 12px ${c.sans}`;
  o.rail.forEach((seg) => {
    const to = Math.min(seg.to ?? o.now, o.now);
    const xa = Math.max(0, cx.X(seg.from));
    const xb = Math.min(cx.plotW, cx.X(to));
    if (to < o.from || xb < 0) {
      return;
    }
    g.fillStyle = c.fault;
    g.fillRect(xa, rail.y, Math.max(3, xb - xa), rail.h);
    const w = g.measureText(seg.label).width + 6;
    const a = Math.min(cx.plotW - w - 2, Math.max(2, xb + 4));
    if (placed.every(([pa, pb]) => a + w + 4 <= pa || a >= pb + 4)) {
      placed.push([a, a + w]);
      g.fillStyle = c.fault;
      g.fillRect(a, rail.y + rail.h, w, 16);
      g.fillStyle = '#fff';
      g.fillText(seg.label, a + 3, rail.y + rail.h + 12);
    }
  });
};

export const drawAxis = (cx: Ctx) => {
  const { g, c, o } = cx;
  const ax = cx.lanes.axis;
  if (!ax) {
    return;
  }
  g.fillStyle = c.ink3;
  g.font = `12px ${c.mono}`;
  g.strokeStyle = c.ink3;
  const step = o.pen ? 5 : Math.max(5, Math.round((o.to - o.from) / 12 / 5) * 5);
  const ticks: number[] = [];
  if (o.pen) {
    for (let t = o.now - step; t > o.from; t -= step) {
      ticks.push(t);
    }
  } else {
    for (let t = o.from; t <= o.to + 0.001; t += step) {
      ticks.push(t);
    }
  }
  ticks.forEach((t) => {
    const x = cx.X(t);
    g.beginPath();
    g.moveTo(x, ax.y);
    g.lineTo(x, ax.y + 4);
    g.stroke();
    const label = o.pen ? `${Math.round(t - o.now)}` : `${Math.round(t - o.from)}`;
    if (x > 8 && x < cx.plotW - 20) {
      g.fillText(label, x - 6, ax.y + 14);
    }
  });
  if (o.pen) {
    g.fillStyle = c.ink;
    g.font = `12px ${c.sans}`;
    g.fillText('현재', cx.W - 28, ax.y + 14);
  }
  if (o.blank) {
    return;
  }
  cx.run.events.forEach((e) => {
    if (e.t >= o.from && e.t <= o.now) {
      const x = cx.X(e.t);
      g.fillStyle = c.fault;
      g.beginPath();
      g.moveTo(x, ax.y);
      g.lineTo(x - 4, ax.y + 7);
      g.lineTo(x + 4, ax.y + 7);
      g.fill();
    }
  });
};

export const drawPen = (cx: Ctx) => {
  const {
    g, c, run, o,
  } = cx;
  if (!o.pen || o.blank) {
    return;
  }
  g.strokeStyle = c.ink;
  g.lineWidth = 1;
  g.beginPath();
  g.moveTo(cx.plotW + 0.5, 0);
  g.lineTo(cx.plotW + 0.5, cx.lanes.axis?.y ?? 0);
  g.stroke();
  const speed = run.last[0]?.[2];
  const ln = cx.lanes.speed;
  if (typeof speed === 'number' && ln) {
    const v = speed > OUT_SPEED ? 200 : speed;
    g.fillStyle = speed > OUT_SPEED ? c.fault : c.ink;
    g.beginPath();
    g.arc(cx.plotW, ln.y + 4 + (1 - v / 200) * (ln.h - 8), 3, 0, Math.PI * 2);
    g.fill();
  }
};
