import {
  useCallback, useEffect, useRef, useState,
} from 'react';
import { clearDrive, makeEmpty } from './gatewayState';
import type { DriveView } from './gatewayState';
import { createStore, openLink } from './link';
import type { Link, Store } from './link';

export type { DriveView, ReportData } from './gatewayState';

export const useGateway = (token: string) => {
  const [view, setView] = useState<DriveView>(makeEmpty);
  const link = useRef<Link | null>(null);
  const store = useRef<Store | null>(null);
  const endedAt = useRef(0);
  const [round, setRound] = useState(0);

  useEffect(() => {
    const live = createStore({ ...makeEmpty(), endedAt: endedAt.current }, setView);
    store.current = live;
    const opened = openLink(token, live);
    link.current = opened;
    return () => {
      const last = live.get();
      endedAt.current = last.driving ? performance.now() : last.endedAt;
      opened.dispose();
      live.stop();
      link.current = null;
      store.current = null;
    };
  }, [token, round]);

  const send = useCallback((payload: Record<string, unknown>) => link.current?.send(payload), []);
  const reconnect = useCallback(() => setRound((n) => n + 1), []);

  // 결과지를 닫고 준비 화면으로: 이전 주행 기록만 비우고 연결은 그대로 둔다. 쿨다운 기준(끝난 시각)은 남긴다.
  const rearm = useCallback(() => {
    const live = store.current;
    if (live) {
      live.set({ ...clearDrive(live.get()), endedAt: live.get().endedAt }, true);
    }
  }, []);

  return {
    view, send, reconnect, rearm,
  };
};
