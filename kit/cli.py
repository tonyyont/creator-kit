"""Unified CLI for Creator Kit (`./bin/ckit`)."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from kit import (
    autocut,
    blind,
    cards,
    config,
    daily,
    enrich,
    experiments,
    hookset_sync,
    library,
    loop_ledger,
    pipeline_backfill,
    store,
    visualize,
    weekly,
)


def _seed_from_config(con) -> int:
    handles = config.COHORT_CFG.get("starter_handles") or []
    default_arch = next(iter(config.ARCHETYPES.keys()), "storytime_commentary")
    added = 0
    for entry in handles:
        raw = str(entry).strip()
        if not raw:
            continue
        if ":" in raw:
            h, tag = raw.split(":", 1)
        else:
            h, tag = raw, default_arch
        store.upsert_creator(
            con,
            {
                "platform": "tiktok",
                "handle": h.strip().lstrip("@"),
                "category_tag": tag.strip() or default_arch,
                "status": "candidate",
            },
        )
        added += 1
    con.commit()
    return added


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="ckit", description="Creator Kit CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_init = sub.add_parser("init", help="Initialize SQLite database and optionally seed handles from creator.yaml")
    p_init.add_argument("--seed-from-config", action="store_true")

    p_add = sub.add_parser("add-creator", help="Add a TikTok creator handle to track")
    p_add.add_argument("handle")
    p_add.add_argument("--tag", default="storytime_commentary")

    p_bf = sub.add_parser("backfill", help="Backfill posts across creators & persist 1:1 2-sigma outlier pairs")
    p_bf.add_argument("--n", type=int, default=60)
    p_bf.add_argument("--workers", type=int, default=3)

    p_mine = sub.add_parser("mine", help="Blinded multimodal teardown + Fisher lift + rebuild format library")
    p_mine.add_argument("--max-pairs", type=int, default=20)

    sub.add_parser("build-library", help="Rebuild data/library/formats_library.yaml & FORMAT_LIBRARY.md")

    p_daily = sub.add_parser("daily", help="Generate today's 5-10 artifact-bound film-ready prompts")
    p_daily.add_argument("--date", default="")
    p_daily.add_argument("--note", default="")
    p_daily.add_argument("--count", type=int, default=None)

    p_wk = sub.add_parser("weekly", help="Run rolling viral breakout monitor + Whisper spoken-hook generalization")
    p_wk.add_argument("--date", default="")
    p_wk.add_argument("--skip-fetch", action="store_true")
    p_wk.add_argument("--require-2sigma", action="store_true")
    p_wk.add_argument("--days", type=int, default=14)
    p_wk.add_argument("--top", type=int, default=20)

    p_cards = sub.add_parser("cards", help="Render 1080x1620 swipeable carousel cards & optionally deliver")
    p_cards.add_argument("--deck", choices=["daily", "breakouts", "all"], default="all")
    p_cards.add_argument("--date", default="")
    p_cards.add_argument("--sample-only", action="store_true")
    p_cards.add_argument("--reuse-existing", action="store_true")
    p_cards.add_argument("--max-breakouts", type=int, default=None)
    p_cards.add_argument("--send", action="store_true")
    p_cards.add_argument("--mode", default="", help="Override delivery.mode (local|imessage|slack|telegram)")
    p_cards.add_argument("--to", default="", help="Override recipient phone/email/chat_id")

    p_sync = sub.add_parser("sync", help="Push rendered cards to Hookset web briefing app")
    p_sync.add_argument("--deck", choices=["all", "breakouts", "daily"], default="all")
    p_sync.add_argument("--date", default="")

    p_enrich = sub.add_parser("enrich", help="Drain pending Hookset creators, prune muted handles, refresh outliers")
    p_enrich.add_argument("--tracked-only", action="store_true", help="Only fetch pending tracked creators from Hookset")
    p_enrich.add_argument("--backfill-n", type=int, default=60)
    p_enrich.add_argument("--workers", type=int, default=3)

    p_vis = sub.add_parser("visualize", help="Build interactive Glass-Box Pipeline Explorer HTML")
    p_vis.add_argument("--db", type=Path, default=None)
    p_vis.add_argument("--data-dir", type=Path, default=None)
    p_vis.add_argument("--out", type=Path, default=None)
    p_vis.add_argument("--date", default="")

    p_lint = sub.add_parser("punchup-lint", help="Lint a Loop Ledger JSON script against the 9 retention rules")
    p_lint.add_argument("ledger", type=Path)
    p_lint.add_argument("--html", type=Path, default=None, help="Optional HTML audit sheet output path")

    p_cut = sub.add_parser("cut", help="Auto-cut A-roll into a postable 1080x1920 Reel (Styles A/B/C/D)")
    p_cut.add_argument("--aroll", type=Path, required=True)
    p_cut.add_argument("--style", choices=["A", "B", "C", "D", "a", "b", "c", "d"], required=True)
    p_cut.add_argument("--hook", default="")
    p_cut.add_argument("--proof1", type=Path, default=None)
    p_cut.add_argument("--proof2", type=Path, default=None)
    p_cut.add_argument("--max-pause", type=float, default=0.75)
    p_cut.add_argument("--trim-start", type=float, default=None)
    p_cut.add_argument("--trim-end", type=float, default=None)
    p_cut.add_argument("--neutral-wb", action="store_true")
    p_cut.add_argument("--out", type=Path, default=None)

    p_log = sub.add_parser("log-result", help="Log 72-hour post-publish experiment telemetry")
    p_log.add_argument("--date", required=True)
    p_log.add_argument("--platform", default="instagram")
    p_log.add_argument("--format", required=True)
    p_log.add_argument("--style", default="A")
    p_log.add_argument("--url", default="")
    p_log.add_argument("--views", type=int, default=0)
    p_log.add_argument("--hold3s", type=float, default=0.0)
    p_log.add_argument("--avg-watch", type=float, default=0.0)
    p_log.add_argument("--saves", type=int, default=0)
    p_log.add_argument("--shares", type=int, default=0)
    p_log.add_argument("--comments", type=int, default=0)
    p_log.add_argument("--notes", default="")

    sub.add_parser("scorecard", help="Print experiment scorecard")
    sub.add_parser("status", help="Print DB & pipeline status")

    args = parser.parse_args(argv)

    if args.cmd == "punchup-lint":
        data = json.loads(args.ledger.read_text())
        rep = loop_ledger.lint_ledger(data)
        if args.html:
            loop_ledger.render_audit_html(data, rep, args.html)
            rep["html_path"] = str(args.html)
        print(json.dumps(rep, indent=2))
        return 0 if rep["pass"] else 2

    if args.cmd == "visualize":
        res = visualize.run_visualize(
            db_path=args.db,
            data_dir=args.data_dir,
            out_path=args.out,
            date_str=args.date,
        )
        print(json.dumps(res, indent=2))
        return 0

    if args.cmd == "cut":
        res = autocut.run_autocut(
            aroll=args.aroll,
            style=args.style,
            hook=args.hook,
            proof1=args.proof1,
            proof2=args.proof2,
            max_pause=args.max_pause,
            trim_start=args.trim_start,
            trim_end=args.trim_end,
            neutral_wb=args.neutral_wb,
            out_dir=args.out,
        )
        print(json.dumps(res, indent=2))
        return 0

    con = store.connect()

    if args.cmd == "init":
        seeded = _seed_from_config(con) if args.seed_from_config else 0
        print(json.dumps({"db": str(config.DB_PATH), "seeded_creators": seeded}, indent=2))
    elif args.cmd == "add-creator":
        h = args.handle.lower().lstrip("@").strip()
        store.upsert_creator(con, {"platform": "tiktok", "handle": h, "category_tag": args.tag, "status": "candidate"})
        con.commit()
        print(json.dumps({"added": h, "tag": args.tag}, indent=2))
    elif args.cmd == "backfill":
        print(json.dumps(pipeline_backfill.run_backfill(con, n=args.n, workers=args.workers), indent=2))
    elif args.cmd == "mine":
        b_res = blind.run_blind_labeling(con, max_pairs=args.max_pairs)
        l_res = library.build_library(con)
        print(json.dumps({"blind": b_res, "library": l_res}, indent=2))
    elif args.cmd == "build-library":
        print(json.dumps(library.build_library(con), indent=2))
    elif args.cmd == "daily":
        print(json.dumps(daily.generate_daily_prompts(con, date_str=args.date, extra_note=args.note, count=args.count), indent=2))
    elif args.cmd == "weekly":
        print(json.dumps(weekly.run_weekly_monitor(
            con,
            date_str=args.date,
            skip_fetch=args.skip_fetch,
            require_2sigma=args.require_2sigma,
            lookback_days=args.days,
            top_n=args.top,
        ), indent=2))
    elif args.cmd == "cards":
        print(json.dumps(cards.run_cards(
            con,
            deck=args.deck,
            date_str=args.date,
            sample_only=args.sample_only,
            reuse_existing=args.reuse_existing,
            max_breakouts=args.max_breakouts,
            send=args.send,
            delivery_mode=args.mode,
            to=args.to,
        ), indent=2))
    elif args.cmd == "sync":
        print(json.dumps(hookset_sync.push_deck(con, date_str=args.date, deck=args.deck), indent=2))
    elif args.cmd == "enrich":
        print(json.dumps(enrich.run_enrich(
            con,
            tracked_only=args.tracked_only,
            backfill_n=args.backfill_n,
            workers=args.workers,
        ), indent=2))
    elif args.cmd == "log-result":
        eid = experiments.log_result(
            con,
            post_date=args.date,
            platform=args.platform,
            format_slug=args.format,
            style=args.style,
            post_url=args.url,
            views_72h=args.views,
            hold_3s_pct=args.hold3s,
            avg_watch_pct=args.avg_watch,
            saves_72h=args.saves,
            shares_72h=args.shares,
            comments_72h=args.comments,
            notes=args.notes,
        )
        print(json.dumps({"logged": eid}, indent=2))
    elif args.cmd == "scorecard":
        print(json.dumps(experiments.build_scorecard(con), indent=2))
    elif args.cmd == "status":
        print(json.dumps({
            "db": str(config.DB_PATH),
            "posts_summary": store.summary_stats(con),
            "tracked_creators": con.execute("SELECT COUNT(*) FROM creators").fetchone()[0],
            "active_creators": con.execute("SELECT COUNT(*) FROM creators WHERE status='active'").fetchone()[0],
            "outlier_pairs": con.execute("SELECT COUNT(*) FROM outlier_pairs").fetchone()[0],
            "blind_labels": con.execute("SELECT COUNT(*) FROM blind_labels").fetchone()[0],
            "formats": con.execute("SELECT COUNT(*) FROM formats").fetchone()[0],
            "experiments": con.execute("SELECT COUNT(*) FROM experiments").fetchone()[0],
        }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
