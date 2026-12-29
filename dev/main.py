"""Local RimLLM dashboard: python dev/main.py."""
import json
import sqlite3
import subprocess
import sys
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from http.server import HTTPServer, ThreadingHTTPServer
from urllib.request import Request, urlopen
from http.client import HTTPException
from urllib.parse import urlsplit, parse_qs

import narration
import combat
from host_frontend import DIRECTORY, SPEECH_LOCK, Handler as DiaryHandler
from diary_settings import SETTINGS_PATH, load_settings, regeneration_target, validate_settings
from receiver import open_database, make_handler
from narrator_personality import narrators, write_backstory

PORT = 8766
SERVICES = {
    "receiver": "http://127.0.0.1:8765/health",
    "comfyui": "http://127.0.0.1:8188/system_stats",
    "ollama": "http://127.0.0.1:11434/api/tags",
    "voicestudio": "/health",
}
LOCK = threading.Lock()
generation = None
last_diary_model = None
regeneration = None
PROGRESS_FILENAME = "generation_progress.json"


class EventRate:
    """Count newly committed events in the last second across all batches."""
    def __init__(self):
        self.batches = deque()
        self.lock = threading.Lock()

    def sample(self, count=0):
        with self.lock:
            now = time.monotonic()
            while self.batches and self.batches[0][0] <= now - 1:
                self.batches.popleft()
            if count:
                self.batches.append((now, count))
            return sum(size for _, size in self.batches)


event_rate = EventRate()


def service_status(item):
    name, endpoint = item
    try:
        if name == "voicestudio":
            data = json.loads(narration.voice_api(endpoint, timeout=2))
            return name, {"online": data["status"] == "ok"}
        with urlopen(endpoint, timeout=2) as response:
            body = response.read()
        result = {"online": True}
        if name == "ollama":
            result["models"] = [m["name"] for m in json.loads(body)["models"]]
        return name, result
    except (OSError, ValueError, KeyError, TypeError, narration.VoiceError):
        return name, {"online": False}


def generation_status():
    with LOCK:
        code = generation.poll() if generation else None
        job = {"running": generation is not None and code is None, "exit_code": code}
        rate = event_rate.sample()
        if rate:
            job["events_per_second"] = rate
        if regeneration is not None:
            job["regeneration"] = regeneration
        if job["running"] or code == 0:
            try:
                progress = json.loads((DIRECTORY / PROGRESS_FILENAME).read_text(encoding="utf-8"))
                if job["running"]:
                    job["progress"] = progress
                elif progress.get("writing"):
                    job["writing"] = progress["writing"]
            except (OSError, ValueError):
                pass
        return job


def release_diary_model(model):
    """Ollama acknowledges an unload before the runner has finished exiting."""
    api = "http://127.0.0.1:11434/api"

    def loaded():
        with urlopen(api + "/ps", timeout=2) as response:
            return any(item["name"] in (model, model + ":latest")
                       for item in json.load(response)["models"])

    try:
        if not loaded():
            return
        data = json.dumps({"model": model, "keep_alive": 0}).encode()
        request = Request(api + "/generate", data, {"Content-Type": "application/json"})
        with urlopen(request, timeout=5) as response:
            response.read()
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and loaded():
            time.sleep(.2)
    except (OSError, HTTPException, ValueError, KeyError, TypeError):
        # Speech also works when Ollama is offline.
        return


