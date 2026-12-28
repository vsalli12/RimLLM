"""Local Ollama resource settings shared by all text generation passes."""
import json
from pathlib import Path

from diary_settings import DEFAULTS
from generation_progress import progress

GPU_LAYERS_PATH = Path(__file__).with_name("ollama_gpu_layers.json")


def inference_options(model, context_tokens=None, output_tokens=None):
    options = {"num_ctx": context_tokens or DEFAULTS["context_tokens"]}
    if output_tokens is not None:
        options["num_predict"] = output_tokens
    # GPU memory depends on the machine and model. Keep automatic placement
    # for every model without a local override.
    if GPU_LAYERS_PATH.exists():
        overrides = json.loads(GPU_LAYERS_PATH.read_text(encoding="utf-8"))
        if not isinstance(overrides, dict):
            raise ValueError(f"{GPU_LAYERS_PATH} must map model names to GPU layer counts")
        if model in overrides:
            layers = overrides[model]
            if type(layers) is not int or layers < 0:
                raise ValueError(f"Invalid GPU layer count for {model} in {GPU_LAYERS_PATH}")
            options["num_gpu"] = layers
    return options


def report_speed(payload):
    """Ollama reports durations in nanoseconds, separately for input and output."""
    if not isinstance(payload, dict):
        return
    parts = []
    for label, key in (("prompt", "prompt_eval"), ("generation", "eval")):
        duration = payload.get(key + "_duration")
        count = payload.get(key + "_count")
        if type(count) is int and count > 0 and isinstance(duration, (int, float)) and duration > 0:
            speed = count * 1e9 / duration
            parts.append(f"{label} {count} tokens at {speed:.1f} tok/s")
            if key == "eval":
                progress.output(count, speed)
    if parts:
        print("Ollama " + ", ".join(parts), flush=True)
