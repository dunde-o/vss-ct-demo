import { useCallback, useEffect, useState } from 'react';
import type { ChangeEvent } from 'react';
import { useSeconds } from './hooks';
import { PATH_NAMES, WS_URL } from './messages';
import type { Seat } from './messages';
import { SIG } from './run';

const OPEN_AFTER_S = 5;

const limitText = (s: number): string => (s % 60 === 0 ? `${s / 60}분` : `${s}초`);

// 연결하려던 주소에서 사용자·질의·해시를 뺀다(키나 토큰이 섞일 수 없게).
const safeAddress = (): string => {
  try {
    const url = new URL(WS_URL);
    return `${url.protocol}//${url.host}${url.pathname}`;
  } catch {
    return WS_URL ? '(주소 형식 오류)' : '(주소 미설정)';
  }
};

interface ReadyProps {
  limit: number; open: boolean; blocked: number; rejectN: number; onStart: (missing: string) => void;
}

const REPLY_WAIT_MS = 8000;

// 시작을 보낸 뒤에는 서버 응답(started·reject)이나 연결 종료까지 단추를 잠근다. 8초 안에 답이 없으면 따로 알리고 다시 누를 수 있게 한다.
export const ReadyPanel = ({
  limit, open, blocked, rejectN, onStart,
}: ReadyProps) => {
  const [missing, setMissing] = useState('');
  const [sentAt, setSentAt] = useState<number | null>(null);
  const [lateAt, setLateAt] = useState<number | null>(null);
  const waiting = sentAt !== null && sentAt === rejectN;
  const late = waiting && lateAt === sentAt;
  useEffect(() => {
    if (!waiting) {
      return undefined;
    }
    const timer = window.setTimeout(() => setLateAt(sentAt), REPLY_WAIT_MS);
    return () => window.clearTimeout(timer);
  }, [waiting, sentAt]);
  const handleMissing = useCallback((event: ChangeEvent<HTMLSelectElement>) => setMissing(event.target.value), []);
  const handleStart = useCallback(() => {
    setSentAt(rejectN);
    onStart(missing);
  }, [onStart, missing, rejectN]);
  return (
    <div className="panel">
      <h3>주행 준비 완료</h3>
      <p>{`주행은 '주행 종료'를 누를 때까지 계속되며, 최대 ${limitText(limit)}까지 진행됩니다.`}</p>
      <div className="field">
        <span>신호 누락 <span className="dim mono" style={{ fontSize: 12 }}>missing</span></span>
        <select aria-label="신호 누락" value={missing} onChange={handleMissing}>
          <option value="">없음</option>
          {PATH_NAMES.map((path, i) => <option key={path} value={path}>{SIG[i]}</option>)}
        </select>
      </div>
      {late && <p className="small" role="alert">서버가 시작 요청에 응답하지 않았습니다.</p>}
      <button
        type="button"
        className="btn primary wide"
        style={{ height: 56 }}
        disabled={!open || blocked > 0 || (waiting && !late)}
        onClick={handleStart}
      >
        {blocked > 0 ? `${blocked}초 후 시작할 수 있습니다` : '주행 시작'}
      </button>
    </div>
  );
};

interface ViewerProps {
  remain: number | null; seat: Seat | null; holdLeft: number; onTake: () => void; onLeave: () => void;
}

const viewerLine = (seat: Seat | null, holdLeft: number): string => {
  if (seat === 'free') {
    return '지금 운전을 시작할 수 있습니다.';
  }
  if (seat === 'held') {
    return `운전자의 재접속을 기다리는 중입니다(${holdLeft}초)`;
  }
  return '운전석이 비면 "운전 시작" 버튼이 활성화됩니다.';
};

export const ViewerPanel = ({
  remain, seat, holdLeft, onTake, onLeave,
}: ViewerProps) => (
  <div className="panel">
    <h3>{seat === 'free' ? '운전석이 비어 있습니다' : '다른 사용자가 운전 중입니다'}</h3>
    <p>{viewerLine(seat, holdLeft)}</p>
    {remain !== null && (
      <p className="small">{`현재 주행은 최대 ${remain}초 후 종료됩니다.`}</p>
    )}
    <button type="button" className="btn primary wide" disabled={seat !== 'free'} onClick={onTake}>운전 시작</button>
    <button type="button" className="btn wide" onClick={onLeave}>나가기</button>
  </div>
);

export const DiscPanel = ({ asDriver }: { asDriver: boolean }) => (
  <div className="panel">
    <h3>연결이 끊겼습니다</h3>
    <p>서버에 재연결하는 중입니다.</p>
    {asDriver && <p className="small">운전자 연결이 끊기면 주행이 종료됩니다. 같은 로그인 세션으로 10초 안에 재접속하면 운전석이 유지됩니다.</p>}
    <p className="small">계기와 그래프는 연결이 끊기기 직전 값을 표시합니다.</p>
  </div>
);

interface ClosedProps { notice: string; everOpen: boolean; onRetry: () => void; onLogin: () => void }

export const ClosedPanel = ({
  notice, everOpen, onRetry, onLogin,
}: ClosedProps) => (
  <div className="panel">
    <h3>{everOpen || notice ? '연결 실패' : '실시간 서버에 연결할 수 없습니다'}</h3>
    {!everOpen && !notice && (
      <>
        <p className="small">접속 대상 주소</p>
        <p className="mono" style={{ fontSize: 12 }}>{safeAddress()}</p>
        <p className="small">서버가 중지되었거나 이 주소로의 포트 전달이 설정되지 않았을 수 있습니다.</p>
      </>
    )}
    {(everOpen || notice) && <p className="mono" style={{ fontSize: 12 }}>{notice || 'websocket · 연결 실패'}</p>}
    <button type="button" className="btn primary wide" onClick={onRetry}>재연결</button>
    <button type="button" className="btn wide" onClick={onLogin}>다시 로그인</button>
  </div>
);

export const ErrorPanel = ({ why, onRetry }: { why: string; onRetry: () => void }) => (
  <div className="panel">
    <h3>시험 서버가 응답하지 않습니다</h3>
    <p className="mono" style={{ fontSize: 12 }}>{`reject · ${why}`}</p>
    <p className="small">응답이 끊기기 전까지의 차트와 로그는 화면에 유지됩니다.</p>
    <button type="button" className="btn primary wide" onClick={onRetry}>재연결</button>
  </div>
);

interface WaitProps { title: string; onAgain: () => void; onLeave: () => void }

// 시간 만료·끝내는 중: 공식 판정이 올 때까지 기다린다. 5초가 지나도 안 오면 받지 못한 것으로 알리고(늦게 오면 결과지로 넘어간다) 다시 운전할 수 있게 한다.
export const WaitPanel = ({ title, onAgain, onLeave }: WaitProps) => {
  const sec = useSeconds();
  if (sec < OPEN_AFTER_S) {
    return (
      <div className="panel">
        <h3>{title}</h3>
        <p>공식 판정을 기다리는 중입니다. 판정을 수신하면 결과지로 전환됩니다.</p>
      </div>
    );
  }
  return (
    <div className="panel">
      <h3>결과를 수신하지 못했습니다</h3>
      <p>제한 시간 안에 공식 판정이 도착하지 않았습니다. 이후 수신되면 결과지로 전환됩니다.</p>
      <button type="button" className="btn primary wide" onClick={onAgain}>다시 운전</button>
      <button type="button" className="btn wide" onClick={onLeave}>나가기</button>
    </div>
  );
};