class Handler(DiaryHandler):
    def prepare_narration(self):
        global last_diary_model
        with LOCK:
            if generation is not None and generation.poll() is None:
                raise BlockingIOError("Wait for diary generation to finish before narrating a new page.")
            model = last_diary_model
            last_diary_model = None
        if model:
            release_diary_model(model)

    def log_request(self, code="-", size="-"):
        if code == 200 and self.command == "GET" and self.path in ("/api/generation", "/api/status"):
            return
        super().log_request(code, size)

    def do_GET(self):
        if self.path == "/api/games":
            database = DIRECTORY / "events.sqlite3"
            try:
                games = []
                if database.is_file():
                    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
                        games = [game_id for (game_id,) in db.execute(
                            "SELECT playthrough_id FROM events GROUP BY playthrough_id ORDER BY MAX(rowid) DESC"
                        )]
                self.reply_json({"games": games})
            except sqlite3.Error:
                self.reply_json({"error": "Could not read recorded games."}, 500)
        elif urlsplit(self.path).path == "/api/encounters":
            game = parse_qs(urlsplit(self.path).query).get("game_id", [""])[0]
            try:
                fights = combat.preview(DIRECTORY / "events.sqlite3", game)
                self.reply_json({"encounters": [{k: v for k, v in f.items() if k != "actors"} for f in fights]})
            except (ValueError, sqlite3.Error) as error:
                self.reply_json({"error": str(error)}, 400)
        elif urlsplit(self.path).path == "/api/personalities":
            try:
                game_id = parse_qs(urlsplit(self.path).query).get('game_id', [''])[0]
                self.reply_json(narrators(game_id))
            except (OSError, ValueError) as error:
                self.reply_json({'error': str(error)}, 400)


        elif self.path == "/api/settings":
            try:
                self.reply_json(load_settings())
            except (OSError, ValueError) as error:
                self.reply_json({"error": str(error)}, 500)



        elif self.path == "/api/generation":
            self.reply_json(generation_status())

            
        elif self.path == "/api/status":
            with ThreadPoolExecutor(max_workers=len(SERVICES)) as pool:
                services = dict(pool.map(service_status, SERVICES.items()))
            self.reply_json({"services": services, "generation": generation_status()})

        elif self.path == "/":
            body = (DIRECTORY / "web/dashboard.html").read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

            
        else:
            if self.path in ("/diary", "/diary/", "/web/diary", "/web/diary/"):
                self.path = "/"
            super().do_GET()

    def do_POST(self):
        global generation, regeneration, last_diary_model
        if self.path == "/api/narrate":
            return super().do_POST()
        if self.headers.get("Origin") != f"http://127.0.0.1:{self.server.server_port}":
            self.reply_json({"error": "Open the dashboard using its 127.0.0.1 address."}, 403)
            return
        try:
            if self.path == "/api/personalities":
                length = int(self.headers.get('Content-Length', '0'))
                if not 0 < length <= 100000:
                    raise ValueError('Invalid personality request size')
                
                value = json.loads(self.rfile.read(length))
                if not isinstance(value, dict):
                    raise ValueError('Invalid personality request')
                
                game_id, pawn_id = value.get('game_id'), value.get('pawn_id')
                with LOCK:
                    if generation is not None and generation.poll() is None:
                        self.reply_json({'error': 'Wait for generation to finish before changing personality.'}, 409)
                        return
                    if pawn_id not in [n['pawn_id'] for n in narrators(game_id)['narrators']]:
                        raise ValueError('Select a recorded diary teller for this game.')
                    text = write_backstory(game_id, pawn_id, value.get('backstory'))
                self.reply_json({'backstory': text})



            elif self.path == "/api/settings":
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 16384:
                    raise ValueError("Invalid settings request size")
                settings = validate_settings(json.loads(self.rfile.read(length)))
                with LOCK:
                    temporary = SETTINGS_PATH.with_suffix(".tmp")
                    temporary.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")
                    temporary.replace(SETTINGS_PATH)
                self.reply_json(settings)



            elif self.path in ("/api/generate", "/api/regenerate"):
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 <= length <= 100000:
                    raise ValueError("Invalid generation request size")
                submitted = json.loads(self.rfile.read(length)) if length else {}
                with LOCK:
                    if SPEECH_LOCK.locked():
                        self.reply_json({"error": "Wait for narration to finish before generating."}, 409)
                        return
                    if generation is not None and generation.poll() is None:
                        self.reply_json({"error": "Generation is already running."}, 409)
                        return
                    target = None
                    extra = []
                    if self.path == "/api/regenerate":
                        if not isinstance(submitted, dict) or set(submitted) != {"game", "timeline", "day"}:
                            raise ValueError("Choose a daily diary entry")
                        regeneration_target(DIRECTORY / "chronicles", **submitted)
                        settings = validate_settings({**load_settings(), "game_id": submitted["game"]})
                        target = submitted
                        extra = ["--regenerate", target["timeline"], str(target["day"])]
                    else:
                        if not isinstance(submitted, dict):
                            raise ValueError("Invalid generation settings")
                        ids = submitted.pop("encounter_ids", None)
                        settings = validate_settings(load_settings() if submitted == {} else submitted)
                        if settings["mode"] == "combat":
                            if not isinstance(ids, list) or not ids or not all(isinstance(i, str) and i for i in ids):
                                raise ValueError("Select at least one completed encounter.")
                            settings["encounter_ids"] = ids
                    if not settings["game_id"]:
                        raise ValueError("Set a game ID before generating.")
                    snapshot = DIRECTORY / "generation_settings.json"
                    snapshot.write_text(json.dumps(settings), encoding="utf-8")
                    progress = DIRECTORY / PROGRESS_FILENAME
                    progress.unlink(missing_ok=True)
                    generation = subprocess.Popen(
                        [sys.executable, "-u", str(DIRECTORY / "generate_chronicles.py"),
                         "--settings", str(snapshot), "--progress-file", str(progress), *extra], cwd=DIRECTORY)
                    regeneration = target
                    last_diary_model = settings["model"]
                self.reply_json({"started": True}, 202)
            else:
                self.reply_json({"error": "Not found"}, 404)



        except (OSError, ValueError) as error:
            self.reply_json({"error": str(error)}, 400)


@contextmanager
def managed_receiver(port=8765, database=DIRECTORY / "events.sqlite3"):
    """Run the receiver in this process so it cannot outlive the dashboard."""
    db = open_database(database)
    try:
        with HTTPServer(("127.0.0.1", port), make_handler(db, event_rate.sample)) as receiver:
            thread = threading.Thread(target=receiver.serve_forever, daemon=True)
            thread.start()
            try:
                yield receiver
            finally:
                receiver.shutdown()
                thread.join()
    finally:
        db.close()


def main():
    with ThreadingHTTPServer(("127.0.0.1", PORT), Handler) as server, managed_receiver():
        print(f"RimLLM: http://127.0.0.1:{PORT} (Ctrl+C to stop)", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            if generation is not None and generation.poll() is None:
                generation.terminate()
                generation.wait()


if __name__ == "__main__":
    main()
