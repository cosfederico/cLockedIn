import datetime as dt
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from clockedin import db
from clockedin.agent import providers, run
from clockedin.agent.chats import Message, authors, guess_me, parse_teams, parse_whatsapp, read_chat
from clockedin.agent.prefilter import render, select
from clockedin.rules import Calendar, load_schedule
from test_build_docx import new_db

D = dt.date(2026, 3, 10)  # Tuesday


def test_whatsapp_formats():
    ios = ('‎[3/10/26, 9:05:33 PM] Anna: Messages are end-to-end encrypted.\n'
           '[3/10/26, 9:05:33 PM] Tu: still working\n'
           '[3/12/26, 7:01:00 AM] Anna: ok')
    m = parse_whatsapp(ios)
    assert [(x.ts, x.author) for x in m] == [(dt.datetime(2026, 3, 10, 21, 5, 33), 'Anna'),
                                            (dt.datetime(2026, 3, 10, 21, 5, 33), 'Tu'),
                                            (dt.datetime(2026, 3, 12, 7, 1), 'Anna')]
    it = '[10/03/26, 21:05:33] Tu: ciao\n[25/03/26, 08:00:00] Bea: buongiorno'
    assert parse_whatsapp(it)[1].ts == dt.datetime(2026, 3, 25, 8)  # day first, seen from the 25
    android = ('10/03/26, 21:05 - I messaggi sono crittografati end-to-end.\n'
               '10/03/26, 21:05 - Io Rossi: prima riga\nseconda riga\n'
               '10/03/26, 21:07 - Bea: Audio di 12 secondi, trascrizione: arrivo\n'
               '31/02/26, 10:00 - Bea: impossible date is skipped')
    m = parse_whatsapp(android)
    assert [(x.author, x.text) for x in m] == [('Io Rossi', 'prima riga\nseconda riga'),
                                              ('Bea', 'Audio di 12 secondi, trascrizione: arrivo')]
    assert authors(m) == ['Io Rossi', 'Bea'] or authors(m) == ['Bea', 'Io Rossi']
    with pytest.raises(ValueError):
        parse_whatsapp('just some text')


def test_teams_and_me(tmp_path):
    data = [{'mid': '1', 'dt': '2026-03-10T20:05:00.000Z', 'author': 'Rossi, Io', 'mine': True, 'text': 'deploy'},
            {'mid': '2', 'dt': '2026-03-10T20:06:00Z', 'author': 'Bea', 'mine': False, 'text': 'ok'}]
    (tmp_path / 't.json').write_text(json.dumps(data), encoding='utf-8')
    kind, m = read_chat(tmp_path / 't.json', dt.timezone(dt.timedelta(hours=1)))
    assert kind == 'teams' and m[0].ts == dt.datetime(2026, 3, 10, 21, 5) and m[0].mine
    assert guess_me(m, []) == 'Rossi, Io'
    assert guess_me(parse_whatsapp('[10/03/26, 21:05:33] Tu: x'), []) == 'Tu'
    assert guess_me(parse_whatsapp('[10/03/26, 21:05:33] Io Rossi: x'), ['Io Rossi']) == 'Io Rossi'
    with pytest.raises(ValueError):
        parse_teams({'x': 1}, None)


def msg(h, m, author='Me', text='...', day=D):
    return Message(dt.datetime.combine(day, dt.time(h, m)), author, text)


def sched(d):
    return [] if d.weekday() >= 5 else [(540, 780), (840, 1080)]


