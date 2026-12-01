import {ExternalLink, FileText} from 'lucide-react';
import type {CtlEntity, CtlLog, CtlStatus, ListId, MatchReason, NoticeKind, NoticeRef} from '../../api';
import {list} from '../../format';
import {isEn, t} from '../../i18n';

export const LISTS: ListId[] = ['control', 'watch'];
export const STATES: CtlStatus[] = ['active', 'suspended', 'lifted', 'removed'];

export const listName = (l: ListId) => l === 'control' ? t('出口管制管控名单', 'Export control list') : t('关注名单', 'Watch list');
export const listShort = (l: ListId) => l === 'control' ? t('管控名单', 'Control list') : t('关注名单', 'Watch list');

export function stateLabel(state: CtlStatus, l: ListId = 'control'): string {
  return {
    active: l === 'watch' ? t('关注中', 'On watch') : t('管控中', 'In force'),
    suspended: t('暂停实施', 'Suspended'), lifted: t('已停止执行', 'Lifted'), removed: t('已移出', 'Removed'),
  }[state];
}

/** Colour family for a status: red = in force, amber = watch or suspended, grey = no longer applies. */
export function stateTone(state: CtlStatus, l: ListId): 'red' | 'amber' | 'muted' {
  if (state === 'active') return l === 'watch' ? 'amber' : 'red';
  return state === 'suspended' ? 'amber' : 'muted';
}

const REGIONS: Record<string, string> = {'美国': 'United States', '日本': 'Japan', '欧盟': 'EU', '台湾地区': 'Taiwan region'};
export const regionName = (r: string) => isEn() ? REGIONS[r] || r : r;

export function reasonLabel(reason: MatchReason): string {
  return {
    same: t('名称完全一致', 'Exact name'),
    same_core: t('忽略公司类型、大小写和标点后一致', 'Same name, ignoring company type, case and punctuation'),
    name_contains: t('名单上的名称包含查询内容', 'The listed name contains your query'),
    query_contains: t('查询内容包含名单上的名称', 'Your query contains the listed name'),
    similar: t('拼写相近', 'Similar spelling'),
    words: t('主要词语相同', 'Same key words'),
  }[reason];
}

export const fieldLabel = (f: 'name_zh' | 'name_en' | 'alias') =>
  ({name_zh: t('中文名称', 'Chinese name'), name_en: t('英文名称', 'English name'), alias: t('其他名称', 'Other name')})[f];

export const noticeKindLabel = (k: NoticeKind) =>
  ({announcement: t('公告', 'Announcement'), statement: t('答记者问', 'Statement'), other: t('其他', 'Other')})[k];

export const noticeName = (n: Pick<NoticeRef, 'number' | 'title'>) => n.number || n.title;

/** Main name first: Chinese in the Chinese interface, English in the English one. */
export function names(e: Pick<CtlEntity, 'name_zh' | 'name_en'>): [string, string] {
  const [a, b] = isEn() ? [e.name_en, e.name_zh] : [e.name_zh, e.name_en];
  return a ? [a, b] : [b, ''];
}

export function StatePill({entity}: {entity: Pick<CtlEntity, 'state' | 'list' | 'suspension_ended'>}) {
  return <span className={'pill ' + stateTone(entity.state, entity.list)}>{stateLabel(entity.state, entity.list)}
    {entity.suspension_ended ? t('（暂停期已结束）', ' (suspension ended)') : ''}</span>;
}

export function ListTag({l}: {l: ListId}) {
  return <span className={'list-tag list-' + l}>{listShort(l)}</span>;
}

/** Link to the official text: opens the monitored copy when there is one, otherwise the site. */
export function NoticeLink({n, onOpen}: {n: NoticeRef; onOpen: (articleId: string) => void}) {
  const label = noticeName(n);
  if (n.article_id) return <button className="link" onClick={() => onOpen(n.article_id!)} title={n.title}><FileText size={13}/>{label}</button>;
  if (n.url) return <a className="link" href={n.url} target="_blank" rel="noreferrer" title={n.title}>{label}<ExternalLink size={12}/></a>;
  return <span title={n.title}>{label}</span>;
}

