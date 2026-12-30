# RimLLM

RimLLM is a RimWorld 1.6 and 1.7 mod and local companion app that records colony events and turns them into a narrator-led diary using a local language model. The goal is to retain mementos of RimWorld saves, a feature that more or less is missing from the game.

The diary teller is aware of the colony history, day's events and social, health and mood records. The diary teller is fleshed out to help personalize the story. 

The LLM and the optional image generati on runs locally. A GPU is needed with optimally 16GB VRAM. 

## Requirements

- RimWorld 1.6 or 1.7 and the [Harmony](https://steamcommunity.com/sharedfiles/filedetails/?id=2009463077) mod for that version
- Python 3.10 or newer and the packages in `requirements.txt`
- [Ollama](https://ollama.com/) with a chat model for diary generation
  * [gemma3:12b](https://ollama.com/library/gemma3) runs well at 8GB
  * [deepseek-v4.1-flash-1017:27b](https://ollama.com/eriktonon/deepseek-v4.1-flash-1017) produces very good results, but is ~17GB
- ComfyUI is optional and only needed for diary illustrations
- VoiceStudio with OmniVoice is optional for spoken diary entries

The Ollama models must be loaded onto RAM/VRAM to operate. Optimally it should fit entirely on VRAM. 

## Installation

1. Clone or download this repository into RimWorld's `Mods` folder. Prebuilt assemblies are included under `1.6/Assemblies` and `1.7/Assemblies`. For an existing installation, remove the old `Assemblies/RimLLM.dll` at the root of the mod folder.
2. Install the Python packages with `python -m pip install -r requirements.txt`.
3. Enable Harmony and RimLLM in RimWorld, with Harmony above RimLLM in the mod list.

## Use

1. Start dev/main.py. This will start the local server to which RimWorld sends event data, and a dashboard.
2. Load a colony with RimLLM mod enabled. Ingame, a notification will be displayed if the local server seems to be offline.
3. RimLLM assigns a diary teller automatically. To change it, select a free colonist, open **Social** and click **Make diary teller**. Existing saves keep their diary holder when eligible and retire the old item.
4. Choose an installed Ollama model under **Diary model**, then click **Generate** in the dashboard. Each run uses that model for all new text, including event cleanup, narrator backstories, and prompts for optional illustrations.

The last teller assigned during a day or battle narrates the entire entry. Death or kidnapping triggers succession and a message in the upper left. Downed colonists and caravan members keep their assignment. If nobody is available, the entry uses neutral third-person prose. For older recordings, the generator can choose a surviving colonist when the recorded writer died or was kidnapped.

Leave **Overwrite existing entries in this mode** unchecked to continue a diary after reloading a save. You can leave the start day at 1. Completed days stay unchanged even if you recorded more events later that day. If you load an earlier save, the generator keeps the original diary and carries only entries covered by that save into the new timeline.

### Combat Diary

Completed encounters qualify with a recorded human death or a confirmed kidnapping. Colonists, visitors and enemies all count, including participants who die during the aftermath. Kidnappings require a game notification confirming who was taken. An attempted kidnapping, downing, animal death or unrelated death elsewhere on the map does not qualify.

Choose **Combat Diary**, set the game and day range, then click **Find encounters**. Review the times and triggers, uncheck any fights you want to skip, and click **Save & generate**. The range filters by the day combat began. A battle can span several days, and one day can contain several battles. Battle numbers follow the full save history, so a selection can have gaps. Open **Diary** and choose the book marked **Combat Diary**. It shares the narrator's personality with the daily book and keeps its own story memory.

The detector follows the latest save and its ancestors. It looks for raid notices and active fighting, including fights between visitors and hostiles. It ignores dormant threats, routine hunting and wildlife predation. A hunt that triggers animal revenge can become a battle. The entry can include up to three hours of relevant preparation and three hours of aftermath after the threat or related fire subsides.

The recorder cannot always establish when an enemy left. Review entries marked **Estimated ending**. With no clear ending, the detector waits for six quiet game hours (24 for raids and manhunter packs) before estimating from the last activity. Ongoing fights are omitted until the aftermath is complete unless all known colonists die. Scan again after recording more gameplay. Battles without a recorded teller use neutral narration. Detection relies on recorded hostility and English notification labels, so some fights can be missed.

To rewrite one entry, open **Diary** in the dashboard, select a day and click **Regenerate**. The saved model runs event cleanup again and rewrites the prose using the original title and story bits. The reader refreshes when the rewrite finishes. Other days and story memory stay unchanged. This works independently of the overwrite checkbox and does not run illustration generation. An illustration based on the old text stays on disk but the reader hides it when the text changes.

To rebuild after changing the C# source, install the .NET 10 SDK and run `dotnet build --configuration Release`. The project detects the installed RimWorld version and writes to its assembly folder. Set `RimWorldDir` or `HarmonyDll` if those installations are outside their default Steam locations.

## Diary narration

Start VoiceStudio and wait for its local API to load. Open **Diary**, click **Refresh** to pick up saved voice profiles, then choose a voice and click **Narrate**. The reader remembers the voice for each diary in this browser. Playback starts when the recording is ready. If your browser blocks autoplay, press Play. Use **Save WAV** to download a copy.

RimLLM sends only the page prose to the local speech engine, in English. It saves the WAV beside the entry in `dev/chronicles`. Selecting **Narrate** again with the same voice and text reuses the recording even if VoiceStudio is closed. Changing the voice or rewriting the prose creates a separate file on the next narration. Old recordings remain on disk.

The default VoiceStudio address is `http://127.0.0.1:3900`. If you customized it, set `OMNIVOICE_PORT` and, if required, `OMNIVOICE_API_KEY` before starting RimLLM.

To free GPU memory before a new recording, the dashboard asks Ollama to unload the last model used for diary generation in this server session. This can add a model reload to your next diary run. New speech and diary generation run one at a time. Cached recordings can play during generation.

## Inspect a generated prompt

Open `dev/chronicles/<game>/<timeline>/prompts/`. A timeline starting with `combat-` numbers entries by battle. For example, `day008.prompt.txt` contains the final system and user messages for battle 8. The same filename prefix connects the stages of generation.

| File in the book | Contents |
| --- | --- |
| `events/day008.raw_event_log.txt` | Recorded event JSON, one record per line |
| `events/day008.events.raw.txt` | Selected events before model cleanup |
| `events/day008.events.cleaned.txt` | Cleanup model output |
| `prompts/day008.prompt.txt` | Writing prompt with memory and glossary context |
| `responses/day008.response.txt` | Model reply before parsing |
| `prose/day008.txt` | Published diary text |

Page JSON, book metadata, story memory, images and audio stay at the book root. Prologues use the same text folders. Standalone previews from `python dev/prompt_constructor.py --day 1` go in `dev/previews/` and precede event cleanup and glossary enrichment.

For older books, run `python dev/chronicle_files.py` from the repository root to preview the move. Add `--apply` to organize the files while generation is idle. Existing destinations are skipped and reported.

## Diary wording and event filters

Edit [dev/narrative_rules.py](dev/narrative_rules.py) to change what reaches the diary. The Python generator applies these rules before event cleanup. They leave SQLite records, raw event logs and previously written entries intact. The next generation run picks up edits without rebuilding the mod.

| What you want to change | Where to edit |
| --- | --- |
| Hide a whole notification | Add an exact title to `SKIPPED_LETTER_LABELS` or a specific letter type to `SKIPPED_LETTER_TYPES`. Avoid broad types like `NeutralEvent`, which also covers visitors. |
| Match reminders with changing names | Add a case-insensitive regular expression to `SKIP_TITLE_PATTERNS` or `SKIP_BODY_PATTERNS`. |
| Keep the event and remove an instruction | Add a sentence pattern to `REMOVE_FROM_LETTERS`. |
| Hide routine activity | Add the internal name to `SKIPPED_JOBS`, `SKIPPED_INTERACTIONS`, `BACKGROUND_THOUGHTS` or `TRANSIENT_CONDITIONS`. |
| Translate a job | Add an action and target connector to `JOB_DESCRIPTIONS`. For example, `"SocialFight": ("fighting", "with")` produces “started fighting with Sam”. |
| Translate a structured identifier | Add an exact mapping to `TRANSLATIONS`. A descriptive display label takes precedence so details like injury severity survive. |

Run `python dev/narrative_rules.py` from the repository root to list suppressed notifications, jobs skipped by default and unfamiliar job names. Add `--letters` to review retained notifications. The preview reads all recorded sessions without contacting Ollama. Job counts precede contextual exceptions such as repositioning after an ordered attack.

## Local inference speed

The generator prints prompt processing and generation speeds separately in tokens per second. If GPU memory is nearly full and generation slows down, try putting fewer layers on the GPU. The optional local file `dev/ollama_gpu_layers.json` maps exact model names to Ollama's `num_gpu` setting. For example, this configuration worked well on one 16 GB RTX 5060 Ti with a 16,384-token context.

```json
{
  "eriktonon/deepseek-v4.1-flash-1017:27b": 48
}
```

Compare speeds with the same prompt and other GPU applications running as usual. Remove a model's entry to restore automatic placement. Git ignores this machine-specific file.
