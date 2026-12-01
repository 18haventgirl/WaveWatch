import {useState} from 'react';
import {api, type CtlLog, type Page} from '../../api';
import {fullTime} from '../../format';
import {useData} from '../../hooks';
import {t} from '../../i18n';
import {IconRuns} from '../../icons';
import {Empty, ErrorNote, Loading, Pager} from '../../ui';
import {logText, UndoButton, undoable} from './shared';

const ACTIONS: Record<string, [string, string, string]> = {
  seed: ['导入', 'Loaded', 'teal'], create: ['新增', 'Added', 'blue'], batch_add: ['批量添加', 'Added', 'blue'], update: ['修改', 'Edited', ''],
  status: ['状态', 'Status', 'amber'], delete: ['删除', 'Deleted', 'red'], notice_create: ['公告', 'Notice', ''], notice_update: ['公告', 'Notice', ''],
  notice_delete: ['公告', 'Notice', 'red'], dismiss: ['忽略', 'Set aside', ''], import: ['录入', 'Recorded', 'blue'],
  auto_dismiss: ['自动忽略', 'Set aside', ''], hold: ['待确认', 'To check', 'amber'], undo: ['撤销', 'Undone', 'red'], settings: ['设置', 'Settings', ''],
};

function label(item: CtlLog): [string, string, string] {
  if (item.action === 'import' && item.detail.auto) return ['自动更新', 'Automatic', 'teal'];
  return ACTIONS[item.action] || [item.action, item.action, ''];
}

export default function LogTab({bump, onEntity, onChanged}: {bump: number; onEntity: (id: number) => void; onChanged: () => void}) {
  const [page, setPage] = useState(1);
  const {data, error, reload} = useData(s => api<Page<CtlLog>>(`/controls/log?page=${page}`, {signal: s}), [page, bump]);
  return <section className="glass panel">
    <div className="panel-head"><h2>{t('变更记录', 'Change log')}</h2>
      <span className="muted small">{t('名单的每一次新增、修改、状态调整和删除都记录在这里，自动更新也不例外。', 'Every addition, edit, status change and deletion is recorded here, automatic ones included.')}</span></div>
    {error ? <ErrorNote message={error} onRetry={reload}/> : !data ? <Loading/> : !data.items.length
      ? <Empty icon={<IconRuns size={26}/>} title={t('还没有变更', 'No changes yet')}/> :
      <ul className="log-list ctl-log">{data.items.map(item => {
        const [zh, en, tone] = label(item);
        const open = item.entity_id && item.action !== 'delete' ? () => onEntity(item.entity_id!) : undefined;
        return <li key={item.id} className={item.detail.undone ? 'undone' : undefined}>
          <span className={'pill ' + tone}>{t(zh, en)}</span>
          {open ? <button className="log-text link-title" onClick={open}>{logText(item)}</button> : <span className="log-text">{logText(item)}</span>}
          <span className="log-side">
            {item.detail.undone ? <span className="pill muted">{t('已撤销', 'Undone')}</span>
              : undoable(item) ? <UndoButton item={item} onDone={() => { reload(); onChanged(); }}/> : null}
            <time>{fullTime(item.at)}</time></span>
        </li>;
      })}</ul>}
    {data ? <Pager page={page} total={data.total} size={data.size} onPage={setPage}/> : null}
  </section>;
}
