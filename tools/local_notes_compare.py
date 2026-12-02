"""Run the staged local-model notes pipeline against a real Ollama and write the notes plus a timing report.

    python tools/local_notes_compare.py transcript.md workflow.md --base-url http://HOST:11434 \
        --model lfm2.5:8b --num-ctx 8192 --out out/lfm

Writes ``<out>/notes.json`` (the payload the bridge would post), ``<out>/report.json`` and prints a short table.
``--reference notes.json`` (e.g. the Claude notes for the same meeting) adds a per-field count comparison.
The transcript and workflow are the files the bridge downloads (``transcript.md`` / ``workflow.md`` in its temp dir).
Needs ``httpx``; nothing is sent anywhere but the Ollama URL you give.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx  # noqa: E402

from meeting_notes import local_notes  # noqa: E402
from meeting_notes.review_contract import _resource_text  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("transcript", type=Path)
    ap.add_argument("workflow", type=Path)
    ap.add_argument("--base-url", default="http://127.0.0.1:11434")
    ap.add_argument("--model", required=True)
    ap.add_argument("--num-ctx", type=int)
    ap.add_argument("--chunk-chars", type=int)
    ap.add_argument("--timeout", type=float)
    ap.add_argument("--retries", type=int)
    ap.add_argument("--out", type=Path, default=Path("local-notes-out"))
    ap.add_argument("--reference", type=Path, help="notes JSON from another provider, for a field-count comparison")
    ap.add_argument("--debug-dir", type=Path, help="save every model call (messages, raw answer, done_reason) here")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args(argv)

    import logging
    logging.basicConfig(level=logging.INFO if args.verbose else logging.WARNING, format="%(message)s")
    provider = {k: v for k, v in {
        "ollama_num_ctx": args.num_ctx, "ollama_chunk_chars": args.chunk_chars,
        "ollama_timeout": args.timeout, "ollama_retries": args.retries}.items() if v is not None}
    config = local_notes.LocalConfig.from_env(provider)
    transcript = args.transcript.read_text(encoding="utf-8")
    workflow = args.workflow.read_text(encoding="utf-8")
    system = _resource_text("prompt.md")

    report: dict = {}
    started = time.time()

    def progress(stage: str) -> None:
        print(f"  {time.time() - started:7.1f}s  {stage}", flush=True)

    calls = []

    def debug(entry: dict) -> None:
        calls.append(entry)
        if args.debug_dir:
            args.debug_dir.mkdir(parents=True, exist_ok=True)
            name = f"{len(calls):03d}-{entry['stage'].replace(' ', '_').replace('/', 'of')}-a{entry['attempt']}.json"
            (args.debug_dir / name).write_text(json.dumps(entry, indent=2, ensure_ascii=False), encoding="utf-8")
        m = entry["meta"]
        print(f"      [{entry['stage']}] reason={m.get('done_reason')} in={m.get('prompt_eval_count')} "
              f"out={m.get('eval_count')} raw={len(entry['raw'])}ch", flush=True)

    with httpx.Client() as client:
        chat = local_notes.make_chat(client, args.base_url, args.model, config)
        try:
            notes = local_notes.run_staged_notes(transcript, workflow, system, provider, chat,
                                                 progress=progress, report=report, config=config,
                                                 debug=debug if (args.debug_dir or args.verbose) else None)
        except local_notes.LocalNotesError as exc:
            print(f"FAILED: {exc}", file=sys.stderr)
            args.out.mkdir(parents=True, exist_ok=True)
            (args.out / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
            return 1
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "notes.json").write_text(json.dumps(notes, indent=2, ensure_ascii=False), encoding="utf-8")
    report["model"] = args.model
    (args.out / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")

    print(f"\nmodel {args.model}  num_ctx {config.num_ctx}  chunk {config.chunk_limit} chars  "
          f"note type {report.get('note_type')}")
    print(f"{report['chunks']} chunks ({report['failed_chunks']} failed), {report['calls']} calls, "
          f"{report['total_seconds']}s total; fallbacks: {report.get('fallbacks', [])}")
    groups: dict = {}
    for stage in report["stages"]:
        name = stage["stage"].split(" ")[0] if not stage["stage"].startswith("field") else stage["stage"]
        slot = groups.setdefault(name, [0, 0.0, 0])
        slot[0] += 1
        slot[1] += stage["seconds"]
        slot[2] += stage["attempts"] - 1
    for name, (count, seconds, retries) in groups.items():
        print(f"  {name:<22} calls {count:>3}  {seconds:7.1f}s  retries {retries}")
    ref = json.loads(args.reference.read_text(encoding="utf-8")) if args.reference else None
    print("\nfield counts" + ("  (local / reference)" if ref else ""))
    for key, value in notes.items():
        size = len(value) if isinstance(value, (list, str)) else 0
        unit = "chars" if isinstance(value, str) else "items"
        other = ""
        if ref and key in ref:
            other = f" / {len(ref[key]) if isinstance(ref[key], (list, str)) else 0}"
        print(f"  {key:<14} {size}{other} {unit}")
    print(f"\nwrote {args.out / 'notes.json'} and {args.out / 'report.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
