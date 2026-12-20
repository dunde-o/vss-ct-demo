import { applyOther, applyTickState, closeNotice } from './gatewayState';
import type { DriveView } from './gatewayState';
import { parseMessage, WS_URL } from './messages';

const FLUSH_MS = 100;
const RETRY_MS = [1000, 2000, 4000];

// 모아 둔 값을 100ms마다 한 번만 화면 상태로 넘긴다. tick(초당 10개)은 모으기만 하고, 나머지는 즉시 넘긴다.
export const createStore = (initial: DriveView, setView: (view: DriveView) => void) => {
  let acc = initial;
  let dirty = false;
  const flush = () => {
    dirty = false;
    setView({ ...acc });
  };
  const timer = window.setInterval(() => {
    if (dirty) {
      flush();
    }
  }, FLUSH_MS);
  return {
    get: () => acc,
    set: (next: DriveView, now: boolean) => {
      acc = next;
      if (now) {
        flush();
      } else {
        dirty = true;
      }
    },
    stop: () => window.clearInterval(timer),
  };
};

export type Store = ReturnType<typeof createStore>;

export interface Link { send: (payload: Record<string, unknown>) => void; dispose: () => void }

// 받은 메시지를 상태에 반영한다. welcome이면 true.
const ingest = (live: Store, event: MessageEvent): boolean => {
  const msg = parseMessage(event.data);
  if (msg?.t === 'tick') {
    live.set(applyTickState(live.get(), msg), false);
  } else if (msg) {
    live.set(applyOther(live.get(), msg, performance.now()), true);
  }
  return msg?.t === 'welcome';
};

// 연결이 끊긴 뒤 상태. 다시 시도할 차례(1·2·4초)면 새 시도 번호를, 아니면 null을 돌려준다.
const afterClose = (live: Store, code: number, attempt: number): number | null => {
  const now = live.get();
  // 운전 중에 끊기면 서버가 그 자리에서 주행을 끝낸다. 쿨다운 기준 시각을 지금으로 잡는다.
  if (now.driving && now.role === 'driver') {
    live.set({
      ...now, driving: false, started: false, endedAt: performance.now(),
    }, true);
  }
  const notice = closeNotice(code);
  if (notice) {
    live.set({ ...live.get(), link: 'closed', notice }, true);
    return null;
  }
  if (attempt < RETRY_MS.length) {
    live.set({ ...live.get(), link: 'connecting', attempt: attempt + 1 }, true);
    return attempt + 1;
  }
  live.set({ ...live.get(), link: 'closed' }, true);
  return null;
};

// 소켓 하나의 수명: 연결, 메시지 반영, 예기치 않은 끊김의 재시도. 폐기된 연결의 늦은 콜백은 모두 버린다.
export const openLink = (token: string, live: Store): Link => {
  let socket: WebSocket | null = null;
  let attempt = 0;
  let retryTimer = 0;
  let disposed = false;

  const connect = () => {
    live.set({ ...live.get(), link: 'connecting', attempt }, true);
    const ws = new WebSocket(WS_URL, ['vss-ct.v1', token]);
    socket = ws;
    const alive = () => !disposed && socket === ws;
    ws.onopen = () => {
      if (alive()) {
        live.set({
          ...live.get(), link: 'open', everOpen: true, notice: '', role: null, reject: null,
        }, true);
      }
    };
    ws.onmessage = (event) => {
      if (alive() && ingest(live, event)) {
        attempt = 0;
      }
    };
    ws.onclose = (event) => {
      const next = alive() ? afterClose(live, event.code, attempt) : null;
      if (next !== null) {
        attempt = next;
        retryTimer = window.setTimeout(connect, RETRY_MS[next - 1]);
      }
    };
  };
  // 개발 모드 StrictMode는 효과를 켰다 끄고 다시 켠다. 바로 붙으면 첫 연결이 운전석을 잡았다 놓아 10초간 구경꾼이 되므로 한 틱 미룬다.
  retryTimer = window.setTimeout(connect, 0);

  return {
    send: (payload) => {
      if (socket?.readyState === WebSocket.OPEN) {
        socket.send(JSON.stringify(payload));
      }
    },
    dispose: () => {
      disposed = true;
      window.clearTimeout(retryTimer);
      if (socket) {
        socket.onopen = null;
        socket.onmessage = null;
        socket.onclose = null;
        socket.close();
      }
      socket = null;
    },
  };
};
