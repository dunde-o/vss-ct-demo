// 같은 종류(CAN ID·VSS 신호)의 직전 값과 달라진 것만 기록하는 로그와, 종류별 누적 통계.
interface Count { recv: number; dropped: number; changed: number; same: number }
interface ChangeLine<V> { seq: number; t: number; key: number; value: V; prev: V | undefined; same: number }

const LOG_MAX = 2000;

export default class ChangeLog<V> {
  counts: Record<number, Count> = {};

  lines: ChangeLine<V>[] = [];

  // 지금까지 쌓인 변경 줄 수(일시정지 중 새 줄 수의 기준).
  n = 0;

  private lastValue: Record<number, V> = {};

  count(key: number): Count {
    const found = this.counts[key];
    if (found) {
      return found;
    }
    const fresh = {
      recv: 0, dropped: 0, changed: 0, same: 0,
    };
    this.counts[key] = fresh;
    return fresh;
  }

  // 폐기된 프레임: 받은 수와 폐기 수만 늘리고 값 비교에는 넣지 않는다.
  drop(key: number) {
    const c = this.count(key);
    c.recv += 1;
    c.dropped += 1;
  }

  // 값이 직전과 같으면 같은 값 수만 늘리고, 다르면(첫 값 포함) 변경 줄을 하나 쌓는다. 변경 수는 직전 값이 있을 때만 센다.
  note(key: number, t: number, value: V) {
    const c = this.count(key);
    c.recv += 1;
    const prev = this.lastValue[key];
    if (key in this.lastValue && prev === value) {
      c.same += 1;
      return;
    }
    if (key in this.lastValue) {
      c.changed += 1;
    }
    this.n += 1;
    this.lines.push({
      seq: this.n, t, key, value, prev, same: c.same,
    });
    c.same = 0;
    this.lastValue[key] = value;
    if (this.lines.length > LOG_MAX) {
      this.lines.splice(0, LOG_MAX / 4);
    }
  }

  total(field: 'recv' | 'changed'): number {
    return Object.values(this.counts).reduce((sum, c) => sum + c[field], 0);
  }
}
