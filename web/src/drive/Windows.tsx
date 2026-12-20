import { useCallback } from 'react';
import type { RefCallback } from 'react';
import { useFlash } from './hooks';
import { buildCan, buildDet, buildVss } from './paneData';
import type {
  CanData, DetData, FlowRow, Totals, VssData,
} from './paneData';
import { usePane } from './usePane';
import type { PaneView } from './usePane';
import type { Run } from './run';
import type { DriveView } from './useGateway';

interface Props { view: DriveView; blank: boolean }

const LAG_SHOW_MS = 2000;
const canSeq = (run: Run, view: PaneView): number => (view === 'flow' ? run.seq : run.canLog.n);
const vssSeq = (run: Run, view: PaneView): number => (view === 'flow' ? run.vssN : run.vssLog.n);

interface HeadProps {
  title: string;
  sub: string;
  paused: boolean;
  fresh: number;
  onToggle: () => void;
  views?: [string, string];
  view?: PaneView;
  onView?: (view: PaneView) => void;
}

const Head = ({
  title, sub, paused, fresh, onToggle, views, view, onView,
}: HeadProps) => {
  const handleTable = useCallback(() => onView?.('table'), [onView]);
  const handleFlow = useCallback(() => onView?.('flow'), [onView]);
  return (
    <div className={`phead${paused ? ' frozen' : ''}`}>
      {title}
      {' '}
      {!paused && <span className="dim">{`· ${sub}`}</span>}
      <span className="tools">
        {views && (
          <>
            <button type="button" aria-pressed={view === 'table'} aria-disabled={paused} className={view === 'table' ? 'on' : ''} onClick={handleTable}>{views[0]}</button>
            <button type="button" aria-pressed={view === 'flow'} aria-disabled={paused} className={view === 'flow' ? 'on' : ''} onClick={handleFlow}>{views[1]}</button>
          </>
        )}
        <button type="button" aria-pressed={paused} className={paused ? 'on' : ''} onClick={onToggle}>
          {paused ? `일시정지 · 새 줄 ${fresh}` : '일시정지'}
        </button>
      </span>
    </div>
  );
};

const Empty = () => <div className="empty">주행 전 · 수신 프레임 없음</div>;

const FlowLine = ({ row }: { row: FlowRow }) => {
  if (row.kind === 'fold') {
    return <div className="row fold"><span>{row.text}</span></div>;
  }
  return (
    <div className={`row${row.kind === 'shelf' ? ' shelf' : ''}`}>
      <span className="mono">{row.t}</span>
      <span className="id">{row.id}</span>
      {row.bytes && <span className="bytes">{row.bytes}</span>}
      <span className="act">{row.kind === 'shelf' ? <span className="drop">{row.text}</span> : row.text}</span>
    </div>
  );
};

interface BodyProps { bodyRef: RefCallback<HTMLDivElement>; paused: boolean }

const nf = (n: number): string => n.toLocaleString('ko-KR');

const TotalLine = ({ totals }: { totals: Totals }) => (
  <div className="detsum">
    {'합계 수신 '}
    <b>{nf(totals.recv)}</b>
    {' · 변경 '}
    <b>{nf(totals.changed)}</b>
  </div>
);

const SameNote = ({ n }: { n: number }) => (n > 0 ? <span className="same">{`같은 값 ×${nf(n)}`}</span> : null);

const Bytes = ({ bytes }: { bytes: { key: number; hex: string; changed: boolean }[] }) => (
  <span className="bytes">
    {bytes.map((b) => (b.changed ? <b key={b.key}>{`${b.hex} `}</b> : <span key={b.key}>{`${b.hex} `}</span>))}
  </span>
);

const CanBody = ({ data, bodyRef, paused }: { data: CanData } & BodyProps) => (
  <div className={`rows${paused ? ' paused' : ''}`} ref={bodyRef}>
    {data.stats.map((s) => (
      <div className="stat" key={s.id}>
        <div className="row">
          <span className="id">{s.id}</span>
          <span className={`hz${s.cut ? ' cut' : ''}`}>{`${s.hz.toFixed(1)}Hz`}</span>
          <Bytes bytes={s.bytes} />
        </div>
        <div className="row sub">
          {`수신 ${nf(s.recv)} · 폐기 `}
          <span className={s.dropped > 0 ? 'cutn' : ''}>{nf(s.dropped)}</span>
          {` · 변경 ${nf(s.changed)}`}
        </div>
      </div>
    ))}
    {data.shelf.map((row) => <FlowLine key={row.key} row={row} />)}
    {data.changes.map((c) => (
      <div className="row" key={c.key}>
        <span className="mono">{c.t}</span>
        <span className="id">{c.id}</span>
        <Bytes bytes={c.bytes} />
        <SameNote n={c.same} />
      </div>
    ))}
    {data.lines.map((row) => <FlowLine key={row.key} row={row} />)}
  </div>
);

