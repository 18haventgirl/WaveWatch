import {useMemo, useState, type ReactNode} from 'react';
import {Download, ListChecks, Search, ShieldAlert, ShieldCheck, ShieldOff, ShieldQuestion, ShieldX, X} from 'lucide-react';
import {api, post, type CtlMatch, type CtlSearch, type CtlSummary, type ListId, type Verdict} from '../../api';
import {useData, useStored} from '../../hooks';
import {t} from '../../i18n';
import {Button, ErrorNote, Loading, Segmented, useAction, useDebounced} from '../../ui';
import {dayOf, downloadCsv, fieldLabel, ListTag, listName, names, NoticeLink, noticeName, reasonLabel, regionName, stateLabel, StatePill,
  stateSentence, stateTone, today} from './shared';

type Scope = '' | ListId;
type Tone = 'stop' | 'watch' | 'pause' | 'past' | 'check' | 'clear' | 'neutral';

/** What the lists cover, stated next to every answer. */
export function Coverage({summary}: {summary: CtlSummary}) {
  const [control, watch] = summary.lists;
  const asOf = summary.seed.as_of;
  const changed = summary.last_change && summary.seed.at && summary.last_change > summary.seed.at + 60
    ? dayOf(summary.last_change) : '';
  return <p className="coverage">
    {t(`查询范围：出口管制管控名单 ${control?.total ?? 0} 条、关注名单 ${watch?.total ?? 0} 条`,
      `Covers the export control list (${control?.total ?? 0}) and the watch list (${watch?.total ?? 0})`)}
    {asOf ? t(`，资料截至 ${asOf}`, `, compiled up to ${asOf}`) : ''}
    {changed ? t(`，最后维护于 ${changed}`, `, last maintained ${changed}`) : ''}
    {t('。不包括不可靠实体清单和反制措施名单。', '. The unreliable entity list and countermeasure lists are not included.')}
  </p>;
}

function headline(result: CtlSearch): {tone: Tone; icon: ReactNode; title: string; sub: string} {
  const top = result.matches[0];
  if (result.verdict === 'too_short') return {tone: 'neutral', icon: <ShieldQuestion size={26}/>, title: t('请输入更完整的名称', 'Enter a fuller name'),
    sub: t('至少两个字，并且不能只是“公司”“Co., Ltd.”这类通用词。', 'At least two characters, and more than a word like "Co., Ltd.".')};
  if (result.verdict === 'none') return {tone: 'clear', icon: <ShieldCheck size={26}/>, title: t(`名单中没有“${result.query.trim()}”`, `"${result.query.trim()}" is not on the lists`),
    sub: t('没有完全一致或相近的名称。这只代表本库收录的名单，重要交易请再核对官方公告。', 'No exact or close name. This only covers the lists in this database; check the official notices for important deals.')};
  if (result.verdict === 'possible') return {tone: 'check', icon: <ShieldQuestion size={26}/>,
    title: t(`没有完全一致的名称，有 ${result.total} 个相近条目`, `No exact name; ${result.total} close match${result.total === 1 ? '' : 'es'}`),
    sub: t('请对照中英文名称和地址，判断是不是同一主体。', 'Compare the Chinese and English names and the address to decide whether it is the same party.')};
  if (top.suspension_ended || top.state === 'active') {
    return top.list === 'watch'
      ? {tone: 'watch', icon: <ShieldAlert size={26}/>, title: t('已列入关注名单', 'On the watch list'),
        sub: t('出口两用物项不能用通用许可，申请单项许可时要提交风险评估报告和书面承诺。', 'Dual-use exports need an individual licence with a risk assessment and a written undertaking; general licences are not available.')}
      : {tone: 'stop', icon: <ShieldX size={26}/>, title: t('已列入出口管制管控名单', 'On the export control list'),
        sub: t('禁止向其出口两用物项；特殊情况下确需出口的，须向商务部申请。', 'Exports of dual-use items to it are prohibited; in special cases an application to MOFCOM is required.')};
  }
  if (top.state === 'suspended') return {tone: 'pause', icon: <ShieldAlert size={26}/>, title: t('已列入管控名单，措施暂停实施', 'Listed; measures suspended'),
    sub: stateSentence(top) + t('。', '.')};
  return {tone: 'past', icon: <ShieldOff size={26}/>,
    title: top.state === 'removed' ? t(`曾列入${listName(top.list)}，已移出`, `Previously on the ${listName(top.list).toLowerCase()}; removed`)
      : t('曾列入管控名单，相关措施已停止执行', 'Previously listed; measures lifted'),
    sub: stateSentence(top) + t('。', '.')};
}

