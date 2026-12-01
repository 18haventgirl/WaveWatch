import {useEffect, useState} from 'react';
import {ExternalLink, FileText, Pencil, Plus, Trash2} from 'lucide-react';
import {api, del, post, type CtlCandidate, type CtlEntity, type CtlNotice, type CtlSummary, type Page} from '../../api';
import {useData} from '../../hooks';
import {t} from '../../i18n';
import {IconBuoy} from '../../icons';
import {Button, Confirm, Empty, ErrorNote, Loading, Modal, useAction} from '../../ui';
import {BatchAddDialog, NoticeDialog, StatusDialog, type NoticeDraft} from './dialogs';
import {listName, names, noticeKindLabel, noticeName} from './shared';

type Target = {id: number; name: string};

/** Pick the announcements a statement is about; all their entries get the new status. */
function StatusFromNotices({notices, preselect, basisDraft, since, skipPick, onClose, onDone}: {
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

type Dialog =
  | {kind: 'import'; candidate: CtlCandidate}
  | {kind: 'status'; preselect: number[]; basisDraft?: Partial<NoticeDraft>; since?: string; skipPick?: boolean}
  | {kind: 'notice'; notice?: CtlNotice}
  | {kind: 'delete'; notice: CtlNotice};

export default function NoticesTab({summary, bump, onChanged, onOpen, showEntities}: {
  summary: CtlSummary; bump: number; onChanged: () => void; onOpen: (articleId: string) => void; showEntities: (noticeId: number, label: string) => void;
}) {
  const notices = useData(s => api<{items: CtlNotice[]}>('/controls/notices', {signal: s}), [bump]);
  const pending = useData(s => api<{items: CtlCandidate[]}>('/controls/candidates', {signal: s}), [bump], 60000);
  const [dialog, setDialog] = useState<Dialog | null>(null);
  const {busy, run} = useAction();
  const close = () => setDialog(null);
  const items = notices.data?.items || [];

  return <div className="ctl-notices-page">
    {pending.data?.items.length ? <section className="glass panel candidates">
      <div className="panel-head"><h2><IconBuoy size={19}/>{t(`监测到 ${pending.data.items.length} 条与名单有关的新信息`, `${pending.data.items.length} new item(s) about the lists`)}</h2></div>
      <p className="field-hint">{t('标题提到“管控名单”或“关注名单”的新文章会出现在这里。列入新实体的公告可以直接导入；暂停、停止执行之类的说明请据此调整状态。',
        'New articles whose titles mention the control or watch list appear here. Import announcements that list new entities; use statements about suspensions or lifting to change statuses.')}</p>
      <div className="cand-list">{pending.data.items.map(c => <div key={c.id} className="cand-row">
        <span className="cand-main"><b>{c.title}</b>
          <small>{(c.published || '').slice(0, 10)}{c.parsed.entries.length
            ? t(`，识别到 ${c.parsed.entries.length} 个条目${c.parsed.list ? `（${listName(c.parsed.list)}）` : ''}`,
              `; ${c.parsed.entries.length} entries found${c.parsed.list ? ` (${listName(c.parsed.list).toLowerCase()})` : ''}`)
            : c.saved ? t('，没有名单条目，可能是对已列入条目的调整', '; no entries, probably a change to listed entries') : t('，正文还没有保存', '; text not saved yet')}
            {c.parsed.refs?.length ? t(`，提到 ${c.parsed.refs.map(r => r.number).join('、')}`, `; mentions ${c.parsed.refs.map(r => r.number).join(', ')}`) : ''}</small></span>
        <span className="cand-actions">
          {c.parsed.entries.length ? <Button small variant="primary" onClick={() => setDialog({kind: 'import', candidate: c})}>{t('导入名单', 'Import entries')}</Button>
            : <Button small variant="primary" onClick={() => setDialog({kind: 'status', preselect: (c.parsed.refs || []).map(r => r.id),
              since: c.parsed.effective || undefined,
              basisDraft: {kind: 'statement', title: c.title, issued: c.parsed.issued || (c.published || '').slice(0, 10), url: c.url, article_id: c.id}})}>
              {t('据此调整状态', 'Change status per this')}</Button>}
          <Button small variant="quiet" icon={<FileText size={14}/>} onClick={() => onOpen(c.id)}>{t('阅读原文', 'Read')}</Button>
          <Button small variant="quiet" busy={busy === c.id} onClick={() => run(c.id, async () => { await post(`/controls/candidates/${c.id}/dismiss`); pending.reload(); onChanged(); },
            t('已标记为不需要录入', 'Marked as not needed'))}>{t('不需要录入', 'Not needed')}</Button>
        </span>
      </div>)}</div>
    </section> : null}

    <section className="glass panel">
      <div className="panel-head"><h2>{t('公告和答记者问', 'Notices and statements')}</h2>
        <Button small icon={<Plus size={15}/>} onClick={() => setDialog({kind: 'notice'})}>{t('新增公告', 'New notice')}</Button></div>
      {notices.error ? <ErrorNote message={notices.error} onRetry={notices.reload}/> : !notices.data ? <Loading/>
        : !items.length ? <Empty title={t('还没有公告', 'No notices yet')}>{t('名单条目的依据会列在这里。', 'The notices behind the entries are listed here.')}</Empty> :
        <div className="notice-list">{items.map(n => <div key={n.id} className="notice-row">
          <span className="notice-date">{n.issued}</span>
          <span className="notice-main">
            <span className="notice-title"><span className={'pill' + (n.kind === 'announcement' ? ' blue' : '')}>{noticeKindLabel(n.kind)}</span>
              {n.article_id ? <button className="link-title" onClick={() => onOpen(n.article_id!)}>{n.title}</button>
                : n.url ? <a className="link-title" href={n.url} target="_blank" rel="noreferrer">{n.title}<ExternalLink size={12}/></a> : <b>{n.title}</b>}</span>
            <small>{[
              ...Object.entries(n.lists).map(([l, c]) => t(`列入${listName(l as 'control' | 'watch')} ${c} 个`, `${c} added to the ${listName(l as 'control' | 'watch').toLowerCase()}`)),
              n.adjusted ? t(`调整 ${n.adjusted} 个条目的状态`, `changed the status of ${n.adjusted}`) : '',
              n.effective && n.effective !== n.issued ? t(`${n.effective} 起施行`, `effective ${n.effective}`) : '',
            ].filter(Boolean).join(t('；', '; '))}</small>
            {n.note ? <small className="muted">{n.note}</small> : null}
          </span>
          <span className="notice-actions">
            {n.listed || n.adjusted ? <Button small variant="quiet" onClick={() => showEntities(n.id, noticeName(n))}>{t('查看条目', 'Entries')}</Button> : null}
            {n.listed ? <Button small variant="quiet" onClick={() => setDialog({kind: 'status', preselect: [n.id], skipPick: true})}>{t('调整状态', 'Change status')}</Button> : null}
            <button className="icon-btn" onClick={() => setDialog({kind: 'notice', notice: n})} aria-label={t('修改公告', 'Edit notice')}><Pencil size={15}/></button>
            {!n.listed && !n.adjusted ? <button className="icon-btn" onClick={() => setDialog({kind: 'delete', notice: n})} aria-label={t('删除公告', 'Delete notice')}><Trash2 size={15}/></button> : null}
          </span>
        </div>)}</div>}
    </section>

    {dialog?.kind === 'import' ? <BatchAddDialog candidate={dialog.candidate} summary={summary} onClose={close} onDone={onChanged}/> : null}
    {dialog?.kind === 'status' ? <StatusFromNotices notices={items} preselect={dialog.preselect} basisDraft={dialog.basisDraft} since={dialog.since} skipPick={dialog.skipPick}
      onClose={close} onDone={onChanged}/> : null}
    {dialog?.kind === 'notice' ? <NoticeDialog notice={dialog.notice} onClose={close} onSaved={onChanged}/> : null}
    {dialog?.kind === 'delete' ? <Confirm title={t('删除这条公告？', 'Delete this notice?')} action={t('删除', 'Delete')} danger onClose={close}
      onConfirm={async () => { await del(`/controls/notices/${dialog.notice.id}`); onChanged(); }}>
      <p>{dialog.notice.title}</p></Confirm> : null}
  </div>;
}
