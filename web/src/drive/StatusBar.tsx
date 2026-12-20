import { useCallback, useEffect, useState } from 'react';
import type { ReactNode } from 'react';
import { clock } from './format';
import type { Phase } from './phase';
import { STATUS_TEXT } from './phase';

interface Props {
  phase: Phase;
  failed: boolean;
  attempt: number;
  sim: number;
  maxS: number;
  canEnd: boolean;
  onEnd: () => void;
  onLeave: () => void;
}

const CONFIRM_MS = 3000;
const CAR_NOTE = '가상 차량: 주행 모델이 생성한 CAN 프레임(실제 차량 데이터 아님)';

const LAST_S = 30;

const middle = (phase: Phase, attempt: number, remain: number | null, failed: boolean): ReactNode => {
  if (phase === 'driving') {
    return (
      <>
        <b>연결됨</b>
        {remain !== null && <span className="warn">{` · 잔여 시간 ${remain}초`}</span>}
        {` · ${CAR_NOTE}`}
      </>
    );
  }
  if (phase === 'closed' && failed) {
    return '연결 실패';
  }
  if (phase === 'disc') {
    return `연결 끊김 · 재연결 ${attempt}/3`;
  }
  return phase === 'connecting' && attempt > 0 ? `연결 중 · 재시도 ${attempt}/3` : STATUS_TEXT[phase];
};

// 주행 종료는 두 번 눌러야 한다. 한 번 누르면 3초 동안 `종료 확인`.
const StatusBar = ({
  phase, failed, attempt, sim, maxS, canEnd, onEnd, onLeave,
}: Props) => {
  const [confirm, setConfirm] = useState(false);
  useEffect(() => {
    if (!confirm) {
      return undefined;
    }
    const timer = window.setTimeout(() => setConfirm(false), CONFIRM_MS);
    return () => window.clearTimeout(timer);
  }, [confirm]);
  const handleEnd = useCallback(() => {
    if (confirm) {
      setConfirm(false);
      onEnd();
    } else {
      setConfirm(true);
    }
  }, [confirm, onEnd]);
  const shown = phase === 'expired' ? maxS : sim;
  const remain = Math.max(0, Math.ceil(maxS - shown));
  const late = phase === 'driving' && shown > 0 && maxS - shown <= LAST_S;
  return (
    <div className="status">
      {canEnd
        ? <button className="end" type="button" onClick={handleEnd}>{confirm ? '종료 확인' : '주행 종료'}</button>
        : <button className="end" type="button" onClick={onLeave}>나가기</button>}
      <div className="mid">{middle(phase, attempt, late ? remain : null, failed)}</div>
      <div className={`clock${late ? ' late' : ''}`}>{`${clock(shown)} / ${clock(maxS)}`}</div>
      <i className="progress" style={{ width: `${Math.min(100, (shown / maxS) * 100)}%` }} />
    </div>
  );
};

export default StatusBar;