def test_prefilter():
    is_me = lambda m: m.author == 'Me'  # noqa: E731
    msgs = [msg(10, 0, text='normal work chat'),
            msg(12, 50, 'Bob', 'pranzo?'), msg(13, 20, text='non ho pranzato'),  # keyword in hours: kept with context
            msg(17, 40, 'Bob', 'context before'),
            msg(20, 0, text='still on it'), msg(20, 20, text='done'),  # out-of-hours session of 2
            msg(20, 45, 'Bob', 'context after'), msg(21, 30, 'Bob', 'too late for context'),
            msg(23, 0, text='single message, no keyword'),  # dropped
            msg(23, 50, text='deploy at midnight'),  # single but keyword: kept
            msg(11, 0, text='saturday', day=dt.date(2026, 3, 14)), msg(11, 5, text='also saturday',
                                                                     day=dt.date(2026, 3, 14))]
    kept = [m.text for m in select(msgs, is_me, sched, ['pranzo', 'deploy'])]
    assert kept == ['pranzo?', 'non ho pranzato', 'still on it', 'done', 'context after', 'deploy at midnight',
                    'saturday', 'also saturday']
    chunks = render(select(msgs, is_me, sched, ['pranzo', 'deploy']), is_me, lambda d: f'[{d:%d}]', 120)
    assert len(chunks) >= 2 and chunks[0].startswith('## 2026-03-10 (Tue) [10]') and '[ME]' in chunks[0]
    assert all('## 2026-03-14' not in c or c.startswith('## 2026-03-14') for c in chunks)  # split only between days


def test_parse_findings():
    answer = 'Sure! ' + json.dumps({'findings': [
        {'date': '2026-03-10', 'start': '21:05', 'end': '21:48', 'activity': 'remote', 'strength': 'strong',
         'quote': 'deploy', 'reasoning': 'r'},
        {'date': '2026-03-10', 'start': '23:50', 'end': '00:20', 'activity': 'teleport', 'strength': '??'},
        {'date': '2025-01-01', 'start': '21:00', 'end': '22:00'},  # outside the period
        {'date': '2026-03-11', 'start': '25:00', 'end': '26:00'},  # impossible time
        {'date': '2026-03-11', 'start': '21:00', 'end': '21:00'}]}) + ' done'
    p = run.parse_findings(answer, dt.date(2026, 3, 1), dt.date(2026, 3, 31), 'test')
    assert [(x.start, x.end, x.activity, x.evidence['strength']) for x in p] == [
        (1265, 1308, 'remote', 'strong'), (1430, 1460, 'remote', 'weak')]
    with pytest.raises(ValueError):
        run.parse_findings('no json here', D, D, 'x')


def test_analyse_keeps_good_parts():
    def provider(prompt, text):
        if 'bad' in text:
            raise providers.ProviderError('boom')
        return json.dumps({'findings': [{'date': '2026-03-10', 'start': '20:00', 'end': '21:00'}]})
    done = []
    props, errors = run.analyse('p', ['good', 'bad', 'good'], provider, 'x', D, D, parallel=2, done=done)
    assert len(props) == 2 and errors == ['part 2: boom'] and sorted(done) == [0, 1, 2]


def test_run_command():
    echo = [sys.executable, '-c', 'import sys; print(sys.stdin.read().upper())']
    assert providers.run_command(echo, 'ciao', 10).strip() == 'CIAO'
    with pytest.raises(providers.ProviderError, match='failed'):
        providers.run_command([sys.executable, '-c', 'import sys; sys.exit(3)'], '', 10)
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(providers.ProviderError, match='cancelled'):
        providers.run_command([sys.executable, '-c', 'import time; time.sleep(30)'], '', 60, cancel)


def test_http_provider():
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            seen.append((self.path, self.headers.get('Authorization'), body))
            if 'response_format' in body:  # an endpoint without JSON mode
                self.send_response(400)
                self.end_headers()
                return
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps({'choices': [{'message': {'content': '{"findings": []}'}}]}).encode())

        def log_message(self, *a):
            pass

    server = HTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        fn = providers.http(f'http://127.0.0.1:{server.server_port}/v1', 'm', 'secret', 10)
        assert fn('system prompt', 'chat') == '{"findings": []}'
        path, auth, body = seen[-1]
        assert path == '/v1/chat/completions' and auth == 'Bearer secret'
        assert body['messages'] == [{'role': 'system', 'content': 'system prompt'}, {'role': 'user', 'content': 'chat'}]
        with pytest.raises(providers.ProviderError, match='set the endpoint'):
            providers.http('', '', None, 10)
        with pytest.raises(providers.ProviderError, match='cannot reach'):
            providers.http('http://127.0.0.1:9/v1', 'm', None, 2)('p', 't')
    finally:
        server.shutdown()


