from pathlib import Path
import tempfile
import unittest

from chronicle_files import inherit_assets, organize, transcript
from host_frontend import narrator_name


class ChronicleFilesTests(unittest.TestCase):
    def test_organize_only_known_files_preserving_contents_and_order(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            book = root / "game" / "session"
            book.mkdir(parents=True)
            page = book / "day008.json"
            old = page.with_suffix(".prompt.txt")
            old.write_bytes(b"The writer's background:\r\nRin is a 25-year-old human\r\n")
            (book / "day008.notes.txt").write_text("private")
            (book / "prologue.response.txt").write_text("response")
            modified = book.stat().st_mtime_ns
            self.assertEqual(organize(root), 2)
            self.assertEqual(narrator_name({}, page, {}), "Rin")
            original = old.read_bytes()
            self.assertEqual(organize(root, apply=True), 2)
            self.assertEqual(book.stat().st_mtime_ns, modified)
            self.assertEqual(organize(root, apply=True), 0)
            self.assertEqual(narrator_name({}, page, {}), "Rin")
            self.assertEqual((book / "responses/prologue.response.txt").read_text(), "response")
            self.assertTrue((book / "day008.notes.txt").exists())
            old.write_text("different")
            self.assertEqual(organize(root, apply=True), 0)
            self.assertEqual(old.read_text(), "different")
            self.assertEqual((book / "prompts/day008.prompt.txt").read_bytes(), original)

    def test_fork_carries_mixed_layout_and_media(self):
        with tempfile.TemporaryDirectory() as temp:
            page = Path(temp) / "day001.json"
            target = Path(temp) / "branch" / page.name
            target.parent.mkdir()
            page.with_suffix(".prompt.txt").write_text("prompt")
            page.with_suffix(".scribble.png").write_bytes(b"image")
            transcript(page, ".txt", writing=True).write_text("entry")
            inherit_assets(page, target)
            self.assertEqual((target.parent / "prompts/day001.prompt.txt").read_text(), "prompt")
            self.assertEqual((target.parent / "prose/day001.txt").read_text(), "entry")
            self.assertEqual(target.with_suffix(".scribble.png").read_bytes(), b"image")
