import { useMemo } from 'react';
import Chart from './Chart';
import {
  detectedOf, END_TEXT, injectedLines, injectedRail, judgeOf, KO, summaryOf,
} from './reportData';
import type { Judge } from './reportData';
import type { CheckResult, Injected } from './messages';
import type { DriveView, ReportData } from './useGateway';

interface Props { view: DriveView; onAgain: () => void; onLeave: () => void }

const VERDICT_KO: Record<string, string> = { pass: '통과', fail: '실패', na: '평가 불가' };
const NO_INJECTED = '서버가 결함 주입 기록을 전송하지 않았습니다';

const Mark = ({ verdict }: { verdict: string }) => {
  if (verdict === 'pass') {
    return <i className="mk-pass" title="통과" />;
  }
  return verdict === 'fail' ? <span className="mk-fail">실패</span> : <span className="dim">평가 불가</span>;
};

const Tick = () => (
  <span className="mk-ok">
    <svg width="16" height="16" viewBox="0 0 16 16" role="img" aria-label="일치"><path d="M3 8.5l3 3 7-7" fill="none" stroke="#0F6B4F" strokeWidth="2" /></svg>
  </span>
);

const VerdictCells = ({ verdict, match, comparable }: { verdict: string; match: boolean; comparable: boolean }) => {
  let matchCell = <span className="dim">-</span>;
  if (comparable) {
    matchCell = match ? <Tick /> : <span className="mk-mis">×</span>;
  }
  return (
    <>
      <td className="v">{match ? <Mark verdict={verdict} /> : <span className="mk-mis">{VERDICT_KO[verdict]}</span>}</td>
      <td className="m">{matchCell}</td>
    </>
  );
};

interface RowProps { check: CheckResult; report: ReportData; view: DriveView; comparable: boolean }

const CheckRows = ({
  check, report, view, comparable,
}: RowProps) => {
  const expected = report.expected?.[check.name] ?? '';
  const match = !comparable || expected === check.verdict;
  return (
    <>
      <tr className={match ? '' : 'misrow'}>
        <td className="k">{KO[check.name] ?? check.name}</td>
        <td className="n">{detectedOf(view.run, check.name)}</td>
        <td className="e">{expected ? VERDICT_KO[expected] : '-'}</td>
        <VerdictCells verdict={check.verdict} match={match} comparable={comparable} />
      </tr>
      {!match && (
        <tr className="misnote">
          <td colSpan={5} className="note">
            {`${KO[check.name] ?? check.name}: 실제 ${VERDICT_KO[check.verdict]}, 기대 ${VERDICT_KO[expected] ?? '-'}`}
          </td>
        </tr>
      )}
    </>
  );
};

const GATE_TEXT: Record<Judge['state'], { badge: string; meta: string }> = {
  ok: { badge: '', meta: '' },
  incomparable: { badge: '비교 불가', meta: '서버가 기대값을 전송하지 않아 비교할 수 없습니다' },
  na: { badge: '평가 불가', meta: '서버가 이 검사를 평가하지 못했습니다. 사유는 오른쪽 목록에 표시됩니다.' },
  error: { badge: '결과 오류', meta: '서버 판정이 기대값 계산 결과와 일치하지 않습니다' },
};

const Gate = ({ report, judge }: { report: ReportData; judge: Judge }) => {
  const total = report.checks.length;
  if (judge.state !== 'ok') {
    return (
      <div className="gate neutral">
        <span className="num">{`- / ${total}`}</span>
        <div>
          <span className="badge">{GATE_TEXT[judge.state].badge}</span>
          <div className="meta">{GATE_TEXT[judge.state].meta}</div>
        </div>
      </div>
    );
  }
  const all = judge.same === total;
  return (
    <div className={`gate ${all ? 'okbg' : 'bad'}`}>
      <span className="num">{`${judge.same} / ${total}`}</span>
      <div>
        <span className="badge">{all ? '기대와 일치' : '기대와 불일치'}</span>
        <div className="meta">{all ? '서버 기대값과 실제 판정이 일치합니다' : `기대와 다른 검사 ${total - judge.same}개`}</div>
      </div>
    </div>
  );
};

