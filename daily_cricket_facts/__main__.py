"""Daily Cricket CLI."""

import argparse
import json
import sqlite3
import sys
from itertools import chain
from pathlib import Path

from pydantic import ValidationError

from .usage import DEFAULT_MAX_MODEL_CALLS
from .verification import DATA, verify


def print_status(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="daily_cricket_facts")
    commands = parser.add_subparsers(required=True)
    command = commands.add_parser("verify", help="verify the answer coverage of a question")
    source = command.add_mutually_exclusive_group(required=True)
    source.add_argument("--preset")
    source.add_argument("--criteria", type=Path)
    command.add_argument("--output", type=Path)
    command.add_argument("--max-tavily-requests", default=5, type=int)
    command.add_argument("--max-model-calls", default=DEFAULT_MAX_MODEL_CALLS, type=int)
    try:
        args = parser.parse_args(argv)
    except SystemExit as error:
        return 1 if error.code else 0
    if args.max_tavily_requests < 0:
        print("error: --max-tavily-requests must be non-negative", file=sys.stderr)
        return 1
    if args.max_model_calls < 0:
        print("error: --max-model-calls must be non-negative", file=sys.stderr)
        return 1
    try:
        output = args.output.resolve() if args.output else None
        if output:
            project = DATA.parent
            protected_dirs = [
                (project / name).resolve() for name in ("daily_cricket_facts", "tests", "examples", "evaluation")
            ]
            protected = {path.resolve() for path in DATA.iterdir()}
            protected.update((project / name).resolve() for name in (
                ".env", "pyproject.toml", "uv.lock", "AGENTS.md", "README.md", "RETRIEVAL_NOTES.md",
                "TECHNICAL_STATEMENT.md",
            ))
            if args.criteria:
                protected.add(args.criteria.resolve())
            protected_files = chain(protected, *(directory.rglob("*") for directory in protected_dirs))
            if output in protected or any(output.is_relative_to(directory) for directory in protected_dirs) or (
                output.is_file() and any(path.is_file() and output.samefile(path) for path in protected_files)
            ):
                raise ValueError("Output would overwrite a protected project or criteria file")
        criteria = json.loads(args.criteria.read_text(encoding="utf-8-sig")) if args.criteria else None
        if output:
            if output.is_dir():
                raise ValueError("Output path points to a directory")
            output.parent.mkdir(parents=True, exist_ok=True)
        report = verify(
            args.preset, criteria, limit=args.max_tavily_requests,
            max_model_calls=args.max_model_calls, progress=print_status,
        )
        if output:
            print_status("Writing JSON report...")
        output_text = json.dumps(report, ensure_ascii=True, indent=2) + "\n"
        if output:
            output.write_text(output_text, encoding="utf-8")
        else:
            sys.stdout.write(output_text)
    except ValidationError as error:
        for item in error.errors(include_input=False, include_url=False, include_context=False):
            location = ".".join(str(part) for part in item["loc"]) or "criteria"
            print(f"error: {location}: {item['msg']}", file=sys.stderr)
        return 1
    except (ValueError, OSError, sqlite3.Error) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    answers = len(report["answers"])
    gaps = len(report["gaps"])
    answer_label = "answer" if answers == 1 else "answers"
    gap_label = "gap" if gaps == 1 else "gaps"
    print_status(f"Finished with {answers} verified {answer_label} and {gaps} unresolved {gap_label}.")
    return 0 if report["coverage"] == "complete" else 2


if __name__ == "__main__":
    sys.exit(main())
