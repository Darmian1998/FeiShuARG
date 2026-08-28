import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from src.application.deployment import (
    build_clue_image_prompt,
    build_scene_image_prompt,
)
from src.application.resource_compiler import GamePlanResourceCompiler
from tests.test_deployment import ROOT, free_world_plan


class ConcurrentImageProvider:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._release = threading.Event()
        self.active = 0
        self.max_active = 0
        self.calls = []
        self.images = []

    def generate(self, prompt, *, purpose):
        with self._lock:
            self.active += 1
            self.max_active = max(self.max_active, self.active)
            self.calls.append(purpose)
            if self.active >= 2:
                self._release.set()
        if not self._release.wait(timeout=1):
            raise RuntimeError("资源任务没有并行启动")
        image = SimpleNamespace(
            path=ROOT / "assets" / "images" / "free-world-threshold-v1.png",
            model="seedream-test",
            output_tokens=1,
            total_tokens=1,
            cleanup=Mock(),
        )
        self.images.append(image)
        with self._lock:
            self.active -= 1
        return image


class ResourceCompilerTests(unittest.TestCase):
    def test_all_gameplan_images_are_compiled_concurrently(self) -> None:
        plan = free_world_plan()
        provider = ConcurrentImageProvider()
        store = Mock()
        settings = SimpleNamespace(
            image_enabled=True,
            ark_image_generation_enabled=False,
            mimo_tts_enabled=False,
            resource_compile_max_workers=4,
        )
        compiler = GamePlanResourceCompiler(
            settings,
            store,
            image_provider=provider,
        )

        bundle = compiler.compile(
            plan,
            owner_open_id="ou_owner",
            scene_prompt_builder=build_scene_image_prompt,
            clue_prompt_builder=build_clue_image_prompt,
        )

        self.assertGreaterEqual(provider.max_active, 2)
        self.assertEqual(set(bundle.scene_images), {item.id for item in plan.locations})
        self.assertEqual(set(bundle.clue_images), {item.id for item in plan.clues})
        self.assertEqual(
            len(provider.calls),
            len(plan.locations) + len(plan.clues),
        )
        self.assertEqual(store.record_llm_usage.call_count, len(provider.calls))
        bundle.cleanup()
        for image in provider.images:
            image.cleanup.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