const Table = ({ report, view, judge }: { report: ReportData; view: DriveView; judge: Judge }) => (
  <table className="cmp">
    <thead>
      <tr>
        <th>검사</th>
        <th style={{ textAlign: 'right' }}>감지</th>
        <th>기대</th>
        <th style={{ textAlign: 'center' }}>판정</th>
        <th style={{ textAlign: 'center' }}>일치</th>
      </tr>
    </thead>
    <tbody>
      {report.checks.map((c) => (
        <CheckRows key={c.name} check={c} report={report} view={view} comparable={judge.state === 'ok'} />
      ))}
    </tbody>
  </table>
);

const InjectedList = ({ injected }: { injected: Injected | null }) => (
  <>
    <div className="sec"><h2>주입한 결함</h2><span className="sub">서버 기록</span></div>
    {injected
      ? <ul className="reasons injlist">{injectedLines(injected).map((t) => <li key={t}><span className="mono">{t}</span></li>)}</ul>
      : <p className="notice">{NO_INJECTED}</p>}
  </>
);

const Reasons = ({ checks }: { checks: CheckResult[] }) => {
  const failed = checks.filter((c) => c.reason);
  if (failed.length === 0) {
    return <ul className="reasons"><li><span className="dim">실패한 검사가 없습니다</span></li></ul>;
  }
  return (
    <ul className="reasons">
      {failed.map((c) => (
        <li key={c.name}>
          <b>{KO[c.name] ?? c.name}</b>
          <span>{c.reason.split('; ').map((s) => <div key={s}>{s}</div>)}</span>
        </li>
      ))}
    </ul>
  );
};

const Report = ({ view, onAgain, onLeave }: Props) => {
  const { report, run } = view;
  const injected = report?.injected ?? null;
  const rail = useMemo(() => (injected ? injectedRail(injected) : []), [injected]);
  if (!report) {
    return null;
  }
  const judge = judgeOf(report);
  const span = Math.max(1, Math.ceil(run.sim));
  return (
    <main className="page wide">
      <header className="rhead">
        <h1>
          {'주행 결과 '}
          {view.sessionId && <span className="mono">{view.sessionId}</span>}
        </h1>
        <p className="sum">{summaryOf(run, view.seed)}</p>
        {view.midJoin && (
          <p className="sum">{`관측 구간 ${run.first.toFixed(1)}~${run.sim.toFixed(1)}초 · 주행 도중 접속해 이 구간만 집계했습니다`}</p>
        )}
        <p className="why">{END_TEXT[view.ended] ?? '종료'}</p>
        <p className="honest">가상 차량 주행 모델이 생성한 CAN 프레임으로 수행한 시험입니다. 실제 차량 데이터가 아닙니다.</p>
      </header>
      <div className="result-grid">
        <div className="left">
          <Gate report={report} judge={judge} />
          <p className="lead2">
            주행 중 감지는 잠정 결과입니다. 최종 판정은 검사 컨테이너가 수신한 데이터만으로 산출하며, 기대 판정은 서버가 계산합니다.
          </p>
          <Table report={report} view={view} judge={judge} />
          <InjectedList injected={injected} />
          <div className="actions">
            <button type="button" className="btn primary wide" onClick={onAgain}>다시 운전</button>
            <button type="button" className="btn wide" onClick={onLeave}>나가기</button>
          </div>
        </div>
        <div className="right">
          <div className="sec"><h2>검사별 판정과 실패 사유</h2></div>
          <Reasons checks={report.checks} />
          <div className="sec">
            <h2>신호 기록</h2>
            <span className="sub">{injected ? `0~${span}초 · 상단 주황 띠는 서버가 주입한 결함` : `0~${span}초`}</span>
          </div>
          <div className="rchart"><Chart run={run} kind="result" span={span} noRail={!injected} rail={rail} /></div>
        </div>
      </div>
    </main>
  );
};

export default Report;
