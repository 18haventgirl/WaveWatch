"""Keep the export-control lists up to date from what the monitor finds.

The monitor fetches every new page in the exportcontrol columns.  Pages whose titles mention
管控名单 or 关注名单 become candidates (controls.candidates).  plan_for() works out what a
candidate would change:

  listing   an announcement putting new entities on a list (the entity table is in its text)
  removal   an announcement taking listed entities off a list
  status    a statement or announcement that suspends, lifts or restores the measures on
            entities listed earlier, e.g. "对第21号公告的16家美国实体继续暂停上述相关措施1年"
  info      a statement that changes nothing, such as the Q&A that comes with a listing
  known     a page whose changes are already recorded
  wait      a Q&A about a listing whose announcement has not been seen yet, or a page whose
            text has not been fetched yet
  unknown   a page that may change the lists but could not be read with confidence

A plan can be applied only when every check passes: stated counts match what was recognised,
every reference resolves to recorded entries, nothing already listed is listed again.  In
automatic mode process() applies such plans and sets info/known pages aside by itself; anything
else, and everything in manual mode, waits for a person, who applies the plan with one click or
records the page by hand.  Pages that wait are e-mailed, and so is every automatic change, which
can also be undone from the change log.
"""
from __future__ import annotations

import calendar
import html
import json
import logging
import re
import sqlite3
import time
from datetime import date, timedelta

from . import config, controls, db, notify
from .controls import LISTS, Conflict, ControlError, NotFound

log = logging.getLogger('wavewatch.controls')

SETTINGS_KEY = 'controls_update'
REVIEWED_KEY = 'controls_reviewed'
DEFAULTS = {'mode': 'auto', 'email': True}
MODES = ('auto', 'manual')
APPLY_KINDS = ('listing', 'removal', 'status')
SET_ASIDE_KINDS = ('info', 'known')
WAIT_DAYS = 3            # how long a listing Q&A waits for its announcement before a person is asked
NEAR_DAYS = 15           # a listing Q&A belongs to an announcement issued this close to it
UNDOABLE = ('import', 'auto_dismiss', 'dismiss')


# --- settings -------------------------------------------------------------------------------------

def settings(conn: sqlite3.Connection) -> dict:
    return {**DEFAULTS, **(db.get_setting(conn, SETTINGS_KEY) or {})}


def reviewed(conn: sqlite3.Connection) -> dict:
    """Pages a person has to look at: {article_id: {result: manual | problem | held, at, kind}}.

    manual   held because the lists are updated by hand; switching to automatic releases it
    problem  automatic mode could not apply it
    held     a person undid what was done with it, so it is never handled automatically again
    """
    return db.get_setting(conn, REVIEWED_KEY) or {}


def _mark(conn: sqlite3.Connection, article_id: str, result: str, kind: str = '') -> None:
    marks = reviewed(conn)
    marks[article_id] = {'result': result, 'at': time.time(), 'kind': kind}
    db.set_setting(conn, REVIEWED_KEY, marks)


def save_settings(conn: sqlite3.Connection, changes: dict) -> dict:
    current = settings(conn)
    updated = {**current, **{k: v for k, v in changes.items() if k in DEFAULTS and v is not None}}
    if updated['mode'] not in MODES:
        raise ControlError('更新方式不正确')
    updated['email'] = bool(updated['email'])
    if updated == current:
        return updated
    db.set_setting(conn, SETTINGS_KEY, updated)
    if updated['mode'] == 'auto' and current['mode'] != 'auto':
        # Pages held only because the lists were updated by hand are now handled automatically.
        db.set_setting(conn, REVIEWED_KEY, {k: v for k, v in reviewed(conn).items() if v.get('result') != 'manual'})
    parts = []
    if updated['mode'] != current['mode']:
        parts.append('更新方式改为' + ('自动更新' if updated['mode'] == 'auto' else '手动更新'))
    if updated['email'] != current['email']:
        parts.append('名单更新邮件' + ('开启' if updated['email'] else '关闭'))
    controls._log(conn, 'settings', '；'.join(parts), mode=updated['mode'], email=updated['email'],
                  before={'mode': current['mode'], 'email': current['email']})
    return updated


def overview(conn: sqlite3.Connection) -> dict:
    """The update settings with what the UI shows next to them."""
    found = conn.execute('''SELECT COUNT(*), MIN(list_minutes), MAX(list_minutes), MAX(last_success), MIN(next_check),
                                   SUM(state='checking') FROM sources WHERE configured=1 AND enabled=1''').fetchone()
    week = time.time() - 7 * 86400
    recent = [controls._log_out(r) for r in db.rows(conn, "SELECT * FROM ctl_log WHERE action='import' AND at>=? ORDER BY id DESC LIMIT 10",
                                                    (week,))]
    return {**settings(conn), 'email_ready': notify.ready(notify.load(conn)),
            'monitor': {'sources': found[0], 'min_minutes': found[1], 'max_minutes': found[2], 'last_check': found[3],
                        'next_check': found[4], 'checking': bool(found[5])},
            'recent': [r for r in recent if r['detail'].get('auto') and not r['detail'].get('undone')]}


