"""
Primary / fallback Whisper models (services/whisper_models.py), with fake models: no download,
no audio. Run from ai_service/:

    python -m unittest discover -s tests -v
"""

import threading
import time
import unittest
import weakref
from unittest import mock

from services import whisper_models as wm


class FakeModel:
    """Stands in for faster_whisper.WhisperModel: transcribe returns a lazy generator."""
    built = []

    def __init__(self, name, fail_with=None, fail_on_iterate=False):
        self.name, self.fail_with, self.fail_on_iterate = name, fail_with, fail_on_iterate
        FakeModel.built.append(name)

    def fresh_error(self):
        # A new exception each time, as a real model raises (a stored one would keep a
        # traceback pointing back at this model and keep it alive).
        return type(self.fail_with)(*self.fail_with.args)

    def transcribe(self, audio, task="transcribe", **kw):
        if self.fail_with and not self.fail_on_iterate:
            raise self.fresh_error()

        def segments():
            if self.fail_with:
                raise self.fresh_error()   # like CTranslate2: the error comes while decoding
            yield f"{self.name}:{task}"
        return segments(), {"model": self.name}


def transcribe(model, task="transcribe"):
    segments, info = model.transcribe(b"audio", task=task)
    return list(segments), info


class FallbackTests(unittest.TestCase):
    def setUp(self):
        FakeModel.built = []
        self.patches = [mock.patch.object(wm, "PRIMARY", "large-v3-turbo"), mock.patch.object(wm, "FALLBACK", "small")]
        for p in self.patches:
            p.start()
        self.manager = wm._Manager()

    def tearDown(self):
        for p in self.patches:
            p.stop()

    def build_with(self, behaviour):
        """behaviour: {name: exception at load | ("runtime", exception) | None}"""
        def build(name):
            b = behaviour.get(name)
            if isinstance(b, BaseException):
                raise b
            if isinstance(b, tuple):
                return FakeModel(name, fail_with=b[1], fail_on_iterate=True)
            return FakeModel(name)
        return mock.patch.object(wm, "_build", side_effect=build)

    def test_primary_model_is_loaded_and_used(self):
        with self.build_with({}):
            self.manager.begin_recording()
            segs, _ = self.manager.run(transcribe)
        self.assertEqual(segs, ["large-v3-turbo:transcribe"])
        self.assertEqual(self.manager.status_info()["active_model"], "large-v3-turbo")
        self.assertEqual(self.manager.status, "ready")
        self.assertEqual(self.manager.used_models(), ["large-v3-turbo"])
        self.assertEqual(FakeModel.built, ["large-v3-turbo"], "only the primary model is loaded")

    def test_startup_falls_back_when_the_primary_cannot_load(self):
        with self.build_with({"large-v3-turbo": OSError("download failed: no internet")}):
            self.manager.load()
            segs, _ = self.manager.run(transcribe)
        info = self.manager.status_info()
        self.assertEqual(info["active_model"], "small")
        self.assertTrue(info["fallback_active"])
        self.assertIn("download failed", info["fallback_reason"])
        self.assertEqual(segs, ["small:transcribe"])

    def test_startup_fails_loudly_when_both_models_fail(self):
        with self.build_with({"large-v3-turbo": OSError("no files"), "small": MemoryError()}):
            with self.assertRaises(wm.WhisperUnavailable):
                self.manager.load()
        self.assertEqual(self.manager.status, "failed")
        self.assertIsNone(self.manager.active)

    def test_runtime_error_retries_the_same_audio_with_the_fallback(self):
        with self.build_with({"large-v3-turbo": ("runtime", RuntimeError("CTranslate2 error"))}):
            self.manager.begin_recording()
            self.manager.load()
            primary = weakref.ref(self.manager._model)
            segs, info = self.manager.run(transcribe)
        self.assertEqual(segs, ["small:transcribe"])
        self.assertEqual(info["model"], "small")
        self.assertEqual(self.manager.active, "small")
        self.assertIn("failed during transcription", self.manager.fallback_reason)
        self.assertIsNone(primary(), "the failed primary model was released")
        self.assertEqual(self.manager.used_models(), ["small"])
        # Later recordings use the fallback without trying the primary again.
        with self.build_with({}):
            self.assertEqual(self.manager.run(transcribe)[0], ["small:transcribe"])
        self.assertEqual(FakeModel.built, ["large-v3-turbo", "small"])

    def test_input_errors_do_not_switch_models(self):
        with self.build_with({"large-v3-turbo": ("runtime", ValueError("'xx' is not a valid language code"))}):
            self.manager.load()
            with self.assertRaises(ValueError):
                self.manager.run(transcribe)
        self.assertEqual(self.manager.active, "large-v3-turbo")
        self.assertEqual(self.manager.status, "ready")
        self.assertEqual(FakeModel.built, ["large-v3-turbo"])

    def test_error_is_raised_when_the_fallback_also_fails(self):
        with self.build_with({"large-v3-turbo": ("runtime", RuntimeError("boom")), "small": ("runtime", RuntimeError("boom too"))}):
            self.manager.load()
            with self.assertRaises(RuntimeError):
                self.manager.run(transcribe)

    def test_no_fallback_configured_raises_the_original_error(self):
        with mock.patch.object(wm, "FALLBACK", None), self.build_with({"large-v3-turbo": ("runtime", RuntimeError("boom"))}):
            self.manager.load()
            with self.assertRaises(RuntimeError):
                self.manager.run(transcribe)
        with mock.patch.object(wm, "FALLBACK", None), self.build_with({"large-v3-turbo": OSError("no files")}):
            with self.assertRaises(wm.WhisperUnavailable):
                wm._Manager().load()

    def test_translation_on_turbo_uses_a_temporary_fallback_model(self):
        with self.build_with({}):
            self.manager.load()
            self.manager.begin_recording()
            segs, _ = self.manager.run_task("translate", lambda m: transcribe(m, "translate"))
            plain, _ = self.manager.run_task("transcribe", transcribe)
        self.assertEqual(segs, ["small:translate"])
        self.assertEqual(plain, ["large-v3-turbo:transcribe"])
        self.assertEqual(self.manager.active, "large-v3-turbo", "the primary model stays active")
        self.assertEqual(self.manager.used_models(), ["small (translation)", "large-v3-turbo"])

    def test_translation_uses_the_active_model_when_it_can_translate(self):
        with mock.patch.object(wm, "PRIMARY", "medium"), self.build_with({}):
            self.manager.load()
            segs, _ = self.manager.run_task("translate", lambda m: transcribe(m, "translate"))
        self.assertEqual(segs, ["medium:translate"])
        self.assertEqual(FakeModel.built, ["medium"])

    def test_concurrent_failures_load_the_fallback_only_once(self):
        gate = threading.Barrier(8)

        def build(name):
            time.sleep(0.05)  # a slow load, so threads overlap
            if name == "large-v3-turbo":
                return FakeModel(name, fail_with=RuntimeError("boom"), fail_on_iterate=True)
            return FakeModel(name)

        results, errors = [], []

        def work():
            try:
                gate.wait()
                results.append(self.manager.run(transcribe)[0])
            except Exception as e:  # noqa: BLE001
                errors.append(e)

        with mock.patch.object(wm, "_build", side_effect=build):
            threads = [threading.Thread(target=work) for _ in range(8)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
        self.assertEqual(errors, [])
        self.assertEqual(results, [["small:transcribe"]] * 8)
        self.assertEqual(FakeModel.built.count("large-v3-turbo"), 1)
        self.assertEqual(FakeModel.built.count("small"), 1, "the fallback model was loaded once")

    def test_settings(self):
        self.assertTrue(wm.can_translate("small"))
        self.assertFalse(wm.can_translate("large-v3-turbo"))
        info = self.manager.status_info()
        for key in ("primary_model", "fallback_model", "active_model", "status", "fallback_active", "fallback_reason"):
            self.assertIn(key, info)


if __name__ == "__main__":
    unittest.main()
