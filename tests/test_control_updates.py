"""Automatic and manual updates of the export-control lists (app/control_updates.py)."""
import json
import time
import unittest
import uuid

from fastapi.testclient import TestClient

from app import control_updates as cu, controls, db, monitor, notify
from app.main import app
from tests.helpers import DataTestCase, article_html, row

# Statements as published on exportcontrol.mofcom.gov.cn (article/gndt/202505/1141, 202508/1156, 202511/1186).
Q_2025_05 = '''商务部新闻发言人就出口管制管控名单答记者问

有记者问：我们注意到，中美日内瓦经贸会谈联合声明中提到中方将暂停或取消自2025年4月2日起针对美国的非关税反制措施，请问在出口管制管控名单方面有什么考虑？
答：根据出口管制相关法律法规规定，商务部于2025年4月4日和9日分别发布了第21号和22号公告，共将28家美国实体列入出口管制管控名单，禁止向其出口两用物项。为落实中美经贸高层会谈的共识，决定自2025年5月14日起，在90天内暂停上述相关措施。出口经营者如需向上述28家实体出口两用物项，应当根据《中华人民共和国两用物项出口管制条例》相关规定向商务部提出申请；商务部将依法依规进行审查，符合规定的将准予许可。'''

Q_2025_08 = '''商务部新闻发言人就出口管制管控名单答记者问

问：我们注意到，中美斯德哥尔摩经贸会谈联合声明提到中方将采取或者维持必要措施，暂停或取消针对美国的非关税反制措施。请问在出口管制管控名单方面有何考虑？
答：根据出口管制相关法律法规规定，商务部于2025年4月4日和9日分别发布了第21号和22号公告，将28家美国实体列入出口管制管控名单，禁止向其出口两用物项。为落实中美经贸高层会谈共识，决定自2025年8月12日起，对于2025年4月4日被列入出口管制管控名单的16家美国实体，继续暂停上述相关措施90天；对于2025年4月9日被列入出口管制管控名单的12家美国实体，停止执行相关措施。出口经营者如需向上述实体出口两用物项，应当根据《中华人民共和国两用物项出口管制条例》相关规定向商务部提出申请；商务部将依法依规进行审查，符合规定的将准予许可。'''

Q_2025_11 = '''商务部新闻发言人就调整出口管制管控名单措施答记者问

问：有消息称，根据中美吉隆坡经贸磋商共识，中方将调整一批针对美国的非关税措施。请问在出口管制管控名单方面有什么考虑？
答：根据出口管制相关法律法规规定，商务部于2025年3月4日和4月4日分别发布了2025年第13号和21号公告，合计将31家美国实体列入出口管制管控名单，禁止向其出口两用物项。为落实中美吉隆坡经贸磋商共识，中方决定自2025年11月10日起，对第13号公告的15家美国实体停止上述相关措施；对第21号公告的16家美国实体继续暂停上述相关措施1年。出口经营者如需向上述实体出口两用物项，应当根据《中华人民共和国两用物项出口管制条例》相关规定向商务部提出申请，商务部将依法依规进行审查，符合规定的将准予许可。'''

# The texts below are made up for the tests, in the wording of the real ones.
EXTEND = '''商务部新闻发言人就调整出口管制管控名单措施答记者问

问：请问在出口管制管控名单方面有什么考虑？
答：根据出口管制相关法律法规规定，商务部于2025年4月4日发布了2025年第21号公告，将16家美国实体列入出口管制管控名单，禁止向其出口两用物项。为落实中美经贸磋商共识，中方决定自2027年1月10日起，对第21号公告的16家美国实体继续暂停上述相关措施3个月。出口经营者如需向上述实体出口两用物项，应当根据《中华人民共和国两用物项出口管制条例》相关规定向商务部提出申请，商务部将依法依规进行审查，符合规定的将准予许可。'''

QA_TITLE = '商务部新闻发言人就调整出口管制管控名单措施答记者问'


def announcement(number: int, names: list[str], *, stated: int | None = None, verb: str = '列入', day: str = '2026年12月5日') -> tuple[str, str]:
    count = len(names) if stated is None else stated
    title = f'商务部公告2026年第{number}号 公布将{count}家美国实体{verb}出口管制管控名单'
    lines = [title, '', '【发布单位】安全与管制局', f'【发布文号】商务部公告2026年第{number}号', f'【发文日期】{day}',
             f'根据《中华人民共和国出口管制法》等法律法规有关规定，决定将{names[0].split("（")[0]}等{count}家美国实体{verb}出口管制管控名单（见附件），并采取以下措施：',
             f'一、禁止出口经营者向上述{count}家实体出口两用物项；正在开展的相关出口活动应当立即停止。' if verb == '列入' else '一、相关措施不再适用。',
             '本公告自公布之日起正式实施。', f'附件：出口管制管控名单（{day}）', '商务部', day, '附件', '出口管制管控名单', f'（{day}）']
    lines += [f'{i}.{name}' for i, name in enumerate(names, start=1)]
    return title, '\n'.join(lines)


