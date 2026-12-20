import type { Ctx, LaneDef } from './paintBase';
import { lastLE, outOf } from './run';

const toNum = (v: number | string | boolean): number => {
  if (typeof v === 'boolean') {
    return v ? 1 : 0;
  }
  return typeof v === 'string' ? 1 : v;
};

const hatch = (cx: Ctx, xa: number, xb: number, y: number, h: number) => {
  const { g } = cx;
  g.save();
  g.beginPath();
  g.rect(xa, y + 1, xb - xa, h - 2);
  g.clip();
  g.fillStyle = 'rgba(194,65,12,0.08)';
  g.fillRect(xa, y, xb - xa, h);
  g.strokeStyle = 'rgba(194,65,12,0.55)';
  g.lineWidth = 1;
  for (let x = xa - h; x < xb + h; x += 6) {
    g.beginPath();
    g.moveTo(x, y + h);
    g.lineTo(x + h, y);
    g.stroke();
  }
  g.restore();
};

const diamond = (cx: Ctx, x: number, y: number) => {
  const { g } = cx;
  g.fillStyle = cx.c.fault;
  g.beginPath();
  g.moveTo(x, y - 4);
  g.lineTo(x + 4, y);
  g.lineTo(x, y + 4);
  g.lineTo(x - 4, y);
  g.fill();
};

const drawLine = (cx: Ctx, def: LaneDef, ln: { y: number; h: number }) => {
  const { g, run, o } = cx;
  const rows = run.series[def.pi] ?? [];
  const i0 = Math.max(0, lastLE(rows, o.from, (r) => r[0]));
  const i1 = lastLE(rows, o.now, (r) => r[0]);
  const clamp = (v: number) => Math.max(def.lo, Math.min(def.hi, v));
  const Y = (v: number) => ln.y + 4 + (1 - (clamp(v) - def.lo) / (def.hi - def.lo)) * (ln.h - 8);
  g.strokeStyle = cx.c.ink;
  g.lineWidth = 1.5;
  g.beginPath();
  let pen = false;
  let prev = -1;
  rows.slice(i0, i1 + 1).forEach((row) => {
    const n = toNum(row[2]);
    if (prev >= 0 && row[0] - prev > 0.3) {
      pen = false;
    }
    [prev] = row;
    if (outOf(def.pi, n)) {
      pen = false;
      return;
    }
    if (pen) {
      g.lineTo(cx.X(row[0]), Y(n));
    } else {
      g.moveTo(cx.X(row[0]), Y(n));
    }
    pen = true;
  });
  g.stroke();
};

const drawMarks = (cx: Ctx, def: LaneDef, ln: { y: number; h: number }) => {
  const { g, run, o } = cx;
  if (def.pi === 0 || def.pi === 2) {
    (run.series[def.pi] ?? []).forEach((row) => {
      if (outOf(def.pi, row[2]) && row[0] >= o.from && row[0] <= o.now) {
        const x = cx.X(row[0]);
        g.fillStyle = cx.c.fault;
        g.beginPath();
        g.moveTo(x - 4, ln.y + 1);
        g.lineTo(x + 4, ln.y + 1);
        g.lineTo(x, ln.y + 8);
        g.fill();
      }
    });
  }
  run.gaps.filter((gap) => gap.pi === def.pi).forEach((gap) => {
    const b = Math.min(gap.to ?? o.now, o.now);
    if (b - gap.from > 0.3 && b >= o.from) {
      hatch(cx, Math.max(0, cx.X(gap.from)), Math.min(cx.plotW, cx.X(b)), ln.y, ln.h);
    }
  });
  if (def.pi === 0) {
    const seen = new Set<number>();
    run.badMarks.forEach((t) => {
      const x = Math.round(cx.X(t));
      if (t >= o.from && t <= o.now && !seen.has(x)) {
        seen.add(x);
        diamond(cx, x, ln.y + ln.h - 6);
      }
    });
  }
};

const drawLane = (cx: Ctx, def: LaneDef) => {
  const { g, c, o } = cx;
  const { [def.key]: ln } = cx.lanes;
  if (!ln) {
    return;
  }
  g.strokeStyle = c.line;
  g.lineWidth = 1;
  g.beginPath();
  g.moveTo(0, ln.y + ln.h - 0.5);
  g.lineTo(cx.W, ln.y + ln.h - 0.5);
  g.stroke();
  g.fillStyle = c.ink3;
  g.font = `12px ${c.mono}`;
  g.fillText(def.label, 4, ln.y + 12);
  if (def.lo < 0) {
    const y0 = ln.y + 4 + (1 - (0 - def.lo) / (def.hi - def.lo)) * (ln.h - 8);
    g.beginPath();
    g.moveTo(0, y0);
    g.lineTo(cx.plotW, y0);
    g.stroke();
  }
  if (!o.blank) {
    drawLine(cx, def, ln);
    drawMarks(cx, def, ln);
  }
};

export default drawLane;
