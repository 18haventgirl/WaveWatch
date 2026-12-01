import {useEffect, useRef, useState} from 'react';
import {Pencil, Trash2, X} from 'lucide-react';
import {api, del, type CtlEntityDetail, type CtlSummary} from '../../api';
import {fullTime} from '../../format';
import {useData, useHotkeys} from '../../hooks';
import {t} from '../../i18n';
import {Button, Confirm, ErrorNote, Loading} from '../../ui';
import {EntityForm, StatusDialog} from './dialogs';
import {ListTag, listName, logText, names, NoticeLink, noticeKindLabel, regionName, stateLabel, StatePill, stateSentence, stateTone} from './shared';

export default function EntitySheet({id, summary, onClose, onChanged, onOpen}: {
  id: number; summary: CtlSummary; onClose: () => void; onChanged: () => void; onOpen: (articleId: string) => void;
}) {
  const {data, error, reload, setData} = useData(s => api<CtlEntityDetail>('/controls/entities/' + id, {signal: s}), [id]);
  const [dialog, setDialog] = useState<'' | 'edit' | 'status' | 'delete'>('');
  const sheet = useRef<HTMLElement>(null);
  // Esc closes this sheet, unless an official text opened from it is showing on top.
  useHotkeys({Escape: () => { if (!location.hash.startsWith('#/article/')) onClose(); }}, !dialog);
  useEffect(() => { sheet.current?.focus(); }, [id]);
  const done = () => { reload(); onChanged(); };

  const [main, other] = data ? names(data) : ['', ''];
  return <div className="sheet-backdrop" onMouseDown={e => { if (e.target === e.currentTarget) onClose(); }}>
    <aside className="sheet glass" ref={sheet} tabIndex={-1} role="dialog" aria-modal="true" aria-label={t('名单条目', 'List entry')}>
      <div className="sheet-top">
        <div className="sheet-tags">{data ? <><ListTag l={data.list}/><StatePill entity={data}/></> : null}</div>
        <button className="icon-btn" onClick={onClose} aria-label={t('关闭（Esc）', 'Close (Esc)')}><X size={19}/></button>
      </div>
      {error ? <ErrorNote message={error} onRetry={reload}/> : !data ? <Loading/> : <>
        <h1 className="sheet-title">{main}</h1>
        {other ? <p className="sheet-sub">{other}</p> : null}

        <div className={'state-callout tone-' + stateTone(data.state, data.list)}>
          <b>{stateLabel(data.state, data.list)}{data.suspension_ended ? t('（暂停期已结束）', ' (suspension ended)') : ''}</b>
          <span>{stateSentence(data)}{t('。', '.')}{data.status_note && !/^列入/.test(data.status_note) ? ' ' + data.status_note : ''}</span>
          {data.status_basis && data.status_basis.id !== data.notice_id ? <span>{t('依据：', 'Basis: ')}<NoticeLink n={data.status_basis} onOpen={onOpen}/></span> : null}
        </div>

        <div className="sheet-actions">
          <Button icon={<Pencil size={15}/>} onClick={() => setDialog('edit')}>{t('修改', 'Edit')}</Button>
          <Button onClick={() => setDialog('status')}>{t('调整状态', 'Change status')}</Button>
          <Button variant="quiet" icon={<Trash2 size={15}/>} onClick={() => setDialog('delete')}>{t('删除', 'Delete')}</Button>
        </div>

        <dl className="entity-facts">
          <div><dt>{t('名单', 'List')}</dt><dd>{listName(data.list)}</dd></div>
          <div><dt>{t('国家/地区', 'Region')}</dt><dd>{regionName(data.region) || '—'}</dd></div>
          <div><dt>{t('列入日期', 'Listed on')}</dt><dd>{data.listed_on}</dd></div>
          <div><dt>{t('依据公告', 'Listed by')}</dt><dd>{data.notice ? <NoticeLink n={data.notice} onOpen={onOpen}/> : '—'}</dd></div>
          {data.address ? <div className="wide"><dt>{t('地址', 'Address')}</dt><dd>{data.address}</dd></div> : null}
          {data.aliases.length ? <div className="wide"><dt>{t('其他名称', 'Other names')}</dt><dd>{data.aliases.join(t('；', '; '))}</dd></div> : null}
          {data.note ? <div className="wide"><dt>{t('备注', 'Note')}</dt><dd>{data.note}</dd></div> : null}
        </dl>

        {data.measures ? <><h3 className="mini-title">{t('公告规定的措施', 'Measures in the notice')}</h3>
          <p className="measures">{data.measures}</p></> : null}

        <h3 className="mini-title">{t('状态记录', 'Status history')}</h3>
        <ol className="state-timeline">{data.history.map(h => <li key={h.id} className={'tone-' + stateTone(h.status, data.list)}>
          <span className="when">{h.since}{h.until ? ` → ${h.until}` : ''}</span>
          <span className="what"><b>{stateLabel(h.status, data.list)}</b>{h.note ? <span>{/^列入/.test(h.note) ? t(h.note, `Added to the ${listName(data.list).toLowerCase()}`) : h.note}</span> : null}
            {h.title ? <span className="muted small">{h.kind ? noticeKindLabel(h.kind) + t('：', ': ') : ''}
              <NoticeLink n={{kind: h.kind || 'other', number: h.number || '', title: h.title, issued: h.issued || '', url: h.url || '', article_id: h.article_id}} onOpen={onOpen}/></span> : null}</span>
        </li>)}</ol>

        <h3 className="mini-title">{t('修改记录', 'Edit history')}</h3>
        {data.log.length ? <ul className="log-list">{data.log.map(l => <li key={l.id}><span className="pill">{l.action === 'create' ? t('新增', 'Added') : t('修改', 'Edited')}</span>
          <span>{logText(l)}</span><time>{fullTime(l.at)}</time></li>)}</ul>
          : <p className="muted small">{t(`这个条目由初始名单导入，之后没有手工修改。录入时间 ${fullTime(data.created)}。`, `Loaded with the initial lists and not edited since. Recorded ${fullTime(data.created)}.`)}</p>}
      </>}
    </aside>
    {data && dialog === 'edit' ? <EntityForm entity={data} summary={summary} onClose={() => setDialog('')} onSaved={saved => { setData(saved); onChanged(); }}/> : null}
    {data && dialog === 'status' ? <StatusDialog targets={[{id: data.id, name: main}]} onClose={() => setDialog('')} onDone={done}/> : null}
    {data && dialog === 'delete' ? <Confirm title={t('删除这个条目？', 'Delete this entry?')} action={t('删除', 'Delete')} danger onClose={() => setDialog('')}
      onConfirm={async () => { await del(`/controls/entities/${data.id}`); onChanged(); onClose(); }}>
      <p>{t(`将从${listName(data.list)}删除「${main}」及其状态记录。删除只用于纠正录错的条目；`, `"${main}" and its status history will be deleted from the ${listName(data.list).toLowerCase()}. Deleting is only for correcting mistakes; `)}
        <b>{t('如果是官方移出名单，请用“调整状态”改为“已移出”。', 'if it was officially removed, use "Change status" and choose "Removed".')}</b></p>
      <p className="muted small">{t('删除会记入变更记录。', 'The deletion is kept in the change log.')}</p>
    </Confirm> : null}
  </div>;
}
