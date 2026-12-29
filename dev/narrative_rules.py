"""Editable English diary rules. Only rendered text changes. Raw events stay intact."""
import re

# Use exact def names here. Never suppress all NeutralEvent letters (visits use it too).
SKIPPED_LETTER_TYPES = {"RitualOpportunity", "FuneralOpportunity"}
SKIPPED_LETTER_LABELS = set()  # Exact titles, e.g. {"Tutorial reminder"}
SKIPPED_INTERACTIONS = set()
SKIPPED_JOBS = {"GotoWander", "Wait_MaintainPosture", "Wait_Wander", "Goto", "Wait_Combat",
                "UnloadYourHauledInventory", "IdleWhileDespawned", "Ignite"}

# Patterns are case-insensitive, after removing formatting and normalizing whitespace.
# A match here drops the whole notification. Named rituals often have custom titles.
SKIP_TITLE_PATTERNS = (
    r"^(?:funeral|ritual) opportunity\b",
    r"^opportunity to (?:hold|perform|begin) (?:a |an |the )?(?:funeral|ritual)\b",
)
SKIP_BODY_PATTERNS = (
    r"^you can (?:now )?hold (?:a |an |the )?[^.!?]*\bfuneral\b",
    r"^you can (?:now )?(?:hold|perform|begin) (?:a |an |the )?[^.!?]*\britual\b",
    r"^to begin the ritual, select\b",
)

# Remove individual UI instructions from letters that also contain story events.
REMOVE_FROM_LETTERS = (
    r"\bThreat points used:\s*[\d.,]+",
    r"\bPrepare a defense or attack them pre-emptively\.",
    r"\bEnsure you have a medical bed and a doctor\.",
    r"\bMake sure that [^.!?]+ gets proper treatment and spends as much time in bed as possible\.",
    r"\bIf you investigate it, you could learn more\.",
    r"\bSelect a colonist and right-click [^.!?]+[.!?]",
    r"\bYou can attack them - but this will anger their faction!",
    r"\bYou should cut or burn the affected plants before the blight spreads\.",
    r"\bYou can attempt to tame (?:him|her|it|them)\.",
    r"\bPrepare for what comes next\.",
    r"\bYou can rescue [^.!?]+ or capture [^.!?]+ for recruitment or slavery purposes\.",
    r"\bUnlike regular colonists, ghouls do not need to be buried and their death will not upset others\.",
    r"\bYou may choose to bury them should you wish\.",
    r"\bHide inside and you'll be safe\.",
    r"\bYou can hide and wait them out, or fight them\.",
    r", so turn your turrets off to save them(?=\.)",
    r"\bIf you don't accept the quest within [^.!?]+, it will expire\.",
    r"\bYour food crops won't grow in the winter cold\. Be sure to store enough food to survive\.",
    r"\bYou can build a walk-in refrigerator to prevent food from spoiling\.",
    r"\bTo prepare for winter, buy, steal, or make some parkas, or you'll freeze when you step outside\.",
    r"\bIf you want to improve relations, you can still offer them gifts using caravans or transport pods\.",
    r"\bIf you don't want [^.!?]+, you can banish [^.!?]+\. However, your other colonists may find this disturbing\.",
    r"(?:^|(?<=[.!?])\s+)[^.!?]+ should be buried and given a funeral so [^.!?]+ can say farewell\.",
)

# Only apply these to structured identifiers, never to names or arbitrary prose.
# Unlisted identifiers still get CamelCase and underscore splitting.
TRANSLATIONS = {
    "Wander_Psychotic": "psychotic wandering",
    "Wander_Sad": "sad wandering",
    "WanderConfused": "confused wandering",
    "PanicFlee": "fleeing in panic",
    "Binging_Food": "food binge",
    "Binging_DrugMajor": "drug binge",
    "ManhunterPermanent": "permanent manhunter state",
    "BeamBypassShields": "shield-piercing beam",
    "RangedStab": "piercing projectile",
    "WoundInfection": "wound infection",
    "WakeUpHigh": "wake-up high",
    "MissingBodyPart": "missing body part",
    "DeepTalk": "a deep conversation",
    "Chitchat": "a chat",
    "RecruitAttempt": "a recruitment attempt",
    "RomanceAttempt": "an attempt at romance",
}

