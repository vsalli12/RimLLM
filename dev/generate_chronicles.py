"""Generate consecutive daily chronicles. Edit the settings below, then run this file."""
import argparse
from generation_progress import progress
import json
from pathlib import Path
from chronicle_files import inherit_assets, transcript
import sqlite3
import tempfile

import requests
import RAG_main
from image_generation import ensure_entry_scribble
from prompt_constructor import BACKSTORY_CACHE, build_document
from combat import game_timeline, detect, encounter_records, restore_raid_start
from story_memory import load_memory, parse_story, save_story
from diary_book import ensure_book, generate_prologue, write_json
from diary_settings import validate_settings, regeneration_target, selected_model
from ollama_runtime import inference_options, report_speed

# Settings: GAME_ID is the packets' playthrough_id, not a session index.
GAME_ID = ""
BEGINNING_DAY = 1
ENDING_DAY = None
DIRECTORY = Path(__file__).resolve().parent
DATABASE = DIRECTORY / "events.sqlite3"
OUTPUT_DIRECTORY = DIRECTORY / "chronicles"
OLLAMA_URL = "http://localhost:11434/api/chat"
CONTEXT_TOKENS = 16384
OUTPUT_TOKENS = 4096
FORCE_GENERATE_NEW = False
GENERATE_SCRIBBLES = False


def within_save(record, checkpoints):
    return (record["session_id"] in checkpoints
            and 0 < (record.get("source_end_sequence") or 0) <= checkpoints[record["session_id"]])


def continue_diary(root, checkpoints, prefix=""):
    """Keep the same book across reloads. Fork only when a save excludes written days."""
    current = next(reversed(checkpoints))
    output = root / (prefix + current)
    sources = []
    for session in reversed(checkpoints):
        folder = root / (prefix + session)
        if not folder.is_dir():
            continue
        records = load_memory(folder / "story_memory.json")
        valid = {r["day"]: r for r in records
                 if r["playthrough_id"] == root.name and within_save(r, checkpoints)}
        if not sources and session != current and not output.exists():
            # A folder may already contain later chapters from another save branch.
            days = {int(p.stem[3:]) for p in folder.glob("day*.json") if p.stem[3:].isdigit()}
            if days and days <= valid.keys() and len(valid) == len(records):
                output = folder
        sources.append((folder, valid))

    output.mkdir(parents=True, exist_ok=True)
    memory_path = output / "story_memory.json"
    memory = {r["day"]: r for r in load_memory(memory_path)}
    inherited = {}
    for folder, valid in sources:
        if folder == output:
            continue
        for day, record in valid.items():
            stem = f"day{day:03d}"
            path = folder / (stem + ".json")
            target = output / path.name
            if target in inherited or target.exists() or not path.is_file():
                continue
            entry = json.loads(path.read_text(encoding="utf-8"))
            # Prose can be rewritten independently of the original memory record.
            if entry["chronicle"] != record["chronicle"] and not (
                    entry.get("session_id") == record["session_id"]
                    and entry.get("story_bits") == record.get("story_bits")):
                continue
            inherit_assets(path, target)
            memory[day] = record
            inherited[target] = entry
    if inherited:
        write_json(memory_path, [memory[day] for day in sorted(memory)])
        for target, entry in inherited.items():
            write_json(target, entry)
        print(f"Carried forward {len(inherited)} existing diary entries.", flush=True)
    return output


def illustrate_entry(path, *, model):
    if not GENERATE_SCRIBBLES:
        return
    try:
        ensure_entry_scribble(path, model=model)
    except (OSError, ValueError, KeyError, RuntimeError, requests.RequestException) as error:
        print(f"Diary text is saved; scribble could not be generated: {error}. "
              f"Retry with image_generation.py on {path}", flush=True)


