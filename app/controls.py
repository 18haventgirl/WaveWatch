"""China's export-control lists (出口管制管控名单, 关注名单): matching and maintenance.

Every entity belongs to one list and was put there by a notice (公告).  Its status
starts as 'active' and may later be suspended (暂停实施), lifted (措施停止执行) or
removed (移出名单); every change rests on a notice too and is kept in ctl_history,
so the UI can show how an entity got to where it is.

Name matching ignores width, case, accents, punctuation and company-type suffixes
(Inc., Co., Ltd., GmbH, 有限公司, 株式会社 …), so "LOCKHEED MARTIN CORP" finds
"Lockheed Martin Corporation".  Anything short of that is reported as a possible
match for a person to judge.  The answer is only as current as the last maintenance,
which the UI states next to every result.

The initial data (config/control_lists.json) was compiled from MOFCOM announcements
and is loaded once into a new or upgraded database; after that the lists are
maintained in the UI.  New announcements found by the monitor are offered for import.
"""
from __future__ import annotations

import csv
import difflib
import io
import json
import re
import sqlite3
import time
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from . import config, db

LISTS = {'control': '出口管制管控名单', 'watch': '关注名单'}
STATUSES = ('active', 'suspended', 'lifted', 'removed')
STATUS_NAMES = {'active': '管控中', 'suspended': '暂停实施', 'lifted': '已停止执行', 'removed': '已移出名单'}
NOTICE_KINDS = ('announcement', 'statement', 'other')
DEFAULT_MEASURES = {
    'control': '禁止向其出口两用物项；正在开展的相关出口活动应当立即停止。特殊情况下确需出口的，出口经营者应当向商务部提出申请。',
    'watch': '向其出口两用物项不得申请通用许可或以登记填报信息方式获得出口凭证；申请单项许可时应提交风险评估报告和书面承诺，'
             '商务部对其实施更严格的最终用户和最终用途审查。',
}
SEED_FILE = config.ROOT / 'config' / 'control_lists.json'
TITLE_HINT = ('管控名单', '关注名单')     # monitored articles with these words may change the lists
BACKFILL_DAYS = 60     # pages the site adds later under an earlier date still count, back to this many days before the data
NOT_CHANGES = ('dismiss', 'auto_dismiss', 'hold', 'settings')   # log actions that leave the lists as they were


class ControlError(ValueError):
    """A request the lists cannot carry out; the message is shown to the user."""
    status = 400


class NotFound(ControlError):
    status = 404


class Conflict(ControlError):
    status = 409


def today() -> str:
    return datetime.now(config.BEIJING).date().isoformat()


def valid_date(value: str) -> str:
    try:
        return date.fromisoformat(value).isoformat()
    except (TypeError, ValueError):
        raise ValueError(f'日期格式应为 YYYY-MM-DD：{value}') from None


# --- names ----------------------------------------------------------------------------------------

_CJK = '\u3040-\u30ff\u3400-\u9fff\uf900-\ufaff'     # kana, CJK ideographs, compatibility ideographs
_TOKEN = re.compile(f'[{_CJK}]+|[^\\W_{_CJK}]+')
_HAS_CJK = re.compile(f'[{_CJK}]')
_LETTERS = str.maketrans({'ł': 'l', 'ø': 'o', 'æ': 'ae', 'œ': 'oe', 'đ': 'd', 'ı': 'i', 'þ': 'th', '&': ' and ', '＆': ' and ', '+': ' and '})
LEGAL_WORDS = frozenset('''
    inc incorporated corp corporation co cos company ltd limited llc lllp llp lp partnership plc
    gmbh mbh ag kg kgaa se sa sas sarl spa srl sro spol as bv nv uab kk pte pty oy oyj ab asa aps sl slu bhd sdn
'''.split())
LEGAL_CJK = ('股份有限公司', '有限责任公司', '有限公司', '株式会社', '分公司', '公司')
STOP_WORDS = frozenset('and of the for de des du la le et und der die'.split())


@dataclass(frozen=True)
class Keys:
    full: str            # every letter and digit, folded
    core: str            # without company-type suffixes and filler words
    words: tuple         # tokens of core, in order
    cjk: bool


def _fold(text: str) -> str:
    text = unicodedata.normalize('NFKC', text or '').casefold().translate(_LETTERS)
    return ''.join(c for c in unicodedata.normalize('NFKD', text) if not unicodedata.combining(c))


def _merge_initials(tokens: list[str]) -> list[str]:
    """'s r o' → 'sro', 'l l c' → 'llc': dotted abbreviations become one word."""
    out, run = [], []
    for tok in tokens + ['']:
        if len(tok) == 1 and 'a' <= tok <= 'z':
            run.append(tok)
            continue
        if run:
            out.extend([''.join(run)] if len(run) > 1 else run)
            run = []
        if tok:
            out.append(tok)
    return out


def name_keys(text: str) -> Keys:
    tokens = _merge_initials(_TOKEN.findall(_fold(text)))
    full = ''.join(tokens)
    core = list(tokens)
    while len(core) > 1 and core[0] == 'the':
        core.pop(0)
    while len(core) > 1 and core[-1] in LEGAL_WORDS:
        core.pop()
    if core:
        last = core[-1]
        for suffix in LEGAL_CJK:
            if last.endswith(suffix) and (len(last) > len(suffix) or len(core) > 1):
                core[-1] = last[:-len(suffix)]
                break
        core = [t for t in core if t]
        while len(core) > 1 and core[-1] in LEGAL_WORDS:
            core.pop()
    meaningful = [t for t in core if t not in STOP_WORDS]
    core = meaningful if len(meaningful) >= 1 else core
    return Keys(full, ''.join(core) or full, tuple(core), bool(_HAS_CJK.search(full)))