MERGE_JOBS = {"FinishFrame", "HaulToContainer", "HaulToCell", "BuildRoof", "Deconstruct", "Clean", "Repair", "Uninstall", "Research", "HarvestDesignated"}
# Daily prompt limits, not recording limits. Merged work counts as one group.
MAX_ROUTINE_WORK = 8
MAX_CASUAL_CONVERSATIONS = 8
ROUTINE_JOBS = MERGE_JOBS | {"LayDown", "Ingest", "TakeInventory", "Wear", "Equip", "Carried"}
CASUAL_INTERACTIONS = {"Chitchat", "DeepTalk"}
BACKGROUND_THOUGHTS = {"NewColonyOptimism", "Expectations", "NeedComfort", "NeedJoy", "Recluse"}
TRANSIENT_CONDITIONS = {"AlcoholHigh", "AlcoholTolerance"}
# Activity and optional target connector. Job assignments are not completed outcomes.
JOB_DESCRIPTIONS = {
    "SocialFight": ("fighting", "with"),
    "DeconstructForBlueprint": ("dismantling", ""),
    "ExtinguishSelf": ("trying to put out the flames on themselves", ""),
    "VisitSickPawn": ("visiting a patient", ""),
    "DropEquipment": ("dropping equipment", ""),
    "PredatorHunt": ("hunting", ""),
    "BuildSnowman": ("building a snowman", "near"),
    "ReleasePrisoner": ("releasing a prisoner", ""),
    "ApplyTechprint": ("applying a techprint", "at"),
    "TakeBeerOutOfFermentingBarrel": ("collecting beer", "from"),
    "CastAbilityOnThing": ("using an ability", "on"),
    "AttackStatic": ("attacking", ""),
    "AttackMelee": ("attacking in melee", "against"),
    "BeatFire": ("beating out fires", "at"),
    "ExtinguishFiresNearby": ("extinguishing nearby fires", "near"),
    "DoBill": ("working at a production station", "at"),
    "Research": ("researching", "at"),
    "Mine": ("mining", ""),
    "FinishFrame": ("constructing", ""),
    "PlaceNoCostFrame": ("placing a construction frame", "for"),
    "BuildRoof": ("building a roof", "over"),
    "Deconstruct": ("dismantling", ""),
    "Clean": ("cleaning", ""),
    "Repair": ("repairing", ""),
    "FixBrokenDownBuilding": ("repairing a broken building", "at"),
    "Uninstall": ("uninstalling", ""),
    "Refuel": ("refueling", ""),
    "Harvest": ("harvesting", ""),
    "HarvestDesignated": ("harvesting", ""),
    "CutPlant": ("cutting plants", "at"),
    "CutPlantDesignated": ("cutting plants", "at"),
    "Sow": ("sowing crops", "at"),
    "HaulToCell": ("hauling to storage", "items:"),
    "HaulToContainer": ("hauling to a container", "items:"),
    "HaulToInventory": ("taking items into inventory", "items:"),
    "TakeInventory": ("taking items into inventory", "items:"),
    "HaulToPortal": ("hauling to a portal", "items:"),
    "Ingest": ("eating or drinking", ""),
    "Wear": ("putting on clothing", "items:"),
    "Equip": ("equipping", ""),
    "RemoveApparel": ("removing clothing", "items:"),
    "ForceTargetWear": ("dressing another person", "target:"),
    "LayDown": ("lying down", "at"),
    "LayDownAwake": ("resting while awake", "at"),
    "Carried": ("being carried", "by"),
    "Rescue": ("rescuing", ""),
    "Capture": ("capturing", ""),
    "Kidnap": ("attempting to kidnap", ""),
    "CarryDownedPawnDrafted": ("carrying a downed person", "target:"),
    "CarryToCryptosleepCasket": ("carrying someone to a cryptosleep casket", "target:"),
    "CarryToEntityHolder": ("carrying an entity to containment", "target:"),
    "EscortPrisonerToBed": ("escorting a prisoner to bed", "target:"),
    "TendPatient": ("tending", ""),
    "FeedPatient": ("feeding a patient", ""),
    "DeliverFood": ("delivering food", "target:"),
    "PrisonerAttemptRecruit": ("trying to recruit a prisoner", "target:"),
    "PrisonerEnslave": ("trying to enslave a prisoner", "target:"),
    "SlaveSuppress": ("suppressing a slave", "target:"),
    "Hunt": ("hunting", ""),
    "Slaughter": ("slaughtering", ""),
    "Strip": ("stripping clothing and equipment", "from"),
    "Steal": ("stealing", ""),
    "TradeWithPawn": ("trading", "with"),
    "Insult": ("insulting", ""),
    "FollowClose": ("following closely", "target:"),
    "Flee": ("fleeing", "from"),
    "FleeAndCower": ("fleeing and cowering", "from"),
    "Wait": ("waiting", "near"),
    "Wait_Downed": ("lying incapacitated", "near"),
    "StandAndStare": ("standing and staring", "at"),
    "GoForWalk": ("going for a walk", "near"),
    "GoSwimming": ("swimming", "at"),
    "Skygaze": ("gazing at the sky", "near"),
    "Meditate": ("meditating", "at"),
    "Pray": ("praying", "at"),
    "Reading": ("reading", ""),
    "SocialRelax": ("relaxing socially", "at"),
    "Play_Hoopstone": ("playing hoopstone", "at"),
    "Play_Horseshoes": ("playing horseshoes", "at"),
    "GiveSpeech": ("giving a speech", "at"),
    "SpectateCeremony": ("watching a ceremony", "at"),
    "DeliverToAltar": ("delivering an offering to an altar", "target:"),
    "Sacrifice": ("performing a sacrifice", "target:"),
    "Vomit": ("vomiting", "near"),
    "Open": ("opening", ""),
    "RemoveFloor": ("removing flooring", "at"),
    "Hack": ("hacking", ""),
    "StudyInteract": ("studying", ""),
    "InvestigateMonolith": ("investigating a monolith", "target:"),
    "ActivateMonolith": ("activating a monolith", "target:"),
    "EnterPortal": ("entering a portal", "target:"),
}