# --- reading a statement --------------------------------------------------------------------------

_D = controls._DATE.pattern
_DATE = controls._DATE
_QA = re.compile(r'(?m)^\s*((?:有记者)?问|答)\s*[:：]')
_CLAUSE = re.compile(r'[^。；;\n]+')
_ACTIONS = (
    ('lifted', re.compile(r'停止(?:执行|实施)?(?:上述)?(?:的)?(?:相关)?措施')),
    ('suspended', re.compile(r'暂停(?:实施|执行)?(?:上述)?(?:的)?(?:相关)?措施|暂停实施')),
    ('removed', re.compile(r'移出(?:出口管制)?(?:管控名单|关注名单|名单)')),
    ('active', re.compile(r'恢复(?:实施|执行)(?:上述)?(?:的)?(?:相关)?措施')),
)
_NEGATED = re.compile(r'(?:不再|不予|不|未|无需|无须|是否|如何|何时)\s*(?:继续)?\s*$')
# Words that mean a page may change entries even when nothing above could be read from it.
_HINT = re.compile(r'暂停|移出|恢复|取消|撤销|停止执行|停止实施|停止相关|停止上述')
_SINCE = re.compile(r'自\s*' + _D + r'[^，。；\n]{0,12}?起')
_SINCE_ISSUE = re.compile(r'(?:自)?(?:即日|公布之日|发布之日)起')
_UNTIL = re.compile(r'(?<!截)(?:至|到)\s*' + _D)
_DURATION = re.compile(r'(?<![\d年月和、])(\d{1,3}|[一二两三四五六七八九十]{1,3}|半)\s*(天|日|个月|年)(?![\d底末初])')
_LISTED_ON = re.compile(_D + r'\s*被?列入')
_COUNT = re.compile(r'(\d+)\s*家')
_TOTAL = re.compile(r'(?:共|合计|共计|总计)\s*将?\s*(\d+)\s*家')
_STATED = re.compile(r'将[^。]{0,400}?(\d+)\s*家')
_MENTION = re.compile(r'将[^。]{0,400}?(\d+)\s*家\s*(\S{1,8}?)(?:实体|企业)\s*列入(?:出口管制)?(管控名单|关注名单)')
_APPLY_NOTE = re.compile(r'[^。\n]*如需[^。\n]*。')
_CN_DIGITS = {'一': 1, '二': 2, '两': 2, '三': 3, '四': 4, '五': 5, '六': 6, '七': 7, '八': 8, '九': 9}


def answers(text: str) -> str:
    """The answers of a Q&A (questions repeat earlier dates and terms); other texts whole."""
    parts = _QA.split(text or '')
    if len(parts) == 1:
        return text or ''
    return '\n'.join(seg for marker, seg in zip(parts[1::2], parts[2::2]) if marker == '答')


def _number(text: str) -> int:
    if text.isdigit():
        return int(text)
    if '十' in text:
        tens, _, ones = text.partition('十')
        return _CN_DIGITS.get(tens, 1) * 10 + _CN_DIGITS.get(ones, 0)
    return _CN_DIGITS.get(text, 0)


def add_period(since: str, amount: int, unit: str) -> str:
    """Last day of a period: 90 days from 2025-05-14 run to 2025-08-11, one year from 2025-11-10 to 2026-11-09."""
    start = date.fromisoformat(since)
    if unit in ('天', '日'):
        end = start + timedelta(days=amount)
    else:
        months = start.month - 1 + amount * (12 if unit == '年' else 1)
        year, month = start.year + months // 12, months % 12 + 1
        end = date(year, month, min(start.day, calendar.monthrange(year, month)[1]))
    return (end - timedelta(days=1)).isoformat()


