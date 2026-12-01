import {useState} from 'react';
import {ExternalLink, Pencil, Plus, Trash2} from 'lucide-react';
import {api, del, type CtlNotice} from '../../api';
import {useData} from '../../hooks';
import {t} from '../../i18n';
import {Button, Confirm, Empty, ErrorNote, Loading} from '../../ui';
import {NoticeDialog, StatusFromNotices} from './dialogs';
import {listName, noticeKindLabel, noticeName} from './shared';

type Dialog =
  | {kind: 'status'; notice: number}
  | {kind: 'notice'; notice?: CtlNotice}
  | {kind: 'delete'; notice: CtlNotice};

export default function NoticesTab({bump, onChanged, onOpen, showEntities}: {
  bump: number; onChanged: () => void; onOpen: (articleId: string) => void; showEntities: (noticeId: number, label: string) => void;
}) {
  const notices = useData(s => api<{items: CtlNotice[]}>('/controls/notices', {signal: s}), [bump]);
  const [dialog, setDialog] = useState<Dialog | null>(null);
  const close = () => setDialog(null);
  const items = notices.data?.items || [];

  return <div className="ctl-notices-page">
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
            {n.listed ? <Button small variant="quiet" onClick={() => setDialog({kind: 'status', notice: n.id})}>{t('调整状态', 'Change status')}</Button> : null}
            <button className="icon-btn" onClick={() => setDialog({kind: 'notice', notice: n})} aria-label={t('修改公告', 'Edit notice')}><Pencil size={15}/></button>
            {!n.listed && !n.adjusted ? <button className="icon-btn" onClick={() => setDialog({kind: 'delete', notice: n})} aria-label={t('删除公告', 'Delete notice')}><Trash2 size={15}/></button> : null}
          </span>
        </div>)}</div>}
    </section>

    {dialog?.kind === 'status' ? <StatusFromNotices notices={items} preselect={[dialog.notice]} skipPick onClose={close} onDone={onChanged}/> : null}
    {dialog?.kind === 'notice' ? <NoticeDialog notice={dialog.notice} onClose={close} onSaved={onChanged}/> : null}
    {dialog?.kind === 'delete' ? <Confirm title={t('删除这条公告？', 'Delete this notice?')} action={t('删除', 'Delete')} danger onClose={close}
      onConfirm={async () => { await del(`/controls/notices/${dialog.notice.id}`); onChanged(); }}>
      <p>{dialog.notice.title}</p></Confirm> : null}
  </div>;
}
