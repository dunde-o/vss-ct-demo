import ChangeLog from './changeLog';
import type {
  BadRow, CanRow, EvRow, ServerMessage, VssRow,
} from './messages';

// 한 번의 주행(또는 구경)에서 tick으로 받은 것을 쌓는 가변 기록. 화면은 읽기만 하고, 쌓는 것은 이 클래스의 메서드만 한다.
export const SIG = ['Speed', 'SpeedUnit', 'Power', 'CurrentGear', 'IsParkLockEngaged'];
export const CAN_IDS = [280, 614, 599];
export const ID_HEX: Record<number, string> = { 280: '118', 614: '266', 599: '257' };
export const SILENT_S = 0.3;
const FLOW_MAX = 2000;
const SERIES_MAX = 12000;
const BAD_MAX = 40;
const MARK_MAX = 2000;
const GROUP_S = 1;

type Ev = 'range' | 'interval' | 'format';
const EV_KIND: Record<string, Ev> = { range: 'range', format: 'format', silent: 'interval' };

interface CanStat { last: string; prev: string; hist: [number, string][] }
type FlowLine = { kind: 'frame'; seq: number; t: number; id: number; hex: string }
  | { kind: 'fold'; seq: number; n: number };
interface DropShelf { t0: number; n: number; last: number }
interface DetEvent { k: Ev; t: number; t1: number; n: number; sig: string }
export interface Seg { key: string; label: string; from: number; to: number | null }
interface Gap { pi: number; from: number; to: number | null }

// 신호별 허용 범위(server/expectations.json): Speed -40~300, Power -500~500.
export const outOf = (pi: number, v: unknown): boolean => {
  if (typeof v !== 'number') {
    return false;
  }
  if (pi === 0) {
    return v < -40 || v > 300;
  }
  return pi === 2 && Math.abs(v) > 500;
};

// 같은 종류·신호의 마지막 사건과 1초 안이면 묶고(간격은 묶지 않음), 아니면 새 줄로 더한다.
const addEvent = (list: DetEvent[], k: Ev, t: number, sig: string) => {
  let at = -1;
  list.forEach((e, i) => {
    if (e.k === k && e.sig === sig) {
      at = i;
    }
  });
  const prev = list[at];
  if (k !== 'interval' && prev && t - prev.t1 <= GROUP_S) {
    list.splice(at, 1, { ...prev, t1: t, n: prev.n + 1 });
    return;
  }
  list.push({
    k, t, t1: t, n: 1, sig,
  });
};

const sigIndex = (key: string): number => Math.max(0, SIG.findIndex((name) => key.endsWith(name)));

export class Run {
  sim = 0;

  at = 0;

  ticks = 0;

  seq = 0;

  canLog = new ChangeLog<string>();

  vssLog = new ChangeLog<VssRow[2]>();

  series: VssRow[][] = SIG.map(() => []);

  last: (VssRow | null)[] = SIG.map(() => null);

  can: Record<number, CanStat> = {};

  flow: FlowLine[] = [];

  shelf: Record<number, DropShelf> = {};

  vssFlow: VssRow[] = [];

  bad: BadRow[] = [];

  first = -1;

  localEv: DetEvent[] = [];

  serverEvList: DetEvent[] = [];

  out: Record<number, { t: number; v: number }> = {};

  floor = 0;

  vssN = 0;

  badMarks: number[] = [];

  gaps: Gap[] = [];

  rail: Seg[] = [];

  shots = { range: 0, format: 0 };

  serverEv = false;

  // 세션의 첫 tick에 ev 필드(빈 배열 포함)가 있으면 그 세션은 끝까지 서버 감지만, 없으면 화면이 직접 센 것만 쓴다.
  // 두 목록을 섞지 않으므로 같은 사건을 두 번 세지 않는다.
  get events(): DetEvent[] {
    return this.serverEv ? this.serverEvList : this.localEv;
  }

  private noteLocal(k: Ev, t: number, sig: string) {
    if (!this.serverEv) {
      addEvent(this.localEv, k, t, sig);
    }
  }

  private applyServerEvents(rows: EvRow[]) {
    rows.forEach(([t, check, pi]) => {
      const kind = EV_KIND[check];
      if (kind) {
        addEvent(this.serverEvList, kind, t, SIG[pi] ?? '');
      }
    });
  }

  private applyCan(rows: CanRow[]) {
    let fold = 0;
    rows.forEach(([t, id, hex, action]) => {
      const stat = this.can[id] ?? { last: '', prev: '', hist: [] };
      this.can[id] = stat;
      stat.hist.push([t, action]);
      while (stat.hist.length > 0 && (stat.hist[0]?.[0] ?? t) < t - 1) {
        stat.hist.shift();
      }
      if (action === 'd') {
        this.canLog.drop(id);
        const shelf = this.shelf[id] ?? { t0: t, n: 0, last: t };
        this.shelf[id] = { ...shelf, n: shelf.n + 1, last: t };
        return;
      }
      this.canLog.note(id, t, hex);
      // 직전 값과 같은 프레임은 prev를 건드리지 않아, 굵은 바이트가 마지막 변경에서 달라진 곳을 가리킨다.
      this.can[id] = hex === stat.last ? stat : { ...stat, prev: stat.last || hex, last: hex };
      if (action === 'i') {
        fold += 1;
      } else {
        this.seq += 1;
        this.flow.push({
          kind: 'frame', seq: this.seq, t, id, hex,
        });
      }
    });
    if (fold > 0) {
      this.seq += 1;
      this.flow.push({ kind: 'fold', seq: this.seq, n: fold });
    }
    this.flow = this.flow.slice(-FLOW_MAX);
  }

