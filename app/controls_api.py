"""HTTP API for the export-control lists (see app/controls.py and app/control_updates.py)."""
from __future__ import annotations

from typing import Annotated, List, Literal
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Response
from pydantic import AfterValidator, BaseModel, Field, field_validator, model_validator

from . import control_updates, controls, db, worker

router = APIRouter(prefix='/api/controls')

ListId = Literal['control', 'watch']
Status = Literal['active', 'suspended', 'lifted', 'removed']
Day = Annotated[str, AfterValidator(controls.valid_date)]
Text = Annotated[str, Field(max_length=300)]


def run(fn, *args, **kwargs):
    """Call into app.controls inside one transaction; its errors become HTTP errors."""
    try:
        with db.tx() as conn:
            return fn(conn, *args, **kwargs)
    except controls.ControlError as exc:
        raise HTTPException(exc.status, str(exc)) from None


def locked(fn):
    """For changes that read, decide and write: take the write lock first (the background pass may be at it too)."""
    def go(conn, *args, **kwargs):
        conn.execute('BEGIN IMMEDIATE')
        return fn(conn, *args, **kwargs)
    return go


def _url(value: str | None) -> str | None:
    if value and not value.startswith(('http://', 'https://')):
        raise ValueError('链接应以 http:// 或 https:// 开头')
    return value


# --- reading ---------------------------------------------------------------------------------------

@router.get('/summary')
def summary():
    return run(lambda conn: {**controls.summary(conn), 'update': control_updates.overview(conn)})


def _lists(value: str) -> List[str] | None:
    return [value] if value in controls.LISTS else None


@router.get('/search')
def search(q: str = '', list: str = ''):
    return run(controls.search, q[:300], _lists(list))


class ScreenRequest(BaseModel):
    names: List[Text] = Field(min_length=1, max_length=1000)
    list: str = ''


@router.post('/screen')
def screen(body: ScreenRequest):
    names = [n.strip() for n in body.names if n.strip()]
    if not names:
        raise HTTPException(400, '请输入至少一个名称')
    return {'items': run(controls.screen, names, _lists(body.list))}


@router.get('/entities')
def entities(list: str = '', state: str = '', region: str = '', notice: int | None = None, q: str = '', page: int = 1, size: int = 50):
    size = max(1, min(size, 200))
    return run(controls.list_entities, list if list in controls.LISTS else '', state if state in controls.STATUSES else '',
               region[:60], notice, q, page, size)


@router.get('/entities/{entity_id}')
def entity(entity_id: int):
    return run(controls.entity_detail, entity_id)


# --- maintenance ---------------------------------------------------------------------------------

class EntityBody(BaseModel):
    name_zh: str = Field('', max_length=300)
    name_en: str = Field('', max_length=300)
    aliases: List[Text] = Field(default_factory=lambda: [], max_length=50)
    region: str = Field('', max_length=60)
    address: str = Field('', max_length=500)
    note: str = Field('', max_length=2000)


class EntityCreate(EntityBody):
    list: ListId
    listed_on: Day
    notice_id: int | None = None
    status: Status = 'active'
    status_since: Day | None = None
    status_until: Day | None = None

    @model_validator(mode='after')
    def _named(self):
        if not self.name_zh.strip() and not self.name_en.strip():
            raise ValueError('请至少填写中文名称或英文名称')
        return self


class EntityPatch(BaseModel):
    list: ListId | None = None
    name_zh: str | None = Field(None, max_length=300)
    name_en: str | None = Field(None, max_length=300)
    aliases: List[Text] | None = Field(None, max_length=50)
    region: str | None = Field(None, max_length=60)
    address: str | None = Field(None, max_length=500)
    listed_on: Day | None = None
    notice_id: int | None = None
    note: str | None = Field(None, max_length=2000)


@router.post('/entities')
def create_entity(body: EntityCreate):
    def go(conn):
        entity_id = controls.create_entity(conn, body.model_dump())
        return controls.entity_detail(conn, entity_id)
    return run(go)


@router.put('/entities/{entity_id}')
def update_entity(entity_id: int, body: EntityPatch):
    def go(conn):
        controls.update_entity(conn, entity_id, body.model_dump(exclude_unset=True))
        return controls.entity_detail(conn, entity_id)
    return run(go)


@router.delete('/entities/{entity_id}')
def delete_entity(entity_id: int):
    run(controls.delete_entity, entity_id)
    return {'ok': True}


class StatusRequest(BaseModel):
    ids: List[int] = Field(min_length=1, max_length=1000)
    status: Status
    since: Day
    until: Day | None = None
    notice_id: int | None = None
    note: str = Field('', max_length=1000)


@router.post('/status')
def set_status(body: StatusRequest):
    return {'updated': len(run(controls.set_status, body.ids, body.status, body.since, body.until, body.notice_id, body.note))}


# --- notices -------------------------------------------------------------------------------------