export const CanPane = ({ view, blank }: Props) => {
  const pane = usePane(buildCan, view.run, canSeq);
  return (
    <section className="pane can" aria-label="CAN 프레임">
      <Head
        title="CAN 프레임"
        sub="3개 ID · 최근 1초"
        paused={pane.paused}
        fresh={pane.fresh}
        onToggle={pane.toggle}
        views={['ID별', '시간순']}
        view={pane.view}
        onView={pane.setView}
      />
      {!blank && <TotalLine totals={pane.data.totals} />}
      {blank ? <Empty /> : <CanBody data={pane.data} bodyRef={pane.body} paused={pane.paused} />}
    </section>
  );
};

const VssBody = ({ data, bodyRef, paused }: { data: VssData } & BodyProps) => (
  <div className={`rows${paused ? ' paused' : ''}`} ref={bodyRef}>
    {data.stats.map((s) => (
      <div className="stat" key={s.name}>
        <div className="row">
          <span className="sig">{s.name}</span>
          <span className="v" title={s.value}>{s.changed ? <span className="hit">{`${s.value} 변경`}</span> : s.value}</span>
        </div>
        <div className="row sub">{`${s.rate}/s · 수신 ${nf(s.recv)} · 변경 ${nf(s.changedN)}`}</div>
      </div>
    ))}
    {data.shelf.map((row) => (
      <div className="row shelf" key={row.key}>
        <span className="mono">{row.t}</span>
        <span className="raw">{row.text}</span>
      </div>
    ))}
    {data.changes.map((c) => (
      <div className="row" key={c.key}>
        <span className="mono">{c.t}</span>
        <span className="sig">{c.name}</span>
        <span className="v" title={c.value}>{c.value}</span>
        <SameNote n={c.same} />
      </div>
    ))}
    {data.lines.map((row) => (
      <div className={`row${row.changed ? ' bad' : ''}`} key={row.key}>
        <span className="mono">{row.t}</span>
        <span className="sig">{row.name}</span>
        <span className="v" title={row.value}>{row.changed ? <><span className="hit">{row.value}</span> 변경</> : row.value}</span>
      </div>
    ))}
  </div>
);

export const VssPane = ({ view, blank }: Props) => {
  const pane = usePane(buildVss, view.run, vssSeq);
  return (
    <section className="pane vss" aria-label="VSS 송신">
      <Head
        title="VSS 송신"
        sub="신호 5개"
        paused={pane.paused}
        fresh={pane.fresh}
        onToggle={pane.toggle}
        views={['신호별', '시간순']}
        view={pane.view}
        onView={pane.setView}
      />
      {!blank && <TotalLine totals={pane.data.totals} />}
      {blank ? <Empty /> : <VssBody data={pane.data} bodyRef={pane.body} paused={pane.paused} />}
    </section>
  );
};

const DetBody = ({ data, bodyRef, paused }: { data: DetData } & BodyProps) => (
  <>
    <div className="detsum">
      {'범위 '}
      <b>{data.count.range}</b>
      {' · 간격 '}
      <b>{data.count.interval}</b>
      {' · 형식 '}
      <b>{data.count.format}</b>
      {' · 도착은 종료 시 판정'}
    </div>
    {data.rows.length === 0 && <div className="empty">감지 항목 없음</div>}
    <div className={`rows${paused ? ' paused' : ''}`} ref={bodyRef}>
      {data.rows.map((row) => (
        <div className="row ev" key={row.key}>
          <span className="t">{row.t}</span>
          <span className="k">{row.k}</span>
          <span className="msg" title={row.msg}>{row.msg}</span>
        </div>
      ))}
    </div>
  </>
);

const detSeq = (run: Run): number => run.events.reduce((sum, e) => sum + e.n, 0);

export const DetPane = ({ view, blank }: Props) => {
  const pane = usePane(buildDet, view.run, detSeq);
  const lagOn = useFlash(view.lagN, LAG_SHOW_MS);
  return (
    <section className="pane det" aria-label="주행 중 감지">
      <Head title="주행 중 감지" sub="잠정" paused={pane.paused} fresh={pane.fresh} onToggle={pane.toggle} />
      {blank ? <div className="empty">주행 전 · 감지 없음</div> : <DetBody data={pane.data} bodyRef={pane.body} paused={pane.paused} />}
      {lagOn && <div className="lagnote" role="status">화면 지연으로 일부 묶음 생략 · 판정에는 영향 없음</div>}
    </section>
  );
};
