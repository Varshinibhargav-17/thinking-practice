import http.client
from html.parser import HTMLParser
import subprocess
import sys
import os
import tempfile
import threading
import unittest
from urllib.parse import urlencode
from http.server import ThreadingHTTPServer
import app


class LinkParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = {}

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'input' and attrs.get('id') in ('coachlink', 'learnerlink'):
            self.links[attrs['id']] = attrs.get('value')


class FlowTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        app.DB = os.path.join(self.tmp.name, 'test.db')
        app.init_db()
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), app.Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.tmp.cleanup()

    def request(self, method, path, fields=None):
        conn = http.client.HTTPConnection('127.0.0.1', self.server.server_port)
        body = urlencode(fields, doseq=True) if fields is not None else None
        conn.request(method, path, body, {'Content-Type': 'application/x-www-form-urlencoded'} if body is not None else {})
        res = conn.getresponse()
        result = (res.status, dict(res.getheaders()), res.read().decode())
        conn.close()
        return result

    def create(self, scenario='Fictional decision'):
        status, headers, _ = self.request('POST', '/create', {'scenario': scenario, 'principle': ['assumptions', 'alternatives']})
        self.assertEqual(status, 303)
        coach = headers['Location']
        status, _, body = self.request('GET', coach)
        self.assertEqual(status, 200)
        parser = LinkParser()
        parser.feed(body)
        self.assertIn('coachlink', parser.links)
        self.assertIn('learnerlink', parser.links)
        from urllib.parse import urlsplit
        self.assertEqual(urlsplit(parser.links['coachlink']).path, coach)
        learner = urlsplit(parser.links['learnerlink']).path
        self.assertTrue(learner.startswith('/learner/'))
        self.assertEqual(self.request('GET', learner)[0], 200)
        return coach, learner

    def test_creation_validation_and_isolation(self):
        self.assertEqual(self.request('POST', '/create', {'scenario': '', 'principle': 'assumptions'})[0], 400)
        self.assertEqual(self.request('POST', '/create', {'scenario': 'x', 'principle': 'invalid'})[0], 400)
        coach, learner = self.create('<First>')
        coach2, learner2 = self.create('Second')
        self.assertNotEqual(coach, coach2)
        self.assertNotEqual(learner, learner2)
        body = self.request('GET', learner)[2]
        self.assertIn('&lt;First&gt;', body)
        self.assertNotIn('Second', body)
        self.assertNotIn(coach.split('/')[-1], body)
        self.assertNotIn('What are you assuming?', body)

    def test_full_flow_role_separation_and_persistence(self):
        coach, learner = self.create()
        self.assertIn('Awaiting learner submission', self.request('GET', coach)[2])
        self.assertEqual(self.request('GET', '/coach/' + learner.split('/')[-1])[0], 404)
        self.assertEqual(self.request('POST', learner + '/assess', {'assumptions_initial': 'clearly evident'})[0], 403)
        self.assertEqual(self.request('POST', learner + '/submit', {'revised': 'Too early'})[0], 409)
        self.assertEqual(self.request('POST', learner + '/initial', {'initial': 'First answer'})[0], 303)
        self.assertEqual(self.request('POST', learner + '/initial', {'initial': 'Overwrite'})[0], 409)
        body = self.request('GET', learner)[2]
        self.assertIn('What are you assuming?', body)
        self.assertIn('What is another plausible option', body)
        self.assertNotIn('Who could be affected', body)
        app.init_db()  # reopening the same file retains saved state
        self.assertIn('First answer', self.request('GET', learner)[2])
        self.assertEqual(self.request('POST', learner + '/submit', {'revised': 'Revised answer'})[0], 303)
        self.assertEqual(self.request('POST', learner + '/submit', {'revised': 'Overwrite'})[0], 409)
        self.assertEqual(self.request('POST', coach + '/assess', {})[0], 400)
        ratings = {f'{k}_{v}': 'partly evident' for k in ('assumptions', 'alternatives') for v in ('initial', 'revised')}
        self.assertEqual(self.request('POST', coach + '/assess', ratings)[0], 303)
        app.init_db()
        coach_body = self.request('GET', coach)[2]
        self.assertIn('Revised answer', coach_body)
        self.assertIn('Assessment saved', coach_body)
        self.assertIn('value="partly evident" selected', coach_body)
        learner_body = self.request('GET', learner)[2]
        self.assertIn('First answer', learner_body)
        self.assertIn('Revised answer', learner_body)
        self.assertNotIn('partly evident', learner_body)
        self.assertNotIn(coach.split('/')[-1], learner_body)


    def test_direct_coach_post_with_learner_token_preserves_assessment(self):
        coach, learner = self.create()
        self.request('POST', learner + '/initial', {'initial': 'A'})
        self.request('POST', learner + '/submit', {'revised': 'B'})
        names = [f'{k}_{v}' for k in ('assumptions', 'alternatives') for v in ('initial', 'revised')]
        original = dict.fromkeys(names, 'partly evident')
        self.assertEqual(self.request('POST', coach + '/assess', original)[0], 303)
        with app.connect() as db:
            before = db.execute('SELECT assessments FROM exercises WHERE coach_token = ?', (coach.split('/')[-1],)).fetchone()['assessments']
        forged_coach_path = '/coach/' + learner.split('/')[-1] + '/assess'
        self.assertEqual(self.request('POST', forged_coach_path, dict.fromkeys(names, 'clearly evident'))[0], 404)
        with app.connect() as db:
            after = db.execute('SELECT assessments FROM exercises WHERE coach_token = ?', (coach.split('/')[-1],)).fetchone()['assessments']
        self.assertEqual(before, after)
        self.assertNotIn('partly evident', self.request('GET', learner)[2])
        self.assertNotIn('Look for a belief', self.request('GET', learner)[2])

    def test_completed_exercises_remain_isolated(self):
        c1, l1 = self.create('Scenario one')
        c2, l2 = self.create('Scenario two')
        for learner, initial, revised in ((l1, 'Initial one', 'Revision one'), (l2, 'Initial two', 'Revision two')):
            self.assertEqual(self.request('POST', learner + '/initial', {'initial': initial})[0], 303)
            self.assertEqual(self.request('POST', learner + '/submit', {'revised': revised})[0], 303)
        names = [f'{k}_{v}' for k in ('assumptions', 'alternatives') for v in ('initial', 'revised')]
        self.assertEqual(self.request('POST', c1 + '/assess', dict.fromkeys(names, 'not yet evident'))[0], 303)
        self.assertEqual(self.request('POST', c2 + '/assess', dict.fromkeys(names, 'clearly evident'))[0], 303)
        for coach, learner, own, other, rating, other_rating in (
            (c1, l1, 'one', 'two', 'not yet evident', 'clearly evident'),
            (c2, l2, 'two', 'one', 'clearly evident', 'not yet evident')):
            body = self.request('GET', coach)[2]
            self.assertIn('Initial ' + own, body)
            self.assertIn('Revision ' + own, body)
            self.assertNotIn('Initial ' + other, body)
            self.assertNotIn('Revision ' + other, body)
            self.assertIn(f'value="{rating}" selected', body)
            self.assertNotIn(f'value="{other_rating}" selected', body)
            learner_body = self.request('GET', learner)[2]
            self.assertIn('Revision ' + own, learner_body)
            self.assertNotIn('Revision ' + other, learner_body)
            self.assertNotIn(coach.split('/')[-1], learner_body)

    def test_validation_preserves_input(self):
        status, _, body = self.request('POST', '/create', {'scenario': 'Retain <this>'})
        self.assertEqual(status, 400)
        self.assertIn('Retain &lt;this&gt;', body)
        self.assertIn('role="alert"', body)
        coach, learner = self.create()
        status, _, body = self.request('POST', learner + '/initial', {'initial': ' ' * 2})
        self.assertEqual(status, 400)
        self.assertIn('name="initial"', body)
        self.assertIn('locked', body)
        self.assertEqual(self.request('POST', learner + '/initial', {'initial': 'Start'})[0], 303)
        status, _, body = self.request('POST', learner + '/submit', {'revised': ' ' * 3})
        self.assertEqual(status, 400)
        self.assertIn('sends both responses to the coach', body.lower())
        self.assertEqual(self.request('POST', learner + '/submit', {'revised': 'Done'})[0], 303)
        status, _, body = self.request('POST', coach + '/assess', {'assumptions_initial': 'clearly evident'})
        self.assertEqual(status, 400)
        self.assertIn('value="clearly evident" selected', body)
        self.assertIn('Look for a belief', body)
        self.assertNotIn('Look for possible outcomes', body)

    def test_bind_address_restrictions(self):
        self.assertEqual(app.bind_address('127.0.0.1'), '127.0.0.1')
        self.assertEqual(app.bind_address('192.168.1.25'), '192.168.1.25')
        for address in ('0.0.0.0', '8.8.8.8', 'localhost'):
            with self.assertRaises(ValueError):
                app.bind_address(address)


