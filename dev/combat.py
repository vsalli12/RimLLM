"""Identify encounters on a single saved history, independently of prose generation."""
import json
import re
import sqlite3
from contextlib import closing

from story_memory import lineage
from narrative_rules import plain, raid_faction

HOUR = 2500
DAY = 24 * HOUR
AFTERMATH = 3 * HOUR


def game_timeline(events, game_id, session_id=None, *, checkpoints=None):
    """Use a selected session (latest by default) and its saved ancestors."""
    game = [e for e in events if e.get("playthrough_id") == game_id]
    if not game:
        raise ValueError(f"No events found for GAME_ID {game_id}")
    starts = [e for e in game if e["type"] == "session.started"]
    latest_session = session_id or (starts[-1] if starts else game[-1])["session_id"]
    if not any(e['session_id'] == latest_session for e in game):
        raise ValueError(f"Session {latest_session} not found in game {game_id}")
    allowed = lineage(game, game_id, latest_session)
    timeline = []
    # Treat this selected save history as one continuous timeline for the existing builder.
    # SQLite records are never modified. A day spanning a reload gets one chronicle.
    for session_id in reversed(list(allowed)):
        part = sorted((e for e in game if e["session_id"] == session_id
                       and e["sequence"] <= allowed[session_id]), key=lambda e: e["sequence"])
        for event in part:
            timeline.append({**event, "session_id": latest_session, "sequence": len(timeline) + 1})
        # Story memory uses these continuous sequence numbers, not per-session ones.
        if checkpoints is not None:
            checkpoints[session_id] = len(timeline)
    return latest_session, timeline


def preview(database, game):
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        events = [json.loads(row[0]) for row in db.execute(
            "SELECT payload FROM events WHERE playthrough_id=? ORDER BY rowid", (game,))]
    _, timeline = game_timeline(events, game)
    return detect(timeline)


def clock(tick):
    minutes = (tick % DAY) * 60 // HOUR
    return f"Day {tick // DAY + 1}, {(12 + minutes // 60) % 24:02d}:{minutes % 60:02d}"


def parties(event):
    data = event["data"]
    if event["type"] == "pawn.job_changed":
        job = data.get("current_job") or {}
        target = job.get("target_a") or {}
        if job.get("def") in {"AttackMelee", "AttackStatic", "PredatorHunt"} and target.get("kind") == "pawn":
            return data.get("pawn_id"), target.get("thing_id")
    roles = {p["role"]: p["pawn_id"] for p in event.get("participants", [])}
    return roles.get("attacker"), roles.get("subject") or data.get("pawn_id")


def resident(profile):
    return profile.get("is_colonist") or profile.get("is_colony_animal")


def wild(profile):
    return profile.get("is_animal") and not (profile.get("faction") or resident(profile))


def attack_threat(attacker, target, profiles):
    """Neutral animals can retaliate during an ordinary hunt. Require confirmed hostility."""
    if not attacker or not target or attacker == target:
        return None
    a, b = profiles.get(attacker, {}), profiles.get(target, {})
    if any(wild(p) and not p.get("hostile_to_player") for p in (a, b)):
        return None
    if wild(a) and wild(b):
        return None
    if a.get("hostile_to_player"):
        return attacker
    if b.get("hostile_to_player"):
        return target
    return None


def lead_in(events, index, actors, profiles, map_id):
    factions = {profiles.get(p, {}).get("faction") for p in actors} - {None, ""}
    start = index
    for i in range(index - 1, -1, -1):
        e = events[i]
        if events[index]["tick"] - e["tick"] > AFTERMATH:
            break
        if e.get("map_id") not in (map_id, None):
            continue
        d = e["data"]
        if e["type"] == "colony.letter":
            text = d.get("label", "") + " " + d.get("text", "")
            if any(f in text for f in factions) and any(w in text.lower() for w in ("caravan", "visitor")):
                return i
        if e["type"] == "pawn.job_changed" and d.get("pawn_id") in actors:
            job = d.get("current_job") or {}
            if job.get("def") in ("Wait_Combat", "Goto") and job.get("player_forced"):
                start = i
            if job.get("def") in ("AttackMelee", "AttackStatic") and parties(e)[1] in actors:
                start = i
    return start


