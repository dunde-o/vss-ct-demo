import { useCallback, useEffect, useState } from 'react';
import type { ChangeEvent, FormEvent, ReactNode } from 'react';
import './gate.css';

const REPO_URL = 'https://github.com/dunde-o/vss-ct-demo';

const RepoLink = () => (
  <a href={REPO_URL} target="_blank" rel="noreferrer">소스 저장소<span className="mono dim">→</span></a>
);

export const Checking = () => (
  <main className="gatepage">
    <h1>직접 운전</h1>
    <p className="lead" role="status">서버 상태를 확인하는 중입니다.</p>
  </main>
);

export const Down = ({ onRecheck }: { onRecheck: () => void }) => (
  <main className="gatepage">
    <h1>시험 서버가 중지되어 있습니다</h1>
    <p className="why"><span className="mono">healthz</span> · 3초간 응답 없음</p>
    <p className="lead">현재 직접 운전을 이용할 수 없습니다.</p>
    <div className="stack">
      <button type="button" className="btn primary" onClick={onRecheck}>다시 확인</button>
      <a className="btn" href={REPO_URL} target="_blank" rel="noreferrer">소스 저장소 보기</a>
    </div>
    <p className="foot">시험 서버는 시연 기간에만 운영합니다.</p>
  </main>
);

interface LoginReply { token?: string; expires_at?: number; remaining?: number; retry_at?: number }

const countdown = (until: number, now: number): string => {
  const left = Math.max(0, Math.ceil(until - now / 1000));
  return `${String(Math.floor(left / 60)).padStart(2, '0')}:${String(left % 60).padStart(2, '0')}`;
};

interface Props { onToken: (token: string, expiresAt: number) => void; onDown: () => void }

const FAIL_TEXT = '로그인에 실패했습니다. 잠시 후 다시 시도해 주세요.';

// 잠김 남은 시간. 잠김이 풀리면 1초 타이머도 멈춘다.
const useLock = () => {
  const [lockedUntil, setLockedUntil] = useState(0);
  const [now, setNow] = useState(() => Date.now());
  const locked = lockedUntil * 1000 > now;
  useEffect(() => {
    if (!locked) {
      return undefined;
    }
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [locked]);
  const lock = useCallback((until: number) => {
    setNow(Date.now());
    setLockedUntil(until);
  }, []);
  return {
    locked, lockedUntil, now, lock,
  };
};

const useLogin = (onToken: Props['onToken'], onDown: Props['onDown']) => {
  const [password, setPassword] = useState('');
  const [wrong, setWrong] = useState<number | null>(null);
  const [fail, setFail] = useState('');
  const [busy, setBusy] = useState(false);
  const lock = useLock();
  const { lock: setLock } = lock;

  const handleSubmit = useCallback(async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setFail('');
    try {
      const response = await fetch('/api/login', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ password }),
      });
      if (response.status === 503) {
        onDown();
        return;
      }
      const body = await response.json() as LoginReply;
      if (response.ok && body.token && typeof body.expires_at === 'number') {
        onToken(body.token, body.expires_at);
      } else if (response.status === 401) {
        setWrong(body.remaining ?? 0);
      } else if (response.status === 429) {
        setLock(body.retry_at ?? 0);
      } else {
        setFail(FAIL_TEXT);
      }
    } catch {
      onDown();
    } finally {
      setBusy(false);
    }
  }, [password, onToken, onDown, setLock]);
  return {
    password, setPassword, wrong, fail, busy, lock, handleSubmit,
  };
};

const helpOf = (lock: ReturnType<typeof useLock>, wrong: number | null, fail: string): ReactNode => {
  if (lock.locked) {
    return <>비밀번호를 5회 잘못 입력해 10분간 잠겼습니다. <span className="mono">{countdown(lock.lockedUntil, lock.now)}</span> 후 다시 시도할 수 있습니다.</>;
  }
  return wrong !== null ? `비밀번호가 일치하지 않습니다. 시도 가능 횟수 ${wrong}회` : fail;
};

interface FieldProps {
  password: string; locked: boolean; invalid: boolean; onChange: (value: string) => void;
}

const Field = ({
  password, locked, invalid, onChange,
}: FieldProps) => {
  const [show, setShow] = useState(false);
  const handleChange = useCallback((event: ChangeEvent<HTMLInputElement>) => onChange(event.target.value), [onChange]);
  const handleShow = useCallback(() => setShow((v) => !v), []);
  return (
    <label htmlFor="drive-password">
      <span className="lbl">비밀번호</span>
      <span className={`pw${invalid ? ' err' : ''}`}>
        <input
          id="drive-password"
          type={show ? 'text' : 'password'}
          autoComplete="current-password"
          value={password}
          onChange={handleChange}
          disabled={locked}
          aria-describedby="drive-password-help"
          aria-invalid={invalid}
        />
        <button type="button" onClick={handleShow} disabled={locked}>{show ? '숨기기' : '보기'}</button>
      </span>
    </label>
  );
};

const Password = ({ onToken, onDown }: Props) => {
  const {
    password, setPassword, wrong, fail, busy, lock, handleSubmit,
  } = useLogin(onToken, onDown);
  const { locked } = lock;
  const help = helpOf(lock, wrong, fail);
  const err = locked || wrong !== null || fail !== '';
  return (
    <main className="gatepage">
      <h1>직접 운전</h1>
      <p className="lead">허가된 사용자만 운전할 수 있습니다. 동시 운전은 한 명으로 제한됩니다.</p>
      <form onSubmit={handleSubmit}>
        <Field password={password} locked={locked} invalid={wrong !== null && !locked} onChange={setPassword} />
        <p className={`help${err ? ' err' : ''}`} id="drive-password-help" role={err ? 'alert' : undefined}>{help}</p>
        <button type="submit" className="btn primary" disabled={locked || busy || password.length === 0}>
          {busy ? '확인 중' : '로그인'}
        </button>
      </form>
      <section className="alt">
        <h2>공개 자료</h2>
        <RepoLink />
      </section>
      <p className="foot">가상 차량 주행 모델이 생성한 CAN 프레임을 송신합니다. 실제 차량 데이터가 아닙니다.</p>
    </main>
  );
};

export default Password;
