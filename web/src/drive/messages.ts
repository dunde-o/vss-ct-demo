// gateway 계약(server/gateway): 메시지는 JSON 텍스트, 키 `t`가 종류.
export const PATH_NAMES = [
  'Vehicle.Speed',
  'Vehicle.Cabin.Infotainment.HMI.SpeedUnit',
  'Vehicle.Powertrain.ElectricMotor.Power',
  'Vehicle.Powertrain.Transmission.CurrentGear',
  'Vehicle.Powertrain.Transmission.IsParkLockEngaged',
];

export type CanRow = [number, number, string, string];
export type VssRow = [number, number, number | string | boolean, string];

export interface CheckResult { name: string; verdict: string; reason: string }

export type BadRow = [number, string, string];
export type EvRow = [number, string, number, string];

export interface Limits { max_s: number; cooldown_s: number }

export type Seat = 'free' | 'taken' | 'held';
const CHECK_NAMES = ['arrival', 'range', 'interval', 'format'];

export interface Injected {
  drop: { id: number; from: number; to: number; paths: string[] }[];
  range: number;
  // 속도 프레임 끊김과 겹쳐 999.0을 한 번도 싣지 못한 범위 이탈 주입 구간
  range_unsent: { from: number; to: number }[];
  format: number;
  missing: string[];
  noise: boolean;
}

export type ServerMessage = | {
  t: 'welcome'; role: 'driver' | 'viewer'; busy: boolean; ready: boolean; seat?: Seat; hold_s?: number; limits?: Limits;
}
  | { t: 'seat'; state: Seat; hold_s?: number }
  | { t: 'session'; state: 'started' | 'ended'; id?: string; seed?: number; reason?: string }
  | {
    t: 'tick'; sim: number; can: CanRow[]; vss: VssRow[]; bad: BadRow[]; ev?: EvRow[]; lag?: number;
  }
  | {
    t: 'report'; id: string; checks: CheckResult[]; expected?: Record<string, string>; gate: string; injected?: Injected;
  }
  | { t: 'reject'; why: string; from?: GearName; to?: GearName };

export type GearName = 'P' | 'R' | 'N' | 'D';
type Obj = Record<string, unknown>;

const isObj = (v: unknown): v is Obj => typeof v === 'object' && v !== null && !Array.isArray(v);
const isNum = (v: unknown): v is number => typeof v === 'number' && Number.isFinite(v);
const isStr = (v: unknown): v is string => typeof v === 'string';
const isGearName = (v: unknown): boolean => v === 'P' || v === 'R' || v === 'N' || v === 'D';
const isList = (v: unknown, row: (r: unknown) => boolean): boolean => Array.isArray(v) && v.every(row);
const isVerdict = (v: unknown): boolean => v === 'pass' || v === 'fail';
const isOfficial = (v: unknown): boolean => isVerdict(v) || v === 'na';
const isSeat = (v: unknown): boolean => v === 'free' || v === 'taken' || v === 'held';

const isCanRow = (r: unknown): boolean => Array.isArray(r) && r.length >= 4
  && isNum(r[0]) && isNum(r[1]) && isStr(r[2]) && isStr(r[3]);
const isVssRow = (r: unknown): boolean => Array.isArray(r) && r.length >= 4
  && isNum(r[0]) && isNum(r[1]) && ['number', 'string', 'boolean'].includes(typeof r[2]) && isStr(r[3]);
const isBadRow = (r: unknown): boolean => Array.isArray(r) && r.length >= 3
  && isNum(r[0]) && isStr(r[1]) && isStr(r[2]);
const isEvRow = (r: unknown): boolean => Array.isArray(r) && r.length >= 4
  && isNum(r[0]) && isStr(r[1]) && isNum(r[2]) && isStr(r[3]);
const isCheck = (r: unknown): boolean => isObj(r) && isStr(r.name) && isOfficial(r.verdict) && isStr(r.reason);
const isLimits = (v: unknown): boolean => isObj(v) && isNum(v.max_s) && v.max_s > 0
  && isNum(v.cooldown_s) && v.cooldown_s >= 0;

// 검사 4종이 이름 하나씩 정확히 있어야 한다.
const hasAllChecks = (checks: unknown): boolean => Array.isArray(checks) && checks.every(isCheck)
  && checks.length === CHECK_NAMES.length
  && CHECK_NAMES.every((name) => checks.some((c: Obj) => c.name === name));
const isExpected = (v: unknown): boolean => v === undefined
  || (isObj(v) && Object.values(v).every(isVerdict));