def detect(events):
    """Keep completed encounters with human casualties or confirmed kidnappings."""
    humans = set()
    deaths = set()
    for event in events:
        if event["type"] == "pawn.profile":
            profile = event["data"]
            pawn = profile["pawn_id"]
            species = (profile.get("species") or "").casefold()
            # Species is a translated label. The vanilla human def in the ID is stable.
            if (species == "human" or re.fullmatch(r"Thing_Human[0-9]+", pawn)
                    or (not species and profile.get("is_humanlike"))):
                humans.add(pawn)
            else:
                humans.discard(pawn)
        elif event["type"] == "pawn.died" and parties(event)[1] in humans:
            deaths.add(event["event_id"])

    eligible = []
    for fight in detect_windows(events):
        if fight["pending"]:
            continue
        records = encounter_records(events, fight)
        fatalities = {parties(e)[1] for e in records if e["event_id"] in deaths}
        if fatalities or fight["kidnappings"]:
            eligible.append(dict(fight, human_deaths=len(fatalities), number=len(eligible) + 1,
                                 carried=any(e.get("diary_carrier_id") for e in records),
                                 label=clock(fight["start"]) + " - " + clock(fight["end"])))
    return eligible


def detect_windows(events):
    """Scan in save order. Only engaged opponents and matching raid members hold a fight open."""
    profiles, active, finished = {}, [], []
    previous_hits = {}
    hostile_since = {}
    attempts = {}
    last_tick = events[-1]["tick"] if events else 0
    living_colonists = set()
    last_colonist_death = None

    def close(fight, pending=False, *, end=None):
        start = events[fight["start"]]
        if end is None:
            end = fight["last"] + AFTERMATH
        trigger = events[fight["trigger"]]
        finished.append(dict(id=trigger["event_id"], trigger_tick=trigger["tick"],
                             day=trigger["game_day"], reason=fight["reason"], map_id=fight["map"],
                             start=start["tick"], end=None if pending else end,
                             start_sequence=start["sequence"], pending=pending,
                             uncertain=bool(fight["estimates"]), estimates=sorted(fight["estimates"]),
                             kidnappings=fight.get("kidnappings", {}),
                             actors=sorted(fight["actors"])))
        active.remove(fight)

    def finish_colony_loss():
        # Process the whole tick first, including a lethal opening hit or a new arrival.
        if not living_colonists:
            for fight in active.copy():
                close(fight, end=last_colonist_death)

    for i, e in enumerate(events):
        tick, kind, d = e["tick"], e["type"], e["data"]
        if last_colonist_death is not None and tick > last_colonist_death:
            finish_colony_loss()
            last_colonist_death = None
        map_id = e.get("map_id")
        for fight in active.copy():
            quiet = tick - fight["last"]
            if fight["threats"] and quiet > (DAY if fight["raid"] else 6 * HOUR):
                fight["estimates"].add("24 quiet hours" if fight["raid"] else "6 quiet hours")
                fight["threats"].clear()
            if not fight["threats"] and quiet > AFTERMATH:
                close(fight)

        if kind == "pawn.job_changed":
            job = d.get("current_job") or {}
            target = job.get("target_a") or {}
            if job.get("def") == "Kidnap" and target.get("label"):
                attempts[plain(target["label"])] = (i, d.get("pawn_id"), target.get("thing_id"))

        if kind == "colony.letter":
            label = d.get("label", "")
            notice = re.fullmatch(r"(.+) kidnapped", plain(label).strip(), re.I)
            if notice and not d.get("letter_type", "").startswith("Quest"):
                victim = notice[1]
                body = plain(d.get("text") or "")
                start, captor, pawn = attempts.pop(victim, (i, None, None))
                if tick - events[start]["tick"] > DAY:
                    start, captor, pawn = i, None, None
                actors = {captor, pawn} - {None}
                if not pawn:
                    actors.update(p for p, profile in profiles.items() if profile.get("name") == victim)
                location = events[start].get("map_id")
                nearby = [f for f in reversed(active) if location is None or f["map"] in (None, location)]
                fight = next((f for f in nearby if actors & f["actors"]), None)
                if fight is None:
                    fight = next((f for f in nearby if f["faction"] and
                                  "kidnapped by " + f["faction"].split(":")[0] in body), None)
                if fight is None:
                    fight = dict(start=start, trigger=i, map=location, reason="Kidnapping",
                                 actors=set(), threats=set(), faction="", raid=False, estimates=set())
                    active.append(fight)
                fight["actors"].update(actors)
                fight["last"] = tick
                fight.setdefault("kidnappings", {})[e["event_id"]] = victim
                continue
            if label.lower().endswith(" revenge"):
                # The hit that provoked revenge can precede the hostility change
                # in the same tick. Bind only the animal named by this letter.
                species = label[:-8].casefold()
                for animal, when in hostile_since.items():
                    if when != tick or (profiles[animal].get("species") or "").casefold() != species:
                        continue
                    if any(animal in f["threats"] for f in active):
                        continue
                    actors = {animal}
                    hit, hunter = previous_hits.get(animal, (None, None))
                    if hunter and hit == tick:
                        actors.add(hunter)
                    active.append(dict(start=i, trigger=i, last=tick, map=profiles[animal].get("map_id"),
                                       reason=label, actors=actors, threats={animal}, faction="",
                                       raid=False, estimates=set()))
                continue
            faction = raid_faction(d)
            if faction is not None or label == "Manhunter pack":
                faction = faction or ""
                # Profiles and letters can be emitted in either order on spawn.
                arrivals = set()
                for j in range(i - 1, -1, -1):
                    prior = events[j]
                    if prior["tick"] != tick:
                        break
                    p = prior["data"]
                    if prior["type"] != "pawn.profile" or not p.get("hostile_to_player"):
                        continue
                    if (faction and p.get("faction") == faction) or (
                            label == "Manhunter pack" and wild(p)):
                        if map_id is None:
                            map_id = p.get("map_id")
                        if map_id == p.get("map_id"):
                            arrivals.add(p["pawn_id"])
                active.append(dict(start=i, trigger=i, last=tick, map=map_id, reason=label,
                                   actors=arrivals, threats=arrivals.copy() or {None},
                                   faction=faction, raid=True, estimates=set()))
            continue
        if not kind.startswith("pawn."):
            continue
        attacker, subject = parties(e)
        if kind == "pawn.injured" and attacker:
            previous_hits[subject] = (tick, attacker)
        if kind == "pawn.profile":
            profiles[subject] = d
            # Keep absent colonists on the roster. A dead profile can precede
            # pawn.died, so only the death record removes a known survivor.
            if d.get("is_colonist") and not d.get("dead"):
                living_colonists.add(subject)
            map_id = d.get("map_id", map_id)
            if d.get("hostile_to_player") and wild(d):
                hostile_since[subject] = tick
            else:
                hostile_since.pop(subject, None)
        profile = profiles.get(subject, {})
        for fight in active:
            if kind == "pawn.profile" and d.get("hostile_to_player") and not d.get("dead"):
                faction = d.get("faction")
                if (fight["raid"] and tick - events[fight["trigger"]]["tick"] <= HOUR
                        and ((faction and fight["faction"] == faction)
                                      or (fight["reason"] == "Manhunter pack" and wild(d) and tick == fight["last"]))
                        and fight["map"] in (None, map_id)):
                    fight["map"] = map_id
                    fight["actors"].add(subject)
                    fight["threats"].discard(None)
                    fight["threats"].add(subject)
            if subject and subject in fight["threats"]:
                if (kind in ("pawn.downed", "pawn.died", "pawn.no_longer_observed")
                        or (kind == "pawn.map_changed" and d.get("new_map_id", map_id) != fight["map"])
                        or (kind == "pawn.profile" and (d.get("dead") or d.get("is_prisoner")
                                                        or d.get("hostile_to_player") is False))):
                    fight["threats"].discard(subject)
                    fight["last"] = tick
                    if kind == "pawn.no_longer_observed":
                        fight["estimates"].add("lost sight of an opponent")

        if kind == "pawn.died" and subject in living_colonists:
            living_colonists.remove(subject)
            if not living_colonists:
                last_colonist_death = tick
        if kind not in ("pawn.job_changed", "pawn.injured", "pawn.died", "pawn.downed"):
            continue
        actors = {attacker, subject} - {None}
        if map_id is None:
            map_id = profile.get("map_id")
        same_map = [f for f in active if f["map"] in (None, map_id)]
        if kind == "pawn.job_changed" and subject not in profiles and not any(
                subject in f["actors"] for f in same_map):
            # Unknown animals are often recorded only when struck. Recover the
            # attack via lead_in when its target is identified by the injury.
            continue
        if kind == "pawn.job_changed" and (d.get("current_job") or {}).get("def") == "Hunt":
            continue
        if (d.get("details") or {}).get("damage_type") == "Flame" and any(
                f["actors"] & actors for f in same_map):
            for f in same_map:
                if f["actors"] & actors:
                    f["last"] = tick
                    f["actors"].update(actors)
            continue
        threat = attack_threat(attacker, subject, profiles)
        if not threat:
            continue
        faction = profiles[threat].get("faction")
        matches = [f for f in same_map if f["actors"] & actors or
                   (None in f["threats"] and (not f["faction"] or f["faction"] == faction)) or
                   (faction and tick - f["last"] < HOUR and
                    any(profiles.get(p, {}).get("faction") == faction for p in f["actors"]
                        if profiles.get(p, {}).get("hostile_to_player")))]
        if matches:
            fight = matches[0]
            for other in matches[1:]:
                fight["actors"].update(other["actors"])
                fight["threats"].update(other["threats"])
                if other["reason"] not in fight["reason"].split(" / "):
                    fight["reason"] += " / " + other["reason"]
                fight["raid"] |= other["raid"]
                fight["estimates"].update(other["estimates"])
                fight.setdefault("kidnappings", {}).update(other.get("kidnappings", {}))
                active.remove(other)
        else:
            start = lead_in(events, i, actors, profiles, map_id)
            enemy = profiles[threat]
            reason = "Engagement with " + (enemy.get("faction") or enemy.get("species") or "hostiles")
            fight = dict(start=start, trigger=i, last=tick, map=map_id, reason=reason,
                         actors=set(), threats=set(), faction="", raid=False, estimates=set())
            active.append(fight)
        fight["map"] = map_id
        fight["last"] = tick
        fight["actors"].update(actors)
        fight["threats"].discard(None)
        if not (threat == subject and kind in ("pawn.died", "pawn.downed")) and not profiles[threat].get("dead"):
            fight["threats"].add(threat)

    if last_colonist_death is not None:
        finish_colony_loss()
    for fight in active.copy():
        close(fight, bool(fight["threats"]) or last_tick < fight["last"] + AFTERMATH)
    # A raid can begin before its first participant joins an already running fight.
    merged = []
    for f in sorted(finished, key=lambda x: x["trigger_tick"]):
        related = [m for m in merged if m["map_id"] == f["map_id"] and
                   (m["end"] is None or m["end"] >= f["trigger_tick"]) and
                   set(m["actors"]).intersection(f["actors"])]
        if not related:
            merged.append(f)
            continue
        first = related[0]
        for other in [*related[1:], f]:
            first["actors"] = sorted(set(first["actors"] + other["actors"]))
            first["kidnappings"].update(other["kidnappings"])
            first["pending"] |= other["pending"]
            first["uncertain"] |= other["uncertain"]
            first["estimates"] = sorted(set(first["estimates"] + other["estimates"]))
            first["end"] = None if first["pending"] else max(first["end"], other["end"])
            if other["reason"] not in first["reason"].split(" / "):
                first["reason"] += " / " + other["reason"]
            if other is not f:
                merged.remove(other)
    return merged


