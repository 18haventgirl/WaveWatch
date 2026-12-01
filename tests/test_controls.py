import json
import re
import sqlite3
import time
import unittest
from unittest import mock

from fastapi.testclient import TestClient

from app import config, controls, db, monitor
from app.main import app
from tests.helpers import DataTestCase, article_html, row

SEED = json.loads(controls.SEED_FILE.read_text(encoding='utf-8'))

ANNOUNCEMENT = '''商务部公告2026年第99号 公布将2家美国实体列入出口管制管控名单

【发布单位】安全与管制局
【发布文号】商务部公告2026年第99号
【发文日期】2026年12月05日
根据《中华人民共和国出口管制法》等法律法规有关规定，决定将甲乙公司等2家美国实体列入出口管制管控名单（见附件），并采取以下措施：
一、禁止出口经营者向上述2家实体出口两用物项；正在开展的相关出口活动应当立即停止。
二、特殊情况下确需出口的，出口经营者应当向商务部提出申请。
本公告自公布之日起正式实施。
附件：出口管制管控名单（2026年12月5日）
商务部
2026年12月5日
附件
出口管制管控名单
（2026年12月5日）
1. 甲乙公司（Alpha Beta, Inc.）
地 址：1 Main St., Springfield, USA
邮 编：12345
常用名称：Alpha Beta, AB Corp
2.洛克希德·马丁公司（Lockheed Martin Corporation）
'''


class NamesTest(unittest.TestCase):
    def test_keys_ignore_width_case_punctuation_and_company_type(self):
        k = controls.name_keys
        self.assertEqual(k('ＬＯＣＫＨＥＥＤ\u3000ＭＡＲＴＩＮ ＣＯＲＰ.').core, k('Lockheed Martin Corporation').core)
        self.assertEqual(k('洛克希德·马丁公司').core, '洛克希德马丁')
        self.assertEqual(k('Gibbs&Cox, Inc.').core, k('Gibbs and Cox').core)
        self.assertEqual(k('EXCALIBUR ARMY spol.s.r.o').core, 'excaliburarmy')
        self.assertEqual(k('TCOM, Limited Partnership').core, 'tcom')
        self.assertEqual(k('Politechnika Wrocławska').full, k('POLITECHNIKA WROCLAWSKA').full)
        self.assertEqual(k('Daimlerstraße').full, k('Daimlerstrasse').full)
        self.assertEqual(k('Source Intelligence公司').core, 'sourceintelligence')
        self.assertEqual(k('The Fujikura Parachute Co., Ltd.').core, 'fujikuraparachute')
        self.assertEqual(k('三井E&S株式会社').core, k('三井E and S').core)

    def test_match_levels(self):
        def level(query, name):
            return controls.compare(controls.name_keys(query), controls.name_keys(name))[1:]
        self.assertEqual(level('Lockheed Martin Corporation', 'Lockheed Martin Corporation'), ('exact', 'same'))
        self.assertEqual(level('Sierra Nevada Corp', 'Sierra Nevada Corporation'), ('exact', 'same_core'))
        self.assertEqual(level('Lockheed', 'Lockheed Martin Aeronautics'), ('partial', 'name_contains'))
        self.assertEqual(level('IHI', 'IHI Aerospace Co., Ltd.'), ('partial', 'name_contains'))
        self.assertEqual(level('HENSOLDT Sensors GmbH', 'HENSOLDT AG'), ('partial', 'query_contains'))
        self.assertEqual(level('Marvin Engineering Company', 'Marvin Engeering Company, Inc.'), ('similar', 'similar'))
        self.assertEqual(level('三菱重工', '三菱重工航空发动机株式会社'), ('partial', 'name_contains'))
        # Short or generic words must match whole words, not pieces of other words.
        self.assertEqual(level('Inc', 'BRINC无人机公司'), ('', ''))
        self.assertEqual(level('Insitute of Technology', 'Insitu, Inc.'), ('', ''))
        self.assertEqual(level('AB', 'Alpha Beta'), ('', ''))

    def test_parse_announcement(self):
        parsed = controls.parse_notice(ANNOUNCEMENT, '商务部公告2026年第99号 公布将2家美国实体列入出口管制管控名单')
        self.assertEqual((parsed['number'], parsed['issued'], parsed['effective'], parsed['list'], parsed['region']),
                         ('商务部公告2026年第99号', '2026-12-05', '', 'control', '美国'))
        self.assertTrue(parsed['measures'].startswith('一、禁止出口经营者') and parsed['measures'].endswith('提出申请。'))
        first, second = parsed['entries']
        self.assertEqual((first['name_zh'], first['name_en']), ('甲乙公司', 'Alpha Beta, Inc.'))
        self.assertEqual(first['address'], '1 Main St., Springfield, USA (12345)')
        self.assertEqual(first['aliases'], ['Alpha Beta', 'AB Corp'])
        self.assertEqual(second['name_en'], 'Lockheed Martin Corporation')
        watch = controls.parse_notice('决定将某株式会社列入关注名单（见附件）。\n附件\n关注名单\n1. 某株式会社（Some Co., Ltd.）', '公布将1家日本实体列入关注名单')
        self.assertEqual((watch['list'], watch['region'], len(watch['entries'])), ('watch', '日本', 1))
        # A statement: dates in its text are about other events, not its own date of issue.
        statement = controls.parse_notice('问：……\n答：商务部于2025年4月4日发布2025年21号公告，将16家美国实体列入出口管制管控名单。'
                                          '中方决定自2026年11月10日起，继续暂停实施2025年第21号公告的相关措施2个月。', '答记者问')
        self.assertEqual((statement['issued'], statement['effective'], statement['refs']), ('', '2026-11-10', ['商务部公告2025年第21号']))
        timed = controls.parse_notice('本公告自2025年4月10日12时01分起正式实施。\n商务部\n2025年4月9日')
        self.assertEqual((timed['issued'], timed['effective']), ('2025-04-09', '2025-04-10'))


