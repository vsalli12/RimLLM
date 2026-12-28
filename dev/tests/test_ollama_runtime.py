import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from ollama_runtime import inference_options, report_speed
from generation_progress import GenerationProgress
from RAG_main import clean_event_log


class OllamaRuntimeTests(unittest.TestCase):
    def test_dashboard_reports_only_completed_output_and_retains_writing_speed(self):
        tracker = GenerationProgress()
        with tempfile.TemporaryDirectory() as folder, patch("ollama_runtime.progress", tracker):
            path = Path(folder) / "progress.json"
            tracker.start(path, "combat")
            tracker.page(2, 5)
            tracker.stage("Cleaning events")
            report_speed({"prompt_eval_count": 200, "prompt_eval_duration": 1000000000})
            self.assertNotIn("last_output", json.loads(path.read_text()))
            report_speed({"eval_count": 125, "eval_duration": 2000000000})
            tracker.stage("Writing entry")
            value = json.loads(path.read_text())
            self.assertEqual(value["stage"], "Writing entry")
            self.assertEqual(value["last_output"]["stage"], "Cleaning events")
            self.assertEqual(value["last_output"]["tokens_per_second"], 62.5)
            report_speed({"eval_count": 600, "eval_duration": 20000000000})
            tracker.stage("Writing image prompt")
            report_speed({"eval_count": 50, "eval_duration": 1000000000})
            value = json.loads(path.read_text())
            self.assertEqual(value["writing"]["tokens"], 600)
            self.assertEqual(value["writing"]["tokens_per_second"], 30)
            self.assertEqual(value["last_output"]["tokens"], 50)

    def test_local_settings_only_apply_to_matching_model(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "layers.json"
            with patch("ollama_runtime.GPU_LAYERS_PATH", path):
                self.assertEqual(inference_options("a"), {"num_ctx": 16384})
                path.write_text('{"a": 48}')
                self.assertEqual(inference_options("a", 8192, 1024),
                                 {"num_gpu": 48, "num_ctx": 8192, "num_predict": 1024})
                self.assertNotIn("num_gpu", inference_options("b"))
                path.write_text('{"a": false}')
                with self.assertRaises(ValueError):
                    inference_options("a")

    @patch("RAG_main.requests.post")
    def test_cleanup_respects_context(self, post):
        post.return_value.json.return_value = {"message": {"content": "Snow fell."}}
        clean_event_log("Snow", model="test", context_tokens=12288)
        self.assertEqual(post.call_args.kwargs["json"]["options"]["num_ctx"], 12288)

    @patch("sys.stdout", new_callable=io.StringIO)
    def test_speed_separates_prompt_and_generation(self, output):
        report_speed({"eval_duration": 0, "eval_count": 1})
        self.assertEqual(output.getvalue(), "")
        report_speed({"prompt_eval_count": 200, "prompt_eval_duration": 1000000000,
                      "eval_count": 20, "eval_duration": 2000000000})
        self.assertIn("200.0 tok/s", output.getvalue())
        self.assertIn("10.0 tok/s", output.getvalue())