function MatchedBy({m}: {m: CtlMatch}) {
  return <span>{reasonLabel(m.reason)}{m.reason !== 'same' || m.matched_field === 'alias'
    ? t(`（${fieldLabel(m.matched_field)}：${m.matched_text}）`, ` (${fieldLabel(m.matched_field)}: ${m.matched_text})`) : ''}</span>;
}

function VerdictCard({result, onEntity, onOpen}: {result: CtlSearch; onEntity: (id: number) => void; onOpen: (articleId: string) => void}) {
  const {tone, icon, title, sub} = headline(result);
  const top = result.verdict === 'hit' ? result.matches[0] : null;
  const [main, other] = top ? names(top) : ['', ''];
  return <section className={'glass verdict verdict-' + tone} aria-live="polite">
    <div className="verdict-head">
      <span className="verdict-icon">{icon}</span>
      <div><h2>{title}</h2><p>{sub}</p></div>
    </div>
    {top ? <div className="verdict-entity">
      <div className="verdict-names">
        <button className="verdict-name" onClick={() => onEntity(top.id)}>{main}</button>
        {other ? <span className="verdict-other">{other}</span> : null}
        {top.aliases.length ? <span className="muted small">{t('其他名称：', 'Also known as: ')}{top.aliases.join(t('；', '; '))}</span> : null}
      </div>
      <dl className="verdict-facts">
        <div><dt>{t('名单', 'List')}</dt><dd><ListTag l={top.list}/> <StatePill entity={top}/></dd></div>
        <div><dt>{t('列入日期', 'Listed on')}</dt><dd>{top.listed_on}</dd></div>
        <div><dt>{t('依据', 'Basis')}</dt><dd>{top.notice ? <NoticeLink n={top.notice} onOpen={onOpen}/> : '—'}</dd></div>
        <div><dt>{t('国家/地区', 'Region')}</dt><dd>{regionName(top.region) || '—'}</dd></div>
        {top.address ? <div className="wide"><dt>{t('地址', 'Address')}</dt><dd>{top.address}</dd></div> : null}
        {top.state !== 'active' || top.suspension_ended ? <div className="wide"><dt>{t('当前状态', 'Status now')}</dt>
          <dd>{stateSentence(top)}{top.status_basis && top.status_basis.id !== top.notice_id
            ? <>{t('，依据', '; per')} <NoticeLink n={top.status_basis} onOpen={onOpen}/></> : null}</dd>
          {top.status_note && !/^列入/.test(top.status_note) ? <dd className="muted small">{top.status_note}</dd> : null}</div> : null}
        <div className="wide"><dt>{t('匹配方式', 'Matched by')}</dt><dd><MatchedBy m={top}/></dd></div>
        {top.note ? <div className="wide"><dt>{t('备注', 'Note')}</dt><dd>{top.note}</dd></div> : null}
      </dl>
      <div className="verdict-actions">
        <Button small onClick={() => onEntity(top.id)}>{t('查看条目详情和记录', 'Entry details and history')}</Button>
      </div>
    </div> : null}
  </section>;
}

function MatchList({result, onEntity}: {result: CtlSearch; onEntity: (id: number) => void}) {
  const rest = result.verdict === 'hit' ? result.matches.slice(1) : result.matches;
  if (!rest.length) return null;
  return <section className="glass panel">
    <div className="panel-head"><h2>{result.verdict === 'hit' ? t('其他相关条目', 'Related entries') : t('相近条目', 'Close matches')}</h2>
      <span className="muted small">{result.total > result.matches.length ? t(`显示前 ${result.matches.length} 个，共 ${result.total} 个`, `First ${result.matches.length} of ${result.total}`) : null}</span></div>
    <div className="match-list">{rest.map(m => {
      const [main, other] = names(m);
      return <button key={m.id} className="match-row" onClick={() => onEntity(m.id)}>
        <span className="match-score" title={t('相似度', 'Similarity')}><i style={{width: `${m.score}%`}}/><b>{m.score}</b></span>
        <span className="match-main"><b>{main}</b>{other ? <small>{other}</small> : null}<small className="muted"><MatchedBy m={m}/></small></span>
        <span className="match-side"><ListTag l={m.list}/><StatePill entity={m}/></span>
      </button>;
    })}</div>
  </section>;
}

