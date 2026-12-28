"""One dashboard generation job runs in its own sequential worker process."""
import json


class GenerationProgress:
    def __init__(self):
        self.path = None
        self.state = {}

    def start(self, path, mode):
        self.path = path
        self.state = {"mode": mode}
        self.stage("Reading records")

    def page(self, day, last_day):
        self.state.update(day=day, last_day=last_day)
        self.stage("Preparing entry")

    def stage(self, name):
        self.state["stage"] = name
        self.publish()

    def output(self, count, speed):
        if not self.path:
            return
        result = {"stage": self.state["stage"], "day": self.state.get("day"),
                  "tokens": count, "tokens_per_second": round(speed, 1)}
        self.state["last_output"] = result
        if result["stage"] == "Writing entry":
            self.state["writing"] = result
        self.publish()

    def publish(self):
        if not self.path:
            return
        temporary = self.path.with_suffix(".tmp")
        try:
            temporary.write_text(json.dumps(self.state), encoding="utf-8")
            temporary.replace(self.path)
        except OSError as error:
            print(f"Could not update dashboard progress: {error}", flush=True)


progress = GenerationProgress()