def _inside(outer: Keys, inner: Keys, loose: bool) -> bool:
    """Whether inner's name appears in outer's.  Short or non-CJK names must match whole words."""
    if not inner.core or len(inner.core) >= len(outer.core):
        return False
    if inner.cjk:
        return len(inner.core) >= 2 and inner.core in outer.core
    if loose and len(inner.core) >= 5 and inner.core in outer.core:
        return True
    n = len(inner.words)
    return any(outer.words[i:i + n] == inner.words for i in range(len(outer.words) - n + 1))


def _similar(a: str, b: str, cjk: bool) -> float:
    shortest = min(len(a), len(b))
    if shortest < (4 if cjk else 6):
        return 0.0
    matcher = difflib.SequenceMatcher(None, a, b, autojunk=False)
    need = 0.8 if cjk else 0.86
    if matcher.real_quick_ratio() < need or matcher.quick_ratio() < need:
        return 0.0
    ratio = matcher.ratio()
    return ratio if ratio >= need else 0.0


def compare(query: Keys, name: Keys) -> tuple[int, str, str]:
    """Score 0-100, level ('exact', 'partial', 'similar') and a reason code."""
    if not query.full or not name.full:
        return 0, '', ''
    if query.full == name.full:
        return 100, 'exact', 'same'
    if query.core == name.core:
        return 97, 'exact', 'same_core'
    if _inside(name, query, loose=True):
        return 70 + int(24 * len(query.core) / len(name.core)), 'partial', 'name_contains'
    if _inside(query, name, loose=False):
        return 70 + int(18 * len(name.core) / len(query.core)), 'partial', 'query_contains'
    ratio = _similar(query.core, name.core, query.cjk or name.cjk)
    if ratio:
        return int(ratio * 92), 'similar', 'similar'
    a = {w for w in query.words if len(w) > 1}
    b = {w for w in name.words if len(w) > 1}
    if not (query.cjk or name.cjk) and len(a & b) >= 2:
        overlap = len(a & b) / len(a | b)
        if overlap >= 0.6:
            return 60 + int(25 * overlap), 'similar', 'words'
    return 0, '', ''


# --- reading -------------------------------------------------------------------------------------

ENTITY_SELECT = '''
    SELECT e.*, n.kind AS n_kind, n.number AS n_number, n.title AS n_title, n.issued AS n_issued, n.effective AS n_effective,
           n.url AS n_url, n.article_id AS n_article, n.measures AS n_measures,
           s.kind AS s_kind, s.number AS s_number, s.title AS s_title, s.issued AS s_issued, s.url AS s_url, s.article_id AS s_article,
           (SELECT note FROM ctl_history WHERE entity_id=e.id ORDER BY since DESC, id DESC LIMIT 1) AS status_note
    FROM ctl_entities e LEFT JOIN ctl_notices n ON n.id=e.notice_id LEFT JOIN ctl_notices s ON s.id=e.status_notice'''

# Status as it applies today: a suspension whose period has ended puts the measures back in force.
STATE_SQL = "CASE WHEN e.status='suspended' AND e.status_until IS NOT NULL AND e.status_until<? THEN 'active' ELSE e.status END"


def effective_state(status: str, until: str | None, on: str) -> tuple[str, bool]:
    if status == 'suspended' and until and until < on:
        return 'active', True
    return status, False


def _notice_ref(row: dict, prefix: str) -> dict | None:
    if not row.get(prefix + 'title'):
        return None
    return {'kind': row[prefix + 'kind'], 'number': row[prefix + 'number'], 'title': row[prefix + 'title'],
            'issued': row[prefix + 'issued'], 'url': row[prefix + 'url'], 'article_id': row[prefix + 'article']}


def entity_out(row: dict, on: str | None = None) -> dict:
    on = on or today()
    out = {k: row[k] for k in ('id', 'list', 'name_zh', 'name_en', 'region', 'address', 'listed_on', 'notice_id', 'position',
                               'status', 'status_since', 'status_until', 'status_notice', 'note', 'created', 'updated')}
    out['status_note'] = row.get('status_note') or ''
    out['aliases'] = json.loads(row['aliases'] or '[]')
    out['state'], out['suspension_ended'] = effective_state(row['status'], row['status_until'], on)
    out['notice'] = _notice_ref(row, 'n_')
    if out['notice']:
        out['notice']['id'] = row['notice_id']
        out['notice']['effective'] = row['n_effective']
    out['status_basis'] = _notice_ref(row, 's_')
    if out['status_basis']:
        out['status_basis']['id'] = row['status_notice']
    out['measures'] = row.get('n_measures') or DEFAULT_MEASURES.get(row['list'], '')
    return out


def get_entity(conn: sqlite3.Connection, entity_id: int) -> dict:
    found = db.row(conn, ENTITY_SELECT + ' WHERE e.id=?', (entity_id,))
    if not found:
        raise NotFound('没有找到这个名单条目')
    return entity_out(found)


def entity_detail(conn: sqlite3.Connection, entity_id: int) -> dict:
    item = get_entity(conn, entity_id)
    item['history'] = db.rows(conn, '''SELECT h.id, h.status, h.since, h.until, h.note, h.notice_id, h.created,
                                              n.kind, n.number, n.title, n.issued, n.url, n.article_id
                                       FROM ctl_history h LEFT JOIN ctl_notices n ON n.id=h.notice_id
                                       WHERE h.entity_id=? ORDER BY h.since DESC, h.id DESC''', (entity_id,))
    item['log'] = [_log_out(r) for r in db.rows(conn, 'SELECT * FROM ctl_log WHERE entity_id=? ORDER BY id DESC LIMIT 50', (entity_id,))]
    return item


