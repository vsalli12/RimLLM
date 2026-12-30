"""Curate RimWorld terminology in resumable batches using local Ollama."""
import argparse
import json
from pathlib import Path
import shutil

import requests

ROOT = Path(__file__).resolve().parent
MAX_WORDS = 20

# Exact labels only. "wall" should never suppress "void metal wall".
OMIT_TERMS = {
    "wall", "door", "map", "human", "carrier", "mood", "unhappy", "happy",
    "clear", "rain", "snow", "underground", "outdoors", "attack", "cut",
    "blood loss", "anesthetic", "infection", "flu", "malnutrition", "heart",
    "beer", "milk", "rice", "steel", "wood", "knife", "short bow", "heavy smg",
    "grizzly bear", "chicken", "cow", "horse", "new arrivals", "ambush", "bandit camp",

}
OMIT_TAGS = {
    "ScenarioDef", "ExpansionDef", "TileMutatorDef", "TrainableDef",
    "IdeoPresetDef", "GeneTemplateDef", "TerrainTemplateDef", "MechWorkModeDef",
}

SYSTEM = """Select only terms that a diary writer would misunderstand without RimWorld lore.
For each input key, return a string. Default to an empty string (omit).
Omit ordinary objects, animals, injuries, weapons, weather, moods, jobs and obvious actions.
Omit if the description provides nothing new beyond the term itself. Omit if the description is a generic effect or consequence.
Default to omitting.
Ordinary uses, construction rules, stats and gameplay mechanics never justify inclusion.
Omit ambiguous everyday labels even if the description refers to a particular gene or item.
Omit if the term incompletely matches the description, example: term: "dirt", description: "dirt in eyes" -> OMIT.
Keep distinctive fictional entities, drugs, technologies and effects when their meaning
or consequence is unclear from the name. Use only facts in that term's description.
For kept terms write a short definition, at most 20 words, never longer than the source.
No explanations. Return one JSON object with every input key exactly once.
Example: {"wall":"","beer":"","spike launch":"","entity skip":"Teleport to a target destination."}"""


def omit(term, entry):
    return term.casefold() in OMIT_TERMS or entry["defTag"] in OMIT_TAGS or "{" in term or "stump" in term or "fert." in term or "unfinished" in term


def classify(batch):
    schema = {
        "type": "object",
        "properties": {term: {"type": "string"} for term in batch},
        "required": list(batch),
        "additionalProperties": False,
    }
    inputs = {term: [entry["defTag"], entry["description"]] for term, entry in batch.items()}
    response = requests.post(
        "http://localhost:11434/api/chat",
        json={
            "model": "gemma3:12b",
            "messages": [
                {"role": "system", "content": SYSTEM},
                {"role": "user", "content": json.dumps(inputs, ensure_ascii=False)},
            ],
            "stream": False, "format": schema,
            "options": {"num_ctx": 8192, "temperature": 0},
        },
        timeout=120,
    )
    response.raise_for_status()
    payload = response.json()
    if payload.get("done_reason") == "length":
        raise ValueError("Truncated reply. Retry with a smaller --batch-size.")
    result = json.loads(payload["message"]["content"])
    if (not isinstance(result, dict) or result.keys() != batch.keys()
            or any(not isinstance(value, str) for value in result.values())):
        raise ValueError("Incomplete glossary decisions. Batch left pending.")
    return result


def compact(original, candidate):
    candidate = " ".join(candidate.split())
    if not candidate:
        return ""
    if len(candidate.split()) <= min(MAX_WORDS, len(original.split())) and len(candidate) <= len(original):
        return candidate
    if len(original.split()) <= MAX_WORDS:
        return original
    return None  # Keep for manual review instead of cutting a sentence mid-fact.


def save(path, data):
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def curate(root, batch_size, *, dry_run=False, limit=None):
    source = json.loads((root / "glossary_total.json").read_text(encoding="utf-8"))
    output = root / "glossary_curated.json"
    state_path = root / "glossary_decisions.json"
    backup = root / "glossary_curated.original.json"
    kept = json.loads(output.read_text(encoding="utf-8")) if output.exists() else {}
    state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else {}
    pending = []
    skipped = 0
    for term, entry in source.items():
        if omit(term, entry):
            kept.pop(term, None)
            skipped += 1
        elif term in kept:
            text = compact(entry["description"], kept[term]["description"])
            if text:
                kept[term]["description"] = text
            else:
                pending.append(term)
        elif term not in state:
            pending.append(term)

    print(f"{skipped} filtered locally, {len(pending)} pending, "
          f"{(len(pending) + batch_size - 1) // batch_size} model requests remaining.")
    if dry_run:
        return
    if output.exists() and not backup.exists():
        shutil.copyfile(output, backup)
    save(output, kept)
    pending = pending[:limit]
    for start in range(0, len(pending), batch_size):
        terms = pending[start:start + batch_size]
        batch = {term: source[term] for term in terms}
        results = classify(batch)
        for term, entry in batch.items():
            text = compact(entry["description"], results[term])
            if text:
                kept[term] = {**entry, "description": text}
                state.pop(term, None)
                print(f"KEEP {term}: {text}")
            else:
                kept.pop(term, None)
                state[term] = {"review": results[term]} if text is None else "omit"
                print("REVIEW" if text is None else "OMIT", term)
        save(output, kept)
        save(state_path, state)
        print(f"{start + len(batch)}/{len(pending)} processed, {len(kept)} kept.", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch-size", type=int, default=8)
    parser.add_argument("--limit", type=int, help="Process at most this many pending terms")
    parser.add_argument("--dry-run", action="store_true", help="Count work without writing or calling Ollama")
    args = parser.parse_args()
    if args.batch_size < 1 or (args.limit is not None and args.limit < 1):
        parser.error("Batch size and limit must be positive.")
    curate(ROOT, args.batch_size, dry_run=args.dry_run, limit=args.limit)
