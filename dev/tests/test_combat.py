import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import host_frontend
from combat import AFTERMATH, DAY, detect, detect_windows, encounter_records, game_timeline, preview
from receiver import open_database
from diary_settings import validate_settings
from generate_chronicles import continue_diary, generate_days, regenerate_page
from prompt_constructor import build_document


class CombatTests(unittest.TestCase):
    def setUp(self):
        self.events = []

    def add(self, tick, kind, *, location=0, subject=None, attacker=None, **data):
        n = len(self.events) + 1
        parts = [{"pawn_id": p, "role": role} for role, p in
                 (("subject", subject), ("attacker", attacker)) if p]
        event = dict(event_id=f"e{n}", playthrough_id="game", session_id="a", sequence=n,
                     game_day=tick // DAY + 1, tick=tick, tick_of_day=tick % DAY,
                     map_id=location, diary_carrier_id="writer", participants=parts, type=kind, data=data)
        self.events.append(event)
        return event

    def profile(self, name, tick=1, hostile=False, location=0, **extra):
        self.add(tick, "pawn.profile", location=location, pawn_id=name, map_id=location, name=name,
                 hostile_to_player=hostile, **extra)

    def test_combat_opening_is_required_for_new_entries_and_rewrites_only(self):
        self.profile("writer", is_colonist=True, species="human")
        self.profile("bystander", is_colonist=True, species="human")
        self.add(5, "colony.letter", label="Raid: Pirates")
        self.profile("enemy", 5, True, faction="Pirates", species="human")
        for tick in (10, 20, 30):
            self.add(tick, "pawn.injured", subject="writer", attacker="enemy")
        self.add(40, "pawn.died", subject="enemy", attacker="writer")
        self.add(8000, "colony.daily_snapshot")
        fight, = detect(self.events)
        for rewrite in (False, True):
            session, = build_document(self.events, encounter=fight, prose_only=rewrite)["sessions"]
            self.assertIn("Colonists: 1 (I (the writer))", session["forces"])
            self.assertIn("Raiders (Pirates): 1", session["forces"])
            self.assertIn("One against one", session["forces"])
            self.assertNotIn("bystander", session["forces"])
            self.assertIn("short, separate paragraph", session["prompt"]["system"])
            self.assertIn("count on each side", session["prompt"]["user"])
            daily, = build_document(self.events, prose_only=rewrite)["sessions"]
            self.assertNotIn("forces", daily)
            self.assertNotIn("count on each side", daily["prompt"]["user"])

    def test_dormant_insects_caravan_fire_and_late_death(self):
        self.profile("spider", hostile=True, faction="Bugs")
        self.profile("dormant", hostile=True, faction="Bugs")
        self.add(2, "colony.letter", label="Ancient danger", text="A warning.")
        start = 6 * DAY - 4000
        self.add(start, "colony.letter", location=None, label="Visitors from Guild", text="A caravan from Guild")
        self.profile("trader", start + 10, faction="Guild", is_humanlike=True)
        self.add(start + 1800, "pawn.job_changed", pawn_id="trader",
                 current_job={"def": "AttackMelee", "target_a": {"kind": "pawn", "thing_id": "spider"}})
        self.add(start + 3000, "pawn.died", subject="spider", attacker="trader")
        self.add(start + 6000, "pawn.injured", subject="trader", details={"damage_type": "Flame"})
        self.add(start + 12000, "pawn.died", subject="trader")
        self.assertEqual(detect(self.events), [])
        self.add(start + 14000, "colony.daily_snapshot")
        fight, = detect(self.events)
        self.assertEqual(fight["human_deaths"], 1)
        self.assertEqual((fight["start"], fight["end"]), (start, start + 6000 + AFTERMATH))
        self.assertNotIn("dormant", fight["actors"])
        session, = build_document(self.events, encounter=fight)["sessions"]
        self.assertIn("Outsiders (Guild): 1", session["forces"])
        self.assertIn("Hostile (Bugs): 1", session["forces"])
        self.assertIn("writer is not recorded in direct combat", session["forces"])
        log = session["event_log"]
        self.assertIn("caravan", log)
        self.assertIn("trader died", log)
        self.assertNotIn("Ancient danger", log)

    def test_hunt_predation_and_revenge(self):
        self.profile("wolf", is_animal=True)
        self.profile("hare", is_animal=True)
        self.profile("writer", is_colonist=True)
        self.add(10, "pawn.injured", subject="hare", attacker="wolf")
        self.add(20, "pawn.injured", subject="hare", attacker="writer")
        self.add(21, "pawn.job_changed", pawn_id="writer", current_job={"def": "Hunt"})
        self.add(22, "pawn.injured", subject="writer", attacker="hare")
        self.assertEqual(detect(self.events), [])
        self.profile("wolf", 25, hostile=True, is_animal=True)
        self.add(30, "pawn.injured", subject="writer", attacker="wolf")
        self.add(35, "pawn.downed", subject="wolf")
        self.add(9000, "colony.daily_snapshot")
        fight, = detect_windows(self.events)
        self.assertEqual((fight["start"], fight["end"]), (30, 35 + AFTERMATH))
        self.assertEqual(detect(self.events), [])

    def test_only_confirmed_kidnappings_qualify(self):
        self.add(10, "colony.letter", label="Raid: Pirates")
        self.profile("raider", 11, True, faction="Pirates")
        for name in ("Rin", "Arty", "Steroid"):
            self.add(15, "pawn.job_changed", pawn_id="raider", current_job={
                "def": "Kidnap", "target_a": {"kind": "pawn", "thing_id": name, "label": name}})
        self.add(20, "pawn.no_longer_observed", pawn_id="raider")
        self.add(21, "pawn.no_longer_observed", pawn_id="Rin")
        end = self.add(9000, "colony.daily_snapshot")
        self.assertEqual(detect(self.events), [])
        self.events.pop()
        for name in ("Arty", "Steroid"):
            self.add(30, "colony.letter", location=None, label=f"(*Name){name}(/Name) kidnapped",
                     text=f"{name} has been kidnapped by Pirates!")
        self.assertEqual(detect(self.events), [])
        self.add(end["tick"], "colony.daily_snapshot")
        fight, = detect(self.events)
        self.assertEqual(fight["human_deaths"], 0)
        self.assertEqual(list(fight["kidnappings"].values()), ["Arty", "Steroid"])
        session, = build_document(self.events, encounter=fight)["sessions"]
        self.assertIn("Arty kidnapped", session["event_log"])
        self.assertIn("Steroid kidnapped", session["event_log"])
        self.assertNotIn("Rin kidnapped", session["event_log"])

    def test_long_raid_and_independent_maps(self):
        self.add(30, "colony.letter", location=None, label="Raid: Pirates")
        self.profile("raider", 31, True, faction="Pirates")
        self.profile("other", 32, True, location=1)
        self.add(50, "pawn.injured", subject="writer", attacker="raider")
        self.add(70, "pawn.died", subject="other", attacker="visitor", location=1)
        self.add(16000, "pawn.injured", subject="writer", attacker="raider")
        self.add(17000, "pawn.no_longer_observed", pawn_id="raider")
        self.add(26000, "colony.daily_snapshot")
        first, second = detect_windows(self.events)
        self.assertTrue(first["uncertain"])
        self.assertEqual(first["estimates"], ["lost sight of an opponent"])
        self.assertEqual((first["start"], first["end"]), (30, 24500))
        self.assertEqual(second["map_id"], 1)
        self.assertNotIn(self.events[4], encounter_records(self.events, first))

    def test_explicit_revenge_after_hunting_hit(self):
        self.profile("bear", is_animal=True, species="bear")
        self.add(60, "pawn.injured", subject="bear", attacker="writer")
        self.profile("bear", 60, True, is_animal=True, species="bear")
        self.add(60, "colony.letter", label="Bear revenge")
        self.add(150, "pawn.map_changed", pawn_id="bear", new_map_id=None)
        self.add(150 + AFTERMATH, "colony.daily_snapshot")
        fight, = detect_windows(self.events)
        self.assertEqual(fight["reason"], "Bear revenge")
        self.assertEqual(fight["end"], 150 + AFTERMATH)
        self.assertEqual(fight["actors"], ["bear", "writer"])
        self.assertEqual(detect(self.events), [])

    def test_only_human_participant_deaths_qualify(self):
        self.profile("bear", hostile=True, species="bear", is_animal=True)
        self.profile("writer", species="human")
        self.profile("bystander", species="human")
        self.add(10, "pawn.injured", subject="writer", attacker="bear")
        self.add(20, "pawn.died", subject="bear", attacker="writer")
        self.add(30, "pawn.died", subject="bystander")
        self.add(20 + AFTERMATH + 1, "pawn.died", subject="writer")
        self.assertEqual(detect(self.events), [])
        self.events[5]["participants"][0]["pawn_id"] = "writer"
        fight, = detect(self.events)
        self.assertEqual(fight["human_deaths"], 1)

    def test_shared_combatants_merge_across_overlapping_threats(self):
        self.profile("raider", 10, True, faction="Pirates", species="human")
        self.add(10, "colony.letter", label="Raid: Pirates")
        self.profile("insect", 15, True)
        self.add(20, "pawn.injured", subject="writer", attacker="insect")
        self.add(25, "pawn.injured", subject="writer", attacker="raider")
        self.add(30, "pawn.died", subject="insect")
        self.add(40, "pawn.died", subject="raider")
        self.add(8000, "colony.daily_snapshot")
        for event in self.events:
            event["diary_carrier_id"] = None
        fight, = detect(self.events)
        self.assertEqual((fight["start"], fight["end"]), (10, 40 + AFTERMATH))
        self.assertFalse(fight["carried"])

    def test_save_branch_and_inactivity(self):
        self.profile("enemy", hostile=True)
        self.add(10, "pawn.injured", subject="writer", attacker="enemy")
        self.add(20, "pawn.died", subject="enemy")
        self.add(30, "session.started", parent_session_id="a", parent_event_id="e2").update(session_id="b", sequence=1)
        self.add(40000, "colony.daily_snapshot").update(session_id="b", sequence=2)
        _, timeline = game_timeline(self.events, "game")
        fight, = detect_windows(timeline)
        self.assertTrue(fight["uncertain"])
        self.assertEqual(fight["estimates"], ["6 quiet hours"])
        self.assertEqual(fight["end"], 10 + AFTERMATH)

    def test_preview_omits_active_combat_and_partial_aftermath(self):
        self.profile("enemy", hostile=True, species="human")
        self.add(10, "pawn.injured", subject="writer", attacker="enemy")
        self.add(20, "pawn.died", subject="enemy")
        self.add(20 + AFTERMATH - 1, "colony.daily_snapshot")
        self.add(20 + AFTERMATH, "colony.daily_snapshot")
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "events.sqlite3"
            db = open_database(path)
            self.addCleanup(db.close)
            for e in self.events:
                db.execute("INSERT INTO events VALUES (?,?,?,?,?)",
                           (e["event_id"], "game", "a", e["sequence"], json.dumps(e)))
                db.commit()
                self.assertEqual(len(preview(path, "game")), int(e is self.events[-1]))
            db.close()

    @patch("generate_chronicles.RAG_main.clean_combat_log", side_effect=lambda text, forces, **kw: text)
    @patch("generate_chronicles.RAG_main.add_context", side_effect=lambda text: text)
    @patch("generate_chronicles.requests.post")
    def test_two_battles_same_day_reader_and_rewrite(self, post, context, clean):
        self.assertEqual(validate_settings({"model": "x"})["mode"], "daily")
        for tick in (10, 20000):
            self.profile("enemy", tick, True, species="human")
            self.add(tick + 1, "pawn.died", subject="enemy", attacker="writer")
        self.add(30000, "colony.daily_snapshot")
        fights = detect(self.events)
        self.assertEqual(len(fights), 2)
        def response(text):
            return {"message": {"content": json.dumps({"chronicle": text, "story_bits": [text]})}}
        post.return_value.json.side_effect = [response("First"), response("Second"), response("Rewrite")]
        with tempfile.TemporaryDirectory() as temp, patch.object(host_frontend, "DIRECTORY", Path(temp)):
            root = Path(temp) / "chronicles" / "game"
            folder = continue_diary(root, {"a": 5}, "combat-")
            progress = []
            generate_days(self.events, folder, 1, model="test", encounters={f["number"]: f for f in fights},
                          report_progress=lambda n, total: progress.append((n, total)))
            self.assertEqual(progress, [(1, 2), (2, 2)])
            self.assertFalse((root / "a").exists())
            self.assertIn("Earlier battle 1: First", (folder / "day002.prompt.txt").read_text(encoding="utf-8"))
            before = (folder / "story_memory.json").read_bytes()
            regenerate_page(self.events, folder / "day002.json", model="test")
            self.assertEqual(before, (folder / "story_memory.json").read_bytes())
            book, = host_frontend.load_diaries()
            self.assertIn("Combat Diary", book["title"])
            self.assertEqual([e["text"] for e in book["entries"]], ["First", "Rewrite"])
            self.assertEqual(book["entries"][1]["kind"], "battle")
            for entry in book["entries"]:
                self.assertEqual(entry["pawns"], [{"pawn_id": "enemy", "name": "enemy", "alignment": "hostile"}])
