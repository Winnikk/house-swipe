import argparse
import json
import shutil
from pathlib import Path

from house_swipe import cleanup, config, demo, extract, llm_io, pipeline, store
from house_swipe.models import load_profile

LLM_DIR = Path("data/private/llm")
LOG_FILE = Path("data/private/logs/daily.log")


def cmd_init(args: argparse.Namespace) -> None:
    targets = [
        (Path("config/profile.example.yaml"), Path("config/profile.local.yaml")),
        (Path(".env.example"), Path(".env")),
    ]
    for source, target in targets:
        if source.exists() and not target.exists():
            shutil.copy(source, target)
            print(f"created {target}")
    store.connect(config.db_path()).close()
    print(f"database ready at {config.db_path()}")


def cmd_scrape(args: argparse.Namespace) -> None:
    from house_swipe.http import polite_fetchers

    profile = load_profile(config.profile_path())
    if args.max_pages:
        profile = profile.model_copy(update={"max_pages": args.max_pages})
    conn = store.connect(config.db_path())
    stats = pipeline.run(conn, profile, polite_fetchers(), config.photos_dir())
    print(dict(stats))


def cmd_rejudge(args: argparse.Namespace) -> None:
    conn = store.connect(config.db_path())
    print(dict(pipeline.rejudge_all(conn, load_profile(config.profile_path()))))


def cmd_cleanup(args: argparse.Namespace) -> None:
    profile = load_profile(config.profile_path())
    conn = store.connect(config.db_path())
    print(dict(cleanup.run(conn, config.photos_dir(), profile.keep_removed_days, LOG_FILE)))


def cmd_extract(args: argparse.Namespace) -> None:
    profile = load_profile(config.profile_path())
    if not extract.PROMPT_FILE.exists():
        print(f"missing {extract.PROMPT_FILE}")
        return
    runner = extract.command_runner(profile.extractor.command, profile.extractor.timeout_s)
    conn = store.connect(config.db_path())
    template = extract.PROMPT_FILE.read_text()
    print(dict(extract.run(conn, profile, runner, template, args.limit)))


SAMPLES_DIR = Path("data/private/samples")


def cmd_probe(args: argparse.Namespace) -> None:
    from house_swipe.http import polite_fetchers
    from house_swipe.scrape import SOURCES, detail

    fetch = polite_fetchers(1.0, 2.0).html
    conn = store.connect(config.db_path())
    rows = conn.execute(
        "SELECT id, url FROM listings WHERE source = ? AND removed_at IS NULL"
        " ORDER BY last_seen DESC LIMIT ?",
        (args.source, args.n),
    ).fetchall()
    parse = getattr(SOURCES[args.source], "fetch_detail", None)
    folder = SAMPLES_DIR / args.source
    folder.mkdir(parents=True, exist_ok=True)
    for row in rows:
        try:
            page = fetch(row["url"])
        except Exception as error:
            print(f"{row['id']}: fetch failed: {error}")
            continue
        (folder / f"{row['id'].split(':')[-1]}.html").write_text(page)
        found = parse(row["url"], lambda _, html=page: html) if parse else {}
        print(f"{row['id']}: {len(page)} bytes, {detail.coverage(found)}")
    print(f"pages saved in {folder}")


def cmd_refetch(args: argparse.Namespace) -> None:
    from house_swipe.http import polite_fetchers

    profile = load_profile(config.profile_path())
    conn = store.connect(config.db_path())
    marked = pipeline.mark_for_refetch(conn, args.source or profile.sources)
    print(f"{marked} listings will get their detail page fetched again")
    stats = pipeline.enrich(conn, profile, polite_fetchers(), config.photos_dir(), print)
    conn.commit()
    print(dict(stats))


def cmd_daily(args: argparse.Namespace) -> None:
    print(f"--- daily run {store.now()}")
    cmd_scrape(argparse.Namespace(max_pages=None))
    cmd_extract(argparse.Namespace(limit=None))
    cmd_export(argparse.Namespace(out=LLM_DIR / "batch.json", limit=60))
    cmd_cleanup(args)


