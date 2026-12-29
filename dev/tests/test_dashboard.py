import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch, Mock
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from http.server import ThreadingHTTPServer
from contextlib import closing

import main
from diary_settings import DEFAULTS, validate_settings, load_settings
from receiver import accept_batch, open_database


class DashboardTests(unittest.TestCase):
    def test_receiving_rate_expires_one_batch_at_a_time(self):
        with patch.object(main, "event_rate", main.EventRate()), patch("main.time.monotonic") as clock:
            clock.return_value = 10
            main.event_rate.sample(20)
            clock.return_value = 10.5
            main.event_rate.sample(7)
            self.assertEqual(main.generation_status()["events_per_second"], 27)
            clock.return_value = 11
            self.assertEqual(main.generation_status()["events_per_second"], 7)
            clock.return_value = 11.5
            self.assertNotIn("events_per_second", main.generation_status())

    def test_voicestudio_status(self):
        service = ('voicestudio', main.SERVICES['voicestudio'])
        with patch('main.narration.voice_api', return_value=b'{"status":"ok"}') as api:
            self.assertEqual(main.service_status(service), ('voicestudio', {'online': True}))
            api.assert_called_once_with('/health', timeout=2)
            api.return_value = b'{}'
            self.assertFalse(main.service_status(service)[1]['online'])
            api.side_effect = main.narration.VoiceError('Offline')
            self.assertFalse(main.service_status(service)[1]['online'])

    def test_validation(self):
        for bad in ({'game_id': '../escape'}, {'beginning_day': True},
                    {'ending_day': 1, 'beginning_day': 2}, {'model': ''},
                    {'generate_scribbles': 'false'}, {'mode': 'unknown'}, {'unknown': 1}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                validate_settings(bad)

    def test_health_endpoint_and_offline(self):
        response = Mock()
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        response.read.return_value = b'Ready'
        with patch('main.urlopen', return_value=response) as get:
            self.assertTrue(main.service_status(('receiver', main.SERVICES['receiver']))[1]['online'])
            self.assertEqual(get.call_args.args[0], 'http://127.0.0.1:8765/health')
        with patch('main.urlopen', side_effect=OSError('offline')):
            self.assertFalse(main.service_status(('receiver', main.SERVICES['receiver']))[1]['online'])

    def test_routes_persistence_and_job_guard(self):
        with tempfile.TemporaryDirectory() as folder:
            settings = Path(folder) / 'settings.json'
            server = ThreadingHTTPServer(('127.0.0.1', 0), main.Handler)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base = f'http://127.0.0.1:{server.server_port}'
            def post(path, value, origin=base):
                request = Request(base+path, json.dumps(value).encode(),
                                  {'Content-Type': 'application/json', 'Origin': origin})
                return urlopen(request)
            try:
                with patch('main.SETTINGS_PATH', settings), patch('main.DIRECTORY', Path(folder)), patch('main.load_settings', side_effect=lambda: load_settings(settings)), patch('main.generation', None), patch('main.subprocess.Popen') as launch:
                    games_url = base + '/api/games'
                    database = Path(folder) / 'events.sqlite3'
                    with urlopen(games_url) as response:
                        self.assertEqual(json.load(response), {'games': []})
                    self.assertFalse(database.exists())
                    events = [
                        dict(schema_version=1, event_id=f'event-{index}', playthrough_id=game,
                             session_id=f'session-{index}', sequence=1, type='session.started',
                             diary_carrier_id=None)
                        for index, game in enumerate(['first-game', 'second-game', 'first-game'])
                    ]
                    with closing(open_database(database)) as db:
                        accept_batch(db, dict(schema_version=1, batch_id='batch', events=events))
                        with urlopen(games_url) as response:
                            self.assertEqual(json.load(response), {'games': ['first-game', 'second-game']})
                    self.assertEqual(json.load(urlopen(base+'/api/settings')), DEFAULTS)
                    saved = {**DEFAULTS, 'game_id': 'game', 'model': 'saved-model'}
                    with patch("main.combat.preview", return_value=[{"id": "raid", "actors": ["enemy"]}]):
                        encounters = json.load(urlopen(base + "/api/encounters?game_id=game"))
                        self.assertEqual(encounters, {"encounters": [{"id": "raid"}]})
                    combat = {**saved, "mode": "combat"}
                    with self.assertRaises(HTTPError) as error:
                        post('/api/generate', combat)
                    self.assertEqual(error.exception.code, 400)
                    launch.return_value.poll.return_value = 0
                    with patch("main.generation", None), post('/api/generate', {**combat, "encounter_ids": ["raid"]}) as response:
                        self.assertEqual(response.status, 202)
                    snapshot = json.loads((Path(folder) / "generation_settings.json").read_text())
                    self.assertEqual(snapshot["encounter_ids"], ["raid"])
                    launch.reset_mock()
                    with post('/api/settings', saved) as response:
                        self.assertEqual(json.load(response), saved)
                    self.assertEqual(load_settings(settings), saved)
                    with self.assertRaises(HTTPError) as error:
                        post('/api/settings', saved, 'http://elsewhere')
                    self.assertEqual(error.exception.code, 403)
                    launch.return_value.poll.return_value = None
                    progress = Path(folder) / main.PROGRESS_FILENAME
                    progress.write_text('{"day": 7, "last_day": 9}')
                    selected = {**saved, 'model': 'current-model'}
                    with post('/api/generate', selected) as response:
                        self.assertEqual(response.status, 202)
                    snapshot = Path(folder) / 'generation_settings.json'
                    self.assertEqual(json.loads(snapshot.read_text()), selected)
                    self.assertFalse(progress.exists())
                    self.assertEqual(launch.call_args.args[0][-2:], ['--progress-file', str(progress)])
                    with patch('main.service_status', side_effect=lambda item: (item[0], {'online': False})):
                        self.assertNotIn('progress', json.load(urlopen(base+'/api/status'))['generation'])
                        progress.write_text('{"day": 1, "last_day": 9}')
                        job = json.load(urlopen(base+'/api/status'))['generation']
                        self.assertEqual(job['progress'], {'day': 1, 'last_day': 9})
                        self.assertEqual(json.load(urlopen(base+'/api/generation')), job)
                        launch.return_value.poll.return_value = 0
                        job = json.load(urlopen(base+'/api/generation'))
                        self.assertEqual(job, {'running': False, 'exit_code': 0})
                        writing = {"tokens": 500, "tokens_per_second": 25.5}
                        progress.write_text(json.dumps({"writing": writing}))
                        self.assertEqual(json.load(urlopen(base+'/api/generation'))["writing"], writing)
                        launch.return_value.poll.return_value = None
                    with self.assertRaises(HTTPError) as error:
                        post('/api/generate', {})
                    self.assertEqual(error.exception.code, 409)
                    self.assertEqual(launch.call_count, 1)
                    launch.return_value.poll.return_value = 0
                    with post('/api/generate', {}) as response:
                        self.assertEqual(response.status, 202)
                    self.assertEqual(json.loads(snapshot.read_text()), saved)
                    target = dict(game="other", timeline="book", day=2)
                    folder_path = Path(folder) / "chronicles" / "other" / "book"
                    folder_path.mkdir(parents=True)
                    (folder_path / "day002.json").write_text("{}")
                    for bad in [dict(target, timeline=".."), dict(target, day=0), dict(target, day=3)]:
                        with self.assertRaises(HTTPError) as error:
                            post('/api/regenerate', bad)
                        self.assertEqual(error.exception.code, 400)
                    with patch("main.regeneration", None):
                        with post('/api/regenerate', target) as response:
                            self.assertEqual(response.status, 202)
                        self.assertEqual(launch.call_args.args[0][-3:], ["--regenerate", "book", "2"])
                        self.assertEqual(json.loads(snapshot.read_text())["game_id"], "other")
                        self.assertEqual(load_settings(settings), saved)
                        launch.return_value.poll.return_value = None
                        self.assertEqual(json.load(urlopen(base+'/api/generation'))['regeneration'], target)
                        with self.assertRaises(HTTPError) as error:
                            post('/api/regenerate', target)
                        self.assertEqual(error.exception.code, 409)
                page = urlopen(base+'/').read()
                self.assertIn(b'<form id="settings">', page)
                self.assertIn(b'aria-label="Recorded games"', page)
                self.assertIn(b'id="generation-progress"', urlopen(base+'/diary').read())
                self.assertIn(b'/api/generation', urlopen(base+'/generation-progress.js').read())
                with urlopen(base+'/generation-icons.png') as icons:
                    self.assertEqual(icons.headers.get_content_type(), 'image/png')
                    self.assertEqual(icons.read(8), b'\x89PNG\r\n\x1a\n')
                self.assertIsInstance(json.load(urlopen(base+'/diaries')), list)
            finally:
                server.shutdown()
                server.server_close()
                thread.join()


if __name__ == '__main__':
    unittest.main()
