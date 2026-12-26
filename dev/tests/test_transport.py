"""Build dev/TransportSmoke first. Use an isolated port even when the dashboard is running."""
import json
from contextlib import ExitStack, contextmanager
from http.server import HTTPServer
from pathlib import Path
import subprocess
import tempfile
import threading
import unittest

from receiver import make_handler, open_database


@contextmanager
def serving(server):
    server.server_activate()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield
    finally:
        server.shutdown()
        server.server_close()


class TransportTests(unittest.TestCase):
    def test_offline_buffer_restart_and_csharp_delivery(self):
        dll = Path(__file__).resolve().parents[1] / "TransportSmoke/bin/Release/net10.0/TransportSmoke.dll"
        with tempfile.TemporaryDirectory() as temp, ExitStack() as cleanup:
            directory = Path(temp)
            outbox = directory / "outbox"
            db = open_database(directory / "events.sqlite3")
            cleanup.callback(db.close)
            server = cleanup.enter_context(HTTPServer(("127.0.0.1", 0), make_handler(db), bind_and_activate=False))
            server.server_bind()
            port = server.server_port
            command = ["dotnet", str(dll), str(outbox), str(port)]
            process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                       stderr=subprocess.PIPE, text=True, encoding="utf-8")
            try:
                self.assertEqual(process.stdout.readline().strip(), "BUFFERED")
                stored = json.loads(next(outbox.glob("*.json")).read_text(encoding="utf-8"))
                data = stored["events"][0]["data"]
                self.assertEqual(data["name"], 'Ääni "Diary"\n雪😀')
                self.assertEqual(data["number"], 1.25)
                self.assertEqual(data["values"], [True, None, 3, "\\"])
            finally:
                process.kill()
                process.communicate(timeout=5)

            # Fresh process must deliver the existing file without re-enqueueing the event.
            process = subprocess.Popen(command + ["replay"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                       stderr=subprocess.PIPE, text=True, encoding="utf-8")
            try:
                self.assertEqual(process.stdout.readline().strip(), "BUFFERED")
                with serving(server):
                    process.stdin.write("\n")
                    process.stdin.flush()
                    self.assertEqual(process.stdout.readline().strip(), "DELIVERED")
                self.assertEqual(process.stdout.readline().strip(), "OFFLINE")
                server = cleanup.enter_context(HTTPServer(("127.0.0.1", port), make_handler(db), bind_and_activate=False))
                server.server_bind()
                with serving(server):
                    output, error = process.communicate(timeout=25)
                self.assertEqual(process.returncode, 0, error)
                self.assertIn("ONLINE", output)
                self.assertEqual(db.execute("SELECT COUNT(*) FROM events").fetchone()[0], 1)
                self.assertEqual(list(outbox.glob("*.json")), [])
            finally:
                if process.poll() is None:
                    process.kill()
                    process.communicate(timeout=5)


if __name__ == "__main__":
    unittest.main()