const VALID: Record<string, (m: Obj) => boolean> = {
  welcome: (m) => (m.role === 'driver' || m.role === 'viewer') && typeof m.busy === 'boolean'
    && typeof m.ready === 'boolean' && (m.seat === undefined || isSeat(m.seat))
    && (m.hold_s === undefined || isNum(m.hold_s)) && (m.limits === undefined || isLimits(m.limits)),
  seat: (m) => isSeat(m.state) && (m.hold_s === undefined || isNum(m.hold_s)),
  session: (m) => (m.state === 'started' || m.state === 'ended') && (m.id === undefined || isStr(m.id))
    && (m.seed === undefined || isNum(m.seed)) && (m.reason === undefined || isStr(m.reason)),
  tick: (m) => isNum(m.sim) && isList(m.can, isCanRow) && isList(m.vss, isVssRow)
    && isList(m.bad, isBadRow) && (m.ev === undefined || isList(m.ev, isEvRow))
    && (m.lag === undefined || isNum(m.lag)),
  report: (m) => isStr(m.id) && hasAllChecks(m.checks) && isVerdict(m.gate) && isExpected(m.expected)
    && (m.injected === undefined || isObj(m.injected)),
  // 변속 거부는 차량 실제 기어(from)와 거부된 기어(to, N 제외, from과 다름)가 없으면 무시한다.
  reject: (m) => isStr(m.why) && (m.why !== 'gear' || (isGearName(m.from) && isGearName(m.to) && m.to !== 'N' && m.from !== m.to)),
};

// 서버가 준 injected를 빠진 칸 없이 맞춘다(모양이 달라도 화면이 깨지지 않게).
const normInjected = (raw: Obj): Injected => {
  const list = (v: unknown): unknown[] => (Array.isArray(v) ? v : []);
  const spans = (v: unknown): { from: number; to: number }[] => list(v).flatMap(
    (e) => (isObj(e) && isNum(e.from) && isNum(e.to) ? [{ from: e.from, to: e.to }] : []),
  );
  const drops = list(raw.drop).flatMap(
    (e) => (isObj(e) && isNum(e.id) && isNum(e.from) && isNum(e.to)
      ? [{
        id: e.id, from: e.from, to: e.to, paths: Array.isArray(e.paths) ? e.paths.filter(isStr) : [],
      }] : []),
  );
  return {
    drop: drops,
    range: isNum(raw.range) ? raw.range : 0,
    range_unsent: spans(raw.range_unsent),
    format: isNum(raw.format) ? raw.format : 0,
    missing: Array.isArray(raw.missing) ? raw.missing.filter(isStr) : [],
    noise: raw.noise === true,
  };
};

// JSON이 아니거나, 모르는 종류이거나, 필드·행 형식이 틀리면 null(상태에 반영하지 않고 버린다).
export const parseMessage = (raw: unknown): ServerMessage | null => {
  if (!isStr(raw)) {
    return null;
  }
  try {
    const value: unknown = JSON.parse(raw);
    if (isObj(value) && isStr(value.t) && Object.hasOwn(VALID, value.t) && VALID[value.t]?.(value)) {
      if (value.t === 'report' && isObj(value.injected)) {
        return { ...value, injected: normInjected(value.injected) } as unknown as ServerMessage;
      }
      return value as unknown as ServerMessage;
    }
  } catch {
    // JSON이 아니면 무시한다.
  }
  return null;
};

const TOKEN_KEY = 'vss-ct-token';
export const WS_URL = process.env.NEXT_PUBLIC_GATEWAY_WS_URL ?? '';

// 토큰은 만료 시각(epoch 초)과 함께 sessionStorage에 둔다. 만료됐으면 null.
export interface Stored { token: string; expiresAt: number }

export const loadToken = (): Stored | null => {
  try {
    const value: unknown = JSON.parse(window.sessionStorage.getItem(TOKEN_KEY) ?? 'null');
    if (isObj(value) && isStr(value.token) && isNum(value.expiresAt) && value.expiresAt * 1000 > Date.now()) {
      return { token: value.token, expiresAt: value.expiresAt };
    }
  } catch {
    // 깨진 값은 없는 것으로 본다.
  }
  window.sessionStorage.removeItem(TOKEN_KEY);
  return null;
};

export const saveToken = (stored: Stored) => window.sessionStorage.setItem(TOKEN_KEY, JSON.stringify(stored));
export const clearToken = () => window.sessionStorage.removeItem(TOKEN_KEY);