def parse_changes(text: str) -> dict:
    """Status changes stated in a text, one per clause that names an action.

    Each change has the new status, its start ('issued' when it applies from the day of the
    statement), its end or duration, and what it applies to: announcement numbers in the clause,
    a date of listing ("2025年4月4日被列入…的16家美国实体"), or else everything the text
    mentioned before ("上述").
    """
    answer = answers(text)
    refs = controls.refs_at(answer)
    starts = sorted([(m.start(), controls._iso(m)) for m in _SINCE.finditer(answer)]
                    + [(m.start(), 'issued') for m in _SINCE_ISSUE.finditer(answer)])
    total = _TOTAL.search(answer)
    extra = _APPLY_NOTE.search(answer)
    out = []
    for clause in _CLAUSE.finditer(answer):
        piece = clause.group()
        found = [(status, m) for status, rx in _ACTIONS for m in rx.finditer(piece)]
        if not found:
            continue
        status, first = min(found, key=lambda f: f[1].start())
        ambiguous = len({s for s, _ in found}) > 1 or any(_NEGATED.search(piece[:m.start()]) for _, m in found)
        own = [value for pos, value in starts if clause.start() <= pos < clause.end()]
        before = [value for pos, value in starts if pos < clause.start()]
        until, duration = '', None
        if status == 'suspended':
            end = _UNTIL.search(piece)
            if end:
                until = controls._iso(end)
            else:
                bare = controls._REF.sub(' ', _DATE.sub(' ', piece))
                period = _DURATION.search(bare)
                if period:
                    duration = (6, '个月') if period.group(1) == '半' else (_number(period.group(1)), period.group(2))
        listed = _LISTED_ON.search(piece)
        count = _COUNT.search(piece)
        party = controls._REGION.search(piece)
        out.append({
            'status': status, 'ambiguous': ambiguous, 'text': piece.strip(' ，,'),
            'since': own[0] if own else before[-1] if before else '',
            'until': until, 'duration': duration,
            'refs': list(dict.fromkeys(n for pos, n, _ in refs if clause.start() <= pos < clause.end())),
            'listed_on': controls._iso(listed) if listed else '',
            'count': int(count.group(1)) if count else None,
            'region': party.group(2) if party else '',
            'list': 'watch' if '关注名单' in piece else 'control' if '管控名单' in piece else '',
            'extra': extra.group().strip() if extra and status == 'suspended' else '',
        })
    return {'changes': out, 'refs': list(dict.fromkeys(n for _, n, _ in refs)), 'total': int(total.group(1)) if total else None,
            'guessed': sorted({n for _, n, certain in refs if not certain})}


# --- plans ----------------------------------------------------------------------------------------

def _note(text: str, extra: str) -> str:
    """The clause as the reason for a status: '自2025年11月10日起，对第21号公告的…继续暂停上述相关措施1年。'"""
    text = re.sub(r'^为[^，]{1,40}，', '', text.strip())
    text = re.sub(r'^(?:中方|我们|商务部)?决定', '', text).strip('，, ')
    return (text + '。' + extra).strip() if text else extra


def _stated(text: str) -> int | None:
    found = _STATED.search(text or '')
    return int(found.group(1)) if found else None


def _notice_row(conn: sqlite3.Connection, number: str) -> dict | None:
    return db.row(conn, '''SELECT n.id, n.number, n.title, n.issued, n.article_id,
                                  (SELECT COUNT(*) FROM ctl_entities e WHERE e.notice_id=n.id) AS listed,
                                  (SELECT COUNT(*) FROM ctl_history h WHERE h.notice_id=n.id) AS history
                           FROM ctl_notices n WHERE n.number=? ORDER BY n.id LIMIT 1''', (number,))


def _ref(row: dict) -> dict:
    return {'id': row['id'], 'number': row['number'], 'title': row['title'], 'issued': row['issued']}


def _exact(index, name: str) -> list[dict]:
    if not name:
        return []
    return [m for m in controls._match(index, name, 5)['matches'] if m['level'] == 'exact']


def plan_for(conn: sqlite3.Connection, cand: dict, now: float | None = None) -> dict:
    """What a candidate page would change, and whether that can be applied without a person checking."""
    now = now or time.time()
    parsed = cand['parsed']
    text = controls.article_text(conn, cand['id'])
    statement = '答记者问' in cand['title'] or bool(_QA.search(text or ''))
    plan = {
        'kind': 'unknown', 'ok': False, 'problems': [], 'notice_id': None, 'list': parsed['list'], 'region': parsed['region'],
        'count': 0, 'changes': [], 'related': None, 'mention': None,
        'notice': {'kind': 'statement' if statement else 'announcement', 'number': '' if statement else parsed['number'],
                   'title': cand['title'], 'issued': parsed['issued'], 'effective': None if statement else parsed['effective'] or None,
                   'url': cand['url'], 'article_id': cand['id'], 'measures': '' if statement else parsed['measures']},
    }
    if text is None:
        plan['kind'] = 'wait'
        plan['problems'].append({'code': 'no_body'})
        return plan
    if parsed['entries']:
        _entries_plan(conn, plan, cand, text)
    else:
        found = parse_changes(text)
        if found['changes']:
            _status_plan(conn, plan, found)
        elif _HINT.search(answers(text)):
            plan['problems'].append({'code': 'unparsed'})
        elif not statement:
            plan['problems'].append({'code': 'no_entries'})
        else:
            _info_plan(conn, plan, cand, answers(text), now)
    if not plan['notice']['issued'] and plan['kind'] in APPLY_KINDS:
        plan['problems'].append({'code': 'no_date'})
    plan['ok'] = plan['kind'] in APPLY_KINDS and not plan['problems']
    return plan