def earlier_sightings(earlier, fight):
    """Only recall prior observations of the actual opponents. A warning alone proves no link."""
    actors = set(fight["actors"])
    seen = {}
    for event in earlier:
        d = event["data"]
        if (event["type"] == "pawn.profile" and d.get("pawn_id") in actors
                and d.get("hostile_to_player") and not d.get("dead")
                and event["game_day"] < fight["day"]
                and d.get("map_id") == fight["map_id"]):
            seen.setdefault(d.get("species") or "opponent", event["game_day"])
    if not seen:
        return ""
    observations = ", ".join(f"{species} on Day {day}" for species, day in seen.items())
    return ("Earlier sightings of participants on this map: " + observations +
            ". Previous sightings do not establish continuous combat or presence.")


def man_in_black_arrival(events, letter):
    """The letter omits the name. Only infer it from a unique new colonist at this tick."""
    tick = letter["tick"]
    seen = set()
    arrivals = {}
    for event in events:
        if event["tick"] > tick:
            break
        if event["type"] != "pawn.profile":
            continue
        profile = event["data"]
        pawn = profile["pawn_id"]
        if (event["tick"] == tick and pawn not in seen and profile.get("is_colonist")
                and not profile.get("dead")):
            arrivals[pawn] = profile.get("name")
        seen.add(pawn)
    name = next(iter(arrivals.values())) if len(arrivals) == 1 else None
    text = f"{name} arrived." if name else "A mysterious stranger arrived."
    return {**letter, "data": {**letter["data"], "text": text}}