def list_entities(conn: sqlite3.Connection, list_: str = '', state: str = '', region: str = '', notice: int | None = None,
                  q: str = '', page: int = 1, size: int = 50) -> dict:
    on = today()
    where, args = ['1'], []
    if list_:
        where.append('e.list=?')
        args.append(list_)
    if state:
        where.append(f'{STATE_SQL}=?')
        args += [on, state]
    if region:
        where.append('e.region=?')
        args.append(region)
    if notice:
        where.append('(e.notice_id=? OR e.id IN (SELECT entity_id FROM ctl_history WHERE notice_id=?))')
        args += [notice, notice]
    for term in q.strip()[:100].split():
        where.append('(e.name_zh LIKE ? OR e.name_en LIKE ? OR e.aliases LIKE ? OR e.address LIKE ?)')
        args += [f'%{term}%'] * 4
    clause = ' AND '.join(where)
    total = conn.execute(f'SELECT COUNT(*) FROM ctl_entities e WHERE {clause}', args).fetchone()[0]
    rows = db.rows(conn, f'{ENTITY_SELECT} WHERE {clause} ORDER BY e.listed_on DESC, e.notice_id DESC, e.position, e.id LIMIT ? OFFSET ?',
                   args + [size, (max(page, 1) - 1) * size])
    return {'items': [entity_out(r, on) for r in rows], 'total': total, 'page': page, 'size': size}


def summary(conn: sqlite3.Connection) -> dict:
    on = today()
    counts = {f'{r[0]}:{r[1]}': r[2] for r in conn.execute(
        f'SELECT e.list, {STATE_SQL} AS state, COUNT(*) FROM ctl_entities e GROUP BY e.list, state', (on,))}
    lists = [{'id': key, 'name': name, **{s: counts.get(f'{key}:{s}', 0) for s in STATUSES}} for key, name in LISTS.items()]
    for item in lists:
        item['total'] = sum(item[s] for s in STATUSES)
    regions = db.rows(conn, "SELECT region, COUNT(*) AS count FROM ctl_entities WHERE region!='' GROUP BY region ORDER BY count DESC, region")
    seed_info = db.get_setting(conn, 'controls_seed') or {}
    last_change = conn.execute(f"SELECT MAX(at) FROM ctl_log WHERE action NOT IN ({','.join('?' * len(NOT_CHANGES))})",
                               NOT_CHANGES).fetchone()[0]
    latest = db.row(conn, 'SELECT id, number, title, issued FROM ctl_notices ORDER BY issued DESC, id DESC LIMIT 1')
    ending = db.rows(conn, f'''SELECT e.status_until AS until, COUNT(*) AS count FROM ctl_entities e
                               WHERE e.status='suspended' AND e.status_until IS NOT NULL GROUP BY e.status_until ORDER BY e.status_until''')
    return {'today': on, 'lists': lists, 'regions': regions, 'seed': seed_info, 'last_change': last_change,
            'latest_notice': latest, 'suspensions': ending,
            'notices': conn.execute('SELECT COUNT(*) FROM ctl_notices').fetchone()[0],
            'pending': len(candidates(conn))}


# --- searching -----------------------------------------------------------------------------------

def _index(conn: sqlite3.Connection, lists: list[str] | None) -> list[tuple[dict, list[tuple[str, str, Keys]]]]:
    on = today()
    where = f"WHERE e.list IN ({','.join('?' * len(lists))})" if lists else ''
    out = []
    for row in db.rows(conn, f'{ENTITY_SELECT} {where}', lists or []):
        item = entity_out(row, on)
        names = [('name_zh', item['name_zh']), ('name_en', item['name_en'])] + [('alias', a) for a in item['aliases']]
        out.append((item, [(field, text, name_keys(text)) for field, text in names if text]))
    return out


STATE_ORDER = {'active': 0, 'suspended': 1, 'lifted': 2, 'removed': 3}


def _match(index, query: str, limit: int) -> dict:
    keys = name_keys(query)
    generic = all(w in LEGAL_WORDS or w in STOP_WORDS or w in LEGAL_CJK for w in keys.words)
    if len(keys.core) < 2 or generic:
        return {'query': query, 'verdict': 'too_short', 'matches': [], 'total': 0}
    found = []
    for item, names in index:
        best = None
        for field, text, name in names:
            score, level, reason = compare(keys, name)
            if score and (best is None or score > best[0]):
                best = (score, level, reason, field, text)
        if best and best[0] >= 60:
            found.append({**item, 'score': best[0], 'level': best[1], 'reason': best[2], 'matched_field': best[3], 'matched_text': best[4]})
    found.sort(key=lambda m: (-m['score'], STATE_ORDER.get(m['state'], 9), m['listed_on'] or '', m['id']))
    verdict = 'none' if not found else 'hit' if found[0]['level'] == 'exact' else 'possible'
    return {'query': query, 'verdict': verdict, 'matches': found[:limit], 'total': len(found)}


def search(conn: sqlite3.Connection, query: str, lists: list[str] | None = None, limit: int = 20) -> dict:
    return _match(_index(conn, lists), query, limit)


def screen(conn: sqlite3.Connection, names: list[str], lists: list[str] | None = None) -> list[dict]:
    index = _index(conn, lists)
    out = []
    for name in names:
        result = _match(index, name, 3)
        out.append({'query': name, 'verdict': result['verdict'], 'total': result.get('total', 0), 'matches': result['matches']})
    return out


# --- writing ------------------------------------------------------------------------------------