// --- many names at once ------------------------------------------------------------------------

type ScreenRow = {query: string; verdict: Verdict; total: number; matches: CtlMatch[]};

function verdictLabel(row: ScreenRow): [string, string] {
  if (row.verdict === 'too_short') return [t('名称过短', 'Too short'), 'muted'];
  if (row.verdict === 'none') return [t('未命中', 'Not listed'), 'green'];
  if (row.verdict === 'possible') return [t(`需核对（${row.total}）`, `Check (${row.total})`), 'blue'];
  const top = row.matches[0];
  const state = top.suspension_ended ? 'active' : top.state;
  return [t('命中：', 'Listed: ') + (state === 'active' ? listName(top.list) : stateLabel(state, top.list)), stateTone(state, top.list)];
}

function Batch({scope, onEntity}: {scope: Scope; onEntity: (id: number) => void}) {
  const [text, setText] = useState('');
  const [rows, setRows] = useState<ScreenRow[] | null>(null);
  const [filter, setFilter] = useState<'' | 'hit' | 'possible' | 'none'>('');
  const {busy, run} = useAction();
  // One name per line; pasted Excel rows keep only their first column.
  const lines = useMemo(() => text.split(/\r?\n/).map(l => l.split('\t')[0].trim()).filter(Boolean), [text]);
  const counts = useMemo(() => ({hit: 0, possible: 0, none: 0, too_short: 0, ...(rows || []).reduce((acc, r) => ({...acc, [r.verdict]: (acc[r.verdict] || 0) + 1}), {} as Record<string, number>)}), [rows]);
  const shown = (rows || []).map((row, index) => ({row, index})).filter(({row}) => !filter || row.verdict === filter);

  const exportRows = () => downloadCsv(t(`名单核查结果_${today()}.csv`, `screening_${today()}.csv`), [
    [t('查询名称', 'Name checked'), t('结果', 'Result'), t('最接近的条目', 'Closest entry'), t('英文名称', 'English name'),
      t('名单', 'List'), t('状态', 'Status'), t('依据', 'Basis'), t('匹配方式', 'Matched by')],
    ...(rows || []).map(r => {
      const m = r.matches[0];
      return [r.query, verdictLabel(r)[0], m?.name_zh || '', m?.name_en || '', m ? listName(m.list) : '', m ? stateLabel(m.state, m.list) : '',
        m?.notice ? noticeName(m.notice) : '', m ? reasonLabel(m.reason) : ''];
    })]);

  return <>
    <section className="glass panel batch-input">
      <textarea value={text} onChange={e => setText(e.target.value)} rows={8} spellCheck={false} aria-label={t('要核查的名称', 'Names to check')}
        placeholder={t('每行一个名称，最多 1000 行。可以直接从 Excel 复制一列粘贴进来。', 'One name per line, up to 1,000. You can paste a column straight from Excel.')}/>
      <div className="form-actions">
        <Button variant="primary" icon={<ListChecks size={16}/>} busy={busy === 'screen'} disabled={!lines.length || lines.length > 1000}
          onClick={() => run('screen', async () => { setRows((await post<{items: ScreenRow[]}>('/controls/screen', {names: lines, list: scope})).items); setFilter(''); })}>
          {lines.length ? t(`核查 ${lines.length} 个名称`, `Check ${lines.length} name${lines.length === 1 ? '' : 's'}`) : t('核查', 'Check')}</Button>
        {text ? <Button variant="quiet" onClick={() => { setText(''); setRows(null); }}>{t('清空', 'Clear')}</Button> : null}
        {lines.length > 1000 ? <span className="err small">{t('一次最多 1000 个名称', 'At most 1,000 names at a time')}</span> : null}
      </div>
    </section>
    {rows ? <section className="glass panel">
      <div className="panel-head">
        <Segmented label={t('筛选结果', 'Filter results')} value={filter} onChange={setFilter} options={[
          {value: '', label: t('全部', 'All'), count: rows.length}, {value: 'hit', label: t('命中', 'Listed'), count: counts.hit},
          {value: 'possible', label: t('需核对', 'Check'), count: counts.possible}, {value: 'none', label: t('未命中', 'Not listed'), count: counts.none}]}/>
        <Button small variant="quiet" icon={<Download size={15}/>} onClick={exportRows}>{t('导出结果', 'Export results')}</Button>
      </div>
      <div className="screen-table" role="table">
        <div className="screen-row screen-head" role="row"><span>#</span><span>{t('查询名称', 'Name checked')}</span><span>{t('结果', 'Result')}</span>
          <span>{t('最接近的条目', 'Closest entry')}</span></div>
        {shown.map(({row: r, index}) => {
          const [label, tone] = verdictLabel(r);
          const m = r.matches[0];
          return <div key={index} className="screen-row" role="row">
            <span className="muted">{index + 1}</span>
            <span className="screen-query">{r.query}</span>
            <span><span className={'pill ' + tone}>{label}</span></span>
            <span>{m ? <button className="link" onClick={() => onEntity(m.id)}>{names(m)[0]}</button> : <span className="muted">—</span>}
              {m ? <small className="muted"> {reasonLabel(m.reason)}</small> : null}</span>
          </div>;
        })}
      </div>
    </section> : null}
  </>;
}

