import html
import ipaddress
from contextlib import contextmanager
import json
import os
import secrets
import sqlite3
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

DB = os.environ.get('THINKING_DB', 'thinking.db')
PRINCIPLES = {
    'assumptions': ('Identify assumptions', 'What are you assuming? Which assumption most needs checking?'),
    'alternatives': ('Consider alternatives', 'What is another plausible option, and why might it work?'),
    'consequences': ('Weigh consequences', 'Who could be affected by your choice, and what might happen?'),
}
GUIDANCE = {
    'assumptions': 'Look for a belief the response treats as true and, if present, how it could be checked.',
    'alternatives': 'Look for another possible option and a reason to consider or reject it.',
    'consequences': 'Look for possible outcomes and who or what might be affected.',
}
RATINGS = ('not yet evident', 'partly evident', 'clearly evident')


def bind_address(value):
    # Only loopback or a specific RFC 1918 IPv4 interface may be selected.
    try:
        address = ipaddress.IPv4Address(value)
    except ipaddress.AddressValueError as exc:
        raise ValueError('BIND_ADDRESS must be a loopback or private IPv4 address.') from exc
    allowed = address.is_loopback or any(address in ipaddress.IPv4Network(block) for block in (
        '10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16'))
    if not allowed:
        raise ValueError('BIND_ADDRESS must be a specific loopback or private IPv4 address; wildcard and public addresses are not allowed.')
    return str(address)


@contextmanager
def connect():
    db = sqlite3.connect(DB, timeout=10)
    db.row_factory = sqlite3.Row
    try:
        with db:
            yield db
    finally:
        db.close()


def init_db():
    with connect() as db:
        db.execute('''CREATE TABLE IF NOT EXISTS exercises (
            id INTEGER PRIMARY KEY, coach_token TEXT UNIQUE NOT NULL, learner_token TEXT UNIQUE NOT NULL,
            scenario TEXT NOT NULL, principles TEXT NOT NULL, initial TEXT, revised TEXT, assessments TEXT)''')


def esc(value):
    return html.escape(str(value), quote=True)


