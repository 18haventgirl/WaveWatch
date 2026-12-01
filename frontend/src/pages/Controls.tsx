import {useCallback, useState} from 'react';
import {api, type CtlStatus, type CtlSummary, type ListId} from '../api';
import {clock} from '../format';
import {useData, useStored} from '../hooks';
import {t} from '../i18n';
import {IconBuoy} from '../icons';
import {Button, Dot, ErrorNote, Loading, Segmented} from '../ui';
import EntitySheet from './controls/EntitySheet';
import ListTab, {noFilters, type ListFilters} from './controls/ListTab';
import LogTab from './controls/LogTab';
import NoticesTab from './controls/NoticesTab';
import SearchTab from './controls/SearchTab';
import {logText} from './controls/shared';
import UpdatesTab from './controls/UpdatesTab';

type Tab = 'search' | 'list' | 'updates' | 'notices' | 'log';

const daysUntil = (day: string, today: string) => Math.round((Date.parse(day) - Date.parse(today)) / 86400000);

export default function Controls({onOpen, refreshKey, onChanged}: {onOpen: (articleId: string) => void; refreshKey: number; onChanged: () => void}) {
  const [tab, setTab] = useStored<Tab>('wavewatch.controls.tab', 'search');
  const [bump, setBump] = useState(0);
  const [entity, setEntity] = useState<number | null>(null);
  const [filters, setFilters] = useState<ListFilters>(noFilters);
  const summary = useData(s => api<CtlSummary>('/controls/summary', {signal: s}), [refreshKey, bump], 60000);
  // Changes reload this page and the shell (the badge in the sidebar counts unrecorded announcements).
  const changed = useCallback(() => { setBump(b => b + 1); onChanged(); }, [onChanged]);

  if (!summary.data) return summary.error ? <ErrorNote message={summary.error} onRetry={summary.reload}/> : <Loading/>;
  const data = summary.data;
  const [control, watch] = data.lists;
  const show = (list: '' | ListId, state: '' | CtlStatus) => { setFilters({...noFilters, list, state}); setTab('list'); };
  const ending = data.suspensions.map(s => ({...s, days: daysUntil(s.until, data.today)})).filter(s => s.days <= 14);
  const update = data.update;
  // Automatic updates of the last three days stay in view until someone has had a chance to see them.
  const fresh = update ? update.recent.filter(r => r.at > Date.now() / 1000 - 3 * 86400) : [];

  return <div className="page controls-page">
    <header className="page-head">
      <div><h1>{t('管控名单', 'Control lists')}</h1>
        <p>{t('依据商务部公告整理的出口管制管控名单和关注名单。输入名称即可查到是否被管控；名单有变化时在这里维护，每次修改都有记录。',
          'MOFCOM\'s export control list and watch list, compiled from its notices. Type a name to see whether it is listed; maintain the lists here when they change, with every edit recorded.')}</p>
        {update ? <button className={'update-chip' + (update.mode === 'auto' ? ' on' : '')} onClick={() => setTab('updates')}>
          <Dot tone={update.mode === 'auto' ? 'live' : 'idle'}/>
          <b>{update.mode === 'auto' ? t('自动更新', 'Automatic updates') : t('手动更新', 'Manual updates')}</b>
          <span>{t(`官网上次检查 ${clock(update.monitor.last_check)}`, `site last checked ${clock(update.monitor.last_check)}`)}</span>
        </button> : null}</div>
      <div className="ctl-figures">
        <button onClick={() => show('control', 'active')}><span>{t('管控中', 'In force')}</span><b className="fig-red">{control.active}</b></button>
        <button onClick={() => show('control', 'suspended')}><span>{t('暂停实施', 'Suspended')}</span><b className="fig-amber">{control.suspended}</b></button>
        <button onClick={() => show('control', 'lifted')}><span>{t('已停止执行', 'Lifted')}</span><b>{control.lifted}</b></button>
        {control.removed ? <button onClick={() => show('control', 'removed')}><span>{t('已移出', 'Removed')}</span><b>{control.removed}</b></button> : null}
        <button onClick={() => show('watch', '')}><span>{t('关注名单', 'Watch list')}</span><b className="fig-violet">{watch.total}</b></button>
      </div>
    </header>

    {data.pending || ending.length || fresh.length ? <div className="ctl-alerts">
      {fresh.length && tab !== 'updates' ? <div className="ctl-alert done"><IconBuoy size={20}/>
        <span>{clock(fresh[0].at)} {logText(fresh[0])}{fresh.length > 1 ? t(`，另有 ${fresh.length - 1} 次自动更新`, `, and ${fresh.length - 1} more`) : ''}</span>
        <Button small variant="quiet" onClick={() => setTab('updates')}>{t('查看', 'View')}</Button></div> : null}
      {data.pending && tab !== 'updates' ? <div className="ctl-alert"><IconBuoy size={20}/>
        <span>{t(`有 ${data.pending} 条与名单有关的新信息待处理。`, `${data.pending} new item(s) about the lists are waiting.`)}</span>
        <Button small onClick={() => setTab('updates')}>{t('去处理', 'Review')}</Button></div> : null}
      {ending.map(s => <div key={s.until} className={'ctl-alert' + (s.days < 0 ? ' warn' : '')}><IconBuoy size={20}/>
        <span>{s.days < 0
          ? t(`${s.count} 个条目的暂停期已于 ${s.until} 结束，没有录入延续的公告，现按恢复管控处理。请核实商务部是否发布了新的说明。`,
            `The suspension of ${s.count} entr${s.count === 1 ? 'y' : 'ies'} ended on ${s.until} with no extension recorded, so they count as in force again. Check whether MOFCOM has said more.`)
          : t(`${s.count} 个条目的暂停期将于 ${s.until} 结束（还有 ${s.days} 天）。`, `The suspension of ${s.count} entr${s.count === 1 ? 'y' : 'ies'} ends on ${s.until} (in ${s.days} days).`)}</span>
        <Button small variant="quiet" onClick={() => show('control', s.days < 0 ? 'active' : 'suspended')}>{t('查看', 'View')}</Button></div>)}
    </div> : null}

    <div className="subbar">
      <Segmented<Tab> label={t('管控名单', 'Control lists')} value={tab} onChange={setTab} options={[
        {value: 'search', label: t('查询', 'Search')},
        {value: 'list', label: t('名单', 'Lists'), count: control.total + watch.total},
        {value: 'updates', label: t('更新', 'Updates'), count: data.pending || undefined},
        {value: 'notices', label: t('公告', 'Notices'), count: data.notices},
        {value: 'log', label: t('变更记录', 'Change log')}]}/>
    </div>

    {tab === 'search' ? <SearchTab summary={data} onEntity={setEntity} onOpen={onOpen}/> : null}
    {tab === 'list' ? <ListTab summary={data} filters={filters} setFilters={setFilters} onEntity={setEntity} bump={bump} onChanged={changed}/> : null}
    {tab === 'updates' ? <UpdatesTab summary={data} bump={bump} onChanged={changed} onOpen={onOpen}/> : null}
    {tab === 'notices' ? <NoticesTab bump={bump} onChanged={changed} onOpen={onOpen}
      showEntities={(notice, label) => { setFilters({...noFilters, notice, noticeLabel: label}); setTab('list'); }}/> : null}
    {tab === 'log' ? <LogTab bump={bump} onEntity={setEntity} onChanged={changed}/> : null}

    {entity !== null ? <EntitySheet id={entity} summary={data} onClose={() => setEntity(null)} onChanged={changed} onOpen={onOpen}/> : null}
  </div>;
}
