'use client';

import { useCallback, useEffect, useState } from 'react';
import Password, { Checking, Down } from './Password';
import {
  clearToken, loadToken, saveToken, WS_URL,
} from './messages';
import type { Stored } from './messages';
import Session from './Session';
import './drive.css';
import './console.css';
import './report.css';

type Health = 'checking' | 'up' | 'down';

const MIN_WIDTH = 1024;

const useWide = (): boolean | null => {
  const [wide, setWide] = useState<boolean | null>(null);
  useEffect(() => {
    const query = window.matchMedia(`(min-width: ${MIN_WIDTH}px)`);
    const handleChange = () => setWide(query.matches);
    handleChange();
    query.addEventListener('change', handleChange);
    return () => query.removeEventListener('change', handleChange);
  }, []);
  return wide;
};

const useHealth = (): [Health, () => void] => {
  const [health, setHealth] = useState<Health>('checking');
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let stale = false;
    fetch('/api/health', { cache: 'no-store' }).then(
      (response) => {
        if (!stale) {
          setHealth(response.ok ? 'up' : 'down');
        }
      },
      () => {
        if (!stale) {
          setHealth('down');
        }
      },
    );
    return () => {
      stale = true;
    };
  }, [attempt]);
  const recheck = useCallback(() => {
    setHealth('checking');
    setAttempt((n) => n + 1);
  }, []);
  return [health, recheck];
};

const NoteScreen = ({ children }: { children: string }) => (
  <main className="gatepage"><h1>직접 운전</h1><p className="lead">{children}</p></main>
);

const Stage = ({ wide }: { wide: boolean }) => {
  const [health, recheck] = useHealth();
  const [token, setToken] = useState<Stored | null>(loadToken);
  const handleToken = useCallback((value: string, expiresAt: number) => {
    const stored = { token: value, expiresAt };
    saveToken(stored);
    setToken(stored);
  }, []);
  const handleExpired = useCallback(() => {
    clearToken();
    setToken(null);
  }, []);

  if (health === 'checking') {
    return <Checking />;
  }
  if (health === 'down') {
    return <Down onRecheck={recheck} />;
  }
  if (!token) {
    return <Password onToken={handleToken} onDown={recheck} />;
  }
  if (!wide) {
    return <NoteScreen>운전 화면은 PC 환경(화면 너비 1024px 이상)에서 이용할 수 있습니다.</NoteScreen>;
  }
  return <Session token={token.token} onExpired={handleExpired} onLeave={handleExpired} />;
};

const Drive = () => {
  const wide = useWide();
  if (!WS_URL) {
    return <NoteScreen>실시간 서버가 설정되지 않았습니다.</NoteScreen>;
  }
  if (wide === null) {
    return <NoteScreen>불러오는 중입니다.</NoteScreen>;
  }
  return <Stage wide={wide} />;
};

export default Drive;
