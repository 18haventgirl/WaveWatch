import {useState} from 'react';
import {ExternalLink, FileText, Undo2} from 'lucide-react';
import {post, type CtlCandidate, type CtlEntity, type CtlLog, type CtlPlan, type CtlStatus, type ListId, type MatchReason, type NoticeKind,
  type NoticeRef, type PlanChange, type PlanProblem} from '../../api';
import {list} from '../../format';
import {isEn, t} from '../../i18n';
import {Button, Confirm} from '../../ui';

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

// --- updates from the monitor ------------------------------------------------------------------------

/** "商务部公告2025年第21号的 16 个条目自 2025-11-10 起暂停实施至 2026-11-09" */
export function changeText(c: Pick<PlanChange, 'status' | 'since' | 'until' | 'count' | 'targets'>): string {
  const targets = list((c.targets || []).map(noticeName));
  const zh = {suspended: '暂停实施' + (c.until ? `至 ${c.until}` : ''), lifted: '停止执行相关措施', removed: '移出名单', active: '恢复实施'}[c.status];
  const en = {suspended: 'suspended', lifted: 'measures lifted', removed: 'removed', active: 'back in force'}[c.status]
    + ` from ${c.since}` + (c.status === 'suspended' && c.until ? ` until ${c.until}` : '');
  return t(`${targets ? targets + '的 ' : ''}${c.count} 个条目自 ${c.since} 起${zh}`,
    `${c.count} entr${c.count === 1 ? 'y' : 'ies'}${targets ? ' of ' + targets : ''}: ${en}`);
}

/** What a page found by the monitor would do, in a line or two. */
export function planLines(plan: CtlPlan, c: CtlCandidate): string[] {
  const related = plan.related ? noticeName(plan.related) : '';
  switch (plan.kind) {
    case 'listing': {
      const region = plan.region ? t(`（${regionName(plan.region)}）`, ` (${regionName(plan.region)})`) : '';
      const all = c.parsed.entries.map(e => names(e)[0]);
      const shown = list(all.slice(0, 6)) + (all.length > 6 ? t(' 等', ' and more') : '');
      return [t(`列入${listName(plan.list || 'control')} ${plan.count} 个条目${region}`, `Adds ${plan.count} entries to the ${listName(plan.list || 'control').toLowerCase()}${region}`),
        t('条目：', 'Entries: ') + shown];
    }
    case 'removal':
    case 'status': return plan.changes.filter(ch => ch.count).map(changeText);
    case 'info': return [t('答记者问，不改变名单', 'A statement; the lists do not change') + (related ? t(`（对应${related}）`, ` (goes with ${related})`) : '')];
    case 'known': return [t('内容已经录入过', 'Already recorded') + (related ? t(`（${related}）`, ` (${related})`) : '')];
    case 'wait': return plan.mention
      ? [t(`提到将 ${plan.mention.count} 家${plan.mention.region}实体列入${listName(plan.mention.list)}，对应的公告还没有监测到`,
        `Says ${plan.mention.count} entities (${regionName(plan.mention.region)}) were added to the ${listName(plan.mention.list).toLowerCase()}; the announcement has not been seen yet`)]
      : [t('正在获取正文', 'The text is being fetched')];
    default: return [];
  }
}

export function problemText(p: PlanProblem): string {
  const quote = p.text ? t(`“${p.text}”`, `"${p.text}"`) : '';
  switch (p.code) {
    case 'no_body': return t('正文还没有获取到', 'The text has not been fetched yet');
    case 'no_entries': return t('正文里没有识别出名单条目（可能在附件里）', 'No entries found in the text (they may be in an attachment)');
    case 'no_list': return t('无法判断是管控名单还是关注名单', 'Cannot tell whether this is the control list or the watch list');
    case 'no_date': return t('没有识别出发布日期', 'No date of issue found');
    case 'no_count': return t('标题和正文都没有写明家数，无法核对', 'Neither the title nor the text says how many, so the count cannot be checked');
    case 'count_mismatch': return t(`写明 ${p.expected} 家，识别出 ${p.found} 家`, `States ${p.expected}, but ${p.found} were recognised`);
    case 'existing': return t('已在名单上：', 'Already listed: ') + list((p.items || []).map(i => `${i.name}${t(`（${listShort(i.list)}）`, ` (${listShort(i.list).toLowerCase()})`)}`));
    case 'also_changes': return t('正文还提到暂停、停止或移出等调整', 'The text also mentions suspending, lifting or removing');
    case 'unparsed': return t('提到了暂停、停止或移出等调整，但没有识别出具体内容', 'Mentions suspending, lifting or removing, but the details could not be read');
    case 'ambiguous': return t(`${quote}的意思不够明确`, `Unclear: ${quote}`);
    case 'no_since': return t(`没有识别出${quote}从哪天开始`, `No start date found for ${quote}`);
    case 'no_target': return t(`没有找到${quote}对应的已录入公告`, `No recorded notice matches ${quote}`);
    case 'target_count': return t(`${quote}写明 ${p.expected} 家，对应的条目有 ${p.found} 家`, `${quote} states ${p.expected}, but ${p.found} entries match`);
    case 'target_region': return t(`${quote}所指条目的国家/地区和名单记录不一致`, `The region in ${quote} does not match the listed entries`);
    case 'overlap': return t(`同一条目出现在多项调整里：${quote}`, `The same entries appear in more than one change: ${quote}`);
    case 'partly_known': return t('其中部分调整已经录入过', 'Some of these changes are already recorded');
    case 'not_listed': return t(`要移出的“${p.name}”不在名单上，或对应多个条目`, `"${p.name}" is not listed, or matches more than one entry`);
    case 'no_announcement': return t(`答记者问提到将 ${p.count} 家${p.region}实体列入${listName(p.list || 'control')}，但监测到的栏目里没有对应的公告`,
      `The statement says ${p.count} entities (${regionName(p.region || '')}) were added to the ${listName(p.list || 'control').toLowerCase()}, but no such announcement was found in the monitored columns`);
    case 'error': return t(`处理时出错：${p.message}`, `Processing failed: ${p.message}`);
    default: return p.code;
  }
}