def _entries_plan(conn: sqlite3.Connection, plan: dict, cand: dict, text: str) -> None:
    parsed = cand['parsed']
    entries = parsed['entries']
    body, _ = controls.split_annex(text)
    removal = '移出' in cand['title']
    plan['kind'] = 'removal' if removal else 'listing'
    plan['count'] = len(entries)
    problems = plan['problems']
    stated = _stated(cand['title']) or _stated(body)
    if stated is None:
        problems.append({'code': 'no_count'})
    elif stated != len(entries):
        problems.append({'code': 'count_mismatch', 'expected': stated, 'found': len(entries)})
    if not parsed['list']:
        problems.append({'code': 'no_list'})
    if not removal and _HINT.search(body):
        problems.append({'code': 'also_changes'})

    same = _notice_row(conn, parsed['number']) if parsed['number'] else None
    if same and (same['history'] if removal else same['listed']):
        plan['kind'], plan['related'], plan['problems'] = 'known', _ref(same), []
        return
    if same:
        plan['notice_id'] = same['id']          # recorded by hand without entries: add them to it

    index = controls._index(conn, None)
    if not removal:
        clashes = {}
        for entry in entries:
            for match in _exact(index, entry['name_zh']) + _exact(index, entry['name_en']):
                clashes.setdefault(match['id'], {'id': match['id'], 'name': controls.display_name(match), 'list': match['list']})
        if clashes:
            problems.append({'code': 'existing', 'items': list(clashes.values())[:10]})
        return
    ids, names = [], []
    for entry in entries:
        name = entry['name_zh'] or entry['name_en']
        matches = {m['id']: m for m in _exact(index, entry['name_zh']) + _exact(index, entry['name_en'])
                   if m['state'] != 'removed' and (not parsed['list'] or m['list'] == parsed['list'])}
        if len(matches) != 1:
            problems.append({'code': 'not_listed', 'name': name})
            continue
        ids.append(next(iter(matches)))
        names.append(name)
    since = plan['notice']['effective'] or plan['notice']['issued']
    plan['changes'] = [{'status': 'removed', 'since': since, 'until': None, 'ids': ids, 'count': len(ids), 'names': names[:20],
                        'targets': [], 'text': cand['title'], 'note': '', 'known': False}]


def _by_number(conn: sqlite3.Connection, number: str, guessed: bool) -> dict | None:
    """A recorded announcement that lists entries.  When the year was only guessed ('第21号公告' after a
    2026 date), the one recorded announcement with that number in any year is taken instead."""
    row = _notice_row(conn, number)
    if row and row['listed']:
        return row
    if not guessed:
        return None
    serial = number[number.index('第'):]
    rows = db.rows(conn, '''SELECT n.id, n.number, n.title, n.issued FROM ctl_notices n
                            WHERE n.number LIKE ? AND EXISTS(SELECT 1 FROM ctl_entities e WHERE e.notice_id=n.id)''', ('%年' + serial,))
    return rows[0] if len(rows) == 1 else None


def _targets(conn: sqlite3.Connection, change: dict, found: dict) -> tuple[list[dict], list[str], str]:
    """The announcements a change applies to, the references that could not be found, and how they were found."""
    mentioned = found['refs']
    if change['refs']:
        numbers, how = change['refs'], 'refs'
    elif change['listed_on']:
        rows = db.rows(conn, f'''SELECT n.id, n.number, n.title, n.issued FROM ctl_notices n
                                 WHERE n.issued=? AND EXISTS(SELECT 1 FROM ctl_entities e WHERE e.notice_id=n.id
                                                             {'AND e.list=?' if change['list'] else ''})
                                 ORDER BY n.id''', [change['listed_on']] + ([change['list']] if change['list'] else []))
        return rows, [] if rows else [change['listed_on']], 'date'
    elif mentioned:
        numbers, how = mentioned, 'all'
    else:
        return [], [change['text']], 'none'
    rows, missing = [], []
    for number in numbers:
        row = _by_number(conn, number, number in found['guessed'])
        if row and all(r['id'] != row['id'] for r in rows):
            rows.append(row)
        elif not row:
            missing.append(number)
    return rows, missing, how