export default function SearchTab({summary, onEntity, onOpen}: {summary: CtlSummary; onEntity: (id: number) => void; onOpen: (articleId: string) => void}) {
  const [mode, setMode] = useStored<'one' | 'batch'>('wavewatch.controls.mode', 'one');
  const [query, setQuery] = useState('');
  const [scope, setScope] = useState<Scope>('');
  const q = useDebounced(query.trim(), 220);
  const result = useData(signal => q ? api<CtlSearch>('/controls/search?' + new URLSearchParams({q, list: scope}), {signal}) : Promise.resolve(null),
    [q, scope, summary.last_change]);
  const fresh = result.data && result.data.query === q;

  // Side by side on wide screens only when there is a listed entry to show next to the related ones.
  const twoColumns = mode === 'one' && fresh && result.data?.verdict === 'hit' && result.data.matches.length > 1;
  return <div className={'ctl-search-page' + (twoColumns ? ' has-result' : '')}>
    <section className="glass ctl-search">
      <div className="ctl-search-top">
        <Segmented label={t('查询方式', 'Mode')} value={mode} onChange={setMode}
          options={[{value: 'one', label: t('查询一个名称', 'One name')}, {value: 'batch', label: t('批量核查', 'Many names')}]}/>
        <select value={scope} onChange={e => setScope(e.target.value as Scope)} aria-label={t('查询范围', 'Lists to search')}>
          <option value="">{t('全部名单', 'All lists')}</option>
          <option value="control">{listName('control')}</option><option value="watch">{listName('watch')}</option>
        </select>
      </div>
      {mode === 'one' ? <label className="search ctl-search-box"><Search size={20}/>
        <input value={query} onChange={e => setQuery(e.target.value)} autoFocus spellCheck={false} aria-label={t('企业或机构名称', 'Company or organisation name')}
          placeholder={t('输入企业或机构名称，中英文都可以，例如 Lockheed Martin 或 三菱重工', 'Type a company or organisation name in English or Chinese, e.g. Lockheed Martin')}/>
        {query ? <button onClick={() => setQuery('')} aria-label={t('清除', 'Clear')}><X size={16}/></button> : null}</label> : null}
      <Coverage summary={summary}/>
    </section>

    {mode === 'batch' ? <Batch scope={scope} onEntity={onEntity}/> : <>
      {result.error ? <ErrorNote message={result.error} onRetry={result.reload}/> : null}
      {q && !fresh && !result.error ? <Loading label={t('正在查询…', 'Searching…')}/> : null}
      {fresh && result.data ? <>
        <VerdictCard result={result.data} onEntity={onEntity} onOpen={onOpen}/>
        <MatchList result={result.data} onEntity={onEntity}/>
      </> : null}
      {!q ? <div className="ctl-hints">
        <p>{t('名称不必完全一样：大小写、全角半角、标点和 Inc.、Co., Ltd.、有限公司、株式会社 这类公司类型都会忽略。', 'Names need not match exactly: case, full-width characters, punctuation and company types such as Inc., Co., Ltd. are ignored.')}</p>
        <p>{t('输入名称的一部分（例如“三菱重工”或“IHI”）可以列出所有相关条目；只有名称一致才会判定为命中。', 'Part of a name (e.g. "IHI") lists every related entry; only a matching name counts as listed.')}</p>
      </div> : null}
    </>}
  </div>;
}
