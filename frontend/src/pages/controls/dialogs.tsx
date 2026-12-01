import {useEffect, useMemo, useState} from 'react';
import {Trash2} from 'lucide-react';
import {api, post, put, type CtlCandidate, type CtlEntity, type CtlEntityDetail, type CtlNotice, type CtlStatus, type CtlSummary, type ListId,
  type NoticeKind, type Page, type ParsedEntry, type ParsedNotice} from '../../api';
import {useData} from '../../hooks';
import {t} from '../../i18n';
import {Button, ErrorNote, Field, Loading, Modal, Segmented, useAction} from '../../ui';
import {LISTS, listName, names, noticeKindLabel, noticeName, regionName, stateLabel, STATES, today} from './shared';

// --- the notice a change rests on -----------------------------------------------------------------

export type NoticeDraft = {kind: NoticeKind; number: string; title: string; issued: string; effective: string; url: string;
  article_id: string | null; measures: string; note: string};

export const emptyNotice = (over: Partial<NoticeDraft> = {}): NoticeDraft => ({kind: 'announcement', number: '', title: '', issued: today(),
  effective: '', url: '', article_id: null, measures: '', note: '', ...over});

const noticeBody = (d: NoticeDraft) => ({...d, number: d.number.trim(), title: d.title.trim(), url: d.url.trim(),
  effective: d.effective || null, measures: d.measures.trim(), note: d.note.trim()});

