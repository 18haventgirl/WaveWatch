import {useState} from 'react';
import {AlertTriangle, FileText, RefreshCw} from 'lucide-react';
import {api, post, put, type CtlCandidate, type CtlNotice, type CtlSummary, type CtlUpdate, type UpdateMode} from '../../api';
import {clock, fullTime, interval} from '../../format';
import {useData} from '../../hooks';
import {t} from '../../i18n';
import {IconBuoy} from '../../icons';
import {Button, Dot, Empty, ErrorNote, Loading, Segmented, Toggle, useAction} from '../../ui';
import {BatchAddDialog, StatusFromNotices, type NoticeDraft} from './dialogs';
import {logText, planLines, problemText, UndoButton} from './shared';

/** How the lists follow the official site: automatic or by hand, e-mail, and when the site was last checked. */
function UpdateSettings({update, onSaved}: {update: CtlUpdate; onSaved: () => void}) {
  const {busy, run} = useAction();
  const save = (changes: Partial<Pick<CtlUpdate, 'mode' | 'email'>>, done: string) =>
    run('save', async () => { await put('/controls/settings', changes); onSaved(); }, done);
  const check = () => run('check', async () => { await post('/check'); onSaved(); },
    t('已开始检查官网，发现新公告会按当前方式处理', 'Checking the site now; new notices are handled as set'));
  const m = update.monitor;
  const every = m.min_minutes ? interval(m.min_minutes) : '';
  return <section className="glass panel update-panel">
    <div className="panel-head"><h2>{t('名单更新方式', 'How the lists are updated')}</h2>
      <Segmented<UpdateMode> label={t('名单更新方式', 'How the lists are updated')} value={update.mode}
        onChange={mode => save({mode}, mode === 'auto' ? t('已切换为自动更新', 'Switched to automatic updates') : t('已切换为手动更新', 'Switched to manual updates'))}
        options={[{value: 'auto', label: t('自动更新', 'Automatic')}, {value: 'manual', label: t('手动更新', 'Manual')}]}/></div>
    <p className="update-explain">{update.mode === 'auto'
      ? t('监测到新的名单公告后立即处理：家数、所指公告、是否已在名单上都核对无误的，直接录入；答记者问等不改变名单的，自动忽略；有疑问的留在下方等你确认。每次自动更新都记在变更记录里，可以撤销。',
        'New notices about the lists are handled as soon as they are found. When the count, the notices referred to and the existing entries all check out, the notice is recorded; statements that change nothing are set aside; anything doubtful waits below for you. Every automatic update is in the change log and can be undone.')
      : t('监测到新的名单公告后只提醒，不改动名单。识别结果列在下方，确认无误后点“按识别结果录入”，或逐条核对后录入。',
        'New notices about the lists are only flagged; the lists stay as they are. What was recognised is listed below: record it in one click when it looks right, or check it item by item.')}</p>
    <div className="update-monitor">
      <span><Dot tone={m.checking ? 'live' : 'ok'}/>{m.checking ? t('正在检查官网…', 'Checking the site…')
        : t(`官网 ${m.sources} 个栏目${every}检查一次，上次检查 ${clock(m.last_check)}`, `${m.sources} site columns checked ${every}; last checked ${clock(m.last_check)}`)}</span>
      <Button small icon={<RefreshCw size={14}/>} busy={busy === 'check'} onClick={check}>{t('立即检查官网', 'Check the site now')}</Button>
    </div>
    {m.min_minutes && m.min_minutes > 60 ? <p className="field-hint">{t('检查间隔越短，新公告录入越及时。间隔可在', 'Shorter check intervals find new notices sooner; change them on the ')}
      <a className="link" href="#/sources">{t('“栏目”页', 'Columns page')}</a>{t('调整。', '.')}</p> : null}
    <div className="check-row">
      <Toggle checked={update.email} label={t('名单更新邮件', 'List e-mails')} disabled={busy === 'save'}
        onChange={email => save({email}, email ? t('已开启名单更新邮件', 'List e-mails on') : t('已关闭名单更新邮件', 'List e-mails off'))}/>
      <span>{t('自动更新了名单，或有公告需要确认时，发邮件通知', 'E-mail me when the lists are updated automatically or a notice needs checking')}
        <small>{update.email_ready ? t('发送给“邮件通知”页设置的收件人。', 'Sent to the recipients set on the E-mail page.')
          : <>{t('邮件通知还没有设置好，', 'E-mail is not set up yet; ')}<a className="link" href="#/notify">{t('去设置', 'set it up')}</a>{t('。', '.')}</>}</small></span>
    </div>
    <p className="field-hint">{t('依据的是中国出口管制信息网上监测的栏目。只发布在商务部官网其他栏目的说明不在监测范围内，看到后请在“公告”页手动录入。',
      'This follows the monitored columns of the export control website. Statements MOFCOM publishes only elsewhere on its own site are not covered; record those by hand on the Notices tab.')}</p>
  </section>;
}

