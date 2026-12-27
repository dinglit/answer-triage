"""Command line entry points for serving, evaluating, and resetting the demo."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import config
from .uqlm_runner import SCORER_NAMES, build_artifact, save_artifact


def _evaluate(args: argparse.Namespace) -> int:
    scorers = [name.strip() for name in args.scorers.split(",") if name.strip()]
    unsupported = [name for name in scorers if name not in SCORER_NAMES]
    if unsupported:
        raise SystemExit(f"Unsupported scorer(s): {', '.join(unsupported)}. Choose from {', '.join(SCORER_NAMES)}.")
    artifact = build_artifact(
        Path(args.dataset),
        model=args.model,
        base_url=args.base_url,
        scorers=scorers,
        num_responses=args.num_responses,
        device=args.device,
        nli_model=args.nli_model,
        accept_budget=args.accept_budget,
        quarantine_budget=args.quarantine_budget,
    )
    save_artifact(artifact, Path(args.output))
    items = artifact["items"]
    dev = [item for item in items if item["split"] == "dev"]
    test = [item for item in items if item["split"] == "test"]
    print(f"Wrote {args.output}")
    print(f"Run: {artifact['run']['id']} | model: {args.model} | elapsed: {artifact['run']['runtime']['elapsed_seconds']}s")
    print(f"Accuracy: dev {sum(i['correct'] for i in dev)}/{len(dev)} | holdout {sum(i['correct'] for i in test)}/{len(test)}")
    print("Default policy (fit on dev, holdout scoring happens in the app):", json.dumps(artifact["default_policy"], ensure_ascii=False))
    return 0


def _serve(args: argparse.Namespace) -> int:
    import uvicorn

    uvicorn.run("app.main:app", host=args.host, port=args.port, reload=args.reload)
    return 0


def _reset(args: argparse.Namespace) -> int:
    path = Path(args.db).expanduser().resolve() if args.db else config.get_db_path()
    if path.exists():
        if not args.yes:
            answer = input(f"Delete local review database {path}? [y/N] ").strip().lower()
            if answer not in {"y", "yes"}:
                print("Cancelled.")
                return 1
        path.unlink()
        print(f"Deleted {path}")
    else:
        print("Database does not exist; nothing to remove.")
    return 0


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(description="AnswerTriage command line tools")
    sub = root.add_subparsers(dest="command", required=True)

    evaluate = sub.add_parser("evaluate", help="Run UQLM with a local Ollama model and write an artifact")
    evaluate.add_argument("--dataset", default=str(config.DEFAULT_DATASET_PATH))
    evaluate.add_argument("--output", default=str(config.DEFAULT_RUN_PATH))
    evaluate.add_argument("--model", default=config.get_ollama_model())
    evaluate.add_argument("--base-url", default=config.get_ollama_base_url())
    evaluate.add_argument("--scorers", default=",".join(SCORER_NAMES))
    evaluate.add_argument("--num-responses", type=int, default=5)
    evaluate.add_argument("--device", default="cpu")
    evaluate.add_argument("--nli-model", default=config.get_nli_model())
    evaluate.add_argument("--accept-budget", type=float, default=0.6)
    evaluate.add_argument("--quarantine-budget", type=float, default=0.1)
    evaluate.set_defaults(func=_evaluate)

    serve = sub.add_parser("serve", help="Launch the local FastAPI workbench")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    serve.add_argument("--reload", action="store_true")
    serve.set_defaults(func=_serve)

    reset = sub.add_parser("reset", help="Delete the local review database (demo reviews)")
    reset.add_argument("--db", default=None)
    reset.add_argument("--yes", action="store_true")
    reset.set_defaults(func=_reset)
    return root


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
