from __future__ import annotations

import argparse
import json
import os
import tempfile
from pathlib import Path

from .app import CoolantApplication
from .http_api import serve
from .invariant_probe import InvariantProbe


def _print(payload: object) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True))


def _database_argument(value: str, temporary: str | None) -> str:
    if value:
        return value
    if temporary is None:
        raise RuntimeError("temporary database was not initialized")
    return str(Path(temporary) / "coolant.sqlite3")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m coolantproof")
    subparsers = parser.add_subparsers(dest="command", required=True)
    demo = subparsers.add_parser("demo", help="run one scoped capacity delivery")
    demo.add_argument("--db", default="", help="SQLite path; default is temporary")
    demo.add_argument("--strategy", choices=("wait", "scoped"), default="scoped")
    bench = subparsers.add_parser("bench", help="run the linear processing baseline")
    bench.add_argument("--items", type=int, default=2000)
    fuzz = subparsers.add_parser("fuzz", help="replay shuffled and chunked evidence")
    fuzz.add_argument("--iterations", type=int, default=40)
    server = subparsers.add_parser("serve", help="start the HTTP interface")
    server.add_argument("--db", default="var/coolant.sqlite3")
    server.add_argument("--host", default="127.0.0.1")
    server.add_argument("--port", type=int, default=int(os.environ.get("COOLANT_PORT", "24390")))
    diagnose = subparsers.add_parser("diagnose", help="inspect a JSON reading array")
    diagnose.add_argument("--input", required=True)
    diagnose.add_argument("--row-id", default="row-r7")
    diagnose.add_argument("--generation", default="preview")
    diagnose.add_argument("--strategy", choices=("wait", "scoped"), default="scoped")
    verify = subparsers.add_parser(
        "verify", help="run the public acceptance checks for results A and B"
    )
    verify.add_argument(
        "--db",
        default="",
        help="fresh SQLite path for the result B run; default is temporary",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "bench":
        _print(InvariantProbe().bench(args.items))
        return 0
    if args.command == "fuzz":
        result = InvariantProbe().fuzz(args.iterations)
        _print(result.as_dict())
        return 0 if result.passed else 1
    if args.command == "diagnose":
        rows = json.loads(Path(args.input).read_text(encoding="utf-8"))
        _print(InvariantProbe().compare(args.strategy) if not isinstance(rows, list) else {
            "input_rows": len(rows),
            "result": CoolantApplication(":memory:").analyze(
                rows, args.row_id, args.generation, args.strategy
            )[0].as_dict(),
        })
        return 0
    if args.command == "serve":
        with CoolantApplication(args.db) as application:
            serve(application, args.host, args.port)
        return 0
    if args.command == "verify":
        from .acceptance import run_acceptance

        result = run_acceptance(args.db or None)
        _print(result)
        return 0 if result["passed"] else 1
    with tempfile.TemporaryDirectory(prefix="coolantproof-") as directory:
        database = _database_argument(args.db, directory)
        with CoolantApplication(database) as application:
            _print(application.demo(args.strategy))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