type Card = {label: string; tone: string};

function cardState(c: CtlCandidate, mode: UpdateMode): Card {
  const plan = c.plan;
  if (plan.kind === 'wait') return plan.mention ? {label: t('等待对应公告', 'Waiting for its announcement'), tone: 'blue'} : {label: t('正文获取中', 'Fetching text'), tone: 'muted'};
  if (plan.kind === 'info') return {label: t('仅说明', 'Information only'), tone: 'muted'};
  if (plan.kind === 'known') return {label: t('已录入过', 'Already recorded'), tone: 'muted'};
  if (plan.ok) {
    if (c.review?.result === 'held') return {label: t('已撤销自动更新', 'Automatic update undone'), tone: 'amber'};
    if (mode === 'auto' && !c.review) return {label: t('即将自动录入', 'About to be recorded'), tone: 'teal'};
    return {label: t('识别无误，待确认', 'Recognised; to confirm'), tone: 'green'};
  }
  return {label: t('需要核对', 'Needs checking'), tone: 'amber'};
}

function CandidateCard({c, mode, busy, onApply, onReview, onRead, onDismiss}: {
  c: CtlCandidate; mode: UpdateMode; busy: string; onApply: () => void; onReview: () => void; onRead: () => void; onDismiss: () => void;
}) {
  const plan = c.plan;
  const state = cardState(c, mode);
  const lines = planLines(plan, c);
  const reviewable = plan.kind === 'listing' ? c.parsed.entries.length > 0 : plan.kind === 'status' || plan.kind === 'unknown';
  return <article className={'cand-card tone-' + state.tone}>
    <div className="cand-meta"><span className={'pill ' + state.tone}>{state.label}</span>
      <span>{(c.published || '').slice(0, 10)}</span></div>
    <button className="link-title cand-title" onClick={onRead}>{c.title}</button>
    {lines.length ? <ul className="cand-plan">{lines.map(line => <li key={line}>{line}</li>)}</ul> : null}
    {plan.problems.length && plan.kind !== 'wait' ? <ul className="cand-problems">{plan.problems.map((p, i) =>
      <li key={i}><AlertTriangle size={14}/>{problemText(p)}</li>)}</ul> : null}
    <div className="cand-actions">
      {plan.ok ? <Button small variant="primary" busy={busy === 'apply:' + c.id} onClick={onApply}>{t('按识别结果录入', 'Record as recognised')}</Button> : null}
      {reviewable ? <Button small onClick={onReview}>{t('逐条核对', 'Check item by item')}</Button> : null}
      <Button small variant="quiet" icon={<FileText size={14}/>} onClick={onRead}>{t('阅读原文', 'Read')}</Button>
      <Button small variant="quiet" busy={busy === 'dismiss:' + c.id} onClick={onDismiss}>{t('不需要录入', 'Not needed')}</Button>
    </div>
  </article>;
}

type Dialog =
  | {kind: 'import'; candidate: CtlCandidate}
  | {kind: 'status'; preselect: number[]; basisDraft: Partial<NoticeDraft>; since?: string};