/** Log entries that can be taken back: updates made from a page, and pages set aside. */
export const undoable = (item: CtlLog) => ['import', 'auto_dismiss', 'dismiss'].includes(item.action) && !item.detail.undone;

export function UndoButton({item, onDone}: {item: CtlLog; onDone: () => void}) {
  const [asking, setAsking] = useState(false);
  const d = item.detail as {kind?: string; count?: number; title?: string};
  const what = item.action !== 'import' ? t('这条信息会回到“更新”页的待处理列表。', 'The item goes back to the list waiting on the Updates tab.')
    : d.kind === 'listing' ? t(`这次录入的 ${d.count} 个条目会被删除，`, `The ${d.count} entries it added are deleted, `)
    : t(`这次调整的 ${d.count} 个条目恢复到之前的状态，`, `the ${d.count} entries it changed go back to their earlier status, `);
  return <>
    <Button small variant="quiet" icon={<Undo2 size={14}/>} onClick={() => setAsking(true)}>{t('撤销', 'Undo')}</Button>
    {asking ? <Confirm title={t('撤销这次更新？', 'Undo this update?')} action={t('撤销', 'Undo')} danger onClose={() => setAsking(false)}
      onConfirm={async () => { await post(`/controls/log/${item.id}/undo`); onDone(); }}>
      <p><b>{d.title}</b></p>
      <p>{item.action === 'import' ? what + t('公告回到“更新”页等待确认，之后不会再自动录入。', 'and the notice goes back to the Updates tab to be checked; it will not be recorded automatically again.') : what}</p>
    </Confirm> : null}
  </>;
}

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
    case 'import': {
      const auto = Boolean(d.auto);
      if (d.kind === 'listing') return t(`${auto ? '自动' : ''}按「${s('title')}」将 ${s('count')} 个条目列入${listName(d.list)}`,
        `${auto ? 'Automatically added' : 'Added'} ${s('count')} entries to the ${listName(d.list).toLowerCase()} from "${s('title')}"`);
      const changes = ((d.changes as PlanChange[]) || []).map(changeText).join(t('；', '; '));
      return t(`${auto ? '自动' : ''}按「${s('title')}」调整状态：`, `${auto ? 'Automatically changed' : 'Changed'} statuses from "${s('title')}": `) + changes;
    }
    case 'auto_dismiss': return d.reason === 'known'
      ? t(`自动忽略「${s('title')}」：内容已经录入过`, `Set aside "${s('title')}": already recorded`)
      : t(`自动忽略「${s('title')}」：答记者问，不改变名单`, `Set aside "${s('title')}": a statement that changes nothing`);
    case 'hold': return d.mode === 'manual'
      ? t(`新公告待确认：「${s('title')}」`, `New notice to check: "${s('title')}"`)
      : t(`「${s('title')}」需要人工确认：`, `"${s('title')}" needs checking: `) + ((d.problems as PlanProblem[]) || []).slice(0, 2).map(problemText).join(t('；', '; '));
    case 'undo': return d.of === 'import' ? t(`撤销按「${s('title')}」的更新`, `Undid the update from "${s('title')}"`)
      : t(`撤销忽略「${s('title')}」，重新待处理`, `"${s('title')}" is waiting again`);
    case 'settings': {
      const before = (d.before || {}) as {mode?: string; email?: boolean};
      const parts = [];
      if (d.mode !== before.mode) parts.push(d.mode === 'auto' ? t('更新方式改为自动更新', 'Switched to automatic updates') : t('更新方式改为手动更新', 'Switched to manual updates'));
      if (d.email !== before.email) parts.push(d.email ? t('开启名单更新邮件', 'Turned list e-mails on') : t('关闭名单更新邮件', 'Turned list e-mails off'));
      return parts.join(t('；', '; ')) || item.summary;
    }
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