class SeedTest(DataTestCase):
    def test_counts_match_the_announcements(self):
        for notice in SEED['notices']:
            if notice['kind'] != 'announcement':
                continue
            stated = int(re.search(r'将(\d+)家', notice['title']).group(1))
            self.assertEqual(len(notice['entities']), stated, notice['title'])
            for entity in notice['entities']:
                self.assertTrue(entity['zh'] and entity['en'], entity)
                self.assertNotIn('?', entity['en'] + entity.get('address', ''), entity)
        self.assertEqual(self.one('SELECT COUNT(*) FROM ctl_entities'), 193)
        self.assertEqual(self.one("SELECT COUNT(*) FROM ctl_entities WHERE list='watch'"), 40)
        self.assertEqual(self.one('SELECT COUNT(*) FROM ctl_notices'), len(SEED['notices']))
        seed = self.q("SELECT value FROM settings WHERE key='controls_seed'")[0]
        self.assertEqual(json.loads(seed['value'])['as_of'], SEED['as_of'])
        self.assertEqual(self.one("SELECT COUNT(*) FROM ctl_log WHERE action='seed'"), 1)

    def test_status_history_follows_the_statements(self):
        def state_of(number):
            return {r['status'] for r in self.q('''SELECT e.status FROM ctl_entities e JOIN ctl_notices n ON n.id=e.notice_id
                                                  WHERE n.number=?''', (number,))}
        self.assertEqual(state_of('商务部公告2025年第1号'), {'active'})
        self.assertEqual(state_of('商务部公告2025年第13号'), {'lifted'})
        self.assertEqual(state_of('商务部公告2025年第21号'), {'suspended'})
        self.assertEqual(state_of('商务部公告2025年第22号'), {'lifted'})
        suspended = self.q("SELECT DISTINCT status_since, status_until FROM ctl_entities WHERE status='suspended'")
        self.assertEqual(suspended, [{'status_since': '2026-11-10', 'status_until': '2027-01-09'}])
        sierra = self.q("SELECT id FROM ctl_entities WHERE name_en='Sierra Nevada Corporation'")[0]['id']
        steps = [(h['status'], h['since']) for h in self.q('SELECT * FROM ctl_history WHERE entity_id=? ORDER BY since', (sierra,))]
        self.assertEqual(steps, [('active', '2025-04-04'), ('suspended', '2025-05-14'), ('suspended', '2025-08-12'),
                                 ('suspended', '2025-11-10'), ('suspended', '2026-11-10')])
        insitu = self.q("SELECT status_since, listed_on FROM ctl_entities WHERE name_en='Insitu, Inc.'")[0]
        self.assertEqual(insitu, {'status_since': '2025-08-12', 'listed_on': '2025-04-09'})

    def test_seed_runs_once_and_not_over_user_data(self):
        with db.tx() as conn:
            conn.execute('DELETE FROM ctl_entities')
        db.init()
        self.assertEqual(self.one('SELECT COUNT(*) FROM ctl_entities'), 0)

    def test_upgrade_from_first_schema(self):
        with db.tx() as conn:
            for table in ('ctl_log', 'ctl_history', 'ctl_entities', 'ctl_notices'):
                conn.execute(f'DROP TABLE {table}')
            conn.execute("DELETE FROM settings WHERE key='controls_seed'")
            conn.execute('PRAGMA user_version=1')
        db.init()
        self.assertEqual(self.one('PRAGMA user_version'), db.SCHEMA_VERSION)
        self.assertEqual(self.one('SELECT COUNT(*) FROM ctl_entities'), 193)
        with db.tx() as conn:
            conn.execute(f'PRAGMA user_version={db.SCHEMA_VERSION + 1}')
        with self.assertRaises(RuntimeError):
            db.init()