def _status_plan(conn: sqlite3.Connection, plan: dict, found: dict) -> None:
    plan['kind'] = 'status'
    problems = plan['problems']
    issued = plan['notice']['issued']
    seen: set[int] = set()
    for change in found['changes']:
        item = {'status': change['status'], 'since': '', 'until': None, 'ids': [], 'count': 0, 'names': [], 'targets': [],
                'text': change['text'], 'note': '', 'known': False}
        plan['changes'].append(item)
        if change['ambiguous']:
            problems.append({'code': 'ambiguous', 'text': change['text']})
            continue
        since = issued if change['since'] == 'issued' else change['since']
        if not since:
            problems.append({'code': 'no_since', 'text': change['text']})
        until = change['until'] or None
        if change['duration'] and since:
            until = add_period(since, *change['duration'])
        targets, missing, how = _targets(conn, change, found)
        for what in missing:
            problems.append({'code': 'no_target', 'text': what})
        entities = []
        if targets:
            marks = ','.join('?' * len(targets))
            entities = db.rows(conn, f'''SELECT id, name_zh, name_en, list, region FROM ctl_entities
                                         WHERE notice_id IN ({marks}) {'AND list=?' if change['list'] else ''}
                                         ORDER BY notice_id, position, id''',
                               [t['id'] for t in targets] + ([change['list']] if change['list'] else []))
        expected = change['count'] if change['count'] is not None else found['total'] if how == 'all' else None
        if targets and expected is not None and expected != len(entities):
            problems.append({'code': 'target_count', 'text': change['text'], 'expected': expected, 'found': len(entities)})
        if change['region'] and any(e['region'] and e['region'] != change['region'] for e in entities):
            problems.append({'code': 'target_region', 'text': change['text']})
        ids = [e['id'] for e in entities]
        if seen & set(ids):
            problems.append({'code': 'overlap', 'text': change['text']})
        seen |= set(ids)
        if since and until and until < since:
            problems.append({'code': 'ambiguous', 'text': change['text']})
        item.update(since=since, until=until, ids=ids, count=len(ids), names=[controls.display_name(e) for e in entities][:20],
                    targets=[_ref(t) for t in targets], note=_note(change['text'], change['extra']))
        item['known'] = bool(ids) and since != '' and all(conn.execute(
            'SELECT 1 FROM ctl_history WHERE entity_id=? AND status=? AND since=? AND until IS ?',
            (i, change['status'], since, until)).fetchone() for i in ids)
    known = [c['known'] for c in plan['changes']]
    if known and all(known) and not problems:
        plan['kind'] = 'known'
    elif any(known):
        problems.append({'code': 'partly_known'})
    if plan['changes'] and plan['changes'][0]['since']:
        plan['notice']['effective'] = plan['changes'][0]['since']


def _info_plan(conn: sqlite3.Connection, plan: dict, cand: dict, answer: str, now: float) -> None:
    """A statement without changes.  If it reports a listing, the listing's announcement should be on record."""
    plan['kind'] = 'info'
    mention = _MENTION.search(answer)
    if not mention:
        return
    count, region = int(mention.group(1)), mention.group(2)
    list_ = 'watch' if mention.group(3) == '关注名单' else 'control'
    plan['mention'] = {'count': count, 'region': region, 'list': list_}
    try:
        day = date.fromisoformat(plan['notice']['issued'])
    except ValueError:
        day = date.fromisoformat(controls.today())
    rows = db.rows(conn, '''SELECT n.id, n.number, n.title, n.issued, COUNT(e.id) AS count
                            FROM ctl_notices n JOIN ctl_entities e ON e.notice_id=n.id
                            WHERE n.issued BETWEEN ? AND ? AND e.list=?
                            GROUP BY n.id ORDER BY ABS(julianday(n.issued) - julianday(?)), n.id''',
                       ((day - timedelta(days=NEAR_DAYS)).isoformat(), (day + timedelta(days=NEAR_DAYS)).isoformat(), list_,
                        day.isoformat()))
    match = next((r for r in rows if r['count'] == count), None)
    if match:
        plan['related'] = _ref(match)
    elif now - (cand.get('discovered') or now) < WAIT_DAYS * 86400:
        plan['kind'] = 'wait'
    else:
        plan['kind'] = 'unknown'
        plan['problems'].append({'code': 'no_announcement', 'count': count, 'region': region, 'list': list_})


# --- applying -------------------------------------------------------------------------------------

def change_text(change: dict) -> str:
    """'商务部公告2025年第21号的 16 个条目自 2025-11-10 起暂停实施至 2026-11-09'"""
    numbers = '、'.join(t['number'] or t['title'] for t in change.get('targets') or [])
    what = f'{numbers}的 {change["count"]} 个条目' if numbers else f'{change["count"]} 个条目'
    label = {'suspended': '暂停实施' + (f'至 {change["until"]}' if change.get('until') else ''),
             'lifted': '停止执行相关措施', 'removed': '移出名单', 'active': '恢复实施'}[change['status']]
    return f'{what}自 {change["since"]} 起{label}'


def describe(plan: dict) -> list[str]:
    """What a plan does, in a line or two."""
    if plan['kind'] == 'listing':
        return [f'列入{LISTS.get(plan["list"], "名单")} {plan["count"]} 个条目' + (f'（{plan["region"]}）' if plan['region'] else '')]
    if plan['kind'] in ('removal', 'status'):
        return [change_text(c) for c in plan['changes']]
    if plan['kind'] == 'info':
        return ['答记者问，没有改变名单' + (f'（对应{plan["related"]["number"] or plan["related"]["title"]}）' if plan['related'] else '')]
    if plan['kind'] == 'known':
        return ['内容已经录入过' + (f'（{plan["related"]["number"] or plan["related"]["title"]}）' if plan['related'] else '')]
    return []