def plain(text):
    """Keep the text inside Unity styling and RimWorld semantic markers."""
    return re.sub(r"</?(?:color|size|b|i|material)(?:=[^>]*)?>|\([*/][a-z][\w.]*\)",
                  "", text, flags=re.I)


def quest_message(label, body):
    """Translate the standard notification without inferring a decision from a title."""
    match = re.fullmatch(r"Quest (available|active):\s*(.+)", label, re.I)
    if not match:
        return None
    status, title = match.groups()
    active = status.lower() == "active"
    text = (f'Active quest “{title}”.' if active else f'Message received titled “{title}”.')
    # Strip only the boilerplate for this exact title. Keep extra information from mods.
    body = body.removeprefix("A new quest is available.").strip()
    body = body.removeprefix(f"The quest is called '{title}'.").strip()
    expiry = re.match(r"(?:If you don['’]t accept the quest within (.+?), it will expire"
                      r"|It will expire in (\d+(?:\.\d+)?\s+\w+))\.(?:\s+|$)", body, re.I)
    if expiry:
        duration = expiry.group(1) or expiry.group(2)
        text += f" It expires in {duration}." if active else f" The offer expires in {duration}."
        body = body[expiry.end():]
    return (text + " " + body).strip()


def format_trade(data):
    """Describe how goods changed hands from the colony's perspective."""
    items = {"bought": [], "sold": []}
    for item in data.get("items", []):
        action = item.get("action")
        if action not in items or not item.get("label"):
            continue
        label = plain(item["label"])
        if item.get("slave"):
            label += " as a slave"
        count = item.get("count", 1)
        items[action].append(f"{count} × {label}" if count > 1 else label)
    trader = plain(data.get("trader_kind") or "trader")
    if data.get("faction"):
        trader += " from " + plain(data["faction"])
    actions = [verb + " " + ", ".join(goods) for verb, goods in items.items() if goods]
    return f"Trade with {trader}: the colony " + " and ".join(actions) + "." if actions else ""