NEW = ['甲乙公司（Alpha Beta, Inc.）', '丙丁科技公司（Gamma Delta Technologies）']


class ParseTest(unittest.TestCase):
    def test_real_statements(self):
        found = cu.parse_changes(Q_2025_05)
        self.assertEqual((found['refs'], found['total']), (['商务部公告2025年第21号', '商务部公告2025年第22号'], 28))
        [change] = found['changes']
        self.assertEqual((change['status'], change['since'], change['duration'], change['refs']), ('suspended', '2025-05-14', (90, '天'), []))
        self.assertEqual(cu.add_period(change['since'], *change['duration']), '2025-08-11')

        first, second = cu.parse_changes(Q_2025_08)['changes']
        self.assertEqual((first['status'], first['since'], first['listed_on'], first['count']), ('suspended', '2025-08-12', '2025-04-04', 16))
        self.assertEqual((second['status'], second['since'], second['listed_on'], second['count']), ('lifted', '2025-08-12', '2025-04-09', 12))

        first, second = cu.parse_changes(Q_2025_11)['changes']
        self.assertEqual((first['status'], first['refs'], first['count']), ('lifted', ['商务部公告2025年第13号'], 15))
        self.assertEqual((second['status'], second['refs'], second['duration'], second['since']),
                         ('suspended', ['商务部公告2025年第21号'], (1, '年'), '2025-11-10'))
        self.assertEqual(cu._note(first['text'], first['extra']), '自2025年11月10日起，对第13号公告的15家美国实体停止上述相关措施。')

    def test_questions_are_not_read_as_decisions(self):
        self.assertNotIn('2025年4月2日', cu.answers(Q_2025_05))
        self.assertEqual(cu.parse_changes('问：是否会暂停上述相关措施？\n答：我们将根据情况研究。')['changes'], [])
        [change] = cu.parse_changes('答：自2026年1月1日起不再暂停上述相关措施。')['changes']
        self.assertTrue(change['ambiguous'])

    def test_year_of_a_bare_number(self):
        later = '答：中方决定自2027年1月10日起，继续暂停实施第21号公告的相关措施两个月。'
        found = cu.parse_changes(later)
        self.assertEqual((found['refs'], found['guessed']), (['商务部公告2027年第21号'], ['商务部公告2027年第21号']))
        self.assertEqual(found['changes'][0]['duration'], (2, '个月'))
        found = cu.parse_changes(EXTEND)
        self.assertEqual((found['refs'], found['guessed']), (['商务部公告2025年第21号'], []))   # the year it was given earlier

    def test_periods(self):
        self.assertEqual(cu.add_period('2025-11-10', 1, '年'), '2026-11-09')
        self.assertEqual(cu.add_period('2026-11-10', 2, '个月'), '2027-01-09')
        self.assertEqual(cu.add_period('2027-01-31', 1, '个月'), '2027-02-27')
        self.assertEqual(cu._number('九十'), 90)
        self.assertEqual(cu._number('十二'), 12)
        self.assertEqual(cu._number('两'), 2)