class NoticeBody(BaseModel):
    kind: Literal['announcement', 'statement', 'other'] = 'announcement'
    number: str = Field('', max_length=100)
    title: str = Field(min_length=1, max_length=300)
    issued: Day
    effective: Day | None = None
    url: str = Field('', max_length=500)
    article_id: str | None = Field(None, max_length=64)
    measures: str = Field('', max_length=4000)
    note: str = Field('', max_length=2000)

    @field_validator('url')
    @classmethod
    def _check_url(cls, value: str) -> str:
        return _url(value.strip()) or ''


class NoticePatch(BaseModel):
    kind: Literal['announcement', 'statement', 'other'] | None = None
    number: str | None = Field(None, max_length=100)
    title: str | None = Field(None, min_length=1, max_length=300)
    issued: Day | None = None
    effective: Day | None = None
    url: str | None = Field(None, max_length=500)
    measures: str | None = Field(None, max_length=4000)
    note: str | None = Field(None, max_length=2000)

    @field_validator('url')
    @classmethod
    def _check_url(cls, value: str | None) -> str | None:
        return _url(value.strip()) if value is not None else value


@router.get('/notices')
def notices():
    return {'items': run(controls.list_notices)}


@router.post('/notices')
def create_notice(body: NoticeBody):
    return run(lambda conn: controls.notice(conn, controls.create_notice(conn, body.model_dump())))


@router.put('/notices/{notice_id}')
def update_notice(notice_id: int, body: NoticePatch):
    return run(controls.update_notice, notice_id, body.model_dump(exclude_unset=True))


@router.delete('/notices/{notice_id}')
def delete_notice(notice_id: int):
    run(controls.delete_notice, notice_id)
    return {'ok': True}


# --- announcements found by the monitor ------------------------------------------------------------

def _mark_existing(entries: list[dict]) -> None:
    """Point out entries that are already on a list, so they are not added twice."""
    names = [e['name_zh'] or e['name_en'] for e in entries]
    if not names:
        return
    for entry, result in zip(entries, run(controls.screen, names, None)):
        entry['existing'] = [{'id': m['id'], 'list': m['list'], 'name_zh': m['name_zh'], 'name_en': m['name_en'], 'state': m['state']}
                             for m in result['matches'] if m['level'] == 'exact']


@router.get('/candidates')
def candidates():
    def go(conn):
        items = controls.candidates(conn)
        marks = control_updates.reviewed(conn)
        for item in items:
            item['plan'] = control_updates.plan_for(conn, item)
            item['review'] = marks.get(item['id'])
        return items
    items = run(go)
    for item in items:
        _mark_existing(item['parsed']['entries'])
    return {'items': items}


@router.post('/candidates/{article_id}/apply')
def apply_candidate(article_id: str):
    return run(locked(control_updates.apply_candidate), article_id)


@router.post('/candidates/{article_id}/dismiss')
def dismiss(article_id: str):
    run(controls.dismiss, article_id)
    return {'ok': True}


class ParseRequest(BaseModel):
    text: str = Field(max_length=200_000)
    title: str = Field('', max_length=300)


@router.post('/parse')
def parse(body: ParseRequest):
    parsed = controls.parse_notice(body.text, body.title)
    _mark_existing(parsed['entries'])
    parsed['refs'] = run(controls.notice_refs, parsed['refs'])
    return parsed


class BatchEntry(EntityBody):
    pass


class BatchRequest(BaseModel):
    list: ListId
    region: str = Field('', max_length=60)
    listed_on: Day | None = None
    effective: Day | None = None
    notice_id: int | None = None
    notice: NoticeBody | None = None
    entries: List[BatchEntry] = Field(min_length=1, max_length=500)

    @model_validator(mode='after')
    def _basis(self):
        if self.notice_id is None and self.notice is None:
            raise ValueError('请选择或填写依据的公告')
        return self


@router.post('/batch')
def batch(body: BatchRequest):
    return run(controls.batch_add, body.model_dump())


# --- history and export ------------------------------------------------------------------------------

@router.get('/log')
def log(page: int = 1, size: int = 50):
    return run(controls.log_page, page, max(1, min(size, 200)))


@router.post('/log/{log_id}/undo')
def undo(log_id: int):
    return run(locked(control_updates.undo), log_id)


# --- automatic or manual updates --------------------------------------------------------------------

class UpdateSettings(BaseModel):
    mode: Literal['auto', 'manual'] | None = None
    email: bool | None = None


@router.get('/settings')
def update_settings():
    return run(control_updates.overview)


@router.put('/settings')
def save_update_settings(body: UpdateSettings):
    def go(conn):
        control_updates.save_settings(conn, body.model_dump(exclude_none=True))
        return control_updates.overview(conn)
    result = run(go)
    worker.wake_content.set()       # handle waiting announcements under the new setting right away
    return result


@router.get('/export.csv')
def export(list: str = ''):
    name = f'{controls.LISTS.get(list, "出口管制名单")}_{controls.today()}.csv'
    body = run(controls.export_csv, list if list in controls.LISTS else '')
    return Response(body.encode('utf-8'), media_type='text/csv; charset=utf-8',
                    headers={'Content-Disposition': f"attachment; filename=\"export-control-lists.csv\"; filename*=UTF-8''{quote(name)}",
                             'Cache-Control': 'no-store'})
