# Astra Bootstrap Prompt (Copy-Paste Into Your Local Agent)

Paste this prompt into your local Astra (or Claude Code / Codex / Antigravity) session anywhere on your Mac:

---

> Help me set up **Creator Kit** from `https://github.com/tonyyont/creator-kit.git` for my own niche and run my first end-to-end smoke test.
>
> **Do these steps in order:**
> 1. Clone the repository into `~/creator-kit` (`git clone https://github.com/tonyyont/creator-kit.git ~/creator-kit && cd ~/creator-kit`) and read `START_HERE.md` and `creator.example.yaml`.
> 2. Run `./setup.sh` to create `.venv`, install Python dependencies, compile the macOS Vision Swift helpers (`scripts/measure_face` and `scripts/segment_person`), install Playwright's headless browser if needed, and copy `skills/*` into `~/.agents/skills/` (and `~/.claude/skills/` if present).
> 3. Ask me 5 quick questions so you can create my personalized `creator.yaml` from `creator.example.yaml`:
>    - What is my niche / target audience?
>    - Who are 10–30 TikTok creators in my niche whose talking-head videos I respect (handles)?
>    - What is my personal voice / banned clichés list?
>    - Which local folders (notes, journal, or project READMEs) should daily prompt cards draw from?
>    - How should daily cards be delivered (`local` only, macOS `imessage` phone/email, `slack` webhook, or `telegram`)?
> 4. Write `creator.yaml`, run `./bin/ckit init --seed-from-config`, and verify `./bin/ckit punchup-lint examples/sample_loop_ledger.json --html data/sample_audit.html` passes.
> 5. Run a starter backfill (`./bin/ckit backfill --n 25 --workers 3`), `./bin/ckit mine --max-pairs 8`, `./bin/ckit weekly --days 60 --top 8`, `./bin/ckit daily --count 5`, `./bin/ckit cards --deck all`, and `./bin/ckit visualize`.
> 6. Open `data/pipeline_explorer.html` for me and show me the links to today's cards and audit sheet.
> 7. From now on, use the installed `hook-scout`, `loop-ledger`, and `talking-head-edit` skills whenever I ask for hook ideas, script punch-ups, or Reel edits.