class UpdatesTest(DataTestCase):
    def setUp(self):
        super().setUp()
        app.state.no_workers = True
        self.client = TestClient(app)
        self.client.__enter__()
        with db.tx() as conn:
            notify.save(conn, {'enabled': True, 'host': 'smtp.example.com', 'recipients': ['team@example.com']})

    def tearDown(self):
        self.client.__exit__(None, None, None)
        super().tearDown()

    def page(self, title: str, text: str, published: str | None = '2026-12-05 10:00:00', discovered: float | None = None) -> str:
        """A page as the monitor saves it."""
        article_id = uuid.uuid4().hex[:24]
        now = time.time() if discovered is None else discovered
        with db.tx() as conn:
            conn.execute('INSERT INTO articles(id, url, kind, title, published, discovered, last_check, next_check) VALUES(?,?,?,?,?,?,?,?)',
                         (article_id, f'https://exportcontrol.mofcom.gov.cn/article/gndt/{article_id}.html', 'article', title, published,
                          now, now, now + 3600))
            conn.execute("INSERT INTO versions(article_id, created, digest, content, baseline) VALUES(?,?,?,?,1)", (article_id, now, article_id, text))
        return article_id

    def plan(self, article_id: str) -> dict:
        with db.tx() as conn:
            row = db.row(conn, 'SELECT id, title, url, published, discovered FROM articles WHERE id=?', (article_id,))
            return cu.plan_for(conn, controls.read_candidate(conn, row))

    def mails(self) -> list[dict]:
        return self.q("SELECT kind, subject, text_body FROM emails ORDER BY id")

    def entity(self, name_en: str) -> dict:
        with db.tx() as conn:
            return controls.get_entity(conn, conn.execute('SELECT id FROM ctl_entities WHERE name_en=?', (name_en,)).fetchone()[0])

    def test_recorded_statements_are_recognised_as_known(self):
        for text, published in ((Q_2025_05, '2025-05-15 09:57:34'), (Q_2025_08, '2025-08-12 11:27:43'), (Q_2025_11, '2025-11-06 09:01:29')):
            plan = self.plan(self.page(QA_TITLE, text, published))
            self.assertEqual((plan['kind'], plan['problems']), ('known', []), text[-80:])
        plan = self.plan(self.page(QA_TITLE, Q_2025_11, '2025-11-06 09:01:29'))
        lifted, suspended = plan['changes']
        self.assertEqual((lifted['count'], lifted['targets'][0]['number']), (15, '商务部公告2025年第13号'))
        self.assertEqual((suspended['since'], suspended['until'], suspended['count']), ('2025-11-10', '2026-11-09', 16))

    def test_statement_is_applied_mailed_and_undone(self):
        article = self.page(QA_TITLE, EXTEND)
        plan = self.plan(article)
        self.assertEqual((plan['kind'], plan['ok'], plan['notice']['kind']), ('status', True, 'statement'))
        result = cu.process()
        self.assertEqual((result['applied'], result['held'], result['mail']), (1, 0, self.one('SELECT MAX(id) FROM emails')))
        sierra = self.entity('Sierra Nevada Corporation')
        self.assertEqual((sierra['status'], sierra['status_since'], sierra['status_until']), ('suspended', '2027-01-10', '2027-04-09'))
        self.assertTrue(sierra['status_note'].startswith('自2027年1月10日起，对第21号公告的16家美国实体继续暂停上述相关措施3个月。出口经营者如需'))
        self.assertEqual(sierra['status_basis']['article_id'], article)
        [mail] = self.mails()
        self.assertEqual(mail['kind'], 'alert')
        self.assertIn('管控名单已自动更新', mail['subject'])
        self.assertIn('商务部公告2025年第21号的 16 个条目自 2027-01-10 起暂停实施至 2027-04-09', mail['text_body'])
        self.assertEqual(self.client.get('/api/controls/candidates').json()['items'], [])
        self.assertEqual(cu.process()['applied'], 0)                       # nothing twice

        entry = self.client.get('/api/controls/log').json()['items'][0]
        self.assertEqual((entry['action'], entry['detail']['auto'], entry['detail']['count']), ('import', True, 16))
        update = self.client.get('/api/controls/summary').json()['update']
        self.assertEqual((update['mode'], [r['id'] for r in update['recent']]), ('auto', [entry['id']]))

        self.assertEqual(self.client.post(f"/api/controls/log/{entry['id']}/undo").status_code, 200)
        self.assertEqual(self.client.post(f"/api/controls/log/{entry['id']}/undo").status_code, 409)
        sierra = self.entity('Sierra Nevada Corporation')
        self.assertEqual((sierra['status_since'], sierra['status_until']), ('2026-11-10', '2027-01-09'))
        self.assertEqual(self.one('SELECT COUNT(*) FROM ctl_notices WHERE article_id=?', (article,)), 0)
        [back] = self.client.get('/api/controls/candidates').json()['items']
        self.assertEqual((back['id'], back['review']['result'], back['plan']['ok']), (article, 'held', True))
        self.assertEqual(cu.process()['applied'], 0)                       # a person decides now
        actions = [r['action'] for r in self.client.get('/api/controls/log').json()['items'][:2]]
        self.assertEqual(actions, ['undo', 'import'])

        self.assertEqual(self.client.post(f'/api/controls/candidates/{article}/apply').status_code, 200)
        entry = self.client.get('/api/controls/log').json()['items'][0]
        self.assertEqual((entry['action'], entry['detail']['auto']), ('import', False))
        self.assertEqual(self.entity('Sierra Nevada Corporation')['status_until'], '2027-04-09')
        self.assertEqual(self.client.post(f'/api/controls/candidates/{article}/apply').status_code, 404)

    def test_undo_is_refused_after_later_changes(self):
        self.page(QA_TITLE, EXTEND)
        cu.process()
        entry = self.client.get('/api/controls/log').json()['items'][0]
        sierra = self.entity('Sierra Nevada Corporation')
        self.client.post('/api/controls/status', json={'ids': [sierra['id']], 'status': 'lifted', 'since': '2027-02-01'})
        self.assertEqual(self.client.post(f"/api/controls/log/{entry['id']}/undo").status_code, 409)
        status_entry = self.client.get('/api/controls/log').json()['items'][0]
        self.assertEqual(self.client.post(f"/api/controls/log/{status_entry['id']}/undo").status_code, 400)

    def test_guessed_year_resolves_to_the_one_recorded_announcement(self):
        self.page(QA_TITLE, '问：有何考虑？\n答：中方决定自2027年1月10日起，继续暂停实施第21号公告的相关措施两个月。')
        self.assertEqual(cu.process()['applied'], 1)
        self.assertEqual(self.entity('Sierra Nevada Corporation')['status_until'], '2027-03-09')

    def test_listing_found_by_the_monitor_is_applied(self):
        title, text = announcement(99, NEW)
        self.site.set_list(15, [row(7, title, date='2026-12-05 10:00:00')])
        self.site.set_page('/article/zcfg/7.html', article_html(title, [line for line in text.split('\n')[2:] if line]))
        monitor.check_source('cn-policy-rules')
        for aid in monitor.due_articles(10, now=time.time() + 1):
            monitor.check_article(aid)
        self.assertEqual(cu.process()['applied'], 1)
        alpha = self.entity('Alpha Beta, Inc.')
        self.assertEqual((alpha['list'], alpha['region'], alpha['listed_on'], alpha['state']), ('control', '美国', '2026-12-05', 'active'))
        self.assertEqual(alpha['notice']['number'], '商务部公告2026年第99号')
        self.assertIn('禁止出口经营者向上述2家实体出口两用物项', alpha['measures'])
        self.assertIn('条目：甲乙公司、丙丁科技公司', self.mails()[0]['text_body'])
        self.assertEqual(self.client.get('/api/controls/summary').json()['lists'][0]['total'], 155)

        # The Q&A that comes with it changes nothing and is set aside, on record.
        qa = self.page('商务部新闻发言人就将2家美国实体列入出口管制管控名单答记者问',
                       '问：有何考虑？\n答：中方决定将甲乙公司等2家美国实体列入出口管制管控名单，禁止两用物项对其出口。')
        self.assertEqual(self.plan(qa)['related']['number'], '商务部公告2026年第99号')
        self.assertEqual(cu.process()['set_aside'], 1)
        entry = self.client.get('/api/controls/log').json()['items'][0]
        self.assertEqual((entry['action'], entry['detail']['reason']), ('auto_dismiss', 'info'))
        self.client.post(f"/api/controls/log/{entry['id']}/undo")
        self.assertEqual([c['id'] for c in self.client.get('/api/controls/candidates').json()['items']], [qa])

        # Undoing the listing deletes what it added, unless an entry was edited since.
        listing = next(r for r in self.client.get('/api/controls/log').json()['items'] if r['action'] == 'import')
        self.client.put(f"/api/controls/entities/{alpha['id']}", json={'note': '核对过'})
        self.assertEqual(self.client.post(f"/api/controls/log/{listing['id']}/undo").status_code, 409)
        with db.tx() as conn:
            conn.execute('UPDATE ctl_entities SET updated=0 WHERE id=?', (alpha['id'],))
        self.assertEqual(self.client.post(f"/api/controls/log/{listing['id']}/undo").status_code, 200)
        self.assertEqual(self.client.get('/api/controls/summary').json()['lists'][0]['total'], 153)

    def test_doubtful_pages_wait_for_a_person(self):
        clash = self.page(*announcement(97, ['洛克希德·马丁公司（Lockheed Martin Corporation）', NEW[0]]))
        short = self.page(*announcement(98, NEW, stated=3))
        vague = self.page(QA_TITLE, '问：有何考虑？\n答：中方决定暂停或取消针对美国的部分非关税措施。')
        attached = self.page('商务部公告2026年第96号 公布将5家美国实体列入出口管制管控名单', '附件见下载链接。')
        result = cu.process()
        self.assertEqual((result['applied'], result['held']), (0, 4))
        plans = {c['id']: c['plan'] for c in self.client.get('/api/controls/candidates').json()['items']}
        self.assertEqual([p['code'] for p in plans[clash]['problems']], ['existing'])
        self.assertEqual(plans[clash]['problems'][0]['items'][0]['name'], '洛克希德·马丁公司')
        self.assertEqual(plans[short]['problems'], [{'code': 'count_mismatch', 'expected': 3, 'found': 2}])
        self.assertEqual(plans[vague]['problems'], [{'code': 'unparsed'}])
        self.assertEqual(plans[attached]['problems'], [{'code': 'no_entries'}])
        [mail] = self.mails()
        self.assertIn('4 条', mail['subject'])
        self.assertIn('已在名单上：洛克希德·马丁公司（出口管制管控名单）', mail['text_body'])
        self.assertEqual(cu.process()['held'], 0)                          # asked once
        self.assertEqual(self.one("SELECT COUNT(*) FROM ctl_log WHERE action='hold'"), 4)

    def test_listing_qa_waits_for_its_announcement(self):
        qa = self.page('商务部新闻发言人就将2家美国实体列入出口管制管控名单答记者问',
                       '问：有何考虑？\n答：中方决定将甲乙公司等2家美国实体列入出口管制管控名单，禁止两用物项对其出口。')
        self.assertEqual(self.plan(qa)['kind'], 'wait')
        self.assertEqual(cu.process(), {'applied': 0, 'set_aside': 0, 'held': 0, 'mail': None})
        result = cu.process(now=time.time() + (cu.WAIT_DAYS + 1) * 86400)
        self.assertEqual(result['held'], 1)
        self.assertIn('答记者问提到将 2 家美国实体列入出口管制管控名单，但监测到的栏目里没有对应的公告', self.mails()[0]['text_body'])

    def test_removal(self):
        article = self.page(*announcement(95, ['通用动力公司（General Dynamics）', 'L3哈里斯公司（L3 Harris Technologies）'], verb='移出'))
        plan = self.plan(article)
        self.assertEqual((plan['kind'], plan['ok'], plan['changes'][0]['count']), ('removal', True, 2))
        cu.process()
        gd = self.entity('General Dynamics')
        self.assertEqual((gd['state'], gd['status_since'], gd['status_basis']['number']), ('removed', '2026-12-05', '商务部公告2026年第95号'))

    def test_manual_mode(self):
        self.assertEqual(self.client.put('/api/controls/settings', json={'mode': 'other'}).status_code, 422)
        settings = self.client.put('/api/controls/settings', json={'mode': 'manual'}).json()
        self.assertEqual((settings['mode'], settings['email'], settings['email_ready']), ('manual', True, True))
        first = self.page(*announcement(99, NEW))
        qa = self.page('商务部新闻发言人就将2家美国实体列入出口管制管控名单答记者问',
                       '问：有何考虑？\n答：中方决定将甲乙公司等2家美国实体列入出口管制管控名单，禁止两用物项对其出口。', '2026-12-06 09:00:00')
        self.assertEqual(cu.process()['held'], 1)
        self.assertEqual(self.one('SELECT COUNT(*) FROM ctl_entities'), 193)
        self.assertIn('待确认', self.mails()[0]['subject'])
        items = {c['id']: c for c in self.client.get('/api/controls/candidates').json()['items']}
        self.assertEqual((items[first]['review']['result'], items[first]['plan']['kind']), ('manual', 'listing'))
        self.assertEqual(items[qa]['plan']['kind'], 'wait')

        second = self.page(*announcement(94, ['戊己公司（Epsilon Zeta LLC）']))
        cu.process()
        self.assertEqual(self.client.post(f'/api/controls/candidates/{first}/apply').status_code, 200)
        self.assertEqual(self.one('SELECT COUNT(*) FROM ctl_entities'), 195)
        self.client.put('/api/controls/settings', json={'mode': 'auto', 'email': False})
        result = cu.process()
        self.assertEqual((result['applied'], result['set_aside'], result['mail']), (1, 1, None))   # the second one, and the Q&A
        self.assertEqual(self.entity('Epsilon Zeta LLC')['notice']['article_id'], second)
        log = [r['detail'] for r in self.client.get('/api/controls/log').json()['items'] if r['action'] == 'settings']
        self.assertEqual([(d['mode'], d['email']) for d in log], [('auto', False), ('manual', True)])

    def test_pages_added_late_still_count(self):
        late = self.page(QA_TITLE, EXTEND, published='2026-11-09 10:00:00')
        old = self.page(QA_TITLE, EXTEND, published='2025-11-06 10:00:00')
        with db.tx() as conn:
            ids = [r['id'] for r in controls.candidate_rows(conn)]
        self.assertIn(late, ids)
        self.assertNotIn(old, ids)


if __name__ == '__main__':
    unittest.main()
