# Diary narrative problems

These observations come from reading the DeepSeek 4.1 Flash diary for [this playthrough](dev/chronicles/d12d8774bae74b2798c710a9ccf1f973/5239d2a480874e3a97183010043fa26e/). The writing is generally good. Prefer small fixes that work across colonies, narrators and similar events. Leave intrusive changes open unless the benefit justifies them.

| Issue | Status | What remains |
| --- | --- | --- |
| [Story memory](#story-memory) | Proposed | Test a small rotating selection of story bits alongside lasting colony history. |
| [Private opinions](#private-opinions) | Solved in the prompt | Check the prose for invented reciprocity. |
| [Day 28](#day-28--the-writer-uses-their-own-name) | Mitigated | Check whether the writer still slips into third person. |
| [Days 17–18](#days-1718--infection-and-amputation) | Solved for the recorded case in the prompt | Other surgical outcomes need their own evidence. |
| [Day 8](#day-8--the-mining-charge-and-the-megasloth) | Partially solved | Exact placement and the purpose of movement remain unknown. |
| [Day 13](#day-13--the-ancient-danger) | Open | No record links breaking the wall to discovering the insects. |
| [Day 35](#day-35--quest-offers) | Solved in the event text | Check whether the writer treats the offer as optional. |
| [Trades](#trades) | Implemented for new trades | Verify a pawn purchase in game. |
| [Day 25](#day-25--quest-acceptance) | Implemented for new acceptances | Verify a new acceptance in game. Old records lack the decision. |
| [Days 87–88](#day-88) | Patient identified in the prompt | A feeding assignment does not establish that the patient ate. |
| [Day 89](#day-89) | Off-map updates filtered and health summaries shortened | Check future prose for spurious returns after kidnapping. |
| [Fight 8](#fight-8) | Kidnapping attempts restored, pickup and drop recording added | Verify a pickup and drop in game. |
| [Mie's battle 1](#battle-1-mies-story) | Hostile structure attack orders and ignition orders filtered | Verify a successful ignition in game. |

These results cover the evidence supplied to the model. Existing diary entries have not been regenerated. Keep the original examples below when updating a status, and explain what was checked.

## Story memory

`prior_story_bits()` currently includes every eligible earlier bit. Over a long playthrough, a passing detail like a raider getting an infection keeps taking up space in every later prompt.

**Proposal.** Keep two optional lists of factual strings in the entry JSON. Accept missing or empty lists without retrying. Keep all original memories on disk and limit only what goes into each prompt.

- `story_bits` preserve continuity between entries. Save details worth recalling later. Skip routine injuries and temporary conditions unless they affect the colony.
- `historical_moments` preserve turning points across the whole book. Suggested prompt wording follows.

> Record only events that fundamentally changed day-to-day life in the colony. A colonist joining or dying sets the bar. Other events qualify when their lasting impact is comparable. Most entries should have no historical moments.

This leaves room for a fire that destroys the colony’s winter food supply even if everyone survives. A confirmed kidnapping can qualify too. Preserve the outcome as recorded and leave the possibility of a return open.

**Selection experiment.** Apply the existing playthrough and save ancestry checks first. Include all historical moments initially. Compare a random sample of up to 20 ordinary bits per entry with a mix of 10 recent bits, 5 older bits involving the narrator or current actors, and 5 random older bits. Avoid duplicates and leave unused slots empty. Seed sampling by playthrough, book and entry number so a rewrite with the same history gets the same selection.

**Compaction experiment.** Every 20 entries or when the history exceeds a prompt budget, consider summarizing older historical moments into a short colony history. Keep recent moments verbatim. Keep summaries specific to the save branch and retain the source records so a summary can be rebuilt. Check that the summary preserves names, chronology and unresolved outcomes before relying on it.

## Private opinions

**Problem.** The narrator sometimes writes “I dislike him, he seems to be neutral towards me.” The writer should know their own feelings without having access to the other pawn’s private opinion.

**Solution.** [Dialogue formatting](dev/prompt_constructor.py) now uses the final diary carrier’s pawn ID for the entire day. It keeps the conversation topic and includes only the writer’s opinion, whether the writer initiated or received the interaction. If neither participant is the writer, or the writer’s opinion is missing, it keeps just the topic. The [cleanup instructions](dev/RAG_main.py) also discourage inventing reciprocal feelings.

**Verified.** Replaying day 18 produced “Arty and Rin chatted about wearing hats. Rin feels neutral toward Arty.” The reverse opinion was absent. [Tests](dev/tests/test_carrier_filter.py) cover both participant roles, a change of writer, a conversation between other people, and missing or neutral opinions.

## Day 28 — The writer uses their own name

**Problem.** Rin uses his own name once in the diary. Could the event log replace the writer’s name with “I” to prevent this?

**Mitigation.** The final writing prompt names the current narrator and explicitly asks for “I”, “me”, “my” or “myself”. The event log keeps names so the model can distinguish who did what. A blanket replacement would turn “Arty tended Rin” into “Arty tended I” and could change names in quotes or references to another pawn. This instruction reduces the risk but cannot guarantee first-person prose.

## Days 17–18 — Infection and amputation

**Problem.** Arty developed an infection in her left leg. Day 17 says she fought it off. In the game the infection persisted until Rin amputated the leg on day 18. The old event log gave these clues.

> Around 06:00 (next day): Rin started working at a production station at Arty.
>
> Around 07:00 (next day): Arty: new health conditions: Anesthetic (sedated, 1d).
>
> Around 09:00 (next day): Rin started tending Arty.

**Proposal.** Record operations and outcomes as major events, and distinguish healing from other reasons a condition disappears.

**Solution and evidence.** The day 17 snapshot still shows the infection when Arty gets up. The prompt now lists ongoing conditions at that point. A condition disappearing from a snapshot is described as “no longer observed”, since amputation can also remove an infection from the record.

The day 18 records already contain a medical job targeting Arty, a surgical cut to her left leg and a matching missing body part. The prompt now treats the procedure and the confirmed amputation as major events. A job start alone cannot establish success. [Injury tests](dev/tests/test_injury_sources.py) check that a surgical cut without a matching missing part does not establish amputation. No new game hook was needed for this case.

## Day 8 — The mining charge and the megasloth

> Later, the true test arrived. A megasloth wandered into our territory, its massive form usually harmless. But when I harmed it—inflicting shredded wounds to its body and right lung—it did not flee. Instead, rage took hold. The gentle giant entered a manhunter state, its instincts shifting from passive grazing to violent pursuit.

**Problem.** The writer omitted the player-directed sequence. Rin carried an ancient mining charge near the megasloth, detonated it and ran away while drafted. Similar deliberate actions should survive event summarization.

**Partial solution.** Replaying day 8 now shows the installation haul, the attack on the charge, a movement order and mining-bomb damage to the megasloth. [Job selection](dev/prompt_constructor.py) preserves installation hauls even when routine work is capped. It keeps one repositioning order after a directed attack to avoid listing every path adjustment.

**Limit.** These records do not establish the exact placement relative to the animal or why Rin moved. The writer should not invent a planned trap or a retreat from movement orders alone.

## Day 13 — The ancient danger

> For hours, we fought a grueling melee battle while I also dealt with hazards like ancient mining charges and a marble wall that seemed to stand in our way.

**Problem.** Rin broke the marble wall of an ancient danger, revealing an area containing insects. The entry treats the wall as incidental.

**Why this remains open.** The records show an attack on the wall and subsequent movement. They do not confirm the wall broke or identify what became visible. Inferring a discovery from nearby combat would produce false stories elsewhere. A future recorder change could capture newly revealed areas and visible occupants when a barrier opens. This was deferred to keep the fix small.

## Day 35 — Quest offers

> The quest 'The Ambushed Knight' looms on the horizon, a new threat we must accept within two days.

**Problem.** The writer turned an optional message into a mandatory threat. The original letter read as follows.

> Around 14:00: Quest available: The Ambushed Knight: A new quest is available. The quest is called 'The Ambushed Knight'. If you don't accept the quest within 2 days, it will expire.

**Solution.** Translate the notification into a message title and optional deadline before it reaches the model. The [letter rules](dev/narrative_rules.py) distinguish available offers from active quests and preserve additional details. No writing instructions changed.

**Verified.** Replaying day 35 produced “Message received titled ‘The Ambushed Knight’. The offer expires in 2 days.” The [tests](dev/tests/test_narrative_rules.py) also cover a missing deadline, an hourly deadline and an active quest with an apostrophe in its title.

## Trades

**Problem.** A colonist was purchased from a slaver. The chronicle effectively said “Slaver arrived. Then a man called X switched their affiliation to New Arrivals.” The faction change lost the reason the person joined.

**Solution.** The [RimWorld 1.7 recorder](Source/QuestAndTradePatches.cs) snapshots the goods before the game clears the deal and emits `trade.completed` only after a successful exchange. The diary lists purchases and sales from the colony’s perspective, including pawn names and recorded slave status. Gifts and settlement currency are excluded. The game can adjust payment during settlement.

**Verification.** Harmony loaded the patch and a simulated purchase and sale appeared together under major events. A trader visit or faction change alone cannot establish a purchase. Confirm a completed deal and a cancelled deal in game after restarting RimWorld.

## Day 25 — Quest acceptance

> A weather controller hummed to life nearby, its ultratech fields forcing the atmosphere into submission. Shortly after, transport pods descended, bringing relief in the form of ninety-four units of silver and a masterwork nerve spiker. I equipped the new weapon immediately; its promise of paralytic biotoxin feels like insurance against the chaos that has defined our days.

**Problem.** The player remembers accepting roughly seven days of fog in exchange for a nerve spiker and 94 silver. The diary should be able to say “We had a message about a weather controller. We accepted.”

**Solution.** The recorder emits `quest.accepted` when a visible quest changes from unaccepted to accepted. The diary treats that decision as a major event. The title and quest ID identify the decision. This event alone does not establish exact terms or prove that nearby deliveries are rewards.

**Verification.** The old records show the “Paid Forced Weather” offer on day 24 and the controller and delivery on day 25. The eight-day deadline was the offer window, not the duration of fog. The old records contain no acceptance event. Harmony loaded the new patch and a simulated acceptance reached the major events section. A new in-game acceptance still needs verification.


## Day 88
"At three AM, I fed another simple meal to a patient and spoke with Steroid again." The patient was Steroid. The related job event probably doesn't have the name attached.

**Verified.** The quotation appears in Day 87. The recorder stored the meal in the first job target and the patient in the second. Replaying Day 87 produced “Rin started feeding a simple meal to Steroid” at 03:00. Day 88 also identifies Steroid as Rin's patient and Rin as Barr's patient.

## Day 89
- Around 16:00: Arty was DOWNED.
- Around 16:00: Arty started an activity (idle while despawned).
- Around 16:00: Arty was able to get up again. Still present: Peg leg on left leg, Removed on left femur, Removed on left tibia, Removed on left foot, Removed on left little toe, Removed on left fourth toe, Removed on left middle toe, Removed on left second toe, Removed on left big toe, Cut off on left thumb, Cut off on left pinky, Flu (major), Crack (knife blade) on left clavicle, Bruise (knife blade) on left shoulder, Cut (knife blade) on head, Cut (knife blade) on right eye, Cut (knife blade) on left ear, Blood loss (moderate), Bruise (knife blade) on torso, Bruise (knife blade) on right foot, Bruise (knife blade) on right leg, burn on neck, burn on right arm, burn on torso, Bruise (human fist) on neck, Crush (knife blade) on heart, burn on right leg.

I think Arty is kidnapped at this point. Day 88 lists him kidnapped at 20:00. Seems that the game puts them into some weird state that still produces events. Also, that's a really long health context, we need to start compacting that.

**Verified.** Both kidnapping notices remain in the Day 88 prompt. Later profiles placed Steroid and Arty off the map, unspawned and outside any caravan. The prompt builder skips their routine job and health updates while absent. Replaying Day 89 left only Rin and Barr in the active cast. The original database and diary pages are unchanged.

**Health summaries.** Repeated wounds are grouped by affected body parts. A replacement limb makes the list of missing parts beneath it redundant. Rendering Arty's recovery record separately retained the peg leg, missing fingers, major flu, moderate blood loss and distinct clavicle and heart injuries. Replays also retained the Day 17 infection and Day 18 amputation.


## Fight 8
Kidnapping job starts do not produce an event, at least not recorded in the log. Relevant events:

21:00
- MAJOR EVENT: Rin was DOWNED by Mushroom [RAIDER].
21:15
- Rin was able to get up again. Still present: Crack (revolver) on sternum, Bruise (revolver) on torso, burns on 5 body parts, cuts on 4 body parts.

In the middle of this, one of the raiders picked up Rin. When Rin was able to get up again, he escaped the kidnapping attempt. Carried events are pretty interesting so they shouldn't be omitted if they are. However not major events either.

**Verified.** Replaying Battle 8 restored three attempts in the raw log. Sammy targeted Arty, Squooik targeted Rin and Mushroom targeted Steroid. Only Arty and Steroid had confirmed kidnapping letters. The old records cannot establish when Rin was picked up or put down.

**New recordings.** The mod records a pawn entering a carrier's hands and being placed back on the map. Tests show these as ordinary events in sequence. A pickup alone does not confirm a kidnapping.


## Battle 1 Mies story

"Flab and Mologg tore into our structures while Anarchist set fire to the wind turbine. Boo ignited a wall lamp, and Molub engaged the turbine in melee. "

These are intents, they begin to do that. This happens when the raid starts. Only completed ignitions would be good to retain, not intents.

**Verified.** Replaying Mie's first battle removed the three hostile structure attack orders and both ignition orders. The first recorded injuries still follow the raid announcement.

**New recordings.** During a deliberate ignition the recorder checks whether the game actually created a fire at the target. A confirmed fire is a major event. This does not establish that the target was destroyed. Both mod versions built and the Harmony patches loaded against RimWorld 1.7. Live pickup, drop and ignition checks remain open.
