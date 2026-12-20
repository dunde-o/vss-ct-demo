import { useCallback, useLayoutEffect } from 'react';
import DriveScreen from './DriveScreen';
import { useHotkeys } from './Controls';
import { useCooldown, useCountdown, useFlash } from './hooks';
import { derivePhase } from './phase';
import type { Phase } from './phase';
import panelOf from './panelOf';
import Report from './Report';
import { useControls } from './useControls';
import { useGateway } from './useGateway';
import type { DriveView } from './useGateway';

interface Props { token: string; onExpired: () => void; onLeave: () => void }

const GEAR_NOTE_MS = 1500;

type Send = (payload: Record<string, unknown>) => void;

const useActions = (view: DriveView, send: Send, rearm: () => void, onLeave: () => void) => {
  const handleStart = useCallback((missing: string) => {
    send({ t: 'start', ...(missing ? { missing: [missing] } : {}) });
  }, [send]);
  const handleEnd = useCallback(() => send({ t: 'end' }), [send]);
  // 운전자가 나가면 서버가 운전석을 곧바로 비우도록 알린 뒤 닫는다.
  const handleLeave = useCallback(() => {
    if (view.role === 'driver') {
      send({ t: 'leave' });
    }
    onLeave();
  }, [view.role, send, onLeave]);
  return {
    handleStart, handleEnd, handleLeave, handleAgain: rearm,
  };
};

const Session = ({ token, onExpired, onLeave }: Props) => {
  const {
    view, send, reconnect, rearm,
  } = useGateway(token);
  const phase: Phase = derivePhase(view);
  const driver = view.role === 'driver';
  // 조작은 이 연결이 받은 주행(session started) 안에서만 서버로 나간다.
  const live = phase === 'driving' && driver && view.started;
  const guarded = useCallback((payload: Record<string, unknown>) => {
    if (live) {
      send(payload);
    }
  }, [live, send]);
  const api = useControls(guarded, live, view.run, view.sessionId);
  useHotkeys(api, live);
  const actions = useActions(view, send, rearm, onLeave);
  const cooldownAt = view.reject?.why === 'cooldown' ? view.reject.at : 0;
  const blocked = useCooldown(view.endedAt, cooldownAt, view.limits.cooldown_s);
  const holdLeft = useCountdown(Math.ceil(view.holdS), view.seat === 'held' ? view.seatN : 0);
  const gearReject = view.reject?.why === 'gear' ? view.reject : null;
  const gearRejectN = gearReject?.n ?? 0;
  const gearNote = useFlash(gearRejectN + api.blockN, GEAR_NOTE_MS);
  const { revertGear } = api;
  useLayoutEffect(() => {
    if (gearReject?.from && gearReject.to) {
      revertGear(gearReject.from, gearReject.to);
    }
  }, [gearReject, revertGear]);

  if (view.report) {
    return <Report view={view} onAgain={actions.handleAgain} onLeave={actions.handleLeave} />;
  }
  const panel = panelOf(phase, {
    view, blocked, holdLeft, reconnect, onExpired, ...actions,
  });
  return (
    <DriveScreen
      view={view}
      api={api}
      phase={phase}
      gearNote={gearNote}
      panel={panel}
      onEnd={actions.handleEnd}
      onLeave={actions.handleLeave}
    />
  );
};

export default Session;
