"""Tests for the --seed option of the fine-tuning runner (repeated runs for Chapter 5).

Run from the project root (``model_training/``)::

    python -m unittest discover -s tests

No model is loaded: the training functions are replaced by stand-ins that record
their arguments and stop before any data or transformers code runs.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import unittest
from pathlib import Path
from unittest import mock

from modeling import trainer
from modeling.scripts import run_finetune
from modeling.trainer import TrainingConfig, apply_overrides, load_config

CONFIG = Path(__file__).resolve().parents[1] / "modeling" / "configs" / "afroxlmr_base.yaml"


class _Stop(Exception):
    """Raised by a stand-in to end a call once the arguments have been recorded."""


def make_config(**changes) -> TrainingConfig:
    values = dict(run_name="r", model_name="m", language="igbo", seed=42)
    values.update(changes)
    return TrainingConfig(**values)


class SeedValueTests(unittest.TestCase):
    def test_accepts_non_negative_integers(self):
        self.assertEqual(run_finetune.seed_value("0"), 0)
        self.assertEqual(run_finetune.seed_value("43"), 43)

    def test_rejects_negative_and_non_integers(self):
        for text in ("-1", "abc", "4.5", ""):
            with self.subTest(text=text):
                with self.assertRaises(argparse.ArgumentTypeError):
                    run_finetune.seed_value(text)


class ParserTests(unittest.TestCase):
    def test_seed_defaults_to_none(self):
        args = run_finetune.build_parser().parse_args(["--config", str(CONFIG)])
        self.assertIsNone(args.seed)

    def test_seed_is_parsed_as_int(self):
        args = run_finetune.build_parser().parse_args(["--config", str(CONFIG), "--seed", "44"])
        self.assertEqual(args.seed, 44)

    def test_invalid_seed_is_a_usage_error(self):
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                run_finetune.build_parser().parse_args(["--config", str(CONFIG), "--seed", "-3"])


class MainForwardsSeedTests(unittest.TestCase):
    def test_single_language_run_receives_seed(self):
        with mock.patch.object(run_finetune, "train_from_config") as train, mock.patch.object(
            run_finetune, "resolve_config_path", return_value=CONFIG
        ):
            run_finetune.main(["--config", str(CONFIG), "--full", "--lang", "yoruba", "--seed", "7"])
        train.assert_called_once_with(config_path=CONFIG, language_override="yoruba", seed_override=7)

    def test_without_seed_the_config_seed_is_kept(self):
        with mock.patch.object(run_finetune, "train_from_config") as train, mock.patch.object(
            run_finetune, "resolve_config_path", return_value=CONFIG
        ):
            run_finetune.main(["--config", str(CONFIG), "--full", "--lang", "igbo"])
        train.assert_called_once_with(config_path=CONFIG, language_override="igbo", seed_override=None)

    def test_cross_lingual_run_receives_seed(self):
        with mock.patch.object(run_finetune, "run_cross_lingual_train_eval") as cross, mock.patch.object(
            run_finetune, "resolve_config_path", return_value=CONFIG
        ):
            run_finetune.main(
                ["--config", str(CONFIG), "--full", "--train-lang", "igbo", "--test-lang", "yoruba", "--seed", "45"]
            )
        cross.assert_called_once_with(CONFIG, "igbo", "yoruba", seed_override=45)


class ApplyOverridesTests(unittest.TestCase):
    def test_seed_override_replaces_config_seed(self):
        config = apply_overrides(make_config(), seed_override=43)
        self.assertEqual(config.seed, 43)

    def test_no_override_keeps_yaml_values(self):
        config = apply_overrides(make_config(seed=42, language="igbo"))
        self.assertEqual((config.seed, config.language), (42, "igbo"))

    def test_seed_zero_is_applied(self):
        self.assertEqual(apply_overrides(make_config(), seed_override=0).seed, 0)

    def test_language_and_seed_together(self):
        config = apply_overrides(make_config(), language_override="yoruba", seed_override=9)
        self.assertEqual((config.language, config.seed), ("yoruba", 9))

    def test_rejects_invalid_seeds(self):
        for bad in (True, "43", 4.0, -1):
            with self.subTest(bad=bad):
                with self.assertRaises((TypeError, ValueError)):
                    apply_overrides(make_config(), seed_override=bad)

    def test_yaml_config_loads_with_default_seed(self):
        self.assertEqual(load_config(CONFIG).seed, 42)


class TrainFromConfigSeedTests(unittest.TestCase):
    def test_seed_everything_uses_the_override(self):
        seeds = []

        def stop(*_args, **_kwargs):
            raise _Stop()

        with mock.patch.object(trainer, "_require_transformers", return_value=(None,) * 6), mock.patch.object(
            trainer, "seed_everything", side_effect=seeds.append
        ), mock.patch.object(trainer, "_prepare_frames", side_effect=stop):
            config = make_config(seed=42)
            with self.assertRaises(_Stop):
                trainer.train_from_config(config=config, seed_override=46)
        self.assertEqual(seeds, [46])
        self.assertEqual(config.seed, 46)

    def test_seed_everything_uses_yaml_seed_without_override(self):
        seeds = []
        with mock.patch.object(trainer, "_require_transformers", return_value=(None,) * 6), mock.patch.object(
            trainer, "seed_everything", side_effect=seeds.append
        ), mock.patch.object(trainer, "_prepare_frames", side_effect=_Stop()):
            with self.assertRaises(_Stop):
                trainer.train_from_config(config_path=CONFIG)
        self.assertEqual(seeds, [42])

    def test_cross_lingual_forwards_seed_to_training(self):
        with mock.patch.object(trainer, "train_from_config", side_effect=_Stop()) as train:
            with self.assertRaises(_Stop):
                trainer.run_cross_lingual_train_eval(CONFIG, "yoruba", "igbo", seed_override=47)
        _, kwargs = train.call_args
        self.assertEqual(kwargs["language_override"], "yoruba")
        self.assertEqual(kwargs["seed_override"], 47)


class OptunaSeedTests(unittest.TestCase):
    SPACE = {"learning_rate": [1e-5, 2e-5, 3e-5, 5e-5], "batch": [16, 32], "epochs": [3, 5, 8], "warmup": [0.0, 0.1]}

    def _trials(self, seed):
        import optuna

        optuna.logging.set_verbosity(optuna.logging.WARNING)
        study = trainer.create_optuna_study(optuna, seed)
        chosen = []

        def objective(trial):
            params = tuple(trial.suggest_categorical(name, values) for name, values in self.SPACE.items())
            chosen.append(params)
            return 0.0

        study.optimize(objective, n_trials=8)
        self.assertEqual(study.direction, optuna.study.StudyDirection.MAXIMIZE)
        return chosen

    def test_same_seed_tries_the_same_settings(self):
        self.assertEqual(self._trials(42), self._trials(42))

    def test_different_seeds_try_different_settings(self):
        self.assertNotEqual(self._trials(42), self._trials(43))


if __name__ == "__main__":
    unittest.main()