def _log(conn: sqlite3.Connection, action: str, summary_text: str, entity_id: int | None = None,
         notice_id: int | None = None, **detail) -> int:
    return conn.execute('INSERT INTO ctl_log(at, action, entity_id, notice_id, summary, detail) VALUES(?,?,?,?,?,?)',
                        (time.time(), action, entity_id, notice_id, summary_text, json.dumps(detail, ensure_ascii=False))).lastrowid


def _log_out(row: dict) -> dict:
    row = dict(row)
    row['detail'] = json.loads(row['detail'] or '{}')
    return row


def display_name(item: dict) -> str:
    return item.get('name_zh') or item.get('name_en') or ''


def _clean_aliases(aliases) -> list[str]:
    seen, out = set(), []
    for alias in aliases or []:
        alias = re.sub(r'\s+', ' ', str(alias)).strip()
        key = name_keys(alias).full
        if alias and key and key not in seen:
            seen.add(key)
            out.append(alias)
    return out


def _require_notice(conn: sqlite3.Connection, notice_id: int | None) -> None:
    if notice_id is not None and not conn.execute('SELECT 1 FROM ctl_notices WHERE id=?', (notice_id,)).fetchone():
        raise NotFound('依据的公告不存在，请刷新后重新选择')


def _check_list(value: str) -> str:
    if value not in LISTS:
        raise ControlError('名单类型不正确')
    return value


FIELDS = ('list', 'name_zh', 'name_en', 'aliases', 'region', 'address', 'listed_on', 'notice_id', 'note')