function noticeProblem(d: NoticeDraft): string {
  if (!d.title.trim()) return t('请填写公告标题', 'Enter the notice title');
  if (!d.issued) return t('请填写发布日期', 'Enter the date of issue');
  if (d.url.trim() && !/^https?:\/\//.test(d.url.trim())) return t('链接应以 http:// 或 https:// 开头', 'Links must start with http:// or https://');
  return '';
}

function NoticeFields({value, onChange, measures = true}: {value: NoticeDraft; onChange: (d: NoticeDraft) => void; measures?: boolean}) {
  const set = <K extends keyof NoticeDraft>(k: K, v: NoticeDraft[K]) => onChange({...value, [k]: v});
  return <div className="form-grid two">
    <div className="field wide"><span className="field-label">{t('类型', 'Type')}</span>
      <Segmented<NoticeKind> label={t('类型', 'Type')} value={value.kind} onChange={v => set('kind', v)}
        options={(['announcement', 'statement', 'other'] as NoticeKind[]).map(k => ({value: k, label: noticeKindLabel(k)}))}/></div>
    <Field label={t('标题', 'Title')} wide><input value={value.title} onChange={e => set('title', e.target.value)}
      placeholder={t('例如：商务部公告2026年第30号 公布将14家欧盟实体列入出口管制管控名单', 'e.g. the title of the MOFCOM announcement')}/></Field>
    {value.kind !== 'statement' ? <Field label={t('文号', 'Number')}><input value={value.number} onChange={e => set('number', e.target.value)}
      placeholder={t('例如：商务部公告2026年第30号', 'e.g. 商务部公告2026年第30号')}/></Field> : null}
    <Field label={t('发布日期', 'Date of issue')}><input type="date" value={value.issued} onChange={e => set('issued', e.target.value)}/></Field>
    {value.kind === 'announcement' ? <Field label={t('施行日期', 'Effective from')} hint={t('与发布日期相同时可以留空。', 'Leave blank when it is the date of issue.')}>
      <input type="date" value={value.effective} onChange={e => set('effective', e.target.value)}/></Field> : null}
    <Field label={t('链接', 'Link')} wide><input value={value.url} onChange={e => set('url', e.target.value)} placeholder="https://"/></Field>
    {measures ? <Field label={t('管控措施', 'Measures')} wide hint={t('照录公告中的措施条款；条目详情里会显示。', 'Copy the measures from the notice; they are shown with each entry.')}>
      <textarea rows={3} value={value.measures} onChange={e => set('measures', e.target.value)}/></Field> : null}
  </div>;
}

/** Choose an existing notice, or describe a new one. */
function BasisPicker({basis, onBasis, draft, onDraft, allowNone}: {
  basis: number | 'new' | ''; onBasis: (v: number | 'new' | '') => void; draft: NoticeDraft; onDraft: (d: NoticeDraft) => void; allowNone?: boolean;
}) {
  const notices = useData(s => api<{items: CtlNotice[]}>('/controls/notices', {signal: s}), []);
  return <div className="basis">
    <Field label={t('依据的公告', 'Based on')}>
      <select value={String(basis)} onChange={e => onBasis(e.target.value === 'new' || e.target.value === '' ? e.target.value as 'new' | '' : Number(e.target.value))}>
        {allowNone ? <option value="">{t('（不指定）', '(none)')}</option> : null}
        <option value="new">{t('＋ 新的公告或答记者问…', '+ A new notice or statement…')}</option>
        {notices.data?.items.map(n => <option key={n.id} value={n.id}>{n.issued} {noticeName(n)}{n.number ? '' : t(`（${noticeKindLabel(n.kind)}）`, ` (${noticeKindLabel(n.kind)})`)}</option>)}
      </select></Field>
    {basis === 'new' ? <div className="basis-new"><NoticeFields value={draft} onChange={onDraft} measures={false}/></div> : null}
  </div>;
}

async function resolveBasis(basis: number | 'new' | '', draft: NoticeDraft): Promise<number | null> {
  if (basis === 'new') return (await post<CtlNotice>('/controls/notices', noticeBody(draft))).id;
  return basis === '' ? null : basis;
}

// --- one entry --------------------------------------------------------------------------------------

export function EntityForm({entity, summary, onClose, onSaved}: {
  entity?: CtlEntityDetail; summary: CtlSummary; onClose: () => void; onSaved: (e: CtlEntityDetail) => void;
}) {
  const [form, setForm] = useState({
    list: entity?.list || 'control' as ListId, name_zh: entity?.name_zh || '', name_en: entity?.name_en || '',
    aliases: (entity?.aliases || []).join('\n'), region: entity?.region || '', address: entity?.address || '',
    listed_on: entity?.listed_on || today(), note: entity?.note || '',
  });
  const [basis, setBasis] = useState<number | 'new' | ''>(entity ? entity.notice_id ?? '' : 'new');
  const [draft, setDraft] = useState(emptyNotice());
  const [problem, setProblem] = useState('');
  const {busy, run} = useAction();
  const set = <K extends keyof typeof form>(k: K, v: (typeof form)[K]) => setForm({...form, [k]: v});

  const save = () => {
    const missing = !form.name_zh.trim() && !form.name_en.trim() ? t('请至少填写中文名称或英文名称', 'Enter a Chinese or an English name')
      : !form.listed_on ? t('请填写列入日期', 'Enter the date listed') : basis === 'new' ? noticeProblem(draft) : '';
    setProblem(missing);
    if (missing) return;
    run('save', async () => {
      const notice_id = await resolveBasis(basis, draft);
      const body = {...form, aliases: form.aliases.split(/\n|；|;/).map(a => a.trim()).filter(Boolean), notice_id};
      const saved = entity ? await put<CtlEntityDetail>(`/controls/entities/${entity.id}`, body)
        : await post<CtlEntityDetail>('/controls/entities', body);
      onSaved(saved);
      onClose();
    }, entity ? t('已保存修改', 'Changes saved') : t('已添加到名单', 'Added to the list'));
  };

  return <Modal title={entity ? t('修改名单条目', 'Edit entry') : t('新增名单条目', 'New entry')} onClose={onClose} wide footer={<>
    {problem ? <span className="err small">{problem}</span> : null}
    <Button variant="quiet" onClick={onClose}>{t('取消', 'Cancel')}</Button>
    <Button variant="primary" busy={busy === 'save'} onClick={save}>{entity ? t('保存', 'Save') : t('添加', 'Add')}</Button>
  </>}>
    <div className="form-grid two">
      <Field label={t('名单', 'List')}><select value={form.list} onChange={e => set('list', e.target.value as ListId)}>
        {LISTS.map(l => <option key={l} value={l}>{listName(l)}</option>)}</select></Field>
      <Field label={t('列入日期', 'Date listed')}><input type="date" value={form.listed_on} onChange={e => set('listed_on', e.target.value)}/></Field>
      <Field label={t('中文名称', 'Chinese name')}><input value={form.name_zh} onChange={e => set('name_zh', e.target.value)} data-autofocus/></Field>
      <Field label={t('英文名称', 'English name')}><input value={form.name_en} onChange={e => set('name_en', e.target.value)}/></Field>
      <Field label={t('其他名称', 'Other names')} hint={t('每行一个：常用名称、简称、旧名或正确拼写。查询时同样会匹配。', 'One per line: common names, short names, former names or corrected spellings. They are searched too.')}>
        <textarea rows={3} value={form.aliases} onChange={e => set('aliases', e.target.value)}/></Field>
      <div className="field-stack">
        <Field label={t('国家/地区', 'Region')}><input value={form.region} list="ctl-regions" onChange={e => set('region', e.target.value)}/>
          <datalist id="ctl-regions">{summary.regions.map(r => <option key={r.region} value={r.region}>{regionName(r.region)}</option>)}</datalist></Field>
        <Field label={t('地址', 'Address')}><input value={form.address} onChange={e => set('address', e.target.value)}/></Field>
      </div>
      <Field label={t('备注', 'Note')} wide><textarea rows={2} value={form.note} onChange={e => set('note', e.target.value)}/></Field>
    </div>
    <BasisPicker basis={basis} onBasis={setBasis} draft={draft} onDraft={setDraft} allowNone={!!entity}/>
    {entity ? <p className="field-hint">{t('状态（暂停、停止执行、移出）请用“调整状态”修改，这样会留下依据和记录。', 'Change the status (suspended, lifted, removed) with "Change status", so the basis is recorded.')}</p> : null}
  </Modal>;
}

// --- status ------------------------------------------------------------------------------------------

export function StatusDialog({targets, basisDraft, defaultSince, onClose, onDone}: {
  targets: {id: number; name: string}[]; basisDraft?: Partial<NoticeDraft>; defaultSince?: string; onClose: () => void; onDone: () => void;
}) {
  const [status, setStatus] = useState<CtlStatus>('suspended');
  const [since, setSince] = useState(defaultSince || today());
  const [until, setUntil] = useState('');
  const [note, setNote] = useState('');
  const [basis, setBasis] = useState<number | 'new' | ''>(basisDraft ? 'new' : '');
  const [draft, setDraft] = useState(emptyNotice({kind: 'statement', ...basisDraft}));
  const [problem, setProblem] = useState('');
  const {busy, run} = useAction();

  const save = () => {
    const missing = !since ? t('请填写生效日期', 'Enter the effective date')
      : status === 'suspended' && until && until < since ? t('暂停截止日期不能早于生效日期', 'The suspension cannot end before it starts')
      : basis === 'new' ? noticeProblem(draft) : '';
    setProblem(missing);
    if (missing) return;
    run('save', async () => {
      const notice_id = await resolveBasis(basis, draft);
      await post('/controls/status', {ids: targets.map(x => x.id), status, since, until: status === 'suspended' && until ? until : null, notice_id, note});
      onDone();
      onClose();
    }, t(`已调整 ${targets.length} 个条目的状态`, `Status changed for ${targets.length} entr${targets.length === 1 ? 'y' : 'ies'}`));
  };

  const shown = targets.slice(0, 6).map(x => x.name).join(t('、', ', '));
  return <Modal title={t('调整状态', 'Change status')} onClose={onClose} wide footer={<>
    {problem ? <span className="err small">{problem}</span> : null}
    <Button variant="quiet" onClick={onClose}>{t('取消', 'Cancel')}</Button>
    <Button variant="primary" busy={busy === 'save'} onClick={save}>{t(`应用到 ${targets.length} 个条目`, `Apply to ${targets.length} entr${targets.length === 1 ? 'y' : 'ies'}`)}</Button>
  </>}>
    <p className="status-targets">{shown}{targets.length > 6 ? t(` 等 ${targets.length} 个`, ` and ${targets.length - 6} more`) : ''}</p>
    <div className="form-grid two">
      <div className="field wide"><span className="field-label">{t('新的状态', 'New status')}</span>
        <Segmented<CtlStatus> label={t('新的状态', 'New status')} value={status} onChange={setStatus}
          options={STATES.map(s => ({value: s, label: s === 'active' ? t('恢复管控', 'In force again') : stateLabel(s)}))}/></div>
      <Field label={t('生效日期', 'Effective from')}><input type="date" value={since} onChange={e => setSince(e.target.value)}/></Field>
      {status === 'suspended' ? <Field label={t('暂停截止日期', 'Suspended until')} hint={t('填最后一天；公告没写截止日可以留空。', 'The last day; leave blank if the notice gives no end date.')}>
        <input type="date" value={until} onChange={e => setUntil(e.target.value)}/></Field> : <div/>}
      <Field label={t('说明', 'Explanation')} wide><textarea rows={2} value={note} onChange={e => setNote(e.target.value)}
        placeholder={t('例如：落实中美经贸磋商共识，继续暂停 2 个月', 'e.g. suspension extended by two months')}/></Field>
    </div>
    <BasisPicker basis={basis} onBasis={setBasis} draft={draft} onDraft={setDraft} allowNone/>
  </Modal>;
}

// --- notices ---------------------------------------------------------------------------------------

export function NoticeDialog({notice, onClose, onSaved}: {notice?: CtlNotice; onClose: () => void; onSaved: () => void}) {
  const [draft, setDraft] = useState<NoticeDraft>(notice ? {kind: notice.kind, number: notice.number, title: notice.title, issued: notice.issued,
    effective: notice.effective || '', url: notice.url, article_id: notice.article_id, measures: notice.measures, note: notice.note} : emptyNotice());
  const [problem, setProblem] = useState('');
  const {busy, run} = useAction();
  const save = () => {
    const missing = noticeProblem(draft);
    setProblem(missing);
    if (missing) return;
    run('save', async () => {
      const {article_id, ...body} = noticeBody(draft);
      if (notice) await put(`/controls/notices/${notice.id}`, body);
      else await post('/controls/notices', {...body, article_id});
      onSaved();
      onClose();
    }, t('公告已保存', 'Notice saved'));
  };
  return <Modal title={notice ? t('修改公告', 'Edit notice') : t('新增公告', 'New notice')} onClose={onClose} wide footer={<>
    {problem ? <span className="err small">{problem}</span> : null}
    <Button variant="quiet" onClick={onClose}>{t('取消', 'Cancel')}</Button>
    <Button variant="primary" busy={busy === 'save'} onClick={save}>{t('保存', 'Save')}</Button>
  </>}>
    <NoticeFields value={draft} onChange={setDraft}/>
    <Field label={t('备注', 'Note')}><textarea rows={2} value={draft.note} onChange={e => setDraft({...draft, note: e.target.value})}/></Field>
  </Modal>;
}

// --- a whole announcement at once ------------------------------------------------------------------------

type Row = ParsedEntry & {key: number; aliasText: string};
const toRows = (entries: ParsedEntry[]): Row[] => entries.map((e, i) => ({...e, key: i, aliasText: e.aliases.join('；')}));

export function BatchAddDialog({candidate, summary, onClose, onDone}: {
  candidate?: CtlCandidate; summary: CtlSummary; onClose: () => void; onDone: () => void;
}) {
  const [text, setText] = useState('');
  const [parsed, setParsed] = useState<ParsedNotice | null>(candidate?.parsed || null);
  const [rows, setRows] = useState<Row[]>(toRows(candidate?.parsed.entries || []));
  const [list, setList] = useState<ListId>((candidate?.parsed.list || 'control') as ListId);
  const [region, setRegion] = useState(candidate?.parsed.region || '');
  const [basis, setBasis] = useState<number | 'new' | ''>('new');
  const [draft, setDraft] = useState(emptyNotice(candidate ? {title: candidate.title, number: candidate.parsed.number,
    issued: candidate.parsed.issued || today(), effective: candidate.parsed.effective || '', url: candidate.url, article_id: candidate.id,
    measures: candidate.parsed.measures} : {}));
  const [problem, setProblem] = useState('');
  const {busy, run} = useAction();
  const duplicates = useMemo(() => rows.filter(r => r.existing?.length).length, [rows]);

  const recognise = () => run('parse', async () => {
    const result = await post<ParsedNotice>('/controls/parse', {text});
    setParsed(result);
    setRows(toRows(result.entries));
    if (result.list) setList(result.list);
    if (result.region) setRegion(result.region);
    const title = text.split('\n').map(l => l.trim()).find(Boolean) || '';
    setDraft(d => ({...d, number: result.number || d.number, issued: result.issued || d.issued, effective: result.effective || d.effective,
      measures: result.measures || d.measures, title: d.title || (title.length <= 120 ? title : '')}));
    if (!result.entries.length) throw new Error(t('没有识别到名单条目。请粘贴包含“1. 中文名（English name）”这类编号行的附件内容。',
      'No entries found. Paste the annex with numbered lines such as "1. 中文名（English name）".'));
  });

  const setRow = (key: number, patch: Partial<Row>) => setRows(rs => rs.map(r => r.key === key ? {...r, ...patch} : r));

  const save = () => {
    const missing = !rows.length ? t('没有可添加的条目', 'Nothing to add') : basis === 'new' ? noticeProblem(draft) : '';
    setProblem(missing);
    if (missing) return;
    run('save', async () => {
      const entries = rows.map(r => ({name_zh: r.name_zh.trim(), name_en: r.name_en.trim(), address: r.address.trim(),
        aliases: r.aliasText.split(/；|;|\n/).map(a => a.trim()).filter(Boolean)}));
      await post('/controls/batch', {list, region: region.trim(), entries,
        ...(basis === 'new' ? {notice: noticeBody(draft)} : {notice_id: basis === '' ? null : basis}),
        listed_on: basis === 'new' ? draft.issued : null, effective: basis === 'new' ? draft.effective || null : null});
      onDone();
      onClose();
    }, t(`已添加 ${rows.length} 个条目`, `Added ${rows.length} entries`));
  };

  return <Modal title={candidate ? t('从公告导入名单', 'Import from an announcement') : t('批量添加', 'Add several entries')} onClose={onClose} wide footer={<>
    {problem ? <span className="err small">{problem}</span> : null}
    <Button variant="quiet" onClick={onClose}>{t('取消', 'Cancel')}</Button>
    <Button variant="primary" busy={busy === 'save'} disabled={!rows.length} onClick={save}>
      {t(`添加 ${rows.length} 个条目`, `Add ${rows.length} entr${rows.length === 1 ? 'y' : 'ies'}`)}</Button>
  </>}>
    {!candidate ? <div className="paste-box">
      <Field label={t('粘贴公告全文或附件名单', 'Paste the announcement or its annex')}
        hint={t('会自动识别文号、日期、名单类型和每个条目的中英文名称、地址、常用名称。识别后可以逐条修改。', 'The number, date, list and each entry\'s names, address and common names are recognised; you can edit every row afterwards.')}>
        <textarea rows={parsed ? 3 : 9} value={text} onChange={e => setText(e.target.value)} spellCheck={false}/></Field>
      <Button busy={busy === 'parse'} disabled={!text.trim()} onClick={recognise}>{t('识别', 'Recognise')}</Button>
    </div> : <p className="muted small">{t('名单内容来自监测到的公告原文，导入前请逐条核对。', 'Rows come from the monitored announcement; check each one before importing.')}</p>}

    {parsed ? <>
      <div className="form-grid three">
        <Field label={t('加入哪个名单', 'Add to')}><select value={list} onChange={e => setList(e.target.value as ListId)}>
          {LISTS.map(l => <option key={l} value={l}>{listName(l)}</option>)}</select></Field>
        <Field label={t('国家/地区', 'Region')}><input value={region} list="ctl-regions-batch" onChange={e => setRegion(e.target.value)}/>
          <datalist id="ctl-regions-batch">{summary.regions.map(r => <option key={r.region} value={r.region}/>)}</datalist></Field>
        <div/>
      </div>
      <BasisPicker basis={basis} onBasis={setBasis} draft={draft} onDraft={setDraft}/>
      {rows.length ? <div className="batch-rows">
        <div className="batch-row batch-head"><span>#</span><span>{t('中文名称', 'Chinese name')}</span><span>{t('英文名称', 'English name')}</span>
          <span>{t('其他名称（用；分隔）', 'Other names (; separated)')}</span><span>{t('地址', 'Address')}</span><span/></div>
        {rows.map((r, i) => <div key={r.key} className={'batch-row' + (r.existing?.length ? ' dup' : '')}>
          <span className="muted">{i + 1}</span>
          <input value={r.name_zh} onChange={e => setRow(r.key, {name_zh: e.target.value})} aria-label={t('中文名称', 'Chinese name')}/>
          <input value={r.name_en} onChange={e => setRow(r.key, {name_en: e.target.value})} aria-label={t('英文名称', 'English name')}/>
          <input value={r.aliasText} onChange={e => setRow(r.key, {aliasText: e.target.value})} aria-label={t('其他名称', 'Other names')}/>
          <input value={r.address} onChange={e => setRow(r.key, {address: e.target.value})} aria-label={t('地址', 'Address')}/>
          <button className="icon-btn" onClick={() => setRows(rs => rs.filter(x => x.key !== r.key))} aria-label={t('移除这一行', 'Remove this row')}><Trash2 size={15}/></button>
          {r.existing?.length ? <p className="dup-note">{t('已在名单中：', 'Already listed: ')}{r.existing.map(x =>
            `${names(x)[0]}（${listName(x.list)}，${stateLabel(x.state, x.list)}）`).join(t('；', '; '))}</p> : null}
        </div>)}
      </div> : <ErrorNote message={t('没有识别到名单条目', 'No entries recognised')}/>}
      {duplicates ? <p className="field-hint">{t(`${duplicates} 行与已有条目同名。如果是同一主体再次列入，可以删掉这些行；如果是不同的名单，保留即可。`,
        `${duplicates} row(s) share a name with an existing entry. Remove them if it is the same party listed again; keep them if it is a different list.`)}</p> : null}
    </> : !candidate ? null : <Loading/>}
  </Modal>;
}

// --- a statement about earlier announcements ---------------------------------------------------

type Target = {id: number; name: string};

/** Pick the announcements a statement is about; all their entries get the new status. */
export function StatusFromNotices({notices, preselect, basisDraft, since, skipPick, onClose, onDone}: {
  notices: CtlNotice[]; preselect: number[]; basisDraft?: Partial<NoticeDraft>; since?: string; skipPick?: boolean; onClose: () => void; onDone: () => void;
}) {
  const [chosen, setChosen] = useState<Set<number>>(new Set(preselect));
  const [targets, setTargets] = useState<Target[] | null>(null);
  const [error, setError] = useState('');
  const {busy, run} = useAction();
  // Announcements that list entries; the ones the statement mentions come first.
  const listing = notices.filter(n => n.listed > 0).sort((a, b) => Number(preselect.includes(b.id)) - Number(preselect.includes(a.id)));

  const next = () => run('load', async () => {
    const found: Target[] = [];
    for (const id of chosen) {
      const page = await api<Page<CtlEntity>>(`/controls/entities?notice=${id}&size=200`);
      found.push(...page.items.filter(e => e.notice_id === id).map(e => ({id: e.id, name: names(e)[0]})));
    }
    if (!found.length) throw new Error(t('所选公告下没有条目', 'The chosen notices have no entries'));
    setTargets(found);
  });
  useEffect(() => {
    if (skipPick) next().then(ok => { if (!ok) setError(t('没有读取到条目', 'Could not load the entries')); });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  if (targets) return <StatusDialog targets={targets} basisDraft={basisDraft} defaultSince={since} onClose={onClose} onDone={onDone}/>;
  if (skipPick) return error ? <Modal title={t('调整状态', 'Change status')} onClose={onClose}><ErrorNote message={error}/></Modal> : null;
  return <Modal title={t('选择要调整的条目', 'Choose the entries to change')} onClose={onClose} wide footer={<>
    <Button variant="quiet" onClick={onClose}>{t('取消', 'Cancel')}</Button>
    <Button variant="primary" busy={busy === 'load'} disabled={!chosen.size} onClick={next}>{t('下一步', 'Next')}</Button>
  </>}>
    <p className="field-hint">{t('勾选这条信息涉及的公告，这些公告列入的条目会一起调整。只调整其中几个时，请到“名单”页勾选条目。',
      'Tick the announcements this is about; all their entries are changed together. To change only some, select them on the List tab.')}</p>
    <div className="notice-pick">{listing.map(n => <label key={n.id} className="check-line">
      <input type="checkbox" checked={chosen.has(n.id)} onChange={() => setChosen(prev => {
        const set = new Set(prev); if (set.has(n.id)) set.delete(n.id); else set.add(n.id); return set; })}/>
      <span><b>{noticeName(n)}</b><small>{n.issued}{t(`，列入 ${n.listed} 个条目`, `, ${n.listed} entries`)}</small></span>
    </label>)}</div>
  </Modal>;
}