PROBLEMS = {
    'no_body': '正文还没有获取到',
    'no_entries': '正文里没有识别出名单条目（可能在附件里）',
    'no_list': '无法判断是管控名单还是关注名单',
    'no_date': '没有识别出发布日期',
    'no_count': '标题和正文都没有写明家数，无法核对',
    'count_mismatch': '写明 {expected} 家，识别出 {found} 家',
    'existing': '已在名单上：{names}',
    'also_changes': '正文还提到暂停、停止或移出等调整',
    'unparsed': '提到了暂停、停止或移出等调整，但没有识别出具体内容',
    'ambiguous': '“{text}”的意思不够明确',
    'no_since': '没有识别出“{text}”从哪天开始',
    'no_target': '没有找到“{text}”对应的已录入公告',
    'target_count': '“{text}”写明 {expected} 家，对应的条目有 {found} 家',
    'target_region': '“{text}”所指条目的国家/地区和名单记录不一致',
    'overlap': '同一条目出现在多项调整里：“{text}”',
    'partly_known': '其中部分调整已经录入过',
    'not_listed': '要移出的“{name}”不在名单上，或对应多个条目',
    'no_announcement': '答记者问提到将 {count} 家{region}实体列入{list}，但监测到的栏目里没有对应的公告',
    'error': '处理时出错：{message}',
}


def problem_text(problem: dict) -> str:
    values = dict(problem)
    if problem.get('code') == 'existing':
        values['names'] = '、'.join(f'{i["name"]}（{LISTS.get(i["list"], "")}）' for i in problem.get('items', []))
    if problem.get('code') == 'no_announcement':
        values['list'] = LISTS.get(problem.get('list'), '名单')
    try:
        return PROBLEMS.get(problem.get('code'), '{code}').format(**values)
    except (KeyError, IndexError):
        return PROBLEMS.get(problem.get('code'), str(problem.get('code')))


def apply(conn: sqlite3.Connection, cand: dict, plan: dict, *, auto: bool) -> int:
    """Record what a plan says.  Returns the change-log entry, through which it can be undone."""
    if not plan['ok']:
        raise ControlError('识别结果还有需要核对的地方，请逐条核对后录入')
    notice = plan['notice']
    created = plan['notice_id'] is None
    if created:
        notice_id = controls.create_notice(conn, notice, log=False)
    else:
        notice_id = plan['notice_id']
        conn.execute('UPDATE ctl_notices SET article_id=? WHERE id=? AND article_id IS NULL', (cand['id'], notice_id))
    detail = {'auto': auto, 'kind': plan['kind'], 'article_id': cand['id'], 'title': cand['title'], 'notice_created': created}
    if plan['kind'] == 'listing':
        parsed = cand['parsed']
        since = notice['effective'] or notice['issued']
        start = conn.execute('SELECT COALESCE(MAX(position), 0) FROM ctl_entities WHERE notice_id=?', (notice_id,)).fetchone()[0]
        ids = [controls.create_entity(conn, {
            'list': parsed['list'], 'name_zh': e['name_zh'], 'name_en': e['name_en'], 'aliases': e.get('aliases'),
            'region': parsed['region'], 'address': e.get('address'), 'listed_on': notice['issued'], 'status_since': since,
            'notice_id': notice_id}, log=False, position=start + offset) for offset, e in enumerate(parsed['entries'], start=1)]
        names = [e['name_zh'] or e['name_en'] for e in parsed['entries']]
        detail.update(list=parsed['list'], region=parsed['region'], count=len(ids), ids=ids, names=names[:20])
        summary = f'按“{cand["title"]}”将 {len(ids)} 个条目列入{LISTS[parsed["list"]]}'
    else:
        history, changes = [], []
        for change in plan['changes']:
            history += controls.set_status(conn, change['ids'], change['status'], change['since'], change['until'], notice_id,
                                           change['note'], log=False)
            changes.append({k: change[k] for k in ('status', 'since', 'until', 'count', 'ids', 'names', 'targets')})
        detail.update(changes=changes, history_ids=history, count=sum(c['count'] for c in changes))
        summary = f'按“{cand["title"]}”调整状态：' + '；'.join(change_text(c) for c in changes)
    return controls._log(conn, 'import', ('自动更新：' if auto else '') + summary, None, notice_id, **detail)


def set_aside(conn: sqlite3.Connection, cand: dict, plan: dict) -> int:
    """Leave a page that changes nothing out of the queue, on record so it can be brought back."""
    dismissed = db.get_setting(conn, 'controls_dismissed', [])
    if cand['id'] not in dismissed:
        db.set_setting(conn, 'controls_dismissed', dismissed + [cand['id']])
    reason = describe(plan)[0] if describe(plan) else ''
    return controls._log(conn, 'auto_dismiss', f'自动忽略：{cand["title"]}（{reason}）', None, (plan.get('related') or {}).get('id'),
                         article_id=cand['id'], title=cand['title'], reason=plan['kind'], related=plan.get('related'))


def apply_candidate(conn: sqlite3.Connection, article_id: str) -> dict:
    """A person accepts what was recognised in a page (the one-click way of recording it)."""
    row = next((r for r in controls.candidate_rows(conn) if r['id'] == article_id), None)
    if not row:
        raise NotFound('这条信息已经处理过了，请刷新页面')
    cand = controls.read_candidate(conn, row)
    plan = plan_for(conn, cand)
    log_id = apply(conn, cand, plan, auto=False)
    marks = reviewed(conn)
    if marks.pop(article_id, None) is not None:
        db.set_setting(conn, REVIEWED_KEY, marks)
    return {'log_id': log_id, 'kind': plan['kind']}