def raid_faction(data):
    """Return None for unrelated letters, or an empty string for an unnamed raid."""
    label = plain(data.get("label") or "").strip()
    title, _, faction = label.partition(":")
    # Older recordings can lack a letter type. Keep vanilla Raid recognition.
    if title.strip().casefold() == "raid" or (
            data.get("letter_type") == "ThreatBig" and re.search(r"\b(?:raid|siege)\b", label, re.I)):
        return faction.partition(":")[0].strip()
    return None


def format_letter(data):
    """Return one factual letter or an empty string for a player-only notification."""
    label = " ".join(plain(data.get("label") or "").split())
    body = " ".join(plain(data.get("text") or "").split())
    kind = data.get("letter_type") or ""
    if kind in SKIPPED_LETTER_TYPES or label in SKIPPED_LETTER_LABELS:
        return ""
    if kind in {"NewQuest", ""}:
        message = quest_message(label, body)
        if message:
            return message
    if kind.startswith("RitualOutcome"):
        # Preserve the result and description, drop mood points and score breakdowns.
        body = re.split(r"Everyone participating in the ritual gains\b|(?<=[.!?])\s+[^.!?]*total quality was\b",
                        body, maxsplit=1, flags=re.I)[0].strip()
    elif (any(re.search(p, label, re.I) for p in SKIP_TITLE_PATTERNS)
          or any(re.search(p, body, re.I) for p in SKIP_BODY_PATTERNS)
          or (re.search(r"\bopportunity\b", label, re.I)
              and re.search(r"\bto begin the ritual\b", body, re.I))):
        return ""
    for pattern in REMOVE_FROM_LETTERS:
        body = re.sub(pattern, "", body, flags=re.I)
    return ": ".join(part for part in (label, " ".join(body.split())) if part)


def readable_identifier(value):
    """Humanize a game identifier only in fields known to contain one, not names."""
    if value in TRANSLATIONS:
        return TRANSLATIONS[value]
    text = plain(str(value)).replace("_", " ")
    text = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1 \2", text)
    return re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", text).lower()


def display_label(identifier, label=None):
    """Keep informative labels like 'Infection (major)' ahead of the generic def."""
    label = plain(label or "").strip()
    if not label or label == identifier:
        return readable_identifier(identifier) if identifier else ""
    return label


def readable_job(identifier, target=None):
    """Translate known jobs; keep unfamiliar mod jobs readable without guessing."""
    activity, connector = JOB_DESCRIPTIONS.get(
        identifier.replace(" ", ""),
        (f"an activity ({readable_identifier(identifier)})", "involving"))
    if target:
        activity += " " + (connector + " " if connector else "") + plain(target)
    return activity


if __name__ == "__main__":
    from argparse import ArgumentParser
    from collections import Counter
    import json
    from pathlib import Path
    import sqlite3

    parser = ArgumentParser(description="Preview diary rules against recorded events without running the LLM.")
    parser.add_argument("--database", type=Path, default=Path(__file__).with_name("events.sqlite3"))
    parser.add_argument("--letters", action="store_true", help="Also show the retained notification text")
    args = parser.parse_args()
    skipped, routine, unknown, letters = Counter(), Counter(), Counter(), Counter()
    db = sqlite3.connect(args.database.resolve().as_uri() + "?mode=ro", uri=True)
    try:
        for (payload,) in db.execute("SELECT payload FROM events WHERE json_extract(payload, '$.type') "
                                     "IN ('colony.letter', 'pawn.job_changed') ORDER BY rowid"):
            event = json.loads(payload)
            data = event["data"]
            if event["type"] == "colony.letter":
                result = format_letter(data)
                kind = data.get("letter_type", "unknown")
                if not result:
                    skipped[f"{kind} / {data.get('label', '')}"] += 1
                elif args.letters:
                    letters[f"{kind} / {result}"] += 1
            else:
                job = (data.get("current_job") or {}).get("def")
                if job in SKIPPED_JOBS:
                    routine[job] += 1
                elif job and job not in JOB_DESCRIPTIONS:
                    unknown[job] += 1
    finally:
        db.close()
    reports = [("Suppressed letters", skipped), ("Jobs skipped by default", routine),
               ("Jobs using fallback wording", unknown)]
    if args.letters:
        reports.append(("Retained letters", letters))
    for title, counts in reports:
        print(f"{title} ({sum(counts.values())})")
        for key, count in counts.most_common():
            print(f"  {count:5}  {key}")
