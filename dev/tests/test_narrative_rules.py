import copy
import unittest
from unittest.mock import patch

import narrative_rules as rules
from prompt_constructor import Event, build_document, compact_incidents, select_events


class NarrativeRuleTests(unittest.TestCase):
    def test_offer_is_optional_and_deadline_survives_markup(self):
        offer = rules.format_letter(dict(letter_type="NewQuest", label="Quest available: The Ambushed Knight",
            text="A new quest is available. The quest is called 'The Ambushed Knight'.\n\n"
                 "If you don't accept the quest within <color=#87F6F6FF>2 days</color>, it will expire."))
        self.assertEqual(offer, 'Message received titled “The Ambushed Knight”. The offer expires in 2 days.')
        self.assertEqual(rules.format_letter(dict(label="Quest available: A signal", text="")),
                         'Message received titled “A signal”.')

    def test_active_quest_is_distinct_from_acceptance_and_keeps_extra_details(self):
        result = rules.format_letter(dict(letter_type="NewQuest", label="Quest active: Sam's Stash",
            text="A new quest is available. The quest is called 'Sam's Stash'. It will expire in 7 hours. A map arrived."))
        self.assertEqual(result, "Active quest “Sam's Stash”. It expires in 7 hours. A map arrived.")

    def test_acceptance_and_trade_reach_major_events_without_inference_from_letters(self):
        def record(seq, kind, data):
            return dict(event_id=str(seq), sequence=seq, tick=seq, tick_of_day=seq, session_id="a",
                        playthrough_id="game", game_day=1, diary_carrier_id="writer", type=kind, data=data)
        records = [record(1, "colony.letter", {"label": "Forced weather", "text": "Fog appeared."}),
                   record(2, "colony.letter", {"label": "Slaver arrived", "text": "A trader visited."})]
        def major():
            return build_document(records, day=1)["sessions"][0]["event_log"].split("Other events")[0]
        self.assertNotIn("accepted", major())
        self.assertNotIn("bought", major())
        records += [record(3, "quest.accepted", {"quest_id": 8, "label": "Paid Forced Weather"}),
                    record(4, "trade.completed", {"trader_kind": "slaver", "faction": "Union", "items": [
                        {"action": "bought", "label": "Ash", "slave": True, "count": 1, "pawn_id": "p"},
                        {"action": "sold", "label": "wool", "count": 12}]})]
        self.assertIn("The colony accepted the quest “Paid Forced Weather”.", major())
        self.assertIn("Trade with slaver from Union: the colony bought Ash as a slave and sold 12 × wool.", major())

    def test_reminders_are_excluded_from_major_events_and_prompt(self):
        for label, body in [
            ("Funeral opportunity for Sam", "You can hold a funeral for Sam."),
            ("Mourning of Pain opportunity for Sam", "You can hold a painist funeral for Sam."),
            ("Drum party opportunity", "Every year colonists celebrate.\r\nTo begin the ritual, select a spot."),
            ("<b>Ritual opportunity</b>", "Expires tomorrow."),
        ]:
            with self.subTest(label=label):
                record = dict(event_id="a-1", sequence=1, tick=1, tick_of_day=1,
                              session_id="a", playthrough_id="game", game_day=1,
                              diary_carrier_id="writer", type="colony.letter",
                              data=dict(letter_type="NeutralEvent", label=label, text=body))
                original = copy.deepcopy(record)
                session = build_document([record], day=1)["sessions"][0]
                self.assertIn("Major events (cover these in the diary):\nNone recorded.", session["event_log"])
                self.assertNotIn("opportunity", session["prompt"]["user"].lower())
                self.assertNotIn(body, session["prompt"]["user"])
                self.assertEqual(original, record)

    def test_preserves_death_and_genuine_ritual_outcomes(self):
        death = rules.format_letter(dict(letter_type="Death", label="Death: Sam",
            text="Sam has died. Cause: Blood loss.\n\nSam should be buried and given a funeral so his friends and family can say farewell."))
        self.assertEqual(death, "Death: Sam: Sam has died. Cause: Blood loss.")
        outcome = rules.format_letter(dict(letter_type="RitualOutcomeNegative", label="Terrible funeral",
            text="The funeral was terrible! The speech was incoherent. Everyone participating in the ritual gains -3 mood for 6 days."))
        self.assertEqual(outcome, "Terrible funeral: The funeral was terrible! The speech was incoherent.")
        for label in ("Visitor", "Trade opportunity", "Area revealed", "Funeral concluded"):
            self.assertEqual(rules.format_letter(dict(label=label, letter_type="NeutralEvent", text="News.")),
                             f"{label}: News.")

    def test_mixed_letter_keeps_facts_after_instructions_and_names(self):
        text = rules.format_letter(dict(label="Raid: (*Name)McFly(/Name)",
            text="Raiders arrived. Prepare a defense or attack them pre-emptively.\n"
                 "Threat points used: <color=#FF3333FF>40</color>\nThey split up."))
        self.assertEqual(text, "Raid: McFly: Raiders arrived. They split up.")

    def test_new_rules_are_applied_without_changing_event_data(self):
        with patch.object(rules, "SKIPPED_LETTER_LABELS", {"Custom tutorial"}):
            event = Event(dict(type="colony.letter", data={"label": "Custom tutorial"}))
            self.assertEqual(compact_incidents([event]), ([], [], []))
        with patch.dict(rules.TRANSLATIONS, ModState="a strange mood"):
            self.assertEqual(rules.display_label("ModState", "ModState"), "a strange mood")
            self.assertEqual(rules.display_label("ModState", "Dizzy (mild)"), "Dizzy (mild)")
            self.assertEqual(rules.plain("ModState"), "ModState")

    def test_routine_unloading_does_not_hide_unfamiliar_jobs(self):
        items = [Event(dict(type="pawn.job_changed", data={"current_job": {"def": job}}))
                 for job in ("UnloadYourHauledInventory", "VisitSickPawn", "Mod_RepairDrone")]
        self.assertEqual(select_events(items, None), items[1:])
        self.assertIn("visiting a patient", items[1].readable())
        self.assertIn("mod repair drone", items[2].readable())
