import {useEffect, useState} from 'react';
import {ClipboardPaste, Download, Plus, Search, X} from 'lucide-react';
import {api, type CtlEntity, type CtlStatus, type CtlSummary, type ListId, type Page} from '../../api';
import {useData} from '../../hooks';
import {t} from '../../i18n';
import {Button, Empty, ErrorNote, Loading, Pager, useDebounced} from '../../ui';
import {IconLists} from '../../icons';
import {BatchAddDialog, EntityForm, StatusDialog} from './dialogs';
import {LISTS, ListTag, listName, names, noticeName, regionName, stateLabel, StatePill, STATES} from './shared';

export type ListFilters = {list: '' | ListId; state: '' | CtlStatus; region: string; notice: number | null; noticeLabel: string};
export const noFilters: ListFilters = {list: '', state: '', region: '', notice: null, noticeLabel: ''};

function stateNote(e: CtlEntity): string {
  if (e.suspension_ended) return t(`暂停期已于 ${e.status_until} 结束`, `suspension ended ${e.status_until}`);
  if (e.state === 'suspended') return e.status_until ? t(`至 ${e.status_until}`, `until ${e.status_until}`) : '';
  if (e.state === 'lifted' || e.state === 'removed') return t(`自 ${e.status_since}`, `since ${e.status_since}`);
  return '';
}