export default function UpdatesTab({summary, bump, onChanged, onOpen}: {
  summary: CtlSummary; bump: number; onChanged: () => void; onOpen: (articleId: string) => void;
}) {
  const pending = useData(s => api<{items: CtlCandidate[]}>('/controls/candidates', {signal: s}), [bump], 30000);
  const notices = useData(s => api<{items: CtlNotice[]}>('/controls/notices', {signal: s}), [bump]);
  const [dialog, setDialog] = useState<Dialog | null>(null);
  const {busy, run} = useAction();
  const update = summary.update;
  const items = pending.data?.items || [];
  const done = () => { pending.reload(); onChanged(); };
  if (!update) return <ErrorNote message={t('后台服务还是旧版本：请先运行 .\\stop.ps1，再运行 .\\start.ps1 -Background 重启服务。',
    'The service is still the previous version: run .\\stop.ps1 and then .\\start.ps1 -Background to restart it.')}/>;

  const review = (c: CtlCandidate) => {
    if (c.plan.kind === 'listing') return setDialog({kind: 'import', candidate: c});
    const targets = c.plan.changes.flatMap(ch => ch.targets.map(n => n.id));
    setDialog({kind: 'status', preselect: [...new Set([...targets, ...(c.parsed.refs || []).map(r => r.id)])],
      since: c.plan.changes[0]?.since || c.parsed.effective || undefined,
      basisDraft: {kind: c.plan.notice.kind, number: c.plan.notice.number, title: c.title, issued: c.plan.notice.issued || (c.published || '').slice(0, 10),
        url: c.url, article_id: c.id}});
  };

  return <div className="ctl-updates-page">
    <UpdateSettings update={update} onSaved={onChanged}/>

    <section className="glass panel candidates">
      <div className="panel-head"><h2><IconBuoy size={19}/>{items.length
        ? t(`待处理 ${items.length} 条`, `${items.length} waiting`) : t('待处理', 'Waiting')}</h2></div>
      {pending.error ? <ErrorNote message={pending.error} onRetry={pending.reload}/> : !pending.data ? <Loading/> : !items.length
        ? <p className="muted small cand-empty">{t('没有待处理的公告。标题提到“管控名单”或“关注名单”的新发布会出现在这里。',
          'Nothing waiting. New pages whose titles mention the control list or the watch list appear here.')}</p>
        : <div className="cand-list">{items.map(c => <CandidateCard key={c.id} c={c} mode={update.mode} busy={busy}
          onRead={() => onOpen(c.id)} onReview={() => review(c)}
          onApply={() => run('apply:' + c.id, async () => { await post(`/controls/candidates/${c.id}/apply`); done(); },
            t('已按识别结果录入', 'Recorded as recognised'))}
          onDismiss={() => run('dismiss:' + c.id, async () => { await post(`/controls/candidates/${c.id}/dismiss`); done(); },
            t('已标记为不需要录入', 'Marked as not needed'))}/>)}</div>}
    </section>

    {update.recent.length ? <section className="glass panel">
      <div className="panel-head"><h2>{t('最近 7 天的自动更新', 'Automatic updates in the last 7 days')}</h2></div>
      <ul className="log-list ctl-log recent-auto">{update.recent.map(item => <li key={item.id}>
        <span className="pill teal">{t('自动更新', 'Automatic')}</span>
        <span className="log-text">{logText(item)}</span>
        <span className="recent-side"><time>{fullTime(item.at)}</time><UndoButton item={item} onDone={done}/></span>
      </li>)}</ul>
    </section> : null}

    {dialog?.kind === 'import' ? <BatchAddDialog candidate={dialog.candidate} summary={summary} onClose={() => setDialog(null)} onDone={done}/> : null}
    {dialog?.kind === 'status' && notices.data ? <StatusFromNotices notices={notices.data.items} preselect={dialog.preselect} basisDraft={dialog.basisDraft}
      since={dialog.since} onClose={() => setDialog(null)} onDone={done}/> : null}
  </div>;
}