def test_prepare_prompt_and_store(tmp_path):
    conn = new_db(**{'user.first_name': 'Io'})
    s, cal = load_schedule(conn), Calendar('IT')
    msgs = parse_whatsapp('[10/03/26, 21:05:33] Tu: sto lavorando\n[10/03/26, 21:20:00] Tu: deploy fatto')
    p = run.prepare(conn, msgs, 'Tu', dt.date(2026, 3, 1), dt.date(2026, 3, 31), s, cal)
    assert p.kept == 2 and 'working day, schedule 09:00-13:00, 14:00-18:00' in p.chunks[0]
    prompt = run.prompt_text(conn, s)
    assert 'Io' in prompt and 'Mon-Fri 09:00-13:00, 14:00-18:00' in prompt and '{' in prompt and '{user' not in prompt
    (tmp_path / 'c.txt').write_text('x', encoding='utf-8')
    conn.execute("INSERT INTO source_file (kind, path, sha256) VALUES ('whatsapp', 'c.txt', 'h')")
    run.store_messages(conn, 1, msgs, 'Tu')
    run.store_messages(conn, 1, msgs, 'Tu')  # once per source
    assert conn.execute('SELECT count(*), sum(is_me) FROM message').fetchone()[:] == (2, 2)


def test_chat_dialog(tmp_path, monkeypatch):
    import os
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    from PySide6.QtWidgets import QApplication, QMessageBox
    import clockedin.ui.agent_dialog as ad
    app = QApplication.instance() or QApplication([])
    now = dt.date(2026, 3, 31)
    monkeypatch.setattr(ad, 'today', lambda conn=None: now)
    asked = []
    monkeypatch.setattr(QMessageBox, 'question', lambda *a, **k: asked.append(1) or QMessageBox.Yes)
    monkeypatch.setattr(QMessageBox, 'warning', lambda *a, **k: pytest.fail(f'warning: {a[2]}'))
    monkeypatch.setattr(QMessageBox, 'information', lambda *a, **k: pytest.fail(f'info: {a[2]}'))
    fake = lambda prompt, text: json.dumps({'findings': [  # noqa: E731
        {'date': '2026-03-10', 'start': '21:05', 'end': '21:48', 'activity': 'remote', 'strength': 'strong',
         'quote': 'deploy fatto', 'reasoning': 'evening deploy'}]})
    monkeypatch.setattr(ad.providers, 'make', lambda conn, name, cancel=None: fake)
    conn = new_db(**{'archive.root': str(tmp_path / 'A')})
    s, cal = load_schedule(conn), Calendar('IT')
    f = tmp_path / 'chat.txt'
    f.write_text('[10/03/26, 21:05:33] Tu: sto lavorando\n[10/03/26, 21:48:00] Tu: deploy fatto\n', encoding='utf-8')
    for attempt in range(2):
        d = ad.ChatImportDialog(conn, str(f), s, cal)
        assert d.me.currentData() == 'Tu' and d.plan.kept == 2
        d.accept()
        while d.thread.is_alive() or d.poll.isActive():
            app.processEvents()
        assert d.saved == (1 if attempt == 0 else 0)  # the second run finds nothing new
    assert asked == [1]  # privacy question only the first time for this file and provider
    row = conn.execute("SELECT * FROM segment").fetchone()
    assert (row['start'], row['end'], row['status']) == ('21:05', '21:48', 'proposed')
    assert row['source'].startswith('agent:') and json.loads(row['evidence'])['quote'] == 'deploy fatto'
    assert conn.execute('SELECT count(*) FROM message').fetchone()[0] == 2
    assert 'Tu' in db.get_setting(conn, 'user.chat_aliases')
