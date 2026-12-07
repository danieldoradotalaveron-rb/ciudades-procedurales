from __future__ import annotations

import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import cv2
import numpy as np

from src.infer.backend import BackendConfig, OpenAICompatibleClient
from src.infer.capabilities import CapabilityRegistry
from src.infer.router import InferenceError, Router
from src.infer.telemetry import Telemetry
from src.infer.vision import ImageError, split_images


class _Vision(BaseHTTPRequestHandler):
    seen: dict = {}
    answer: dict = {"orientation": "portrait", "mostly": "black"}

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        type(self).seen = body
        out = json.dumps({"model": "qwen3.5:4b", "choices": [{"message": {"content": json.dumps(type(self).answer)},
                                                               "finish_reason": "stop"}],
                          "usage": {"prompt_tokens": 900, "completion_tokens": 8}}).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(out))); self.end_headers(); self.wfile.write(out)

    def log_message(self, *a: object) -> None:
        pass


class VisionTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(); self.addCleanup(self._tmp.cleanup)
        self.png = Path(self._tmp.name, "k.png")
        cv2.imwrite(str(self.png), np.zeros((192, 108), np.uint8))  # a black 9:16 silhouette sheet
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _Vision)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close); self.addCleanup(self.server.shutdown)
        self.router = Router(
            registry=CapabilityRegistry(),
            clients={"ollama": OpenAICompatibleClient(BackendConfig(
                "ollama", f"http://127.0.0.1:{self.server.server_address[1]}/v1"))},
            telemetry=Telemetry(Path(self._tmp.name, "c.jsonl")), coordinate=False)

    def test_image_travels_as_an_image_part_not_as_text(self) -> None:
        result = self.router.run("image_probe", {"images": [str(self.png)]})
        self.assertEqual(result.value, {"orientation": "portrait", "mostly": "black"})
        content = _Vision.seen["messages"][1]["content"]
        self.assertEqual([part["type"] for part in content], ["text", "image_url"])
        self.assertTrue(content[1]["image_url"]["url"].startswith("data:image/png;base64,"))
        self.assertNotIn(str(self.png), content[0]["text"])  # the path never reaches the model

    def test_semantic_validator_catches_a_wrong_reading(self) -> None:
        _Vision.answer = {"orientation": "landscape", "mostly": "black"}
        self.addCleanup(lambda: _Vision.answer.update(orientation="portrait"))
        with self.assertRaises(InferenceError):
            self.router.run("image_probe", {"images": [str(self.png)]})

    def test_bad_images_are_rejected_before_dispatch(self) -> None:
        txt = Path(self._tmp.name, "x.png"); txt.write_text("not an image")
        for bad in ({"images": [str(txt)]}, {"images": ["/nonexistent.png"]}):
            with self.assertRaises(InferenceError):
                self.router.run("image_probe", bad)
        with self.assertRaises(ImageError):
            split_images("images", {"images": []})
        self.assertEqual(split_images(None, {"a": 1}), ({"a": 1}, []))


if __name__ == "__main__":
    unittest.main()
