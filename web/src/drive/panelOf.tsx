import type { ReactNode } from 'react';
import {
  ClosedPanel, DiscPanel, ErrorPanel, ReadyPanel, ViewerPanel, WaitPanel,
} from './Panels';
import type { Phase } from './phase';
import type { DriveView } from './useGateway';

interface PanelArgs {
  view: DriveView;
  blocked: number;
  holdLeft: number;
  reconnect: () => void;
  onExpired: () => void;
  handleStart: (missing: string) => void;
  handleAgain: () => void;
  handleLeave: () => void;
}

const errorWhy = (view: DriveView): string => (view.ready === false ? 'not_ready' : view.reject?.why ?? '');

const remainOf = (view: DriveView): number | null => (view.driving && view.run.ticks > 0
  ? Math.max(0, Math.ceil(view.limits.max_s - view.run.sim)) : null);

// 운전 화면 조작반 자리에 들어갈 안내 패널. 없으면(주행 중·연결 중) 조작반과 결함 패널이 보인다.
const panelOf = (phase: Phase, a: PanelArgs): ReactNode => {
  const { view } = a;
  const remain = remainOf(view);
  switch (phase) {
    case 'ready':
      return (
        <ReadyPanel
          limit={view.limits.max_s}
          open={view.link === 'open'}
          blocked={a.blocked}
          rejectN={view.reject?.n ?? 0}
          onStart={a.handleStart}
        />
      );
    case 'viewer':
      return (
        <ViewerPanel
          remain={remain}
          seat={view.seat}
          holdLeft={a.holdLeft}
          onTake={a.reconnect}
          onLeave={a.handleLeave}
        />
      );
    case 'disc':
      return <DiscPanel asDriver={view.role === 'driver'} />;
    case 'closed':
      return <ClosedPanel notice={view.notice} everOpen={view.everOpen} onRetry={a.reconnect} onLogin={a.onExpired} />;
    case 'error':
      return <ErrorPanel why={errorWhy(view)} onRetry={a.reconnect} />;
    case 'expired':
      return <WaitPanel title="최대 주행 시간에 도달했습니다" onAgain={a.handleAgain} onLeave={a.handleLeave} />;
    case 'ending':
      return <WaitPanel title="주행을 종료하는 중입니다" onAgain={a.handleAgain} onLeave={a.handleLeave} />;
    default:
      return null;
  }
};

export default panelOf;