def draft_day(events, day, stem, memory_path, model, checkpoints, original=None, *, encounter=None):
    memory = load_memory(memory_path)
    if checkpoints:
        # Only remap verified history for the flattened prompt. Keep its origin on disk.
        current = next(reversed(checkpoints))
        memory = [{**r, "session_id": current} for r in memory
                  if r["session_id"] == current or within_save(r, checkpoints)]
    document = build_document(events, day=day, memory=memory,
                              backstory_cache=BACKSTORY_CACHE, model=model, context_tokens=CONTEXT_TOKENS,
                              prose_only=original is not None, encounter=encounter)
    if not document["sessions"]:
        print(f"Skipping day {day}: no events were recorded while the diary was carried.", flush=True)
        return None
    if len(document["sessions"]) != 1:
        raise ValueError("Expected one selected timeline")
    session = document["sessions"][0]
    prompt = dict(session["prompt"])
    if original is not None:
        fixed = {"page_title": original.get("page_title"), "story_bits": original.get("story_bits", [])}
        prompt["user"] += ("\n\nRewrite only this entry's prose. Keep it consistent with the existing "
                           "title and story bits below. Do not repeat the title or output story bits.\n"
                           + json.dumps(fixed, ensure_ascii=False))
    raw_log = session["event_log"]
    if not raw_log or prompt["user"].count(raw_log) != 1:
        raise ValueError(f"Day {day}: cannot locate a unique event-log section")
    transcript(stem, ".events.raw.txt", writing=True).write_text(raw_log, encoding="utf-8")
    progress.stage("Cleaning events")
    if encounter:
        cleaned_log = RAG_main.clean_combat_log(raw_log, session["forces"], model=model,
                                               context_tokens=CONTEXT_TOKENS)
    else:
        cleaned_log = RAG_main.clean_event_log(raw_log, model=model, context_tokens=CONTEXT_TOKENS)
    if not isinstance(cleaned_log, str) or not cleaned_log.strip():
        raise ValueError(f"Day {day}: event cleanup returned no text")
    transcript(stem, ".events.cleaned.txt", writing=True).write_text(cleaned_log, encoding="utf-8")
    progress.stage("Adding context")
    # Only current events may trigger definitions, including during prose rewrites.
    enriched_log = RAG_main.add_context(cleaned_log.strip())
    heading = "Encounter and aftermath" if encounter else "Today's events"
    enriched_prompt = prompt["user"].replace(
        raw_log, heading + " (cleaned from recorded events):\n" + enriched_log, 1)

    transcript(stem, ".prompt.txt", writing=True).write_text(
        prompt["system"] + "\n\n" + enriched_prompt + "\n", encoding="utf-8")
    unit = "battle" if encounter else "day"
    print(f"Generating {unit} {day} ({session['event_count']} recorded events)...", flush=True)

    progress.stage("Writing entry")
    response = requests.post(
        OLLAMA_URL,
        json={"model": model, "messages": [
            {"role": "system", "content": prompt["system"]},
            {"role": "user", "content": enriched_prompt},
        ], "stream": False, "format": "json", 'think': False,
              "options": inference_options(model, CONTEXT_TOKENS, OUTPUT_TOKENS)},
        timeout=600,
    )
    response.raise_for_status()
    payload = response.json()
    report_speed(payload)
    progress.stage("Saving entry")
    content = payload["message"]["content"]
    # Keep the model response even if it is malformed, then stop rather than skip a day.
    transcript(stem, ".response.txt", writing=True).write_text(content, encoding="utf-8")
    if payload.get('done_reason') == 'length':
        raise ValueError(
            f"Day {day}: Ollama reached its context or output token limit. "
            "Increase CONTEXT_TOKENS/OUTPUT_TOKENS or shorten the prompt. "
            "Partial response saved; story memory was not changed."
        )
    try:
        story = parse_story(content, day=day, prose_only=original is not None, allow_missing_bits=True)
    except (ValueError, TypeError) as error:
        raise ValueError(
            f"Day {day}: invalid story response ({error}). "
            f"Inspect {transcript(stem, '.response.txt')}. Story memory was not changed."
        ) from None
    return session, story