def layout(title, content):
    return f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>{esc(title)} · Thinking practice</title><link rel="stylesheet" href="/style.css"></head><body><header><a href="/">Thinking practice</a><span>A structured decision exercise</span></header><main>{content}</main><footer>Non-clinical practice · Use fictional, non-sensitive information</footer></body></html>'''


def page(title, content):
    return layout(title, f'<h1>{esc(title)}</h1>{content}')


def principle_list(keys):
    return '<ul>' + ''.join(f'<li>{esc(PRINCIPLES[k][0])}</li>' for k in keys) + '</ul>'


def comparison(row):
    return f'<div class="comparison"><section><h3>Initial response</h3><p class="response">{esc(row["initial"])}</p></section><section><h3>Revised response</h3><p class="response">{esc(row["revised"])}</p></section></div>'


class Handler(BaseHTTPRequestHandler):
    def send(self, status, body, content_type='text/html; charset=utf-8', extra=None):
        data = body.encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('X-Content-Type-Options', 'nosniff')
        if extra:
            for k, v in extra.items(): self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def redirect(self, path):
        self.send(303, '', extra={'Location': path})

    def lookup(self, role, token):
        if role not in ('coach', 'learner') or not token: return None
        with connect() as db:
            return db.execute(f'SELECT * FROM exercises WHERE {role}_token = ?', (token,)).fetchone()

    def fail(self, message, status=400):
        self.send(status, page('Unable to continue', f'<p class="notice error">{esc(message)}</p><p><a href="javascript:history.back()">Go back</a></p>'))

    def do_GET(self):
        self.render_get()

    def render_get(self, form=None, error=None, status=200):
        form = form or {}
        error_html = f'<div class="notice error" role="alert"><strong>Please check your entry.</strong> {esc(error)}</div>' if error else ''
        path = urlparse(self.path).path
        if path == '/style.css':
            with open(os.path.join(os.path.dirname(__file__), 'style.css'), encoding='utf-8') as f: self.send(200, f.read(), 'text/css; charset=utf-8')
            return
        if path == '/':
            checks = ''.join(f'<label class="check"><input type="checkbox" name="principle" value="{k}" {"checked" if k in form.get("principle", []) else ""}> <span><strong>{esc(v[0])}</strong><br><span class="hint">{esc(v[1])}</span></span></label>' for k, v in PRINCIPLES.items())
            self.send(status, page('Create a thinking exercise', f'''{error_html}<p>Design a decision for someone to work through independently. You will receive separate private links for the coach and learner.</p>
            <button type="button" class="secondary" id="example">Load fictional example</button><p class="hint">Example only: no real people or sensitive information.</p>
            <form action="/create" method="post"><label for="scenario">Decision scenario</label><textarea id="scenario" name="scenario" maxlength="3000" required placeholder="Describe a decision and its context">{esc(form.get("scenario", [""])[0])}</textarea><fieldset><legend>Thinking principles</legend><p class="hint">Choose at least one. Each has a corresponding reflection prompt.</p>{checks}</fieldset><button>Create exercise</button></form>
            <script>document.getElementById('example').addEventListener('click', () => {{ document.getElementById('scenario').value = 'A fictional neighborhood library has a small budget. Should it buy more books or extend its opening hours? Decide what to recommend and explain why.'; document.querySelectorAll('input[name=principle]').forEach(el => el.checked = true); }}); document.querySelectorAll('form').forEach(f => f.addEventListener('submit', () => {{ const b = f.querySelector('button[type=submit], button:not([type])'); if (b) {{ b.textContent = 'Creating…'; b.disabled = true; }} }}));</script>'''))
            return
        parts = path.strip('/').split('/')
        if len(parts) != 2 or parts[0] not in ('coach', 'learner'):
            self.fail('This page does not exist.', 404); return
        role, token = parts
        row = self.lookup(role, token)
        if not row: self.fail('This link is invalid or the exercise no longer exists.', 404); return
        keys = json.loads(row['principles'])
        scenario = f'<section><h2>Scenario</h2><p class="response">{esc(row["scenario"])}</p></section>'
        if role == 'coach':
            links = f'''<section class="links"><h2>Private exercise links</h2><p>Save your coach link somewhere private so you can return. Share only the learner link with the learner. For another device, use the host computer's network address; see the README.</p><label for="coachlink">Coach link</label><input id="coachlink" readonly value="{esc(self.base_url() + '/coach/' + row['coach_token'])}"><label for="learnerlink">Learner link</label><input id="learnerlink" readonly value="{esc(self.base_url() + '/learner/' + row['learner_token'])}"></section>'''
            content = f'<p class="badge">Status: {"Submitted" if row["revised"] is not None else "Awaiting learner submission"}</p>{links}{scenario}<section><h2>Selected principles</h2>{principle_list(keys)}</section>'
            if row['revised'] is None:
                content += '<section><h2>Responses</h2><p class="notice">No completed submission yet. Refresh this page after the learner submits.</p></section>'
            else:
                saved = {name: values[0] for name, values in form.items()} if error else (json.loads(row['assessments']) if row['assessments'] else {})
                fields = ''
                for k in keys:
                    fields += f'<fieldset><legend>{esc(PRINCIPLES[k][0])}</legend><p class="hint">{esc(GUIDANCE[k])}</p>'
                    for version in ('initial', 'revised'):
                        name = f'{k}_{version}'
                        options = '<option value="">Choose assessment</option>' + ''.join(f'<option value="{esc(r)}" {"selected" if saved.get(name) == r else ""}>{esc(r.capitalize())}</option>' for r in RATINGS)
                        fields += f'<label for="{name}">{version.capitalize()} response</label><select id="{name}" name="{name}" required>{options}</select>'
                    fields += '</fieldset>'
                content += f'''<section><h2>Compare responses</h2>{comparison(row)}<p class="hint">This is an assessment of this exercise, not proof of lasting improvement.</p></section><section><h2>Coach assessment</h2><p>For coach review only. Look for evidence in each response; these ratings are your judgment, not an objective measure. The learner cannot see them.</p>{'<p class="notice success">Assessment saved.</p>' if row['assessments'] and not error else ''}{error_html}<form method="post" action="/coach/{esc(token)}/assess">{fields}<button>Save assessment</button></form></section>'''
            self.send(status, page('Coach review', content)); return
        content = scenario + f'<section><h2>Thinking principles</h2>{principle_list(keys)}</section>'
        if row['revised'] is not None:
            content += f'<section><h2>Submission complete</h2><p class="notice success">Your responses have been submitted.</p>{comparison(row)}</section>'
        elif row['initial'] is not None:
            prompts = ''.join(f'<li><strong>{esc(PRINCIPLES[k][0])}</strong><br>{esc(PRINCIPLES[k][1])}</li>' for k in keys)
            content += f'''<section><h2>Reflect and revise</h2><p>Your initial response is saved. Consider each prompt, then write your revised response. Submitting sends both responses to the coach and locks your revision.</p><h3>Your initial response</h3><p class="response">{esc(row['initial'])}</p><ul class="prompts">{prompts}</ul>{error_html}<form method="post" action="/learner/{esc(token)}/submit"><label for="revised">Revised response</label><textarea id="revised" name="revised" maxlength="5000" required>{esc(form.get("revised", [""])[0])}</textarea><button>Submit both responses</button></form></section>'''
        else:
            content += f'''<section><h2>Start independently</h2><p>Read the scenario and explain what you would do and why. Once saved, your initial response is locked and cannot be edited; reflection prompts appear next. Your coach will receive both responses after you submit your revision.</p>{error_html}<form method="post" action="/learner/{esc(token)}/initial"><label for="initial">Initial response</label><textarea id="initial" name="initial" maxlength="5000" required>{esc(form.get("initial", [""])[0])}</textarea><button>Save and reflect</button></form></section>'''
        self.send(status, page('Learner exercise', content))

    def base_url(self):
        # Relative links would be ambiguous when copied, so use the local server address.
        host = self.headers.get('Host', 'localhost:8000')
        if not all(c.isalnum() or c in '.-:[]' for c in host): host = 'localhost:8000'
        return 'http://' + host

    def do_POST(self):
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if length < 0 or length > 50000: return self.fail('Request is too large.', 413)
            data = parse_qs(self.rfile.read(length).decode('utf-8'), keep_blank_values=True)
        except (ValueError, UnicodeDecodeError): return self.fail('Invalid request.')
        path = urlparse(self.path).path
        if path == '/create':
            scenario = data.get('scenario', [''])[0].strip()
            keys = data.get('principle', [])
            if not scenario or len(scenario) > 3000 or not keys or len(set(keys)) != len(keys) or any(k not in PRINCIPLES for k in keys):
                self.path = '/'
                return self.render_get(data, 'Enter a scenario (up to 3,000 characters) and select at least one valid principle.', 400)
            coach, learner = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
            with connect() as db:
                db.execute('INSERT INTO exercises (coach_token, learner_token, scenario, principles) VALUES (?, ?, ?, ?)', (coach, learner, scenario, json.dumps(keys)))
            return self.redirect('/coach/' + coach)
        parts = path.strip('/').split('/')
        if len(parts) != 3: return self.fail('This action does not exist.', 404)
        role, token, action = parts
        row = self.lookup(role, token)
        if not row: return self.fail('Invalid link.', 404)
        if role == 'learner' and action in ('initial', 'submit'):
            field = 'initial' if action == 'initial' else 'revised'
            value = data.get(field, [''])[0].strip()
            if not value or len(value) > 5000:
                self.path = f'/learner/{token}'
                return self.render_get(data, 'Enter a response of up to 5,000 characters.', 400)
            with connect() as db:
                if action == 'initial':
                    result = db.execute('UPDATE exercises SET initial = ? WHERE id = ? AND initial IS NULL AND revised IS NULL', (value, row['id']))
                else:
                    result = db.execute('UPDATE exercises SET revised = ? WHERE id = ? AND initial IS NOT NULL AND revised IS NULL', (value, row['id']))
                if result.rowcount != 1:
                    return self.fail('This step has already been completed or is not available. Go back to copy your entry, then reload the exercise.', 409)
            return self.redirect('/learner/' + token)
        if role == 'coach' and action == 'assess':
            if row['revised'] is None: return self.fail('An assessment is available after submission.', 409)
            names = [f'{k}_{v}' for k in json.loads(row['principles']) for v in ('initial', 'revised')]
            ratings = {name: data.get(name, [''])[0] for name in names}
            if any(v not in RATINGS for v in ratings.values()):
                self.path = f'/coach/{token}'
                return self.render_get(data, 'Choose an assessment for each response and principle.', 400)
            with connect() as db: db.execute('UPDATE exercises SET assessments = ? WHERE id = ?', (json.dumps(ratings), row['id']))
            return self.redirect('/coach/' + token)
        self.fail('This action is not available for this link.', 403)


if __name__ == '__main__':
    init_db()
    port = int(os.environ.get('PORT', '8000'))
    bind = bind_address(os.environ.get('BIND_ADDRESS', '127.0.0.1'))
    server = ThreadingHTTPServer((bind, port), Handler)
    print(f'Thinking practice running at http://{bind}:{server.server_port}', flush=True)
    if bind != '127.0.0.1':
        print('Network mode: trusted private networks only; use fictional, non-sensitive information.', flush=True)
    server.serve_forever()