def undo(conn: sqlite3.Connection, log_id: int) -> dict:
    """Take back an update made from a page (or a page set aside); the page goes back to the queue for a person."""
    row = db.row(conn, 'SELECT * FROM ctl_log WHERE id=?', (log_id,))
    if not row:
        raise NotFound('没有找到这条记录')
    if row['action'] not in UNDOABLE:
        raise ControlError('这条记录不能撤销')
    detail = json.loads(row['detail'] or '{}')
    if detail.get('undone'):
        raise Conflict('这条记录已经撤销过了')
    now = time.time()
    article_id = detail.get('article_id')
    if row['action'] == 'import':
        if detail.get('kind') == 'listing':
            ids = detail.get('ids') or []
            marks = ','.join('?' * len(ids)) or 'NULL'
            current = db.rows(conn, f'SELECT id, name_zh, name_en, updated FROM ctl_entities WHERE id IN ({marks})', ids)
            touched = [controls.display_name(e) for e in current if e['updated'] > row['at']]
            if touched:
                raise Conflict(f'其中 {len(touched)} 个条目之后又修改过（{"、".join(touched[:3])}），不能整体撤销，请在名单中逐条处理')
            conn.execute(f'DELETE FROM ctl_entities WHERE id IN ({marks})', ids)
        else:
            history = detail.get('history_ids') or []
            marks = ','.join('?' * len(history)) or 'NULL'
            affected = [r[0] for r in conn.execute(f'SELECT DISTINCT entity_id FROM ctl_history WHERE id IN ({marks})', history)]
            if affected:
                later = conn.execute(f"SELECT COUNT(*) FROM ctl_history WHERE entity_id IN ({','.join('?' * len(affected))}) AND id>?",
                                     affected + [max(history)]).fetchone()[0]
                if later:
                    raise Conflict('这些条目之后又调整过状态，不能撤销这次更新，请在名单中逐条处理')
                conn.execute(f'DELETE FROM ctl_history WHERE id IN ({marks})', history)
                for entity_id in affected:
                    controls._refresh_status(conn, entity_id, now)
        notice_id = row['notice_id']
        if notice_id and detail.get('notice_created'):
            used = conn.execute('''SELECT (SELECT COUNT(*) FROM ctl_entities WHERE notice_id=? OR status_notice=?)
                                        + (SELECT COUNT(*) FROM ctl_history WHERE notice_id=?)''', (notice_id,) * 3).fetchone()[0]
            if not used:
                conn.execute('DELETE FROM ctl_notices WHERE id=?', (notice_id,))
        elif notice_id:
            conn.execute('UPDATE ctl_notices SET article_id=NULL WHERE id=? AND article_id=?', (notice_id, article_id))
    else:
        dismissed = db.get_setting(conn, 'controls_dismissed', [])
        db.set_setting(conn, 'controls_dismissed', [a for a in dismissed if a != article_id])
    if article_id:
        _mark(conn, article_id, 'held', detail.get('kind') or detail.get('reason') or '')
    detail['undone'] = now
    conn.execute('UPDATE ctl_log SET detail=? WHERE id=?', (json.dumps(detail, ensure_ascii=False), log_id))
    controls._log(conn, 'undo', f'撤销：{row["summary"]}', row['entity_id'], row['notice_id'],
                  log_id=log_id, of=row['action'], title=detail.get('title', ''), kind=detail.get('kind', ''), auto=bool(detail.get('auto')))
    return {'ok': True}


# --- the background pass ---------------------------------------------------------------------------