def generate_days(events, output_directory, beginning_day, ending_day=None, *, model, report_progress=None,
                  checkpoints=None, encounters=None):
    if beginning_day < 1:
        raise ValueError("BEGINNING_DAY must be at least 1")
    output_directory = Path(output_directory)
    output_directory.mkdir(parents=True, exist_ok=True)
    memory_path = output_directory / "story_memory.json"
    recorded_days = {event.get("game_day") for event in events}
    stop_day = beginning_day
    while stop_day in recorded_days and (ending_day is None or stop_day <= ending_day):
        stop_day += 1
    # Combat books use the chronological battle number as the existing page key.
    pages = range(beginning_day, stop_day) if encounters is None else list(encounters)
    for index, day in enumerate(pages, 1):
        encounter = encounters[day] if encounters else None
        if report_progress is not None:
            if encounter:
                report_progress(index, len(pages))
            else:
                report_progress(day, stop_day - 1)
        stem = output_directory / f"day{day:03d}"
        if encounter and stem.with_suffix(".json").exists():
            saved = json.loads(stem.with_suffix(".json").read_text(encoding="utf-8"))
            if saved.get("encounter", {}).get("id") != encounter["id"]:
                pass
                #raise ValueError("Battle numbering changed on this save. Refusing to replace another battle.")
        if stem.with_suffix(".json").exists() and not FORCE_GENERATE_NEW:
            print(f"Skipping day {day}: {stem.with_suffix('.json')} already exists.", flush=True)
            illustrate_entry(stem.with_suffix(".json"), model=model)
            continue
        day_events = encounter_records(events, encounter) if encounter else (
            e for e in events if e.get("game_day") == day)
        transcript(stem, ".raw_event_log.txt", writing=True).write_text(
            "\n".join(json.dumps(e, ensure_ascii=False) for e in day_events) + "\n",
            encoding="utf-8",
        )

        draft = draft_day(events, day, stem, memory_path, model, checkpoints, encounter=encounter)
        if draft is None:
            continue
        session, story = draft
        stem.with_suffix(".json").write_text(
            json.dumps({"day": day, "game_id": session["playthrough_id"],
                        "session_id": session["session_id"], "model": model, **story,
                        "narrator_name": session.get("narrator_name", ""),
                        "pawns": session["pawns"],
                        **({"encounter": encounter} if encounter else {})},
                       ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        transcript(stem, ".txt", writing=True).write_text(story["chronicle"] + "\n", encoding="utf-8")
        save_story(story, session, day, memory_path)
        print(f"Saved {transcript(stem, '.txt')}", flush=True)
        illustrate_entry(stem.with_suffix(".json"), model=model)
    if encounters is not None:
        return
    if stop_day in recorded_days:
        print(f"Stopping at day {stop_day} because ENDING_DAY={ending_day}.", flush=True)
    else:
        print(f"Stopped: no recorded entries for day {stop_day}.", flush=True)
    return stop_day


def regenerate_page(events, path, *, model):
    """Rebuild one page on its original timeline, without running book or memory generation."""
    original_bytes = path.read_bytes()
    original = json.loads(original_bytes)
    day = original["day"]
    game = path.parent.parent.name
    if original.get("game_id") != game or type(day) is not int or path.name != f"day{day:03d}.json":
        raise ValueError("Diary entry does not match the selected game and day")
    checkpoints = {}
    source = original.get("session_id") or path.parent.name
    _, timeline = game_timeline(events, game, source, checkpoints=checkpoints)
    memory_path = path.parent / "story_memory.json"
    record = next((r for r in load_memory(memory_path) if r["day"] == day
                   and r["playthrough_id"] == game and r["session_id"] == source), None)
    if record and record.get("source_end_sequence"):
        timeline = timeline[:record["source_end_sequence"]]
    if record and "story_bits" not in original:
        original["story_bits"] = record["story_bits"]
    if original.get("encounter"):
        original["encounter"] = restore_raid_start(timeline, original["encounter"])

    # Stage the new logs and prose so a failed cleanup or malformed response leaves the page intact.
    with tempfile.TemporaryDirectory(dir=path.parent) as temp:
        stem = Path(temp) / path.stem
        draft = draft_day(timeline, day, stem, memory_path, model, checkpoints, original,
                          encounter=original.get("encounter"))
        if draft is None:
            raise ValueError("No recorded events for this diary page")
        session, story = draft
        if path.read_bytes() != original_bytes:
            raise ValueError("Diary page changed during regeneration")
        updated = {**original, "chronicle": story["chronicle"]}
        if session["narrator_name"] or not session["narrator_id"]:
            updated["narrator_name"] = session["narrator_name"]
        if session["pawns"] or "pawns" in original:
            updated["pawns"] = session["pawns"]
        write_json(stem.with_suffix(".json"), updated)
        transcript(stem, ".txt", writing=True).write_text(story["chronicle"] + "\n", encoding="utf-8")
        for suffix in (".events.raw.txt", ".events.cleaned.txt", ".prompt.txt", ".response.txt", ".txt"):
            transcript(stem, suffix).replace(transcript(path, suffix, writing=True))
        stem.with_suffix(".json").replace(path)


def main():
    global GAME_ID, CONTEXT_TOKENS, OUTPUT_TOKENS, FORCE_GENERATE_NEW, GENERATE_SCRIBBLES
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--settings', type=Path, help='Settings JSON saved by the dashboard')
    parser.add_argument('--model', help='Ollama model (defaults to the saved selection)')
    parser.add_argument('--regenerate', nargs=2, metavar=('TIMELINE', 'DAY'))
    parser.add_argument('--progress-file', type=Path, help='Report the active day to the dashboard')
    parser.add_argument('--beginning-day', type=int, default=BEGINNING_DAY)
    args = parser.parse_args()
    ending_day = ENDING_DAY
    mode, ids = "daily", None
    model = args.model
    if args.settings:
        if not args.settings.is_file():
            parser.error('Settings file does not exist')
        raw = json.loads(args.settings.read_text(encoding="utf-8"))
        ids = raw.pop("encounter_ids", None)
        settings = validate_settings(raw, require_model=False)
        mode = settings["mode"]
        GAME_ID = settings['game_id']
        if model is None:
            model = settings['model']
        CONTEXT_TOKENS = settings['context_tokens']
        OUTPUT_TOKENS = settings['output_tokens']
        FORCE_GENERATE_NEW = settings['force_generate_new']
        GENERATE_SCRIBBLES = settings['generate_scribbles']
        args.beginning_day = settings['beginning_day']
        ending_day = settings['ending_day']
    try:
        model = selected_model(model)
    except ValueError as error:
        parser.error(str(error))
    if args.regenerate:
        mode = "combat" if args.regenerate[0].startswith("combat-") else "daily"
    progress.start(args.progress_file, mode)
    if not DATABASE.is_file():
        raise FileNotFoundError(f"Receiver database not found: {DATABASE}")
    # Snapshot the available records once; this script does not wait for live gameplay.
    with sqlite3.connect(DATABASE.resolve().as_uri() + "?mode=ro", uri=True) as db:
        events = [json.loads(row[0]) for row in db.execute(
            "SELECT payload FROM events WHERE playthrough_id=? ORDER BY rowid", (GAME_ID,))]
    if args.regenerate:
        folder, day = args.regenerate
        path = regeneration_target(OUTPUT_DIRECTORY, GAME_ID, folder, int(day))
        progress.page(int(day), int(day))
        regenerate_page(events, path, model=model)
        return
    checkpoints = {}
    session_id, timeline = game_timeline(events, GAME_ID, checkpoints=checkpoints)
    root = OUTPUT_DIRECTORY / GAME_ID
    prefix = "combat-" if mode == "combat" else ""
    encounters = None
    if mode == "combat":
        progress.stage("Finding battles")
        encounters = {f["number"]: f for f in detect(timeline)
                      if args.beginning_day <= f["day"] <= (ending_day or float("inf"))
                      and (ids is None or f["id"] in ids)}
        if ids is not None and set(ids) != {f["id"] for f in encounters.values()}:
            raise ValueError("The save changed. Refresh the encounter list before generating.")
        if not encounters:
            raise ValueError("No completed battles in the selected range.")
    output = root / (prefix + session_id) if FORCE_GENERATE_NEW else continue_diary(root, checkpoints, prefix)
    print(f"Game {GAME_ID}, timeline {session_id}. Output: {output}", flush=True)
    book = ensure_book(timeline, output)
    #generate_prologue(book, output, model=model, url=OLLAMA_URL,
    #                  context_tokens=CONTEXT_TOKENS, output_tokens=OUTPUT_TOKENS)
    generate_days(timeline, output, args.beginning_day, ending_day, model=model,
                  report_progress=progress.page, checkpoints=checkpoints, encounters=encounters)


if __name__ == "__main__":
    main()
