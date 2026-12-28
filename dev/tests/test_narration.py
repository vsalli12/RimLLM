import io
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import wave

import host_frontend
import main
import narration


class NarrationTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(main, "last_diary_model", None))
        self.enterContext(patch.object(main, "generation", None))
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        folder = root / "chronicles" / "game" / "book"
        folder.mkdir(parents=True)
        self.page = folder / "day074.json"
        self.page.write_text(json.dumps({"chronicle": "Rain fell.", "story_bits": ["private"]}))
        self.target = dict(game="game", timeline="book", day=74, voice="default")
        directory = patch.object(host_frontend, "DIRECTORY", root)
        directory.start()
        self.addCleanup(directory.stop)
        server = main.ThreadingHTTPServer(("127.0.0.1", 0), main.Handler)
        self.base = f"http://127.0.0.1:{server.server_port}"
        threading.Thread(target=server.serve_forever, args=(.02,), daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

    def narrate(self, origin=None, **changes):
        request = Request(self.base + "/api/narrate", json.dumps({**self.target, **changes}).encode(),
                          {"Origin": origin or self.base, "Content-Type": "application/json"})
        with urlopen(request, timeout=5) as response:
            self.assertEqual(response.headers.get_content_type(), "audio/wav")
            return response.read()

    @patch("main.urlopen")
    def test_release_only_the_diary_model(self, request):
        request.side_effect = [io.BytesIO(b'{"models":[{"name":"other"}]}'),
                               io.BytesIO(b'{"models":[{"name":"diary:latest"}]}'),
                               io.BytesIO(b'{}'), io.BytesIO(b'{"models":[]}')]
        main.release_diary_model("diary")
        request.assert_called_once()
        main.release_diary_model("diary")
        unload = request.call_args_list[2].args[0]
        self.assertEqual(unload.full_url, "http://127.0.0.1:11434/api/generate")
        self.assertEqual(json.loads(unload.data), {"model": "diary", "keep_alive": 0})

    @patch("main.release_diary_model")
    @patch("narration.voice_api", return_value=bytes(2400))
    def test_speech_waits_for_generation_but_replay_can_overlap(self, api, release):
        main.last_diary_model = "diary"
        main.generation = Mock()
        main.generation.poll.return_value = None
        with self.assertRaises(HTTPError) as error:
            self.narrate()
        self.assertEqual(error.exception.code, 409)
        release.assert_not_called()
        main.generation.poll.return_value = 0
        first = self.narrate()
        main.generation.poll.return_value = None
        self.assertEqual(self.narrate(), first)
        api.assert_called_once()
        release.assert_called_once_with("diary")

    @patch("narration.voice_api", return_value=bytes(2400))
    def test_cache_is_specific_to_prose_and_voice(self, api):
        first = self.narrate()
        self.assertEqual(api.call_args.args[1]["input"], "Rain fell.")
        self.assertEqual(self.narrate(), first)
        api.assert_called_once()
        self.assertEqual(next(self.page.parent.glob("*.wav")).read_bytes(), first)
        self.narrate(voice="second")
        self.page.write_text('{"chronicle":"New prose."}')
        self.narrate()
        self.assertEqual(api.call_count, 3)
        self.assertEqual(len(list(self.page.parent.glob("*.wav"))), 3)

    @patch("narration.voice_api", return_value=bytes(2400))
    def test_long_prologue_becomes_one_wav(self, api):
        text = "A quiet morning. " * 300
        self.page.with_name("prologue.json").write_text(json.dumps({"chronicle": text}))
        with wave.open(io.BytesIO(self.narrate(day=0))) as audio:
            self.assertEqual(audio.getframerate(), 24000)
            self.assertEqual(audio.getnchannels(), 1)
            self.assertEqual(audio.getnframes(), 2400)
        chunks = [call.args[1]["input"] for call in api.call_args_list]
        self.assertTrue(all(0 < len(chunk) <= 4096 for chunk in chunks))
        self.assertEqual(" ".join(chunks), text.strip())

    @patch("narration.voice_api")
    def test_only_saved_profiles_are_listed(self, api):
        api.return_value = json.dumps({"voices": [
            {"type": "profile", "voice_id": "id", "name": "Reader"},
            {"type": "openai_alias", "name": "Alias"}]}).encode()
        with urlopen(self.base + "/api/voices") as response:
            self.assertEqual(json.load(response), {"voices": [{"id": "id", "name": "Reader"}]})

    @patch("narration.voice_api")
    def test_no_arbitrary_text_or_paths_and_no_partial_files(self, api):
        for field in [dict(game=".."), dict(day=-1), dict(voice=None), dict(text="Other text"),
                      dict(origin="http://example.org")]:
            with self.assertRaises(HTTPError) as error:
                self.narrate(**field)
            self.assertIn(error.exception.code, (400, 403))
        api.assert_not_called()
        self.page.write_text(json.dumps({"chronicle": "Word " * 900}))
        api.side_effect = [bytes(100), narration.VoiceError("Offline")]
        with self.assertRaises(HTTPError) as error:
            self.narrate()
        self.assertEqual(error.exception.code, 502)
        self.assertEqual(list(self.page.parent.iterdir()), [self.page])