class RestartTest(unittest.TestCase):
    def test_real_process_restart_preserves_all_stages(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = os.environ.copy()
            env.update(THINKING_DB=os.path.join(tmp, 'restart.db'), BIND_ADDRESS='127.0.0.1', PORT='0', PYTHONUNBUFFERED='1')
            process = None
            def start():
                proc = subprocess.Popen([sys.executable, '-u', os.path.abspath(app.__file__)], env=env,
                                        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
                line = proc.stdout.readline().strip()
                self.assertIn('http://127.0.0.1:', line)
                return proc, int(line.rsplit(':', 1)[1])
            def stop(proc):
                proc.terminate()
                proc.wait(timeout=10)
                proc.stdout.close()
            def request(port, method, path, fields=None):
                conn = http.client.HTTPConnection('127.0.0.1', port, timeout=5)
                data = urlencode(fields, doseq=True) if fields is not None else None
                conn.request(method, path, data, {'Content-Type': 'application/x-www-form-urlencoded'} if data is not None else {})
                res = conn.getresponse()
                result = res.status, dict(res.getheaders()), res.read().decode()
                conn.close()
                return result
            try:
                process, port = start()
                status, headers, _ = request(port, 'POST', '/create', {'scenario': 'Restart scenario', 'principle': 'assumptions'})
                self.assertEqual(status, 303)
                coach = headers['Location']
                parser = LinkParser()
                parser.feed(request(port, 'GET', coach)[2])
                from urllib.parse import urlsplit
                learner = urlsplit(parser.links['learnerlink']).path
                self.assertEqual(request(port, 'POST', learner + '/initial', {'initial': 'Before restart'})[0], 303)
                stop(process)
                process = None
                process, port = start()
                self.assertIn('Before restart', request(port, 'GET', learner)[2])
                self.assertEqual(request(port, 'POST', learner + '/submit', {'revised': 'After restart'})[0], 303)
                ratings = {'assumptions_initial': 'not yet evident', 'assumptions_revised': 'clearly evident'}
                self.assertEqual(request(port, 'POST', coach + '/assess', ratings)[0], 303)
                stop(process)
                process = None
                process, port = start()
                body = request(port, 'GET', coach)[2]
                self.assertIn('Before restart', body)
                self.assertIn('After restart', body)
                self.assertIn('value="not yet evident" selected', body)
                self.assertIn('value="clearly evident" selected', body)
            finally:
                if process is not None:
                    stop(process)


if __name__ == '__main__': unittest.main()