export default function ListTab({summary, filters, setFilters, onEntity, bump, onChanged}: {
  summary: CtlSummary; filters: ListFilters; setFilters: (f: ListFilters) => void; onEntity: (id: number) => void; bump: number; onChanged: () => void;
}) {
  const [query, setQuery] = useState('');
  const [page, setPage] = useState(1);
  const [selected, setSelected] = useState<Map<number, string>>(new Map());
  const [dialog, setDialog] = useState<'' | 'new' | 'batch' | 'status'>('');
  const q = useDebounced(query.trim());
  useEffect(() => { setPage(1); }, [q, filters]);

  const {data, error, reload} = useData(signal => {
    const params = new URLSearchParams({q, list: filters.list, state: filters.state, region: filters.region, page: String(page), size: '50',
      ...(filters.notice ? {notice: String(filters.notice)} : {})});
    return api<Page<CtlEntity>>('/controls/entities?' + params, {signal});
  }, [q, filters, page, bump]);
  const items = data?.items || [];
  const set = <K extends keyof ListFilters>(k: K, v: ListFilters[K]) => setFilters({...filters, [k]: v});

  const toggle = (e: CtlEntity) => setSelected(prev => {
    const next = new Map(prev);
    if (next.has(e.id)) next.delete(e.id); else next.set(e.id, names(e)[0]);
    return next;
  });
  const pageSelected = items.length > 0 && items.every(e => selected.has(e.id));
  const togglePage = () => setSelected(prev => {
    const next = new Map(prev);
    items.forEach(e => pageSelected ? next.delete(e.id) : next.set(e.id, names(e)[0]));
    return next;
  });
  const changed = () => { reload(); onChanged(); };

  return <div className="ctl-list-page">
    <div className="toolbar glass">
      <label className="search grow"><Search size={16}/><input value={query} onChange={e => setQuery(e.target.value)}
        placeholder={t('按名称、其他名称或地址筛选', 'Filter by name, other name or address')} aria-label={t('筛选名单', 'Filter the list')}/>
        {query ? <button onClick={() => setQuery('')} aria-label={t('清除', 'Clear')}><X size={14}/></button> : null}</label>
      <select value={filters.list} onChange={e => set('list', e.target.value as ListFilters['list'])} aria-label={t('名单', 'List')}>
        <option value="">{t('全部名单', 'All lists')}</option>{LISTS.map(l => <option key={l} value={l}>{listName(l)}</option>)}</select>
      <select value={filters.state} onChange={e => set('state', e.target.value as ListFilters['state'])} aria-label={t('状态', 'Status')}>
        <option value="">{t('全部状态', 'Any status')}</option>{STATES.map(s => <option key={s} value={s}>{stateLabel(s)}</option>)}</select>
      <select value={filters.region} onChange={e => set('region', e.target.value)} aria-label={t('国家/地区', 'Region')}>
        <option value="">{t('全部国家/地区', 'All regions')}</option>
        {summary.regions.map(r => <option key={r.region} value={r.region}>{regionName(r.region)}（{r.count}）</option>)}</select>
      <div className="toolbar-actions">
        <Button small icon={<Plus size={15}/>} onClick={() => setDialog('new')}>{t('新增条目', 'New entry')}</Button>
        <Button small icon={<ClipboardPaste size={15}/>} onClick={() => setDialog('batch')}>{t('批量添加', 'Add several')}</Button>
        <a className="btn btn-quiet btn-small" href={`/api/controls/export.csv?list=${filters.list}`} download>
          <Download size={15}/>{t('导出 CSV', 'Export CSV')}</a>
      </div>
    </div>

    {filters.notice || selected.size ? <div className="subbar chips-bar">
      {filters.notice ? <span className="chip">{t('依据：', 'Notice: ')}{filters.noticeLabel}
        <button onClick={() => setFilters({...filters, notice: null, noticeLabel: ''})} aria-label={t('取消这个筛选', 'Remove this filter')}><X size={12}/></button></span> : null}
      {selected.size ? <span className="selection">
        <b>{t(`已选 ${selected.size} 个`, `${selected.size} selected`)}</b>
        <Button small variant="primary" onClick={() => setDialog('status')}>{t('调整状态', 'Change status')}</Button>
        <Button small variant="quiet" onClick={() => setSelected(new Map())}>{t('取消选择', 'Clear selection')}</Button>
      </span> : null}
    </div> : null}

    {error ? <ErrorNote message={error} onRetry={reload}/> : null}
    <section className="glass panel ctl-table">
      {!data ? <Loading/> : !items.length ? <Empty icon={<IconLists size={26}/>} title={t('没有符合条件的条目', 'No matching entries')}>
        {t('换一个关键词，或者放宽名单、状态和地区。', 'Try another keyword, or widen the list, status and region.')}</Empty> : <>
        <div className="ctl-row ctl-head">
          <input type="checkbox" checked={pageSelected} onChange={togglePage} aria-label={t('选择本页全部', 'Select this page')}/>
          <div className="ctl-cells"><span>{t('名称', 'Name')}</span><span>{t('国家/地区', 'Region')}</span><span>{t('列入日期', 'Listed')}</span>
            <span>{t('依据', 'Basis')}</span><span>{t('状态', 'Status')}</span></div>
        </div>
        {items.map(e => {
          const [main, other] = names(e);
          return <div key={e.id} className={'ctl-row' + (selected.has(e.id) ? ' selected' : '')}>
            <input type="checkbox" checked={selected.has(e.id)} onChange={() => toggle(e)} aria-label={t('选择 ', 'Select ') + main}/>
            <button className="ctl-cells" onClick={() => onEntity(e.id)}>
              <span className="ctl-names"><b>{main}</b>{other ? <small>{other}</small> : null}</span>
              <span className="ctl-region">{regionName(e.region) || '—'}</span>
              <span className="ctl-date">{e.listed_on}</span>
              <span className="ctl-basis"><ListTag l={e.list}/>{e.notice ? noticeName(e.notice) : '—'}</span>
              <span className="ctl-state"><StatePill entity={e}/><small>{stateNote(e)}</small></span>
            </button>
          </div>;
        })}
      </>}
      {data ? <Pager page={page} total={data.total} size={data.size} onPage={setPage}/> : null}
    </section>

    {dialog === 'new' ? <EntityForm summary={summary} onClose={() => setDialog('')} onSaved={saved => { changed(); onEntity(saved.id); }}/> : null}
    {dialog === 'batch' ? <BatchAddDialog summary={summary} onClose={() => setDialog('')} onDone={changed}/> : null}
    {dialog === 'status' ? <StatusDialog targets={[...selected].map(([id, name]) => ({id, name}))} onClose={() => setDialog('')}
      onDone={() => { setSelected(new Map()); changed(); }}/> : null}
  </div>;
}
