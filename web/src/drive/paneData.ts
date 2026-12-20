import { ID_HEX, CAN_IDS, SIG } from './run';
import type { Run } from './run';
import { f2, fmtValue } from './format';
import { canRates, vssRate } from './rates';

// 실시간 창 3개가 그릴 값을 run에서 뽑는다. 줄 수는 보이는 만큼만 들고 있는다.
const DET_KEEP = 200;
const SHELF_HOLD_S = 3;

interface CanStatRow {
  id: string;
  hz: number;
  cut: boolean;
  bytes: { key: number; hex: string; changed: boolean }[];
  recv: number;
  dropped: number;
  changed: number;
}
interface Bytes { key: number; hex: string; changed: boolean }
interface CanChange { key: string; t: string; id: string; bytes: Bytes[]; same: number }
export interface FlowRow {
  key: string; kind: 'frame' | 'fold' | 'shelf'; t?: string; id?: string; bytes?: string; text: string;
}
export interface Totals { recv: number; changed: number }
export interface CanData {
  stats: CanStatRow[];
  changes: CanChange[];
  lines: FlowRow[];
  shelf: FlowRow[];
  seq: number;
  totals: Totals;
}

// rows: 창 안에 들어가는 줄 수, flowOnly: '시간순' 보기(원본 흐름), all: 멈춤 중(보관한 줄 전부).
export interface PaneOpts { rows: number; flowOnly: boolean; all: boolean; cacheKey?: number }

const hexPairs = (hex: string): string[] => hex.match(/../g) ?? [];

const diffBytes = (hex: string, prev: string | undefined): Bytes[] => {
  const before = hexPairs(prev ?? hex);
  return hexPairs(hex).map((b, i) => ({ key: i, hex: b, changed: b !== before[i] }));
};

const statRow = (run: Run, id: number): CanStatRow => {
  const stat = run.can[id];
  const rate = canRates(run).find((r) => r.id === id) ?? { id, passed: 0, dropped: 0 };
  const count = run.canLog.count(id);
  return {
    id: ID_HEX[id] ?? '',
    hz: rate.passed,
    cut: rate.dropped > 0,
    bytes: diffBytes(stat?.last || '0000000000000000', stat?.prev),
    recv: count.recv,
    dropped: count.dropped,
    changed: count.changed,
  };
};

// 여유가 0 이하면 빈 배열(slice(-0)은 전체를 돌려주므로 따로 막는다).
const tail = <T>(rows: T[], room: number): T[] => (room <= 0 ? [] : rows.slice(-room));

const canShelf = (run: Run): FlowRow[] => CAN_IDS.flatMap((id) => {
  const s = run.shelf[id];
  if (!s || s.n === 0 || run.sim - s.last > SHELF_HOLD_S) {
    return [];
  }
  return [{
    key: `shelf-${id}`, kind: 'shelf' as const, t: s.t0.toFixed(3), id: ID_HEX[id], text: `폐기 ×${s.n}`,
  }];
});

// 통계 한 종류는 두 줄(ID·주기·마지막 데이터 / 받은·폐기·변경 수)을 차지한다.
const STAT_LINES = 2;

export const buildCan = (run: Run, o: PaneOpts): CanData => {
  const shelf = canShelf(run);
  const stats = o.flowOnly ? [] : CAN_IDS.map((id) => statRow(run, id));
  const totals = { recv: run.canLog.total('recv'), changed: run.canLog.total('changed') };
  if (o.flowOnly) {
    const room = o.all ? run.flow.length : Math.max(0, o.rows - shelf.length);
    const lines: FlowRow[] = tail(run.flow, room).map((line) => (line.kind === 'fold'
      ? { key: `f${line.seq}`, kind: 'fold' as const, text: `생략 ${line.n}` }
      : {
        key: `c${line.seq}`,
        kind: 'frame' as const,
        t: line.t.toFixed(3),
        id: ID_HEX[line.id],
        bytes: hexPairs(line.hex).join(' '),
        text: '송신',
      }));
    return {
      stats, changes: [], lines, shelf, seq: run.seq, totals,
    };
  }
  const room = o.all ? run.canLog.lines.length : Math.max(0, o.rows - stats.length * STAT_LINES - shelf.length);
  const changes = tail(run.canLog.lines, room).map((line): CanChange => ({
    key: `m${line.seq}`,
    t: line.t.toFixed(3),
    id: ID_HEX[line.key] ?? '',
    bytes: diffBytes(line.value, line.prev),
    same: line.same,
  }));
  return {
    stats, changes, lines: [], shelf, seq: run.canLog.n, totals,
  };
};

