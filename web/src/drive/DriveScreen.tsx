import type { ReactNode } from 'react';
import Chart from './Chart';
import Controls from './Controls';
import Faults from './Faults';
import Flow from './Flow';
import Gauges from './Gauges';
import type { GaugeMode } from './Gauges';
import type { Phase } from './phase';
import StatusBar from './StatusBar';
import type { Controls as ControlsApi } from './useControls';
import type { DriveView } from './useGateway';
import { CanPane, DetPane, VssPane } from './Windows';

interface Props {
  view: DriveView;
  api: ControlsApi;
  phase: Phase;
  gearNote: boolean;
  panel: ReactNode;
  onEnd: () => void;
  onLeave: () => void;
}

const gaugeMode = (view: DriveView, phase: Phase): GaugeMode => {
  if (view.run.ticks === 0) {
    return 'blank';
  }
  return ['disc', 'error', 'closed'].includes(phase) ? 'stale' : 'live';
};

const lastSpeed = (view: DriveView): number => {
  const v = view.run.last[0]?.[2];
  return typeof v === 'number' && v <= 300 ? v : 0;
};

interface BodyProps { api: ControlsApi; panel: ReactNode; speed: number; gearNote: boolean; muted: boolean }

// 콘솔 본문: 상태 패널이 있으면 패널 아래에 결함 격자를 비활성으로 그려 콘솔 모양을 유지한다.
const ConsoleBody = ({
  api, panel, speed, gearNote, muted,
}: BodyProps) => {
  if (panel) {
    return (
      <>
        {panel}
        <div className="deck ghost" inert aria-hidden="true"><Faults api={api} /></div>
      </>
    );
  }
  return (
    <div className={`deck${muted ? ' muted' : ''}`} inert={muted}>
      <Controls api={api} speed={speed} gearNote={gearNote} />
      <Faults api={api} />
      <div className="keys">↑ W 가속 · ↓ S 브레이크 · P R N D 기어 · 1~5 결함</div>
    </div>
  );
};

// 운전 화면(준비·주행·구경·끊김 모두 같은 틀). 조작반 자리만 상태에 따라 패널로 바뀐다.
const DriveScreen = ({
  view, api, phase, gearNote, panel, onEnd, onLeave,
}: Props) => {
  const blank = view.run.ticks === 0;
  const driver = view.role === 'driver';
  const muted = phase === 'connecting';
  return (
    <div className="drive">
      <StatusBar
        key={view.sessionId}
        phase={phase}
        failed={!view.everOpen}
        attempt={view.attempt}
        sim={view.run.sim}
        maxS={view.limits.max_s}
        canEnd={phase === 'driving' && driver}
        onEnd={onEnd}
        onLeave={onLeave}
      />
      <section className="console" aria-label="입력">
        <div className="tag"><b>입력</b>운전 조작 · 결함 주입</div>
        <ConsoleBody api={api} panel={panel} speed={lastSpeed(view)} gearNote={gearNote} muted={muted} />
      </section>
      <section className="out" aria-label="출력">
        <div className="tag"><b>출력</b>수신 신호 · 주행 중 감지 · 판정</div>
        <Flow
          run={view.run}
          blank={blank}
          driver={driver}
          throttle={api.shown.throttle}
          brake={api.shown.brake}
          gear={api.gear}
        />
        <Gauges
          run={view.run}
          mode={gaugeMode(view, phase)}
          throttle={api.shown.throttle}
          brake={api.shown.brake}
          gear={api.gear}
          commanded={driver}
        />
        <div className="chart"><Chart run={view.run} kind="live" blank={blank} noRail={view.role === 'viewer'} /></div>
        <div className="logs">
          <CanPane view={view} blank={blank} />
          <VssPane view={view} blank={blank} />
          <DetPane view={view} blank={blank} />
        </div>
      </section>
    </div>
  );
};

export default DriveScreen;
