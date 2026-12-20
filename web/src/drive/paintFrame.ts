import type { Ctx } from './paintBase';
import { OUT_SPEED, OUT_SPEED_LO } from './paintBase';

const LABEL_ROWS = [0, 1, 2];

interface Span { xa: number; xb: number; label: string }

const railSpans = (cx: Ctx): Span[] => {
  const { o } = cx;
  return o.rail.flatMap((seg) => {
    const to = Math.min(seg.to ?? o.now, o.now);
    const xa = Math.max(0, cx.X(seg.from));
    const xb = Math.min(cx.plotW, cx.X(to));
    return to < o.from || xb < 0 ? [] : [{ xa, xb, label: seg.label }];
  });
};

// 띠(색 막대)만 먼저 그린다. 라벨은 차트를 모두 그린 뒤 drawRailLabels가 맨 위에 그린다.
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
  g.fillStyle = c.fault;
  railSpans(cx).forEach(({ xa, xb }) => g.fillRect(xa, rail.y, Math.max(3, xb - xa), rail.h));
};

interface Tag { a: number; w: number; row: number; text: string }

export const drawRailLabels = (cx: Ctx) => {
  const { g, c, o } = cx;
  const { rail } = cx.lanes;
  if (!rail || o.blank || o.noRail) {
    return;
  }
  // 라벨 자리가 겹치면 아래 줄에 둔다. 3줄이 모두 차면 못 그린 수를 마지막 줄 끝에 '+N'으로 합친다.
  const tags: Tag[] = [];
  const free = (a: number, b: number, row: number) => tags.every(
    (p) => p.row !== row || b + 4 <= p.a || a >= p.a + p.w + 4,
  );
  g.font = `500 12px ${c.sans}`;
  let missed = 0;
  railSpans(cx).forEach(({ xb, label }) => {
    const w = g.measureText(label).width + 6;
    const a = Math.min(cx.plotW - w - 2, Math.max(2, xb + 4));
    const row = LABEL_ROWS.find((r) => free(a, a + w, r));
    if (row === undefined) {
      missed += 1;
    } else {
      tags.push({
        a, w, row, text: label,
      });
    }
  });
  const lastRow = LABEL_ROWS[LABEL_ROWS.length - 1] ?? 0;
  const tail = tags.filter((t) => t.row === lastRow).sort((x, y) => x.a - y.a).pop();
  if (missed > 0 && tail) {
    // 마지막 줄의 마지막 라벨과 '+N'을 한 묶음으로 보고, 넘치면 묶음 전체를 왼쪽으로 옮긴다.
    const text = `+${missed}`;
    const w = g.measureText(text).width + 6;
    tail.a = Math.min(tail.a, cx.plotW - 2 - (tail.w + 4 + w));
    tags.push({
      a: tail.a + tail.w + 4, w, row: lastRow, text,
    });
  }
  tags.forEach(({
    a, w, row, text,
  }) => {
    const y = rail.y + rail.h + row * 18;
    g.fillStyle = c.fault;
    g.fillRect(a, y, w, 16);
    g.fillStyle = '#fff';
    g.fillText(text, a + 3, y + 12);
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
    const out = speed > OUT_SPEED || speed < OUT_SPEED_LO;
    const [lo, hi] = [-30, 200];
    const v = Math.max(lo, Math.min(hi, out && speed > OUT_SPEED ? hi : speed));
    g.fillStyle = out ? c.fault : c.ink;
    g.beginPath();
    g.arc(cx.plotW, ln.y + 4 + (1 - (v - lo) / (hi - lo)) * (ln.h - 8), 3, 0, Math.PI * 2);
    g.fill();
  }
};
