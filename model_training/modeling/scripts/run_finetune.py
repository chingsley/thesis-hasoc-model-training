from __future__ import annotations

import argparse
from pathlib import Path

from modeling.trainer import run_cross_lingual_train_eval, train_from_config
from modeling.runtime_mode import resolve_config_path


def seed_value(text: str) -> int:
    """argparse type for --seed: a non-negative integer."""
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError("--seed must be an integer, got {0!r}".format(text))
    if value < 0:
        raise argparse.ArgumentTypeError("--seed must be >= 0, got {0}".format(value))
    return value


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run config-driven fine-tuning for Phase 2.")
    parser.add_argument("--config", required=True, type=Path)
    parser.add_argument(
        "--lang",
        choices=["igbo", "yoruba", "joint_igbo_yoruba"],
        help="Override the config's language field for single-language fine-tuning.",
    )
    parser.add_argument("--train-lang", choices=["igbo", "yoruba"])
    parser.add_argument("--test-lang", choices=["igbo", "yoruba"])
    parser.add_argument(
        "--seed",
        type=seed_value,
        help="Override the config's seed (for repeated runs). Recorded in metrics.json as config.seed.",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--smoke",
        action="store_true",
        help="Use <stem>_smoke.yaml next to the given config when present (ignores SMOKE_TEST=False).",
    )
    mode.add_argument(
        "--full",
        action="store_true",
        help="Use the given config path as-is (ignores SMOKE_TEST=True and MODELING_SMOKE).",
    )
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.smoke:
        config_path = resolve_config_path(args.config, smoke=True)
    elif args.full:
        config_path = resolve_config_path(args.config, smoke=False)
    else:
        config_path = resolve_config_path(args.config, smoke=None)
    if args.train_lang and args.test_lang:
        if args.lang:
            parser.error("--lang is not compatible with --train-lang/--test-lang")
        run_cross_lingual_train_eval(config_path, args.train_lang, args.test_lang, seed_override=args.seed)
        return
    if args.train_lang or args.test_lang:
        parser.error("--train-lang and --test-lang must be provided together")
    train_from_config(config_path=config_path, language_override=args.lang, seed_override=args.seed)


if __name__ == "__main__":
    main()
