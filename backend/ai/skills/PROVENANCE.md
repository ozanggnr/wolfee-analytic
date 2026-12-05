# Vendored investor skills: provenance and review

Source: https://github.com/questflowai/investorskills (official repository, not a fork; MIT, `LICENSE` copied unchanged).
Pinned commit: `2844d7809a73c01e769c8c1c7ae8189788db4d9e` (2026-08-21, "Add Grayscale Crypto Sectors skill").
Vendored 2026-12-05 by Agent 1 on the user's instruction. Only these four folders, files unchanged, line endings LF (`.gitattributes`; git blob ids match the pinned commit):

| File | SHA-256 |
|------|---------|
| `LICENSE` | `98447ed5db759898dfce2c03791d37b04d860a0a63e38b8e32522355f5fe018b` |
| `darvas-box/SKILL.md` | `68b26826cfbb329a0164b0c738de758bb07342dcb517fc6ee81cf4e26deb7d88` |
| `darvas-box/invest.md` | `f2679e86bd48708f5d378f05c333e7f382932bc70bc0df6987bd5cb5b5173262` |
| `turtle-trading/SKILL.md` | `9d0d1059c190c825cdea1c62cc4e289cbccd2ff9861e5a10d47054013d079ef6` |
| `turtle-trading/invest.md` | `2e31118bc385e9f5eb5598084c16d127e5c1a1400a3846391a86e28aa328293d` |
| `seykota-systematic-trend/SKILL.md` | `e590d55d5b30c33efa5ed7c4f203ef4ef4d0ea152a4dbebc413a9f81b9041068` |
| `seykota-systematic-trend/invest.md` | `340dc552129f1e0b830c97a74c2efebf717de5908d8f5340411b9583d4fa619e` |
| `minervini-vcp/SKILL.md` | `a0ac97348a8609252dd807cbe46ed3c15a1b355a5e74a28188a10195180e1b57` |
| `minervini-vcp/invest.md` | `1ab8197324f29afd48b236066cc43793a5fe7ed148e2a0c9d2cadaceb7a23bf6` |

To update: pick a new commit, repeat the review below, replace the files and this table in one change. Never edit the vendored files in place.

## How these files may be used (API_CONTRACT §8)

These files are **reference material for people writing deterministic code**, not prompts. No file here is sent to the model, loaded at runtime, or shown to users verbatim. Agent 3 turns each method into deterministic rules in `backend/quant/` and a fixed lens description in `backend/ai/`; the model only explains the computed result.

## Review (2026-12-05, Agent 1)

All eight files are plain ASCII Markdown with YAML front matter. No hidden or zero-width characters, no HTML comments, no scripts, no shell commands, no tool or file-system instructions, and nothing addressed to an AI that tries to change its behaviour beyond describing the method. No prompt injection found.

Content that must **not** reach users through Wolfee, because it conflicts with D5 or with this app's data:

1. **Buy verdicts.** The output templates use `Buy Breakout`, `Buyable Breakout`, `Enter`, `Add`. Wolfee's lens stances are descriptive (API_CONTRACT §8.2), never these words.
2. **Personal position sizing.** `sizing` and "Position Sizing" sections (`maxPosition: "10-25%"`, `riskPerTrade: "0.5-1.0% of equity"`, Turtle N-units, pyramiding, portfolio heat). Excluded: no personal sizing.
3. **Stops and entry levels as instructions** ("put the stop below the box", "buy the breakout"). A lens may state a computed level as a fact (for example the 20-day high), never as an order to buy or sell there.
4. **Canonical cases** (Tesla 2013, Nvidia, Monster Beverage, Lorillard, the Turtle experiment, Seykota's record): historical anecdotes, unverified here; never quoted as facts or as evidence of returns.
5. **Inputs Wolfee does not have:** earnings and sales growth (Minervini), backtests (Seykota's "No Backtest" disqualifier), relative strength versus an industry, portfolio heat. Each is "not available", never estimated.
6. **Scope:** Darvas and Minervini list `public equities` only; Turtle and Seykota list futures, FX, commodities and crypto. API_CONTRACT §8.3 fixes which lens applies to which category.
7. **Marketing and links:** "Questflow Use" sections; links to Amazon, Spotify, YouTube searches, minervini.com and alphatrends.net; references to `../../docs/*.md` lists that are not vendored (dangling, harmless).
8. Every commit touching these folders is by the account `xuboyuebobb` ("Bob Xu", the `LICENSE` holder). The files were taken from `questflowai/investorskills` itself, not from an install link or a fork.
