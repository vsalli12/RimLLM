import copy
import unittest
from prompt_constructor import build_document


def event(seq, kind, data, participants=None):
    return dict(event_id=str(seq), sequence=seq, game_day=1, tick=seq,
                tick_of_day=seq, playthrough_id="game", session_id="session",
                type=kind, data=data, participants=participants or [],
                map_id=0, diary_carrier_id="p")


def profile(seq, sid, name, **fields):
    return event(seq, "pawn.profile", dict(pawn_id=sid, name=name,
                 species="human", gender="Female", spawned=True, **fields))


class PawnNameTests(unittest.TestCase):
    def test_actor_ages_use_recorded_biological_years_only(self):
        records = [profile(1, "p", "Rin", is_colonist=True, age_biological=32),
                   profile(2, "c", "Steroid", is_colonist=True, age_biological=3, age_chronological=20),
                   profile(3, "a", "Sam", age_biological=0),
                   profile(4, "b", "Blue", age_biological=1),
                   profile(5, "v", "Guest", age_chronological=50)]
        prompt = build_document(records)["sessions"][0]["prompt"]["user"]
        actors = prompt.split("The actors:\n")[1].split("\n\n")[0]
        self.assertIn("32 years old; diary writer", actors)
        self.assertIn("Steroid — COLONIST; 3 years old", actors)
        self.assertIn("under 1 year old", actors)
        self.assertIn("Blue — OUTSIDER; 1 year old", actors)
        self.assertNotIn("year", next(line for line in actors.splitlines() if line.startswith("Guest ")))

    def test_names_in_combat_targets_and_memory(self):
        records = [profile(1, "p", "Chaz", is_colonist=True),
                   profile(2, "a", "Shift", hostile_to_player=True),
                   profile(3, "b", "Diver", hostile_to_player=True),
                   event(4, "pawn.injured", {"details": {"injury": "Gunshot", "part": "arm"}},
                         [{"pawn_id": "p", "role": "subject"}, {"pawn_id": "a", "role": "attacker"}]),
                   event(5, "pawn.job_changed", {"pawn_id": "p", "current_job": {
                         "def": "AttackStatic", "target_a": {"kind": "pawn", "thing_id": "b", "label": "Diver"}}}),
                   event(6, "social.interaction", {"interaction": "Chitchat", "social_log_text": "Shift discussed secret plans with Diver."},
                         [{"pawn_id": "a", "role": "initiator"}, {"pawn_id": "b", "role": "recipient"}])]
        original = copy.deepcopy(records)
        memory = [{"playthrough_id": "game", "session_id": "session", "day": 0, "story_bits": ["Shift attacked Chaz."]}]
        session = build_document(records, memory=memory)["sessions"][0]
        text = session["prompt"]["user"]
        self.assertNotIn("enemy 1", text)
        self.assertNotIn("secret plans", text)
        self.assertIn("Chaz was injured by Shift", text)
        self.assertIn("started attacking Diver", text)
        self.assertIn("Yesterday: Shift attacked Chaz.", text)
        self.assertEqual({p["name"]: p["alignment"] for p in session["pawns"]},
                         {"Chaz": "colonist", "Shift": "hostile", "Diver": "hostile"})
        self.assertEqual(session["source_end_sequence"], 6)
        self.assertEqual(session["event_count"], 6)
        self.assertEqual(records, original)

    def test_neutral_prisoner_slave_and_pet_names_are_preserved(self):
        records = [profile(1, "visitor", "Ryan", hostile_to_player=False),
                   profile(2, "prisoner", "PrisonerName", hostile_to_player=True, is_prisoner=True),
                   profile(3, "slave", "SlaveName", hostile_to_player=True, is_slave=True),
                   profile(4, "pet", "PetName", is_colony_animal=True, is_animal=True),
                   event(5, "session.snapshot", {"pawns": [{"pawn_id": "visitor", "dead": False}]}),
                   event(6, "social.interaction", {"interaction": "Chitchat", "social_log_text": "Ryan greeted PrisonerName."},
                         [{"pawn_id": "visitor", "role": "initiator"}, {"pawn_id": "prisoner", "role": "recipient"}])]
        session = build_document(records)["sessions"][0]
        text = session["prompt"]["user"]
        self.assertEqual({p["name"]: p["alignment"] for p in session["pawns"]},
                         {"Ryan": "outsider", "PrisonerName": "outsider", "SlaveName": "colonist"})
        for name in ("Ryan", "PrisonerName", "SlaveName", "PetName"):
            self.assertIn(name, text)
        self.assertIn("Ryan greeted PrisonerName", text)

    def test_capture_keeps_name_but_drops_socializing_while_hostile(self):
        records = [profile(1, "a", "Shift", hostile_to_player=True),
                   event(2, "social.interaction", {"interaction": "Chitchat", "social_log_text": "Secret enemy conversation."},
                         [{"pawn_id": "a", "role": "initiator"}]),
                   profile(3, "a", "Shift", hostile_to_player=True, is_prisoner=True)]
        text = build_document(records)["sessions"][0]["prompt"]["user"]
        self.assertIn("Shift", text)
        self.assertNotIn("Secret enemy conversation", text)

    def test_dead_raider_keeps_hostile_alignment(self):
        records = [profile(1, "a", "Shift", hostile_to_player=True),
                   event(2, "pawn.observed", {"pawn_id": "a"}),
                   profile(3, "a", "Shift", hostile_to_player=False, dead=True),
                   event(4, "pawn.died", {}, [{"pawn_id": "a", "role": "subject"}])]
        session = build_document(records)["sessions"][0]
        self.assertEqual(session["pawns"], [{"pawn_id": "a", "name": "Shift", "alignment": "hostile"}])


if __name__ == "__main__":
    unittest.main()