class SearchTest(DataTestCase):
    def search(self, query, **kw):
        with db.tx() as conn:
            return controls.search(conn, query, **kw)

    def test_answers(self):
        hit = self.search('LOCKHEED MARTIN CORP.')
        self.assertEqual(hit['verdict'], 'hit')
        self.assertEqual(hit['matches'][0]['name_zh'], '洛克希德·马丁公司')
        self.assertEqual(hit['matches'][0]['state'], 'active')
        self.assertGreater(hit['total'], 3)                        # subsidiaries come along as partial matches
        self.assertEqual(self.search('洛克希德马丁')['matches'][0]['name_en'], 'Lockheed Martin Corporation')
        self.assertEqual(self.search('USAR')['matches'][0]['matched_field'], 'alias')
        self.assertEqual(self.search('Sierra Nevada Corp')['matches'][0]['state'], 'suspended')
        self.assertEqual(self.search('Shield AI')['matches'][0]['state'], 'lifted')
        self.assertEqual(self.search('Boeing')['verdict'], 'possible')
        self.assertEqual(self.search('Acme Widgets GmbH')['verdict'], 'none')
        self.assertEqual(self.search('Co., Ltd.')['verdict'], 'too_short')
        self.assertEqual(self.search('a')['verdict'], 'too_short')
        self.assertEqual(self.search('SUBARU', lists=['control'])['verdict'], 'none')
        self.assertEqual(self.search('SUBARU', lists=['watch'])['matches'][0]['list'], 'watch')

    def test_suspension_that_ran_out_counts_as_active(self):
        with db.tx() as conn:
            sierra = conn.execute("SELECT id FROM ctl_entities WHERE name_en='Sierra Nevada Corporation'").fetchone()[0]
            controls.set_status(conn, [sierra], 'suspended', '2026-01-01', '2026-06-30')
        with db.tx() as conn:
            # the newer suspension from the seed still wins: latest by effective date
            self.assertEqual(controls.get_entity(conn, sierra)['status_until'], '2027-01-09')
            controls.set_status(conn, [sierra], 'suspended', '2027-01-10', '2027-01-20')
        with mock.patch.object(controls, 'today', return_value='2027-02-01'):
            with db.tx() as conn:
                item = controls.get_entity(conn, sierra)
                self.assertEqual((item['status'], item['state'], item['suspension_ended']), ('suspended', 'active', True))
                counts = controls.summary(conn)['lists'][0]
                self.assertEqual((counts['suspended'], counts['active']), (0, 126))   # every suspension has run out by then


