---
name: loop-ledger
description: Punch up any short-form or talking-head video script using the 9-Rule Loop Ledger and an independent blind second-reader check, then verify mechanically with `ckit punchup-lint`. Use whenever the user asks to punch up, tighten, rewrite, or audit a script for retention.
---

# Loop Ledger — The 9-Rule Retention Compiler

Every sentence in a high-retention script must close an open question and open a real new one (`"Wait, what?"` → answer → `"Wait, what, again?"`). Sentences or words that do neither are dead drop-off points and get cut.

## The Ledger Schema

Every spoken line gets a row in JSON:
- `line_num`: integer `1..N`
- `text`: exact spoken sentence
- `tells`: the one new concrete fact the viewer receives
- `closes`: loop ID(s) resolved by this line (`"none"` only on line 1)
- `opens`: loop ID(s) opened by this line (`[]` only on the CTA)
- `loop_type`: one of `gap | stakes | contradiction | countdown | callback`
- `viewer_question`: the question in the *viewer's* plain words
- `is_cta`: boolean (`true` only on the closing CTA)

## The 9 Rules

1. **Sentence 1 opens the Spine (`S`):** The main stakes-driven question the entire video answers. Drop straight into action + consequence — zero throat-clearing (*"Hey guys"*, *"Today I want to talk about..."*).
2. **Every sentence after Line 1 closes a prior loop**, ideally the one the previous sentence opened.
3. **Every sentence before the CTA opens a new loop.** Any answer that opens nothing is a scroll-away exit.
4. **No zero-loop sentences.** A line that closes nothing and opens nothing gets cut or merged.
5. **No zero-loop words.** Strip filler labels and preamble inside kept sentences.
6. **The viewer's question must be real.** Write it in plain viewer words; if it feels forced, the loop isn't open.
7. **Never close everything before the end.** Keep a parallel background loop (`G`) running behind the Spine so resolving the Spine doesn't kill curiosity before the final payoff.
8. **Close every loop you open** by the CTA.
9. **Never spoil or close the Spine before 65% of the script.** Revealing the outcome early creates a mid-video retention cliff.

## Mandatory 3-Pass Punch-Up Workflow

1. **Pass 1 — Diagnose Original Draft:** Build the ledger for the user's raw draft and flag zero-loop lines, missing stakes at 0s, and early Spine spoilers.
2. **Pass 2 — Rewrite & Lint:** Rewrite into the tightest possible arc (typically 30–40% fewer sentences), write `<slug>_ledger.json`, and run:
   ```bash
   ./bin/ckit punchup-lint <slug>_ledger.json --html data/<slug>_audit.html
   ```
   Fix every mechanical violation until `pass: true` (0 violations).
3. **Pass 3 — Independent Blind Second Reader:** Spawn a fresh subagent (or separate clean prompt) given **ONLY the spoken lines** — zero author notes, zero loop IDs — and ask it to write what question a viewer actually feels after each sentence. Wherever the blind reader sees no real question or disagrees with your intent, rewrite that line or pair it with an on-screen visual that makes the question undeniable, then re-run `ckit punchup-lint`.

Deliver: (a) the clean final script, (b) summary of what was cut and why, and (c) clickable links to `<slug>_ledger.json` and `<slug>_audit.html`.
