import type {
  CheckResult, GearName, Injected, Limits, Seat, ServerMessage,
} from './messages';
import type { Run } from './run';
import { createRun } from './run';

type Link = 'connecting' | 'open' | 'closed';

export interface ReportData {
  id: string;
  checks: CheckResult[];
  expected: Record<string, string> | undefined;
  gate: string;
  injected: Injected | null;
}

export interface DriveView {
  link: Link;
  attempt: number;
  everOpen: boolean;
  notice: string;
  role: 'driver' | 'viewer' | null;
  ready: boolean | null;
  seat: Seat | null;
  holdS: number;
  seatN: number;
  limits: Limits;
  driving: boolean;
  started: boolean;
  sessionId: string;
  seed: number | null;
  ended: string;
  endedAt: number;
  report: ReportData | null;
  reject: { why: string; n: number; at: number; from?: GearName; to?: GearName } | null;
  lagN: number;
  reportedId: string;
  endedId: string;
  midJoin: boolean;
  run: Run;
}

export const makeEmpty = (): DriveView => ({
  link: 'connecting',
  attempt: 0,
  everOpen: false,
  notice: '',
  role: null,
  ready: null,
  seat: null,
  holdS: 0,
  seatN: 0,
  limits: { max_s: 300, cooldown_s: 5 },
  driving: false,
  started: false,
  sessionId: '',
  seed: null,
  ended: '',
  endedAt: 0,
  report: null,
  reject: null,
  lagN: 0,
  reportedId: '',
  endedId: '',
  midJoin: false,
  run: createRun(),
});

// 주행에 속한 모든 값을 비운다(새 연결의 welcome, 새 주행의 started, 결과지를 닫을 때).
export const clearDrive = (acc: DriveView): DriveView => ({
  ...acc,
  run: createRun(),
  driving: false,
  started: false,
  sessionId: '',
  seed: null,
  ended: '',
  endedAt: 0,
  report: null,
  reject: null,
  lagN: 0,
  midJoin: false,
});

type Msg<T extends ServerMessage['t']> = Extract<ServerMessage, { t: T }>;

// 새 연결: 주행 기록을 비운다. 닫은 주행 번호와 쿨다운 기준 시각(endedAt)은 남긴다.
const applyWelcome = (acc: DriveView, msg: Msg<'welcome'>): DriveView => ({
  ...clearDrive(acc),
  endedAt: acc.endedAt,
  reportedId: '',
  endedId: '',
  role: msg.role,
  ready: msg.ready,
  attempt: 0,
  seat: msg.seat ?? (msg.busy ? 'taken' : 'free'),
  holdS: msg.hold_s ?? 0,
  seatN: acc.seatN + 1,
  limits: msg.limits ?? acc.limits,
});

const isClosedId = (acc: DriveView, id: string): boolean => id === acc.reportedId || id === acc.endedId;

// 중간에 들어온 구경꾼(주행 번호를 모른 채 tick을 받는 중)만 처음 받는 번호를 따른다.
const mayAdopt = (acc: DriveView, id: string): boolean => acc.sessionId === '' && acc.midJoin
  && acc.role === 'viewer' && !isClosedId(acc, id);

const applySession = (acc: DriveView, msg: Msg<'session'>, now: number): DriveView => {
  const { id } = msg;
  if (!id) {
    return acc;
  }
  if (msg.state === 'started') {
    return isClosedId(acc, id) ? acc : {
      ...clearDrive(acc), driving: true, started: true, sessionId: id, seed: msg.seed ?? null,
    };
  }
  if (id !== acc.sessionId && !mayAdopt(acc, id)) {
    return acc;
  }
  // 한 주행의 끝내기 처리는 한 번만(report가 먼저 와서 이미 닫았어도 종료 사유만 채운다).
  if (acc.endedId === id) {
    return acc;
  }
  return {
    ...acc,
    driving: false,
    started: false,
    ended: msg.reason ?? 'unknown',
    endedAt: acc.endedAt || now,
    sessionId: id,
    endedId: id,
  };
};

// 다른 주행·이미 받은 결과는 버린다. 받으면 그 즉시 주행을 닫아 조작이 멈춘다.
const applyReport = (acc: DriveView, msg: Msg<'report'>, now: number): DriveView => {
  if (acc.reportedId === msg.id || (acc.sessionId !== msg.id && !mayAdopt(acc, msg.id))) {
    return acc;
  }
  return {
    ...acc,
    sessionId: msg.id,
    reportedId: msg.id,
    driving: false,
    started: false,
    endedAt: acc.endedAt || now,
    report: {
      id: msg.id, checks: msg.checks, expected: msg.expected, gate: msg.gate, injected: msg.injected ?? null,
    },
  };
};

export const applyOther = (acc: DriveView, msg: ServerMessage, now: number): DriveView => {
  switch (msg.t) {
    case 'welcome':
      return applyWelcome(acc, msg);
    case 'seat':
      return {
        ...acc, seat: msg.state, holdS: msg.hold_s ?? 0, seatN: acc.seatN + 1,
      };
    case 'session':
      return applySession(acc, msg, now);
    case 'report':
      return applyReport(acc, msg, now);
    case 'reject':
      return {
        ...acc,
        reject: {
          why: msg.why, n: (acc.reject?.n ?? 0) + 1, at: now, from: msg.from, to: msg.to,
        },
      };
    default:
      return acc;
  }
};

export const applyTickState = (acc: DriveView, msg: Msg<'tick'>): DriveView => {
  if (acc.ended || acc.report) {
    return acc;
  }
  const mid = acc.run.ticks === 0 && !acc.started && acc.sessionId === '';
  acc.run.applyTick(msg, performance.now());
  return {
    ...acc, driving: true, midJoin: acc.midJoin || mid, lagN: acc.lagN + (msg.lag ? 1 : 0),
  };
};

export const closeNotice = (code: number): string => {
  if (code === 1008) {
    return '규칙 위반으로 연결 종료';
  }
  return code === 1013 ? '접속 인원 초과' : '';
};