  private applyVss(rows: VssRow[]) {
    rows.forEach((row) => {
      const [t, pi, value] = row;
      const series = this.series[pi];
      if (!series) {
        return;
      }
      this.gaps = this.gaps.map((gap) => (gap.pi === pi && gap.to === null ? { ...gap, to: t } : gap));
      series.push(row);
      if (series.length > SERIES_MAX) {
        series.splice(0, SERIES_MAX / 6);
      }
      this.vssLog.note(pi, t, value);
      this.last[pi] = row;
      this.vssFlow.push(row);
      this.vssN += 1;
      if (typeof value === 'number' && outOf(pi, value)) {
        this.out[pi] = { t, v: value };
        this.noteLocal('range', t, SIG[pi] ?? '');
      }
    });
    this.vssFlow = this.vssFlow.slice(-FLOW_MAX);
  }

  private applyBad(rows: BadRow[]) {
    rows.forEach((row) => {
      this.bad.push(row);
      this.badMarks.push(row[0]);
      this.noteLocal('format', row[0], SIG[sigIndex(row[1])] ?? 'Speed');
    });
    this.bad = this.bad.slice(-BAD_MAX);
    this.badMarks = this.badMarks.slice(-MARK_MAX);
  }

  // 도착이 끊긴 신호를 모의 시각 0.3초 규칙으로 찾는다(차트 빗금 + 감지 줄). 서버가 ev를 주면 감지 줄은 서버 것을 쓴다.
  private trackGaps() {
    SIG.forEach((name, pi) => {
      const last = this.last[pi];
      const from = Math.max(last ? last[0] : this.first, this.floor);
      const open = this.gaps.some((gap) => gap.pi === pi && gap.to === null);
      if (from >= 0 && this.sim - from > SILENT_S && !open) {
        this.gaps.push({ pi, from, to: null });
        this.noteLocal('interval', from + SILENT_S, name);
      }
    });
  }

  applyTick(msg: Extract<ServerMessage, { t: 'tick' }>, now: number) {
    if (this.ticks === 0) {
      this.serverEv = msg.ev !== undefined;
    }
    if (this.serverEv && msg.ev) {
      this.applyServerEvents(msg.ev);
    }
    this.applyCan(msg.can);
    this.applyVss(msg.vss);
    this.applyBad(msg.bad);
    if (this.first < 0) {
      this.first = msg.sim;
    }
    this.sim = msg.sim;
    this.at = now;
    this.ticks += 1;
    // 화면이 늦어 묶음을 건너뛴 틱 이전의 빈 구간은 끊김으로 세지 않는다(그 틱부터 다시 잰다).
    if (msg.lag) {
      this.floor = msg.sim;
    }
    this.trackGaps();
  }

  // 넣은 결함(조작 쪽 사실). 결함 띠가 켜지고 꺼질 때 모의 시각과 함께 남긴다. 이름이 바뀌면(ID·확률 변경) 구간을 닫고 새로 연다.
  railToggle(key: string, label: string, on: boolean) {
    const open = this.rail.some((seg) => seg.key === key && seg.to === null);
    const renamed = this.rail.some((seg) => seg.key === key && seg.to === null && seg.label !== label);
    if (renamed) {
      this.rail = this.rail.map((seg) => (seg.key === key && seg.to === null ? { ...seg, to: this.sim } : seg));
    }
    if (on && (!open || renamed)) {
      this.rail.push({
        key, label, from: this.sim, to: null,
      });
    } else if (!on && open) {
      this.rail = this.rail.map((seg) => (seg.key === key && seg.to === null ? { ...seg, to: this.sim } : seg));
    }
  }

  railShot(kind: 'range' | 'format') {
    this.shots = { ...this.shots, [kind]: this.shots[kind] + 1 };
    this.rail.push({
      key: `shot-${kind}`,
      label: kind === 'range' ? '범위 이탈' : '형식',
      from: this.sim,
      to: this.sim + (kind === 'range' ? 1 : 0.2),
    });
  }
}

export const createRun = (): Run => new Run();

export const lastLE = <T>(rows: T[], t: number, at: (row: T) => number): number => {
  let lo = 0;
  let hi = rows.length - 1;
  let ans = -1;
  while (lo <= hi) {
    const mid = Math.floor((lo + hi) / 2);
    const row = rows[mid];
    if (row !== undefined && at(row) <= t) {
      ans = mid;
      lo = mid + 1;
    } else {
      hi = mid - 1;
    }
  }
  return ans;
};