/** The current status as a sentence, e.g. "暂停实施至 2027-01-09". */
export function stateSentence(e: CtlEntity): string {
  if (e.suspension_ended) return t(`暂停期已于 ${e.status_until} 结束，没有录入延续的公告，措施按恢复执行处理，请核实`,
    `The suspension ended on ${e.status_until} and no extension has been recorded, so the measures are treated as back in force; please check`);
  switch (e.state) {
    case 'suspended': return e.status_until ? t(`措施暂停实施，自 ${e.status_since} 起至 ${e.status_until}`, `Measures suspended from ${e.status_since} to ${e.status_until}`)
      : t(`措施自 ${e.status_since} 起暂停实施`, `Measures suspended since ${e.status_since}`);
    case 'lifted': return t(`相关措施自 ${e.status_since} 起停止执行`, `Measures lifted since ${e.status_since}`);
    case 'removed': return t(`自 ${e.status_since} 起移出${listName(e.list)}`, `Removed from the ${listName(e.list).toLowerCase()} on ${e.status_since}`);
    default: return t(`自 ${e.status_since} 起${e.list === 'watch' ? '列入关注名单' : '实施管控'}`, `${e.list === 'watch' ? 'On the watch list' : 'In force'} since ${e.status_since}`);
  }
}

const FIELD_NAMES: Record<string, [string, string]> = {
  list: ['名单', 'list'], name_zh: ['中文名称', 'Chinese name'], name_en: ['英文名称', 'English name'], aliases: ['其他名称', 'other names'],
  region: ['国家/地区', 'region'], address: ['地址', 'address'], listed_on: ['列入日期', 'date listed'], notice_id: ['依据公告', 'notice'],
  note: ['备注', 'note'], kind: ['类型', 'type'], number: ['文号', 'number'], title: ['标题', 'title'], issued: ['发布日期', 'date'],
  effective: ['施行日期', 'effective date'], url: ['链接', 'link'], measures: ['管控措施', 'measures'],
};
const fieldNames = (fields: unknown) => list(((fields as string[]) || []).map(f => t(...(FIELD_NAMES[f] || [f, f]))));

/** A change-log entry in the interface language. */
export function logText(item: CtlLog): string {
  const d = item.detail as Record<string, never>;
  const s = (key: string) => String(d[key] ?? '');
  switch (item.action) {
    case 'seed': return t(`导入初始名单：${s('entities')} 个条目、${s('notices')} 条公告（资料截至 ${s('as_of')}）`,
      `Initial lists loaded: ${s('entities')} entries and ${s('notices')} notices (as of ${s('as_of')})`);
    case 'create': return t(`新增「${s('name')}」到${listName(d.list)}`, `Added "${s('name')}" to the ${listName(d.list).toLowerCase()}`);
    case 'update': return t(`修改「${s('name')}」的${fieldNames(d.fields)}`, `Changed the ${fieldNames(d.fields)} of "${s('name')}"`);
    case 'delete': return t(`删除「${s('name')}」`, `Deleted "${s('name')}"`);
    case 'status': {
      const label = stateLabel(d.status as CtlStatus) + (d.until ? t(`（至 ${s('until')}）`, ` (until ${s('until')})`) : '');
      const who = ((d.names as string[]) || []).slice(0, 3).join(t('、', ', ')) + (Number(d.count) > 3 ? t(' 等', ' and others') : '');
      return t(`${s('count')} 个条目自 ${s('since')} 起改为“${label}”：${who}`, `${s('count')} entr${Number(d.count) === 1 ? 'y' : 'ies'} set to "${label}" from ${s('since')}: ${who}`);
    }
    case 'batch_add': return t(`按「${s('title')}」添加 ${s('count')} 个条目到${listName(d.list)}`,
      `Added ${s('count')} entries to the ${listName(d.list).toLowerCase()} from "${s('title')}"`);
    case 'notice_create': return t(`新增公告「${s('title')}」`, `Added notice "${s('title')}"`);
    case 'notice_update': return t(`修改公告「${s('title')}」的${fieldNames(d.fields)}`, `Changed the ${fieldNames(d.fields)} of notice "${s('title')}"`);
    case 'notice_delete': return t(`删除公告「${s('title')}」`, `Deleted notice "${s('title')}"`);
    case 'dismiss': return t(`标记为无需录入：${s('title')}`, `Marked as not needed: ${s('title')}`);
    default: return item.summary;
  }
}

/** YYYY-MM-DD in Beijing time. */
export const dayOf = (ts: number) => new Date(ts * 1000).toLocaleDateString('en-CA', {timeZone: 'Asia/Shanghai'});
export const today = () => dayOf(Date.now() / 1000);

/** Save text as a UTF-8 CSV file that Excel opens correctly. */
export function downloadCsv(name: string, rows: (string | number)[][]) {
  const cell = (v: string | number) => {
    const text = String(v ?? '');
    return /[",\n\r]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
  };
  const blob = new Blob(['\ufeff' + rows.map(r => r.map(cell).join(',')).join('\r\n')], {type: 'text/csv;charset=utf-8'});
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  window.setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}
