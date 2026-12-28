import unittest
from prompt_constructor import Event, compact_incidents, prepare_day


class InjurySourceTests(unittest.TestCase):
    def test_off_map_callbacks_do_not_restore_an_absent_colonist(self):
        profile = {"type": "pawn.profile", "data": {"pawn_id": "p", "name": "Arty",
                   "is_colonist": True, "spawned": False, "map_id": None, "in_caravan": False}}
        state = {"pawn_id": "p", "map_id": None, "dead": False, "mood": .3}
        records = [{"type": "pawn.job_changed", "data": {"pawn_id": "p",
                    "current_job": {"def": "IdleWhileDespawned"}}}]
        records.extend({"type": kind, "data": {"subject_state": state},
                        "participants": [{"role": "subject", "pawn_id": "p"}]}
                       for kind in ("pawn.downed", "pawn.injured", "pawn.condition_changed",
                                    "pawn.recovered_from_downing"))
        _, cast, events, moods = prepare_day([profile], records)
        self.assertEqual((cast, events, moods), ([], [], []))
        death = {**records[1], "type": "pawn.died"}
        self.assertEqual(len(prepare_day([profile], [death])[2]), 1)
        for location in ({"map_id": 0}, {"in_caravan": True}, {"spawned": True}, {"spawned": None}):
            current = {**profile, "data": {**profile["data"], **location}}
            self.assertEqual(len(prepare_day([current], records[1:])[2]), 4)
        returned = {"type": "pawn.observed", "data": {"pawn_id": "p"}}
        self.assertEqual(len(prepare_day([profile], [returned, records[-1]])[2]), 1)

    def test_recovery_compacts_repeated_wounds_and_replaced_limb(self):
        health = [{"def": "PegLeg", "label": "Peg leg", "part": "left leg"},
                  {"def": "Flu", "label": "Flu (major)"},
                  {"def": "BloodLoss", "label": "Blood loss (moderate)"}]
        health += [{"def": "MissingBodyPart", "part": part}
                   for part in ("left foot", "left big toe", "right big toe", "left thumb")]
        health += [{"def": "Cut", "part": part} for part in ("head", "neck", "torso", "torso")]
        event = Event({"type": "pawn.recovered_from_downing",
                       "data": {"subject_state": {"health": health}}})
        text = event.readable()
        for label in ("Peg leg on left leg", "Flu (major)", "Blood loss (moderate)",
                      "right big toe", "left thumb", "cuts on 3 body parts"):
            self.assertIn(label, text)
        self.assertNotIn("left foot", text)
        self.assertNotIn("left big toe", text)

    def test_surgery_requires_matching_limb_loss_to_report_amputation(self):
        details = {"injury": "Cut", "part": "right arm", "damage_type": "SurgicalCut"}
        for part in ("right arm", "left arm", None):
            health = [{"def": "MissingBodyPart", "part": part}] if part else []
            event = Event({"type": "pawn.injured", "tick_of_day": 10, "data": {
                "details": details, "subject_state": {"pawn_id": "p", "health": health}}}, {"p": "Sam"})
            major, notes, _ = compact_incidents([event])
            self.assertEqual("amputation of the right arm" in str(major), part == "right arm")
            self.assertIn("surgical cut", str(notes))

    def test_getting_up_keeps_active_conditions(self):
        state = {"health": [{"def": "WoundInfection", "label": "Infection (major)", "part": "arm"}]}
        text = Event({"type": "pawn.recovered_from_downing", "data": {"subject_state": state}}).readable()
        self.assertIn("Still present: Infection (major) on arm", text)
        self.assertNotIn("recovered", text)

    def render(self, health, attacker=False):
        participants = [{"role": "subject", "pawn_id": "p"}]
        if attacker:
            participants.append({"role": "attacker", "pawn_id": "a"})
        record = dict(type="pawn.injured", tick_of_day=0, map_id=0,
                      participants=participants, data={
                          "details": {"injury": "Gunshot", "part": "liver"},
                          "subject_state": {"health": health}})
        return compact_incidents([Event(record, {"p": "Chaz", "a": "Shift"})])[1][0]

    def test_source_label_and_attacker_are_preserved(self):
        wound = dict(definition="unused", label="Gunshot (ancient defender turret gun)", part="liver")
        wound["def"] = "Gunshot"
        self.assertIn("Gunshot (ancient defender turret gun) to liver", self.render([wound]))
        self.assertIn("injured by Shift", self.render([wound], attacker=True))

    def test_missing_unrelated_or_ambiguous_wounds_do_not_invent_source(self):
        wound = {"def": "Gunshot", "label": "Gunshot (turret)", "part": "liver"}
        for health in ([], [{**wound, "part": "leg"}], [wound, {**wound, "label": "Gunshot (rifle)"}]):
            with self.subTest(health=health):
                text = self.render(health)
                self.assertIn("gunshot to liver", text)
                self.assertNotIn("turret", text)
                self.assertNotIn("rifle", text)


if __name__ == "__main__":
    unittest.main()