class ControlsApiTest(DataTestCase):
    def setUp(self):
        super().setUp()
        app.state.no_workers = True
        self.client = TestClient(app)
        self.client.__enter__()

    def tearDown(self):
        self.client.__exit__(None, None, None)
        super().tearDown()

    def test_summary_search_and_screen(self):
        summary = self.client.get('/api/controls/summary').json()
        control = summary['lists'][0]
        self.assertEqual((control['active'], control['suspended'], control['lifted'], control['total']), (110, 16, 27, 153))
        self.assertEqual(summary['suspensions'], [{'until': '2027-01-09', 'count': 16}])
        self.assertEqual(summary['pending'], 0)
        result = self.client.get('/api/controls/search', params={'q': 'Rheinmetall AG'}).json()
        self.assertEqual((result['verdict'], result['matches'][0]['notice']['number']), ('hit', '商务部公告2026年第30号'))
        screened = self.client.post('/api/controls/screen', json={'names': ['Rheinmetall', 'Boeing', 'Nobody Ltd', '  ']}).json()['items']
        self.assertEqual([r['verdict'] for r in screened], ['hit', 'possible', 'none'])
        self.assertEqual(self.client.post('/api/controls/screen', json={'names': []}).status_code, 422)

    def test_list_filters(self):
        def total(**params):
            return self.client.get('/api/controls/entities', params=params).json()['total']
        self.assertEqual(total(), 193)
        self.assertEqual(total(list='watch'), 40)
        self.assertEqual(total(state='suspended'), 16)
        self.assertEqual(total(region='欧盟'), 21)
        self.assertEqual(total(q='Mitsubishi'), 11)
        notice = self.q("SELECT id FROM ctl_notices WHERE issued='2026-11-09'")[0]['id']
        self.assertEqual(total(notice=notice), 16)
        first = self.client.get('/api/controls/entities', params={'list': 'control', 'size': 1}).json()['items'][0]
        self.assertEqual(first['name_zh'], '拉法特集团')          # newest announcement first, in official order

    def test_create_update_status_delete(self):
        bad = self.client.post('/api/controls/entities', json={'list': 'control', 'listed_on': '2026-13-01', 'name_en': 'X'})
        self.assertEqual(bad.status_code, 422)
        self.assertEqual(self.client.post('/api/controls/entities', json={'list': 'nope', 'listed_on': '2026-12-01', 'name_en': 'X'}).status_code, 422)
        self.assertEqual(self.client.post('/api/controls/entities', json={'list': 'control', 'listed_on': '2026-12-01'}).status_code, 422)
        created = self.client.post('/api/controls/entities', json={
            'list': 'control', 'name_zh': '测试公司', 'name_en': 'Test Widgets Inc.', 'aliases': ['TWI', ' TWI '],
            'region': '美国', 'listed_on': '2026-12-01'}).json()
        entity_id = created['id']
        self.assertEqual((created['state'], created['aliases'], len(created['history'])), ('active', ['TWI'], 1))
        self.assertEqual(self.client.get('/api/controls/search', params={'q': 'test widgets'}).json()['verdict'], 'hit')

        updated = self.client.put(f'/api/controls/entities/{entity_id}', json={'name_en': 'Test Widgets Corporation', 'note': '核对过'}).json()
        self.assertEqual(updated['name_en'], 'Test Widgets Corporation')
        self.assertEqual(updated['log'][0]['detail']['fields'], ['name_en', 'note'])

        notice = self.client.post('/api/controls/notices', json={'kind': 'statement', 'title': '答记者问', 'issued': '2026-12-02'}).json()
        self.assertEqual(self.client.post('/api/controls/status', json={
            'ids': [entity_id], 'status': 'suspended', 'since': '2026-12-02', 'until': '2026-12-01', 'notice_id': notice['id']}).status_code, 400)
        done = self.client.post('/api/controls/status', json={
            'ids': [entity_id], 'status': 'suspended', 'since': '2026-12-02', 'until': '2027-03-01', 'notice_id': notice['id']}).json()
        self.assertEqual(done['updated'], 1)
        detail = self.client.get(f'/api/controls/entities/{entity_id}').json()
        self.assertEqual((detail['status'], detail['status_until'], detail['status_basis']['title']), ('suspended', '2027-03-01', '答记者问'))
        self.assertEqual([h['status'] for h in detail['history']], ['suspended', 'active'])
        self.assertEqual(self.client.post('/api/controls/status', json={'ids': [999999], 'status': 'active', 'since': '2026-12-02'}).status_code, 404)

        self.assertEqual(self.client.delete(f'/api/controls/notices/{notice["id"]}').status_code, 409)
        self.assertEqual(self.client.delete(f'/api/controls/entities/{entity_id}').status_code, 200)
        self.assertEqual(self.client.get(f'/api/controls/entities/{entity_id}').status_code, 404)
        self.assertEqual(self.client.delete(f'/api/controls/notices/{notice["id"]}').status_code, 200)
        actions = [r['action'] for r in self.client.get('/api/controls/log').json()['items']]
        self.assertEqual(actions[:6], ['notice_delete', 'delete', 'status', 'notice_create', 'update', 'create'])

    def test_notice_validation(self):
        self.assertEqual(self.client.post('/api/controls/notices', json={'title': 'x', 'issued': '2026-12-01', 'url': 'javascript:alert(1)'}).status_code, 422)
        self.assertEqual(self.client.post('/api/controls/notices', json={'title': '', 'issued': '2026-12-01'}).status_code, 422)
        notice = self.client.post('/api/controls/notices', json={'title': '公告', 'issued': '2026-12-01', 'url': 'https://www.mofcom.gov.cn/x'}).json()
        changed = self.client.put(f'/api/controls/notices/{notice["id"]}', json={'number': '商务部公告2026年第99号'}).json()
        self.assertEqual(changed['number'], '商务部公告2026年第99号')
        self.assertEqual(self.client.put('/api/controls/notices/999999', json={'number': 'x'}).status_code, 404)
        items = self.client.get('/api/controls/notices').json()['items']
        listing = next(n for n in items if n['number'] == '商务部公告2025年第21号')
        statement = next(n for n in items if n['issued'] == '2026-11-09')
        self.assertEqual((listing['listed'], listing['lists'], statement['adjusted']), (16, {'control': 16}, 16))

    def test_announcement_found_by_the_monitor_can_be_imported(self):
        self.site.set_list(15, [row(7, '商务部公告2026年第99号 公布将2家美国实体列入出口管制管控名单', date='2026-12-05 10:00:00')])
        paragraphs = [line for line in ANNOUNCEMENT.split('\n')[2:] if line]
        self.site.set_page('/article/zcfg/7.html', article_html('商务部公告2026年第99号 公布将2家美国实体列入出口管制管控名单', paragraphs))
        monitor.check_source('cn-policy-rules')
        for aid in monitor.due_articles(10, now=time.time() + 1):
            monitor.check_article(aid)
        pending = self.client.get('/api/controls/candidates').json()['items']
        self.assertEqual(len(pending), 1)
        parsed = pending[0]['parsed']
        self.assertEqual((parsed['number'], parsed['issued'], len(parsed['entries'])), ('商务部公告2026年第99号', '2026-12-05', 2))
        self.assertEqual(self.client.get('/api/overview').json()['controls']['pending'], 1)

        preview = self.client.post('/api/controls/parse', json={'text': ANNOUNCEMENT}).json()
        self.assertEqual(preview['entries'][0]['existing'], [])
        self.assertEqual(preview['entries'][1]['existing'][0]['name_zh'], '洛克希德·马丁公司')   # already listed

        article = pending[0]
        result = self.client.post('/api/controls/batch', json={
            'list': 'control', 'region': '美国', 'entries': preview['entries'][:1],
            'notice': {'title': article['title'], 'number': parsed['number'], 'issued': parsed['issued'],
                       'url': article['url'], 'article_id': article['id'], 'measures': parsed['measures']}}).json()
        self.assertEqual(len(result['ids']), 1)
        added = self.client.get(f"/api/controls/entities/{result['ids'][0]}").json()
        self.assertEqual((added['listed_on'], added['notice']['article_id'], added['aliases']), ('2026-12-05', article['id'], ['Alpha Beta', 'AB Corp']))
        self.assertEqual(self.client.get('/api/controls/candidates').json()['items'], [])
        self.assertEqual(self.client.get('/api/controls/summary').json()['lists'][0]['total'], 154)

    def test_dismissing_a_candidate(self):
        self.site.set_list(1, [row(8, '商务部新闻发言人就出口管制管控名单答记者问', date='2026-12-06 09:00:00')])
        self.site.set_page('/article/zcfg/8.html', article_html('商务部新闻发言人就出口管制管控名单答记者问', ['问：……答：……']))
        monitor.check_source('cn-news-domestic')
        pending = self.client.get('/api/controls/candidates').json()['items']
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]['parsed']['entries'], [])
        self.client.post(f"/api/controls/candidates/{pending[0]['id']}/dismiss")
        self.assertEqual(self.client.get('/api/controls/candidates').json()['items'], [])
        self.assertEqual(self.client.post('/api/controls/candidates/nope/dismiss').status_code, 404)

    def test_export(self):
        resp = self.client.get('/api/controls/export.csv', params={'list': 'watch'})
        self.assertEqual(resp.status_code, 200)
        self.assertIn("filename*=UTF-8''", resp.headers['content-disposition'])
        text = resp.content.decode('utf-8')
        self.assertTrue(text.startswith('\ufeff名单,中文名称'))
        self.assertEqual(text.count('\n'), 41)
        self.assertIn('斯巴鲁株式会社', text)

    def test_rejects_other_origins(self):
        resp = self.client.post('/api/controls/status', headers={'origin': 'http://evil.example'},
                                json={'ids': [1], 'status': 'removed', 'since': '2026-12-01'})
        self.assertEqual(resp.status_code, 403)


if __name__ == '__main__':
    unittest.main()
