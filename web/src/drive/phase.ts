import type { DriveView } from './useGateway';

export type Phase = 'connecting' | 'ready' | 'driving' | 'viewer' | 'disc' | 'error' | 'closed' | 'expired' | 'ending';

const afterWelcome = (view: DriveView): Phase => {
  if (view.role === 'viewer') {
    return 'viewer';
  }
  if (view.driving) {
    return 'driving';
  }
  if (view.ended === 'limit') {
    return 'expired';
  }
  return view.ended ? 'ending' : 'ready';
};

export const derivePhase = (view: DriveView): Phase => {
  if (view.link === 'closed') {
    return 'closed';
  }
  if (view.link === 'connecting') {
    return view.attempt > 0 && view.everOpen ? 'disc' : 'connecting';
  }
  if (view.ready === false || view.reject?.why === 'not_ready') {
    return 'error';
  }
  return view.role === null ? 'connecting' : afterWelcome(view);
};

export const STATUS_TEXT: Record<Phase, string> = {
  connecting: '연결 중',
  ready: '준비 완료',
  driving: '',
  viewer: '관전 중',
  disc: '연결 끊김',
  error: '서버 오류',
  closed: '연결 끊김',
  expired: '시간 만료',
  ending: '종료 중',
};
