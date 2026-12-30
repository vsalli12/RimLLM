import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, Mock

from RAG_main import add_context
from generate_chronicles import continue_diary, game_timeline, generate_days, regenerate_page

MODEL = "test-diary-model"


def event(day, sequence, session="a", data=None, kind="colony.letter"):
    return dict(playthrough_id="game", session_id=session, event_id=f"{session}-{sequence}",
                sequence=sequence, game_day=day, tick=day * 60000, tick_of_day=0,
                diary_carrier_id="writer", type=kind, data=data or {"label": "News", "text": "A visitor arrived."})


class GenerateChroniclesTests(unittest.TestCase):
    @patch("generate_chronicles.requests.post")
    @patch("generate_chronicles.save_story")
    def test_regeneration_rewrites_only_selected_prose_on_original_branch(self, save, post):
        events = [event(1, 1), event(2, 2, data={"label": "Old branch", "text": "A visitor arrived."}),
                  event(2, 3, data={"label": "Later addition", "text": "This was recorded later."}),
                  event(2, 1, "b", kind="session.started")]
        original = dict(day=2, game_id="game", session_id="a", model="original", chronicle="Old prose.",
                        page_title="A visit", story_bits=["Guest arrived."], narrator_name="Sam")
        memory = [dict(playthrough_id="game", session_id="a", day=day, source_end_sequence=day,
                       chronicle="Old prose.", story_bits=[bit])
                  for day, bit in enumerate(["Past event.", "Guest arrived.", "Future event."], 1)]
        post.return_value.json.return_value = {"message": {"content": json.dumps(
            dict(chronicle="New prose.", page_title="Changed", story_bits=["Wrong."]))}}
        with tempfile.TemporaryDirectory() as temp, contextlib.redirect_stdout(io.StringIO()):
            folder = Path(temp) / "game" / "book"
            folder.mkdir(parents=True)
            path = folder / "day002.json"
            path.write_text(json.dumps(original))
            (folder / "story_memory.json").write_text(json.dumps(memory))
            (folder / "day003.json").write_text("unchanged")
            regenerate_page(events, path, model=MODEL)
            self.cleanup.assert_called_once()
            raw = self.cleanup.call_args.args[0]
            self.assertIn("Old branch", raw)
            self.assertNotIn("Later addition", raw)
            prompt = post.call_args.kwargs["json"]["messages"][1]["content"]
            for expected in ["CLEANED_MARKER", "A visit", "Guest arrived.", "Past event."]:
                self.assertIn(expected, prompt)
            self.assertNotIn("Future event.", prompt)
            self.assertEqual(json.loads(path.read_text()), {**original, "chronicle": "New prose."})
            self.assertEqual((folder / "prose/day002.txt").read_text(), "New prose.\n")
            self.assertEqual((folder / "story_memory.json").read_text(), json.dumps(memory))
            self.assertEqual((folder / "day003.json").read_text(), "unchanged")
            save.assert_not_called()
            self.images.assert_not_called()

    @patch("generate_chronicles.requests.post")
    def test_failed_rewrite_preserves_page_and_previous_logs(self, post):
        with tempfile.TemporaryDirectory() as temp, contextlib.redirect_stdout(io.StringIO()):
            folder = Path(temp) / "game" / "a"
            folder.mkdir(parents=True)
            path = folder / "day001.json"
            path.write_text(json.dumps(dict(day=1, game_id="game", chronicle="Original", story_bits=[])))
            path.with_suffix(".prompt.txt").write_text("old prompt")
            before = {p.name: p.read_bytes() for p in folder.iterdir()}
            for payload in [{"message": {"content": "not JSON"}},
                            {"message": {"content": '{"chronicle":"partial"}'}, "done_reason": "length"}]:
                post.return_value.json.return_value = payload
                with self.assertRaises(ValueError):
                    regenerate_page([event(1, 1)], path, model=MODEL)
                self.assertEqual({p.name: p.read_bytes() for p in folder.iterdir()}, before)

    def setUp(self):
        rag_patch = patch('generate_chronicles.RAG_main.add_context', side_effect=lambda prompt: prompt)
        self.rag = rag_patch.start()
        self.addCleanup(rag_patch.stop)
        cleanup_patch = patch('generate_chronicles.RAG_main.clean_event_log',
                              return_value='A visitor arrived. CLEANED_MARKER')
        self.cleanup = cleanup_patch.start()
        self.addCleanup(cleanup_patch.stop)
        image_patch = patch('generate_chronicles.ensure_entry_scribble')
        self.images = image_patch.start()
        self.addCleanup(image_patch.stop)

    @patch('generate_chronicles.GENERATE_SCRIBBLES', True)
    def test_image_failure_does_not_discard_completed_diary(self):
        self.images.side_effect = RuntimeError('ComfyUI offline')
        reply = Mock()
        reply.json.return_value = {'message': {'content': json.dumps({'chronicle': 'Saved diary.', 'story_bits': []})}}
        with tempfile.TemporaryDirectory() as folder, patch('generate_chronicles.requests.post', return_value=reply), contextlib.redirect_stdout(io.StringIO()):
            generate_days([event(1, 1)], folder, 1, model=MODEL)
            self.assertEqual(json.loads((Path(folder) / 'day001.json').read_text())['chronicle'], 'Saved diary.')
            self.assertTrue((Path(folder) / 'story_memory.json').exists())

    @patch('generate_chronicles.GENERATE_SCRIBBLES', True)
    def test_skipped_diary_gets_missing_scribble_without_text_inference(self):
        with tempfile.TemporaryDirectory() as folder, patch('generate_chronicles.FORCE_GENERATE_NEW', False), patch('generate_chronicles.requests.post') as post, contextlib.redirect_stdout(io.StringIO()):
            path = Path(folder) / 'day001.json'
            path.write_text(json.dumps({'day': 1, 'chronicle': 'Saved diary.', 'story_bits': []}))
            generate_days([event(1, 1)], folder, 1, model=MODEL)
            post.assert_not_called()
            self.images.assert_called_once_with(path, model=MODEL)

    def test_explicit_session_can_resume_original_after_new_session_starts(self):
        records = [event(1, 1), event(9, 2),
                   event(9, 1, 'b', kind='session.started')]
        selected, timeline = game_timeline(records, 'game', 'a')
        self.assertEqual(selected, 'a')
        self.assertEqual([e['event_id'] for e in timeline], ['a-1', 'a-2'])
        with self.assertRaisesRegex(ValueError, 'not found'):
            game_timeline(records, 'game', 'missing')

    @patch("generate_chronicles.requests.post")
    def test_daily_output_keeps_palette_out_of_prose(self, post):
        events = [event(1, 1, kind="pawn.profile", data=dict(
            pawn_id="a", name="Shift", is_humanlike=True, hostile_to_player=True)),
            event(1, 2, kind="pawn.observed", data={"pawn_id": "a"})]
        text = "Shift came alone."
        post.return_value.json.return_value = {"message": {"content": json.dumps(
            {"chronicle": text, "story_bits": []})}}
        with tempfile.TemporaryDirectory() as temp:
            generate_days(events, temp, 1, model=MODEL)
            path = Path(temp) / "day001.json"
            entry = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(entry["pawns"], [{"pawn_id": "a", "name": "Shift", "alignment": "hostile"}])
            self.assertEqual(entry["chronicle"], text)
            self.assertEqual((path.parent / "prose/day001.txt").read_text(encoding="utf-8"), text + "\n")

    def test_glossary_uses_only_cleaned_events_and_preserves_history(self):
        with tempfile.TemporaryDirectory() as temp, patch("generate_chronicles.requests.post") as post:
            folder = Path(temp)
            glossary = folder / "glossary.json"
            glossary.write_text(json.dumps({
                "visitor": {"description": "Event definition."},
                "mechanoid": {"description": "Memory definition."},
                "diary": {"description": "Instruction definition."},
            }))
            self.rag.side_effect = lambda log: add_context(log, glossary)
            post.return_value.json.return_value = {"message": {"content": json.dumps(
                {"chronicle": "Entry.", "story_bits": ["A mechanoid attacked."]})}}
            generate_days([event(1, 1), event(2, 2)], folder, 1, model=MODEL)
            sent = post.call_args.kwargs["json"]["messages"][1]["content"]
            self.assertEqual(sent.count("Event definition."), 1)
            self.assertIn("Yesterday: A mechanoid attacked.", sent)
            self.assertNotIn("Memory definition.", sent)
            self.assertNotIn("Instruction definition.", sent)
            self.assertNotIn("Event definition.", (folder / "events/day002.events.cleaned.txt").read_text())

    def test_stops_at_gap_and_passes_memory_to_next_day(self):
        reply = Mock()
        reply.json.return_value = {"message": {"content": json.dumps({"chronicle": "Our diary.", "story_bits": ["We welcomed a visitor."]})}}
        progress = Mock()
        with tempfile.TemporaryDirectory() as folder, patch("generate_chronicles.requests.post", return_value=reply) as post, contextlib.redirect_stdout(io.StringIO()):
            stop = generate_days([event(1, 1), event(2, 2), event(4, 3)], folder, 1,
                                 model=MODEL, report_progress=progress)
            self.assertEqual(stop, 3)
            self.assertEqual([call.args for call in progress.call_args_list], [(1, 2), (2, 2)])
            self.assertEqual(post.call_count, 2)
            self.assertEqual(self.cleanup.call_count, 2)
            self.assertEqual([call.kwargs['model'] for call in self.cleanup.call_args_list], [MODEL, MODEL])
            self.assertEqual([call.kwargs['json']['model'] for call in post.call_args_list], [MODEL, MODEL])
            self.assertEqual(json.loads((Path(folder) / 'day002.json').read_text())['model'], MODEL)
            sent = post.call_args_list[0].kwargs['json']['messages'][1]['content']
            raw = self.cleanup.call_args_list[0].args[0]
            self.assertIn('Major events', raw)
            self.assertNotIn("The writer's background", raw)
            self.assertNotIn(raw, sent)
            self.assertIn('CLEANED_MARKER', sent)
            self.assertIn("The writer's background", sent)
            self.assertEqual((Path(folder) / 'events/day001.events.raw.txt').read_text(), raw)
            self.assertIn('CLEANED_MARKER', (Path(folder) / 'events/day001.events.cleaned.txt').read_text())
            self.assertEqual(self.rag.call_count, 2)
            for call in self.rag.call_args_list:
                self.assertEqual(call.args, ('A visitor arrived. CLEANED_MARKER',))
            for call in post.call_args_list:
                prompt = call.kwargs["json"]["messages"][1]["content"]
                self.assertIn('A visitor arrived.', prompt)
                self.assertIn("Today's events (cleaned from recorded events)", prompt)
                self.assertIn('never pad it with unrecorded actions', prompt)
            self.assertEqual(post.call_args.kwargs["json"]["format"], "json")
            self.assertIn("Yesterday: We welcomed a visitor.", post.call_args_list[1].kwargs["json"]["messages"][1]["content"])
            self.assertEqual((Path(folder) / "prose/day002.txt").read_text(), "Our diary.\n")
            self.assertFalse((Path(folder) / "prose/day004.txt").exists())

    def test_reload_discards_future_and_combines_same_day(self):
        records = [event(1, 1), event(1, 2), event(2, 3),
                   event(1, 1, "b", {"parent_session_id": "a", "parent_event_id": "a-2"}, "session.started"),
                   event(1, 2, "b")]
        latest, timeline = game_timeline(records, "game")
        self.assertEqual(latest, "b")
        self.assertEqual([e["event_id"] for e in timeline], ["a-1", "a-2", "b-1", "b-2"])
        self.assertEqual({e["session_id"] for e in timeline}, {"b"})

    @patch("generate_chronicles.requests.post")
    def test_reload_appends_to_book_and_preserves_partial_day_and_memory(self, post):
        post.return_value.json.return_value = {"message": {"content": json.dumps(
            {"chronicle": "Yesterday's entry.", "story_bits": ["An old friend arrived."]})}}
        with tempfile.TemporaryDirectory() as temp, contextlib.redirect_stdout(io.StringIO()):
            root = Path(temp) / "game"
            original = root / "a"
            events = [event(1, 1)]
            generate_days(events, original, 1, model=MODEL)
            saved = {p: p.read_bytes() for p in original.glob("day001.*")}
            events += [event(1, 1, "b", {"parent_session_id": "a", "parent_event_id": "a-1"}, "session.started"),
                       event(2, 2, "b")]
            checkpoints = {}
            _, timeline = game_timeline(events, "game", checkpoints=checkpoints)
            folder = continue_diary(root, checkpoints)
            self.assertEqual(folder, original)
            generate_days(timeline, folder, 1, model=MODEL, checkpoints=checkpoints)
            self.assertEqual(post.call_count, 2)
            self.assertIn("Yesterday: An old friend arrived.", post.call_args.kwargs["json"]["messages"][1]["content"])
            self.assertTrue((folder / "day002.json").exists())
            self.assertEqual(saved, {p: p.read_bytes() for p in saved})
            self.assertEqual(continue_diary(root, {"a": 1, "b": 3, "c": 4}), original)
            # Reloading the earlier save must not give the new branch day two.
            fork = continue_diary(root, {"a": 1, "other": 2})
            self.assertEqual(fork, root / "other")
            self.assertTrue((fork / "day001.json").exists())
            self.assertFalse((fork / "day002.json").exists())
            self.assertEqual([r["day"] for r in json.loads((fork / "story_memory.json").read_text())], [1])

    @patch("generate_chronicles.requests.post")
    def test_partial_session_keeps_own_entries_and_inherits_only_saved_days(self, post):
        post.return_value.json.return_value = {"message": {"content": json.dumps(
            {"chronicle": "Saved.", "story_bits": []})}}
        with tempfile.TemporaryDirectory() as temp, contextlib.redirect_stdout(io.StringIO()):
            root = Path(temp) / "game"
            generate_days([event(d, d) for d in (1, 2, 3)], root / "a", 1, model=MODEL)
            current = root / "b"
            current.mkdir()
            (current / "day001.json").write_text('{"chronicle":"Newer."}')
            folder = continue_diary(root, {"a": 2, "b": 4})
            self.assertEqual(folder, current)
            self.assertIn("Newer.", (folder / "day001.json").read_text())
            self.assertTrue((folder / "day002.json").exists())
            self.assertFalse((folder / "day003.json").exists())

    def test_bad_response_is_saved_and_stops_generation(self):
        reply = Mock()
        reply.json.return_value = {"message": {"content": "Not JSON"}}
        with tempfile.TemporaryDirectory() as folder, patch("generate_chronicles.requests.post", return_value=reply) as post, contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(ValueError, r"Day 1: invalid story response.*day001.response.txt"):
                generate_days([event(1, 1), event(2, 2)], folder, 1, model=MODEL)
            self.assertEqual(post.call_count, 1)
            self.assertEqual((Path(folder) / "responses/day001.response.txt").read_text(), "Not JSON")
            self.assertFalse((Path(folder) / "story_memory.json").exists())

    def test_token_limit_preserves_partial_response_without_saving_story(self):
        reply = Mock()
        reply.json.return_value = {'message': {'content': '{"chronicle": "unfinished'},
                                   'done_reason': 'length'}
        with tempfile.TemporaryDirectory() as folder, patch('generate_chronicles.requests.post', return_value=reply) as post, contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(ValueError, 'context or output token limit'):
                generate_days([event(1, 1)], folder, 1, model=MODEL)
            options = post.call_args.kwargs['json']['options']
            self.assertGreater(options['num_ctx'], options['num_predict'])
            self.assertTrue((Path(folder) / 'responses/day001.response.txt').exists())
            self.assertFalse((Path(folder) / 'day001.json').exists())
            self.assertFalse((Path(folder) / 'story_memory.json').exists())


if __name__ == "__main__":
    unittest.main()