def restore_raid_start(events, saved):
    """Recover a missed raid letter without changing the saved page's end or number."""
    if not saved.get("reason", "").startswith("Engagement with "):
        return saved
    faction = saved["reason"].split(" / ")[0].removeprefix("Engagement with ")
    for fight in detect_windows([e for e in events if e["tick"] <= saved["end"]]):
        if (fight["map_id"] != saved["map_id"] or fight["start"] > saved["start"]
                or (fight["end"] is not None and fight["end"] < saved["trigger_tick"])
                or not set(saved["actors"]).issubset(fight["actors"])):
            continue
        letter = events[fight["start_sequence"] - 1]
        if letter["type"] == "colony.letter" and raid_faction(letter["data"]) == faction:
            return {**saved, **{key: fight[key] for key in
                    ("id", "trigger_tick", "start", "start_sequence", "day", "reason", "actors")},
                    "label": clock(fight["start"]) + " - " + clock(saved["end"])}
    return saved


def encounter_records(events, fight):
    """Keep local evidence, including rescue and fire response by noncombatants."""
    actors = set(fight["actors"])
    records = []
    for i in range(fight["start_sequence"] - 1, len(events)):
        e = events[i]
        if e["tick"] > fight["end"]:
            break
        if e.get("map_id") not in (None, fight["map_id"]) and fight["map_id"] is not None:
            continue
        d, kind = e["data"], e["type"]
        job = d.get("current_job") or {}
        task = job.get("def", "")
        if kind == "colony.letter":
            label = d.get("label", "")
            if plain(label).strip().casefold() == "man in black":
                records.append(man_in_black_arrival(events, e))
                continue
            if e["event_id"] in fight.get("kidnappings", {}):
                records.append(e)
                continue
            if e["tick"] != fight["start"] and e["event_id"] != fight["id"] and not (
                    label and plain(label) in fight["reason"]):
                continue
        elif kind == "pawn.job_changed":
            if task == "Hunt":
                continue
            if task not in ("Kidnap", "BeatFire", "ExtinguishSelf", "ExtinguishFiresNearby", "Rescue", "TendPatient",
                            "Capture", "CarryDownedPawn", "FeedPatient", "DoctorTendTo"):
                if d.get("pawn_id") not in actors or task not in ("Goto", "Wait_Combat", "AttackMelee",
                                                                 "AttackStatic", "Flee"):
                    continue
                target = job.get("target_a") or {}
                if target.get("kind") == "pawn" and target.get("thing_id") not in actors:
                    continue
        elif kind in ("pawn.injured", "pawn.downed", "pawn.died", "pawn.recovered_from_downing",
                      "pawn.condition_changed", "pawn.mental_state_started", "pawn.faction_changed"):
            if parties(e)[1] not in actors:
                continue
        elif kind not in ("pawn.picked_up", "pawn.dropped", "pawn.ignited",
                          "pawn.profile", "pawn.observed", "pawn.no_longer_observed",
                          "session.snapshot", "colony.daily_snapshot", "diary.owner_changed", "map.environment"):
            continue
        records.append(e)
    return records