def process(now: float | None = None) -> dict:
    """Handle new pages about the lists: apply or set them aside (automatic mode) or hold them for a person.

    Called by the content worker after each round of article checks, so a new announcement is
    handled within seconds of its text being fetched.
    """
    now = now or time.time()
    out = {'applied': 0, 'set_aside': 0, 'held': 0, 'mail': None}
    with db.tx() as conn:
        marks = reviewed(conn)
        if all(r['id'] in marks for r in controls.candidate_rows(conn, link=False)):
            return out
    with db.tx() as conn:
        conn.execute('BEGIN IMMEDIATE')      # one writer at a time: a person may be applying the same page
        cfg = settings(conn)
        marks = reviewed(conn)
        applied, held = [], []
        rows = sorted(controls.candidate_rows(conn), key=lambda r: (r['published'] or '', r['discovered'] or 0))
        for row in rows:
            if row['id'] in marks:
                continue
            cand = controls.read_candidate(conn, row)
            if not cand['saved']:
                continue
            conn.execute('SAVEPOINT page')
            try:
                plan = plan_for(conn, cand, now)
                if plan['kind'] == 'wait':
                    pass
                elif cfg['mode'] == 'auto' and plan['ok']:
                    applied.append((cand, plan, apply(conn, cand, plan, auto=True)))
                elif cfg['mode'] == 'auto' and plan['kind'] in SET_ASIDE_KINDS:
                    set_aside(conn, cand, plan)
                    out['set_aside'] += 1
                else:
                    _hold(conn, cand, plan, cfg['mode'])
                    if plan['kind'] not in SET_ASIDE_KINDS:
                        held.append((cand, plan))
                conn.execute('RELEASE page')
            except Exception as exc:  # noqa: BLE001 - one unreadable page must not stop the others
                log.exception('could not process control-list page %s', cand['id'])
                conn.execute('ROLLBACK TO page')
                conn.execute('RELEASE page')
                plan = {'kind': 'unknown', 'ok': False, 'problems': [{'code': 'error', 'message': str(exc)[:200]}],
                        'changes': [], 'related': None}
                _hold(conn, cand, plan, 'auto')
                held.append((cand, plan))
        out['applied'], out['held'] = len(applied), len(held)
        if (applied or held) and cfg['email']:
            out['mail'] = _mail(conn, applied, held, cfg['mode'], now)
    return out


def _hold(conn: sqlite3.Connection, cand: dict, plan: dict, mode: str) -> None:
    _mark(conn, cand['id'], 'manual' if mode == 'manual' else 'problem', plan['kind'])
    if plan['kind'] in SET_ASIDE_KINDS:
        return
    if mode == 'manual':
        summary = f'新公告待确认：{cand["title"]}'
    else:
        summary = f'需要人工确认：{cand["title"]}（' + '；'.join(problem_text(p) for p in plan['problems'][:3]) + '）'
    controls._log(conn, 'hold', summary, None, None, article_id=cand['id'], title=cand['title'], kind=plan['kind'],
                  mode=mode, problems=plan['problems'][:10])


def _mail(conn: sqlite3.Connection, applied: list, held: list, mode: str, now: float) -> int | None:
    mail = notify.load(conn)
    if not notify.ready(mail):
        return None
    app = config.APP_NAME
    first = (applied or held)[0][0]['title']
    if applied and held:
        subject = f'【{app}】管控名单已自动更新 {len(applied)} 条，另有 {len(held)} 条待确认'
    elif applied:
        subject = f'【{app}】管控名单已自动更新：{first}' + (f' 等 {len(applied)} 条' if len(applied) > 1 else '')
    else:
        subject = f'【{app}】管控名单有新公告待确认：{first}' + (f' 等 {len(held)} 条' if len(held) > 1 else '')
    stamp = notify._bj(now, '%Y-%m-%d %H:%M')
    parts, rows = [], []

    def block(title: str, url: str, lines: list[str], color: str) -> None:
        parts.append(title + '\n' + '\n'.join('  ' + line for line in lines) + f'\n  {url}')
        rows.append(f'''<tr><td style="padding:12px 20px;border-top:1px solid #eef0f4">
  <a href="{html.escape(url)}" style="font-size:15px;font-weight:600;color:#1d1d1f;text-decoration:none">{html.escape(title)}</a>'''
                    + ''.join(f'<div style="font-size:13px;color:{color};margin-top:4px">{html.escape(line)}</div>' for line in lines)
                    + '</td></tr>')

    if applied:
        parts.append('已自动更新：')
        rows.append('<tr><td style="padding:14px 20px 4px;font-size:13px;font-weight:600;color:#1d6b35">已自动更新</td></tr>')
        for cand, plan, _ in applied:
            lines = describe(plan)
            if plan['kind'] == 'listing':
                names = [e['name_zh'] or e['name_en'] for e in cand['parsed']['entries']]
                lines.append('条目：' + '、'.join(names[:8]) + (' 等' if len(names) > 8 else ''))
            block(cand['title'], cand['url'], lines, '#1d6b35')
    if held:
        parts.append('需要人工确认：' if mode == 'auto' else '待确认（当前为手动更新）：')
        rows.append('<tr><td style="padding:14px 20px 4px;font-size:13px;font-weight:600;color:#a15c00">'
                    + ('需要人工确认' if mode == 'auto' else '待确认') + '</td></tr>')
        for cand, plan in held:
            lines = describe(plan) + [problem_text(p) for p in plan['problems']]
            block(cand['title'], cand['url'], lines or ['请阅读原文后录入'], '#a15c00')
    intro = (f'{stamp} 监测到与出口管制管控名单、关注名单有关的新发布。'
             + ('已按识别结果更新名单，如有错误可在「管控名单 › 变更记录」中撤销。' if applied else '')
             + ('需要确认的请在「管控名单 › 更新」中处理。' if held else ''))
    text = intro + '\n\n' + '\n\n'.join(parts)
    body = notify._wrap('管控名单' + ('已自动更新' if applied else '有新公告待确认'), intro, ''.join(rows))
    return notify._queue(conn, 'alert', subject[:200], text, body, mail['recipients'])
