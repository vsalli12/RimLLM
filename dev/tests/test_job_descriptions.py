import copy
import unittest

from prompt_constructor import Event, build_document, condition_change, merged_event_lines


def job_event(identifier, target=None, initial=False, pawn="p"):
    return Event({"type": "pawn.job_changed", "tick_of_day": 0,
                  "data": {"pawn_id": pawn, "initial_observation": initial,
                           "current_job": {"def": identifier,
                                           "target_a": {"label": target}}}},
                 {"p": "Worm", "q": "Cóxadarolán"})


class JobDescriptionTests(unittest.TestCase):
    def test_combat_fire_and_medical_assignments_are_humanized(self):
        for identifier, target, expected in (
                ("AttackStatic", "cyclops", "Worm started attacking cyclops."),
                ("Ignite", "wooden wall", "Worm started setting fire to wooden wall."),
                ("TendPatient", "Cóxadarolán", "Worm started tending Cóxadarolán."),
                ("Ignite", None, "Worm started setting fire.")):
            with self.subTest(identifier=identifier, target=target):
                item = job_event(identifier, target)
                original = copy.deepcopy(item.event)
                self.assertEqual(item.readable(), expected)
                self.assertEqual(item.event, original)

    def test_initial_observation_does_not_claim_a_job_start(self):
        self.assertEqual(job_event("Ignite", "wooden door", True).readable(),
                         "Worm was observed setting fire to wooden door.")

    def test_grouped_jobs_use_the_same_dictionary(self):
        lines = merged_event_lines([job_event("FinishFrame", "wooden wall"),
                                    job_event("FinishFrame", "wooden door", pawn="q")])
        self.assertEqual(len(lines), 1)
        self.assertIn("Worm and Cóxadarolán started constructing wooden wall, wooden door", lines[0])
        self.assertIn("(2 job starts)", lines[0])
        self.assertNotIn("Finish Frame", lines[0])

    def test_unknown_mod_jobs_remain_readable(self):
        self.assertEqual(job_event("Mod_DoStrangeWork", "McDonald").readable(),
                         "Worm started an activity (mod do strange work) involving McDonald.")

    def test_disappeared_malnutrition_is_reported_as_healed(self):
        before = {"health": [{"def": "Malnutrition", "label": "Malnutrition (trivial)"}]}
        self.assertEqual(condition_change(before, {"health": []}, "Cóxadarolán"),
                         "Cóxadarolán: condition healed: Malnutrition (trivial).")

    def test_full_event_log_contains_humanized_jobs(self):
        records = [{"type": "pawn.profile", "data": {
            "pawn_id": "p", "name": "Worm", "is_colonist": True}}]
        records += [job_event("AttackStatic", "cyclops").event,
                    job_event("Ignite", "wooden wall").event]
        for sequence, record in enumerate(records, 1):
            record.update(event_id=str(sequence), sequence=sequence, tick=sequence,
                          tick_of_day=sequence, game_day=1, playthrough_id="game",
                          session_id="session", diary_carrier_id="p", map_id=0,
                          participants=[])
        log = build_document(records)["sessions"][0]["event_log"]
        self.assertIn("Worm started attacking cyclops.", log)
        self.assertIn("Worm started setting fire to wooden wall.", log)
        self.assertNotIn("Attack Static", log)
        self.assertNotIn("Ignite", log)


if __name__ == "__main__":
    unittest.main()