def cmd_export(args: argparse.Namespace) -> None:
    from house_swipe.http import polite_fetchers
    from house_swipe.photos import download_photos

    profile = load_profile(config.profile_path())
    fetchers = polite_fetchers(0.3, 1.0)
    conn = store.connect(config.db_path())

    def fetch_photos(listing_id: str, urls: list[str]) -> list[str]:
        local = download_photos(
            listing_id, urls, fetchers.binary, config.photos_dir(), profile.photos_per_listing
        )
        conn.execute(
            "UPDATE listings SET local_photos = ? WHERE id = ?", (json.dumps(local), listing_id)
        )
        conn.commit()
        return local

    count = llm_io.export_batch(conn, profile, args.out, args.limit, fetch_photos)
    print(f"{count} listings exported to {args.out}")


def cmd_import(args: argparse.Namespace) -> None:
    conn = store.connect(config.db_path())
    stats = llm_io.import_verdicts(conn, args.path, load_profile(config.profile_path()))
    print(f"{stats['extractions']} extractions, {stats['verdicts']} verdicts imported")


def cmd_serve(args: argparse.Namespace) -> None:
    import uvicorn

    from house_swipe.web.app import create_app

    app = create_app(config.db_path(), load_profile(config.profile_path()), config.photos_dir())
    uvicorn.run(app, host=args.host, port=args.port)


def cmd_demo(args: argparse.Namespace) -> None:
    conn = store.connect(config.db_path())
    print(f"{demo.seed(conn, load_profile(config.profile_path()))} demo listings added")


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="house-swipe")
    commands = root.add_subparsers(required=True)

    commands.add_parser("init", help="create local config and database").set_defaults(func=cmd_init)

    scrape = commands.add_parser("scrape", help="scrape sources, run L1, fetch details")
    scrape.add_argument("--max-pages", type=int)
    scrape.set_defaults(func=cmd_scrape)

    commands.add_parser(
        "rejudge", help="re-run L1 on all stored listings after editing the profile"
    ).set_defaults(func=cmd_rejudge)

    extracted = commands.add_parser(
        "extract", help="LLM (codex/claude CLI) reads unclear listings: district, bank, garage, ..."
    )
    extracted.add_argument("--limit", type=int)
    extracted.set_defaults(func=cmd_extract)

    probe = commands.add_parser(
        "probe", help="fetch a few detail pages of one portal, save them, show what was parsed"
    )
    probe.add_argument("source")
    probe.add_argument("--n", type=int, default=3)
    probe.set_defaults(func=cmd_probe)

    refetch = commands.add_parser(
        "refetch", help="fetch detail pages again for active listings (after a scraper fix)"
    )
    refetch.add_argument("--source", action="append")
    refetch.set_defaults(func=cmd_refetch)

    commands.add_parser(
        "cleanup", help="delete photos no longer needed and listings gone for a while"
    ).set_defaults(func=cmd_cleanup)

    commands.add_parser("daily", help="scrape + cleanup, used by the scheduled job").set_defaults(
        func=cmd_daily
    )

    export = commands.add_parser("export", help="write batch for LLM review (L2/L3)")
    export.add_argument("--out", type=Path, default=LLM_DIR / "batch.json")
    export.add_argument("--limit", type=int, default=40)
    export.set_defaults(func=cmd_export)

    imported = commands.add_parser("import-verdicts", help="load LLM verdicts")
    imported.add_argument("path", type=Path, nargs="?", default=LLM_DIR / "verdicts.json")
    imported.set_defaults(func=cmd_import)

    serve = commands.add_parser("serve", help="run the swipe UI")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    serve.set_defaults(func=cmd_serve)

    commands.add_parser("demo", help="add fake listings to try the UI").set_defaults(func=cmd_demo)
    return root


def main(argv: list[str] | None = None) -> None:
    args = parser().parse_args(argv)
    args.func(args)