def create_entity(conn: sqlite3.Connection, data: dict, *, log: bool = True, position: int = 0) -> int:
    name_zh = (data.get('name_zh') or '').strip()
    name_en = (data.get('name_en') or '').strip()
    if not name_zh and not name_en:
        raise ControlError('请至少填写中文名称或英文名称')
    list_ = _check_list(data['list'])
    listed_on = valid_date(data['listed_on'])
    status = data.get('status') or 'active'
    if status not in STATUSES:
        raise ControlError('状态不正确')
    since = valid_date(data.get('status_since') or listed_on)
    notice_id = data.get('notice_id')
    _require_notice(conn, notice_id)
    now = time.time()
    cur = conn.execute(
        '''INSERT INTO ctl_entities(list, name_zh, name_en, aliases, region, address, listed_on, notice_id, position,
                                    status, status_since, status_until, status_notice, note, created, updated)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
        (list_, name_zh, name_en, json.dumps(_clean_aliases(data.get('aliases')), ensure_ascii=False),
         (data.get('region') or '').strip(), (data.get('address') or '').strip(), listed_on, notice_id, position,
         status, since, data.get('status_until'), notice_id, (data.get('note') or '').strip(), now, now))
    entity_id = cur.lastrowid
    conn.execute('INSERT INTO ctl_history(entity_id, status, since, until, notice_id, note, created) VALUES(?,?,?,?,?,?,?)',
                 (entity_id, status, since, data.get('status_until'), notice_id, '列入' + LISTS[list_], now))
    if log:
        _log(conn, 'create', f'新增：{name_zh or name_en}（{LISTS[list_]}）', entity_id, notice_id,
             name=name_zh or name_en, list=list_)
    return entity_id


def update_entity(conn: sqlite3.Connection, entity_id: int, changes: dict) -> dict:
    before = db.row(conn, 'SELECT * FROM ctl_entities WHERE id=?', (entity_id,))
    if not before:
        raise NotFound('没有找到这个名单条目')
    values = {}
    for key in FIELDS:
        if key not in changes or changes[key] is None and key != 'notice_id':
            continue
        value = changes[key]
        if key == 'aliases':
            value = json.dumps(_clean_aliases(value), ensure_ascii=False)
        elif key == 'listed_on':
            value = valid_date(value)
        elif key == 'list':
            value = _check_list(value)
        elif key == 'notice_id':
            _require_notice(conn, value)
        elif isinstance(value, str):
            value = value.strip()
        if value != before[key]:
            values[key] = value
    merged = {**before, **values}
    if not merged['name_zh'] and not merged['name_en']:
        raise ControlError('请至少填写中文名称或英文名称')
    if values:
        values['updated'] = time.time()
        conn.execute(f"UPDATE ctl_entities SET {', '.join(k + '=?' for k in values)} WHERE id=?", [*values.values(), entity_id])
        changed = [k for k in values if k != 'updated']
        _log(conn, 'update', f'修改：{display_name(merged)}（{"、".join(changed)}）', entity_id, merged['notice_id'],
             name=display_name(merged), fields=changed,
             before={k: before[k] for k in changed}, after={k: values[k] for k in changed})
    return get_entity(conn, entity_id)


def _refresh_status(conn: sqlite3.Connection, entity_id: int, now: float) -> None:
    """The entity shows its latest status by effective date; a back-dated entry only adds history."""
    latest = db.row(conn, 'SELECT * FROM ctl_history WHERE entity_id=? ORDER BY since DESC, id DESC LIMIT 1', (entity_id,))
    if latest:
        conn.execute('UPDATE ctl_entities SET status=?, status_since=?, status_until=?, status_notice=?, updated=? WHERE id=?',
                     (latest['status'], latest['since'], latest['until'], latest['notice_id'], now, entity_id))


def set_status(conn: sqlite3.Connection, ids: list[int], status: str, since: str, until: str | None = None,
               notice_id: int | None = None, note: str = '', *, log: bool = True) -> list[int]:
    """Give entities a new status; returns the ids of the history rows added."""
    if status not in STATUSES:
        raise ControlError('状态不正确')
    since = valid_date(since)
    until = valid_date(until) if until else None
    if status != 'suspended':
        until = None
    elif until and until < since:
        raise ControlError('暂停截止日期不能早于生效日期')
    _require_notice(conn, notice_id)
    ids = list(dict.fromkeys(ids))
    if not ids:
        raise ControlError('请先选择要调整的条目')
    marks = ','.join('?' * len(ids))
    found = db.rows(conn, f'SELECT id, name_zh, name_en, list FROM ctl_entities WHERE id IN ({marks})', ids)
    if len(found) != len(ids):
        raise NotFound('部分条目已不存在，请刷新后重试')
    now = time.time()
    added = []
    for item in found:
        added.append(conn.execute('INSERT INTO ctl_history(entity_id, status, since, until, notice_id, note, created) VALUES(?,?,?,?,?,?,?)',
                                  (item['id'], status, since, until, notice_id, note.strip(), now)).lastrowid)
        _refresh_status(conn, item['id'], now)
    if not log:
        return added
    names = [display_name(i) for i in found]
    label = STATUS_NAMES[status] + (f'（至 {until}）' if until else '')
    _log(conn, 'status', f'{len(found)} 个条目调整为“{label}”，自 {since} 起：' + '、'.join(names[:5]) + ('等' if len(names) > 5 else ''),
         found[0]['id'] if len(found) == 1 else None, notice_id,
         ids=ids, names=names[:20], count=len(found), status=status, since=since, until=until)
    return added


def delete_entity(conn: sqlite3.Connection, entity_id: int) -> None:
    before = db.row(conn, 'SELECT * FROM ctl_entities WHERE id=?', (entity_id,))
    if not before:
        raise NotFound('没有找到这个名单条目')
    history = db.rows(conn, 'SELECT status, since, until, notice_id, note FROM ctl_history WHERE entity_id=? ORDER BY id', (entity_id,))
    conn.execute('DELETE FROM ctl_entities WHERE id=?', (entity_id,))
    _log(conn, 'delete', f'删除：{display_name(before)}（{LISTS.get(before["list"], before["list"])}）', entity_id, before['notice_id'],
         name=display_name(before), list=before['list'], before=before, history=history)


# --- notices ------------------------------------------------------------------------------------

NOTICE_FIELDS = ('kind', 'number', 'title', 'issued', 'effective', 'url', 'article_id', 'measures', 'note')


def _notice_values(data: dict) -> dict:
    values = {}
    for key in NOTICE_FIELDS:
        if key not in data:
            continue
        value = data[key]
        if key in ('issued', 'effective') and value:
            value = valid_date(value)
        elif key == 'kind' and value not in NOTICE_KINDS:
            raise ControlError('公告类型不正确')
        elif isinstance(value, str):
            value = value.strip()
        values[key] = value if value != '' or key not in ('effective', 'article_id') else None
    return values


def create_notice(conn: sqlite3.Connection, data: dict, *, log: bool = True) -> int:
    values = _notice_values({'kind': 'announcement', **data})
    if not values.get('title'):
        raise ControlError('请填写公告标题')
    if not values.get('issued'):
        raise ControlError('请填写发布日期')
    if values.get('article_id') and not conn.execute('SELECT 1 FROM articles WHERE id=?', (values['article_id'],)).fetchone():
        values['article_id'] = None
    now = time.time()
    keys = list(values)
    cur = conn.execute(f"INSERT INTO ctl_notices({', '.join(keys)}, created, updated) VALUES({', '.join('?' * len(keys))}, ?, ?)",
                       [*values.values(), now, now])
    if log:
        _log(conn, 'notice_create', f'新增公告：{values["title"]}', None, cur.lastrowid, title=values['title'])
    return cur.lastrowid


def update_notice(conn: sqlite3.Connection, notice_id: int, data: dict) -> dict:
    before = db.row(conn, 'SELECT * FROM ctl_notices WHERE id=?', (notice_id,))
    if not before:
        raise NotFound('没有找到这条公告')
    values = {k: v for k, v in _notice_values(data).items() if v != before[k]}
    if 'title' in values and not values['title']:
        raise ControlError('请填写公告标题')
    if 'issued' in values and not values['issued']:
        raise ControlError('请填写发布日期')
    if values:
        values['updated'] = time.time()
        conn.execute(f"UPDATE ctl_notices SET {', '.join(k + '=?' for k in values)} WHERE id=?", [*values.values(), notice_id])
        changed = [k for k in values if k != 'updated']
        _log(conn, 'notice_update', f'修改公告：{values.get("title", before["title"])}（{"、".join(changed)}）', None, notice_id,
             title=values.get('title', before['title']), fields=changed)
    return notice(conn, notice_id)


def delete_notice(conn: sqlite3.Connection, notice_id: int) -> None:
    before = db.row(conn, 'SELECT * FROM ctl_notices WHERE id=?', (notice_id,))
    if not before:
        raise NotFound('没有找到这条公告')
    used = conn.execute('''SELECT (SELECT COUNT(*) FROM ctl_entities WHERE notice_id=? OR status_notice=?)
                                + (SELECT COUNT(*) FROM ctl_history WHERE notice_id=?)''', (notice_id, notice_id, notice_id)).fetchone()[0]
    if used:
        raise Conflict('还有名单条目以这条公告为依据，不能删除')
    conn.execute('DELETE FROM ctl_notices WHERE id=?', (notice_id,))
    _log(conn, 'notice_delete', f'删除公告：{before["title"]}', None, notice_id, title=before['title'], before=before)


NOTICE_SELECT = '''SELECT n.*, (SELECT COUNT(*) FROM ctl_entities WHERE notice_id=n.id) AS listed,
                          (SELECT COUNT(DISTINCT h.entity_id) FROM ctl_history h JOIN ctl_entities e ON e.id=h.entity_id
                           WHERE h.notice_id=n.id AND e.notice_id IS NOT n.id) AS adjusted
                   FROM ctl_notices n'''


def notice(conn: sqlite3.Connection, notice_id: int) -> dict:
    found = db.row(conn, NOTICE_SELECT + ' WHERE n.id=?', (notice_id,))
    if not found:
        raise NotFound('没有找到这条公告')
    return found


def list_notices(conn: sqlite3.Connection) -> list[dict]:
    link_articles(conn)
    items = db.rows(conn, NOTICE_SELECT + ' ORDER BY n.issued DESC, n.id DESC')
    lists = {}
    for r in conn.execute('SELECT notice_id, list, COUNT(*) FROM ctl_entities WHERE notice_id IS NOT NULL GROUP BY notice_id, list'):
        lists.setdefault(r[0], {})[r[1]] = r[2]
    for item in items:
        item['lists'] = lists.get(item['id'], {})
    return items


def link_articles(conn: sqlite3.Connection) -> None:
    """Connect notices to the monitored copy of the same page, once the monitor has it."""
    unlinked = "article_id IS NULL AND url!='' AND EXISTS(SELECT 1 FROM articles WHERE url=ctl_notices.url)"
    if conn.execute(f'SELECT 1 FROM ctl_notices WHERE {unlinked} LIMIT 1').fetchone():     # read first: this runs on every poll
        conn.execute(f'UPDATE ctl_notices SET article_id=(SELECT id FROM articles WHERE url=ctl_notices.url) WHERE {unlinked}')


# --- announcements found by the monitor ------------------------------------------------------------

_ENTRY = re.compile(r'^\s*(\d{1,3})\s*[.．、]\s*(\S.*?)\s*$')
_FIELD = re.compile(r'^\s*([^:：\d]{1,8}?)\s*[:：]\s*(.*?)\s*$')
_DATE = re.compile(r'(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日')
_NUMBER = re.compile(r'(?:【发布文号】\s*)?((?:商务部|海关总署|[、 \t]|和)*公告\s*\d{4}\s*年\s*第\s*\d+\s*号)')
_REGION = re.compile(r'(\d+)\s*家\s*(\S{1,8}?)(?:实体|企业)')


def _iso(match: re.Match) -> str:
    return date(int(match.group(1)), int(match.group(2)), int(match.group(3))).isoformat()


_REF = re.compile(r'(\d{4})\s*年(?:\s*第?\s*(\d+)\s*号)?|第\s*(\d+)\s*号|[和、及与]\s*(\d+)\s*号')


def refs_at(text: str) -> list[tuple[int, str, bool]]:
    """Announcement numbers a text refers to: (position, number, whether its year is certain).

    '2025年第13号和21号公告' gives 商务部公告2025年第13号 and …第21号.  A bare '第21号' takes the
    year it had earlier in the text; failing that the last year mentioned, which is only a guess.
    """
    out: list[tuple[int, str, bool]] = []
    known: dict[str, tuple[str, bool]] = {}
    year = None
    for m in _REF.finditer(text):
        year = m.group(1) or year
        number = m.group(2) or m.group(3) or m.group(4)
        if not number:
            continue
        if m.group(2):                                   # 2025年第13号
            which, certain = m.group(1), True
        elif number in known:                            # mentioned earlier with its year
            which, certain = known[number]
        elif m.group(4) and out and out[-1][2]:          # …第13号和21号: same year as the one before
            which, certain = out[-1][1][5:9], True
        else:
            which, certain = year, False
        if which:
            known.setdefault(number, (which, certain))
            out.append((m.start(), f'商务部公告{which}年第{number}号', certain))
    return out


def references(text: str) -> list[str]:
    return list(dict.fromkeys(number for _, number, _ in refs_at(text)))


def split_name(text: str) -> tuple[str, str]:
    """'通用动力公司（General Dynamics）' → ('通用动力公司', 'General Dynamics')."""
    text = text.strip().rstrip('；;。，,')
    for opener, closer in (('（', '）'), ('(', ')')):
        start = text.find(opener)
        if start > 0 and text.endswith((closer, '）', ')')):
            return text[:start].strip(), text[start + 1:-1].strip()
    if _HAS_CJK.search(text):
        return text, ''
    return '', text


def _annex_start(lines: list[str]) -> int:
    """Index of the first line after the last bare '附件' heading (0 when there is none)."""
    start = 0
    for i, line in enumerate(lines):
        if line in ('附件', '附件：') or re.fullmatch(r'附\s*件', line):
            start = i + 1
    return start


def split_annex(text: str) -> tuple[str, str]:
    """An announcement's own text and its annex (the entity table)."""
    lines = [line.strip() for line in (text or '').replace('\r', '').split('\n')]
    start = _annex_start(lines)
    return '\n'.join(lines[:start]), '\n'.join(lines[start:])


def parse_notice(text: str, title: str = '') -> dict:
    """Pull the number, date, list, measures and entity table out of an announcement's text."""
    lines = [line.strip() for line in (text or '').replace('\r', '').split('\n')]
    whole = '\n'.join(lines)
    number = _NUMBER.search(title) or _NUMBER.search(whole)
    # Date of issue: the header field, the date on the annex, or the date under the signature.  Other dates
    # in the text (e.g. of earlier announcements a statement refers to) are not the date of issue.
    issued = (re.search(r'【发文日期】\s*' + _DATE.pattern, whole) or re.search(r'名单\s*[（(]\s*' + _DATE.pattern, whole)
              or re.search(r'^\s*' + _DATE.pattern + r'\s*$', whole, re.M))
    # Effective date: the first "自…起" — in a statement, in the answer rather than the question.
    effective = re.search(r'自\s*' + _DATE.pattern + r'[^。\n]{0,12}?起', whole.split('答：', 1)[-1])
    probe = title or whole[:300]
    list_ = 'watch' if '关注名单' in probe and '管控名单' not in probe else 'control' if '管控名单' in probe else ''
    region = _REGION.search(title) or _REGION.search(whole)

    measures = []
    for i, line in enumerate(lines):
        if '决定将' in line and not measures:
            for follow in lines[i + 1:]:
                if follow.startswith(('本公告', '附件')):
                    break
                if follow:
                    measures.append(follow)
    start = _annex_start(lines)
    entries: list[dict] = []
    for line in lines[start:]:
        if not line:
            continue
        entry = _ENTRY.match(line)
        if entry:
            zh, en = split_name(entry.group(2))
            entries.append({'name_zh': zh, 'name_en': en, 'aliases': [], 'address': '', 'number': int(entry.group(1))})
            continue
        field = _FIELD.match(line)
        if entries and field:
            label = re.sub(r'\s', '', field.group(1))
            value = field.group(2)
            current = entries[-1]
            if label == '地址':
                current['address'] = value
            elif label == '邮编' and value:
                current['address'] = f'{current["address"]} ({value})'.strip()
            elif label in ('常用名称', '别名', '其他名称', '又名'):
                current['aliases'] += [a.strip() for a in re.split(r'[,，、;；]', value) if a.strip()]
    for item in entries:
        item.pop('number', None)
    return {
        'number': re.sub(r'\s+', '', number.group(1)) if number else '',
        'issued': _iso(issued) if issued else '',
        'effective': _iso(effective) if effective else '',
        'list': list_,
        'region': region.group(2) if region else '',
        'measures': ''.join(measures),
        'entries': entries,
        'refs': references(whole),
    }


def notice_refs(conn: sqlite3.Connection, numbers: list[str]) -> list[dict]:
    """Recorded announcements among the numbers a text mentions, e.g. one whose measures a statement suspends."""
    if not numbers:
        return []
    return db.rows(conn, f'''SELECT n.id, n.number, n.title, COUNT(e.id) AS count FROM ctl_notices n
                             LEFT JOIN ctl_entities e ON e.notice_id=n.id
                             WHERE n.number IN ({','.join('?' * len(numbers))}) GROUP BY n.id ORDER BY n.issued''', numbers)


def candidate_rows(conn: sqlite3.Connection, *, link: bool = True) -> list[dict]:
    """Monitored articles about the lists that no notice covers yet and nobody set aside, newest first.

    Articles dated from the day the data runs to count, and so do articles found after the data
    was loaded that the site dated a little earlier (it sometimes adds pages late).
    """
    if link:
        link_articles(conn)
    seed_info = db.get_setting(conn, 'controls_seed') or {}
    since = seed_info.get('as_of') or '0000-00-00'
    seeded_at = seed_info.get('at') or 0
    try:
        backfill = (date.fromisoformat(since) - timedelta(days=BACKFILL_DAYS)).isoformat()
    except ValueError:
        backfill = since
    dismissed = set(db.get_setting(conn, 'controls_dismissed', []))
    rows = db.rows(conn, f'''
        SELECT a.id, a.title, a.url, a.published, a.discovered FROM articles a
        WHERE a.kind='article' AND ({' OR '.join("a.title LIKE ?" for _ in TITLE_HINT)})
          AND (substr(a.published, 1, 10) >= ? OR (a.discovered >= ? AND COALESCE(substr(a.published, 1, 10), '9999') >= ?))
          AND NOT EXISTS(SELECT 1 FROM ctl_notices n WHERE n.article_id=a.id OR n.url=a.url)
        ORDER BY COALESCE(a.published, '') DESC, a.discovered DESC''',
        [f'%{w}%' for w in TITLE_HINT] + [since, seeded_at, backfill])
    return [r for r in rows if r['id'] not in dismissed]


def article_text(conn: sqlite3.Connection, article_id: str) -> str | None:
    """The latest saved text of a monitored article, or None before the monitor has fetched it."""
    latest = db.row(conn, 'SELECT content FROM versions WHERE article_id=? ORDER BY id DESC LIMIT 1', (article_id,))
    return latest['content'] if latest else None


def read_candidate(conn: sqlite3.Connection, row: dict) -> dict:
    text = article_text(conn, row['id'])
    parsed = parse_notice(text or '', row['title'])
    if not parsed['issued'] and row['published']:
        parsed['issued'] = row['published'][:10]
    parsed['refs'] = notice_refs(conn, parsed['refs'])
    return {**row, 'parsed': parsed, 'saved': text is not None}


def candidates(conn: sqlite3.Connection) -> list[dict]:
    return [read_candidate(conn, row) for row in candidate_rows(conn)]


def dismiss(conn: sqlite3.Connection, article_id: str) -> None:
    title = db.row(conn, 'SELECT title FROM articles WHERE id=?', (article_id,))
    if not title:
        raise NotFound('没有找到这条信息')
    dismissed = db.get_setting(conn, 'controls_dismissed', [])
    if article_id not in dismissed:
        db.set_setting(conn, 'controls_dismissed', dismissed + [article_id])
        _log(conn, 'dismiss', f'标记为无需录入：{title["title"]}', None, None, article_id=article_id, title=title['title'])


def batch_add(conn: sqlite3.Connection, data: dict) -> dict:
    """Add the entities of one announcement in a single step, creating the notice if needed."""
    entries = [e for e in data.get('entries') or [] if (e.get('name_zh') or '').strip() or (e.get('name_en') or '').strip()]
    if not entries:
        raise ControlError('没有可添加的条目')
    list_ = _check_list(data['list'])
    notice_id = data.get('notice_id')
    if notice_id is None:
        notice_data = data.get('notice') or {}
        notice_id = create_notice(conn, notice_data, log=False)
    else:
        _require_notice(conn, notice_id)
    found = db.row(conn, 'SELECT issued, effective, title FROM ctl_notices WHERE id=?', (notice_id,))
    listed_on = valid_date(data.get('listed_on') or found['issued'])
    since = valid_date(data.get('effective') or found['effective'] or listed_on)
    start = conn.execute('SELECT COALESCE(MAX(position), 0) FROM ctl_entities WHERE notice_id=?', (notice_id,)).fetchone()[0]
    ids = []
    for offset, entry in enumerate(entries, start=1):
        ids.append(create_entity(conn, {
            'list': list_, 'name_zh': entry.get('name_zh'), 'name_en': entry.get('name_en'), 'aliases': entry.get('aliases'),
            'region': entry.get('region') or data.get('region'), 'address': entry.get('address'), 'note': entry.get('note'),
            'listed_on': listed_on, 'status_since': since, 'notice_id': notice_id,
        }, log=False, position=start + offset))
    _log(conn, 'batch_add', f'按“{found["title"]}”添加 {len(ids)} 个条目到{LISTS[list_]}', None, notice_id,
         count=len(ids), list=list_, title=found['title'], ids=ids)
    return {'notice_id': notice_id, 'ids': ids}


def log_page(conn: sqlite3.Connection, page: int = 1, size: int = 50) -> dict:
    total = conn.execute('SELECT COUNT(*) FROM ctl_log').fetchone()[0]
    items = [_log_out(r) for r in db.rows(conn, 'SELECT * FROM ctl_log ORDER BY id DESC LIMIT ? OFFSET ?', (size, (max(page, 1) - 1) * size))]
    return {'items': items, 'total': total, 'page': page, 'size': size}


# --- export --------------------------------------------------------------------------------------

CSV_HEADER = ['名单', '中文名称', '英文名称', '其他名称', '国家/地区', '地址', '列入日期', '依据公告', '公告日期', '公告链接',
              '当前状态', '状态生效日期', '暂停截止日期', '状态依据', '备注']


def export_csv(conn: sqlite3.Connection, list_: str = '') -> str:
    on = today()
    where, args = ('WHERE e.list=?', [list_]) if list_ else ('', [])
    rows = [entity_out(r, on) for r in db.rows(conn, f'{ENTITY_SELECT} {where} ORDER BY e.list, e.listed_on DESC, e.position, e.id', args)]
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(CSV_HEADER)
    for e in rows:
        state = STATUS_NAMES[e['state']] + ('（暂停期已结束）' if e['suspension_ended'] else '')
        notice_ = e['notice'] or {}
        basis = e['status_basis'] or {}
        writer.writerow([LISTS.get(e['list'], e['list']), e['name_zh'], e['name_en'], '；'.join(e['aliases']), e['region'], e['address'],
                         e['listed_on'], notice_.get('number') or notice_.get('title', ''), notice_.get('issued', ''), notice_.get('url', ''),
                         state, e['status_since'], e['status_until'] or '', basis.get('number') or basis.get('title', ''), e['note']])
    return '\ufeff' + buffer.getvalue()


# --- initial data --------------------------------------------------------------------------------

def load(conn: sqlite3.Connection, data: dict) -> dict:
    """Insert a compiled data set (see config/control_lists.json)."""
    keys: dict[str, int] = {}
    entities: dict[str, list[int]] = {}
    for item in data['notices']:
        keys[item['key']] = create_notice(conn, {k: item.get(k, '') for k in NOTICE_FIELDS if k != 'article_id'}, log=False)
        for position, e in enumerate(item.get('entities') or [], start=1):
            entities.setdefault(item['key'], []).append(create_entity(conn, {
                'list': item['list'], 'name_zh': e.get('zh', ''), 'name_en': e.get('en', ''), 'aliases': e.get('aliases', []),
                'region': e.get('region') or item.get('region', ''), 'address': e.get('address', ''), 'note': e.get('note', ''),
                'listed_on': item['issued'], 'status_since': item.get('effective') or item['issued'], 'notice_id': keys[item['key']],
            }, log=False, position=position))
    for change in data.get('changes', []):
        ids = [i for key in change['targets'] for i in entities[key]]
        set_status(conn, ids, change['status'], change['since'], change.get('until'), keys[change['notice']],
                   change.get('note', ''), log=False)
    link_articles(conn)
    return {'notices': len(keys), 'entities': sum(len(v) for v in entities.values())}


def seed(conn: sqlite3.Connection) -> None:
    """Load the compiled lists once, into a database that has none yet."""
    if db.get_setting(conn, 'controls_seed') is not None:
        return
    if conn.execute('SELECT 1 FROM ctl_entities LIMIT 1').fetchone() or not SEED_FILE.exists():
        db.set_setting(conn, 'controls_seed', {'skipped': True, 'as_of': today(), 'at': time.time()})
        return
    data = json.loads(SEED_FILE.read_text(encoding='utf-8'))
    counts = load(conn, data)
    _log(conn, 'seed', f'导入初始名单：{counts["entities"]} 个条目、{counts["notices"]} 条公告（资料截至 {data["as_of"]}）',
         None, None, as_of=data['as_of'], **counts)
    db.set_setting(conn, 'controls_seed', {'as_of': data['as_of'], 'at': time.time(), **counts})