interface VssStat { name: string; value: string; changed: boolean; rate: number; recv: number; changedN: number }
interface VssLine { key: string; t: string; name: string; value: string; changed: boolean }
interface VssChange { key: string; t: string; name: string; value: string; same: number }
export interface VssData {
  stats: VssStat[];
  changes: VssChange[];
  lines: VssLine[];
  shelf: { key: string; t: string; text: string }[];
  seq: number;
  totals: Totals;
}

const badShelf = (run: Run) => {
  const recent = run.bad.filter((b) => run.sim - b[0] < SHELF_HOLD_S);
  const shelf = recent.slice(0, 2).map((b) => ({
    key: `b${b[0]}-${b[2].length}-${b[2].slice(0, 8)}`,
    t: f2(b[0]),
    text: b[2].slice(0, 120),
  }));
  if (recent.length > 2) {
    shelf.push({ key: 'bmore', t: '', text: `외 형식 오류 메시지 ${recent.length - 2}개` });
  }
  return { shelf, shown: Math.min(3, recent.length) };
};

export const buildVss = (run: Run, o: PaneOpts): VssData => {
  const { shelf, shown } = badShelf(run);
  const totals = { recv: run.vssLog.total('recv'), changed: run.vssLog.total('changed') };
  const stats = o.flowOnly ? [] : SIG.map((name, pi): VssStat => {
    const last = run.last[pi];
    const count = run.vssLog.count(pi);
    return {
      name,
      value: last ? fmtValue(pi, last[2]) : '--',
      changed: last?.[3] === 'x',
      rate: vssRate(run, pi),
      recv: count.recv,
      changedN: count.changed,
    };
  });
  if (o.flowOnly) {
    const room = o.all ? run.vssFlow.length : Math.max(0, o.rows - shown);
    const lines = tail(run.vssFlow, room).map((row) => ({
      key: `${row[0]}-${row[1]}-${row[3]}`,
      t: f2(row[0]),
      name: SIG[row[1]] ?? `경로 ${row[1]}`,
      value: fmtValue(row[1], row[2]),
      changed: row[3] === 'x',
    }));
    return {
      stats, changes: [], lines, shelf, seq: run.vssN, totals,
    };
  }
  const room = o.all ? run.vssLog.lines.length : Math.max(0, o.rows - stats.length * STAT_LINES - shown);
  const changes = tail(run.vssLog.lines, room).map((line): VssChange => ({
    key: `v${line.seq}`,
    t: f2(line.t),
    name: SIG[line.key] ?? `경로 ${line.key}`,
    value: fmtValue(line.key, line.value),
    same: line.same,
  }));
  return {
    stats, changes, lines: [], shelf, seq: run.vssLog.n, totals,
  };
};

interface DetRow { key: string; t: string; k: string; msg: string }
export interface DetData {
  rows: DetRow[];
  seq: number;
  count: { range: number; interval: number; format: number };
}

const KO = { range: '범위', interval: '간격', format: '형식' };

export const buildDet = (run: Run, o: PaneOpts): DetData => {
  const count = { range: 0, interval: 0, format: 0 };
  const rows = [...run.events].sort((a, b) => a.t - b.t).map((e): DetRow => {
    count[e.k] += e.n;
    const span = e.t1 > e.t && e.k !== 'interval' ? `${f2(e.t)}~${f2(e.t1)}초` : `${f2(e.t)}초`;
    let msg = `${e.sig} 0.3초 초과 수신 없음`;
    if (e.k === 'range') {
      msg = e.n > 1 ? `${e.sig} ×${e.n}` : `${e.sig} 범위 이탈 값`;
    } else if (e.k === 'format') {
      msg = `${e.sig} 형식 오류 메시지 ×${e.n}`;
    }
    return {
      key: `${e.k}-${e.sig}-${e.t}`, t: span, k: KO[e.k], msg,
    };
  });
  const room = o.all ? DET_KEEP : o.rows;
  // seq: 지금까지 센 사건 수. 일시정지 중 새 줄 수는 이 값이 늘어난 만큼이다.
  return { rows: tail(rows, room), count, seq: count.range + count.interval + count.format };
};
