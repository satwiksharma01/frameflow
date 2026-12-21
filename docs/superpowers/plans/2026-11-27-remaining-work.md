# What is left, and how each piece is done

**Date:** 2026-11-27, reworked 2026-12-07, brought up to date 2026-12-22 · **State:** phases 0 and 1, step 2.1, motion and type (4.1 part 1), R1 and R2 are merged into `master`; R2 was the last, in pull request #4 on 2026-12-15. Measuring is next. On 2026-12-07 Satwik set a new direction: Frameflow is an open-source Cardboard, and the harness is the product. Frameflow gets its own renderer, a type library and exports any editor opens, instead of being built around OpenShot. That is phase R below, from `docs/superpowers/specs/2026-12-07-own-engine-and-exports-design.md`, which replaces 4.5.1 and reshapes 3.3, 3.4 and 4.1 part 2. This is the order of everything still open, each piece with the skills that carry it. Every piece starts with its own design, because each holds decisions only Satwik can make.

## How every piece is run

The same flow as the app's plans, the eyes and the taste engine:

1. **Design:** `superpowers:brainstorming` writes the spec in `docs/superpowers/specs/`, one question at a time, until Satwik approves it. For anything the creator sees in the app, `impeccable` shapes it first, and nothing is saved or built without his confirm.
2. **Plan:** `superpowers:writing-plans` turns the approved spec into tasks, each with its tests.
3. **Build:** Satwik picks the method. `superpowers:executing-plans` (one implementer in the session) or `superpowers:subagent-driven-development` (a fresh implementer and reviewer per task). Either way `superpowers:test-driven-development` governs each step and `superpowers:verification-before-completion` each claim.
4. **Review:** one review of the whole branch at the end, through `superpowers:requesting-code-review` (a fresh reviewer when Satwik asks for one; otherwise a self-review, said as such).
5. **Land:** `superpowers:finishing-a-development-branch`. Commit only at Satwik's word, by path, with no co-author line; push only at his word. Then the vault (status, the milestone, findings, runs) and a short progress note.

Rules that hold throughout: the repository is public, so no personal paths in commits; each file keeps its own line endings; tests run on CI without OpenShot, Piper voices, Pillow or the speech model; no real API key is ever typed or stored by an agent; the creator's own videos are only read, and checks run on scratch copies that are deleted afterwards.

---

## Phase 0: land what is built, and the open calls (Satwik)

**Done, 2026-11-29.** 0.1: the eyes, the taste engine and the fix pass merged as PR #1, the material list (2.1) as PR #2, CI green on both. Satwik's calls: 0.2 yes, a world from a reel is written from the eyes' study (what `projects from-reel` already does); 0.3 a clip's own sound plays only when it has talking, with the music ducked under it, built with 4.1's sound; 0.4 the `.agents/` copies untracked and this PC's `.claude/` files ignored (`cf59072`); 0.5 phase 3 runs 3.1, 3.3, 3.2, 3.4, and no playbooks beyond the four.

| Step | What | Skill |
|---|---|---|
| 0.1 | Push `taste-engine` and open a pull request against `master`; CI runs every test on Ubuntu and Windows for the first time on the eyes and the taste engine. Merge when green, at Satwik's word | `superpowers:finishing-a-development-branch`; the app's pull-request tools for CI |
| 0.2 | Confirm: a world from a reel is written from the eyes' study of it, not Agent Video's analysis | — |
| 0.3 | Decide: does a clip's own sound play under the music? (vault: pending decision) | — |
| 0.4 | Place his own files: the staged `.agents/skills/edit` and `first-cut` deletions, `.claude/agents/`, `.claude/launch.json`, `.claude/skills/impeccable/` | — |
| 0.5 | Order phase 3's engine features, and share any playbooks beyond the four already given, for phase 4.2 | — |

## Phase 1: the fix pass

**Done, 2026-11-29**, merged as PR #1. Every known defect with a clear fix, in one branch: `docs/superpowers/plans/2026-11-27-fix-pass.md`, 7 tasks.

- A speech-model error ends as a message in `produce`, `first_cut` and `shorts`, not a traceback.
- A study made before the speech model was installed is made again once it is.
- A recording's speech is measured once, not twice.
- Repeating `--footage`, `--asset`, `--music` or `--look` adds the files up.
- A clip stored on its side is listed at the size it plays.
- A direction round keeps what it asked for when the catalog changes mid-round.
- `--reroll` always names its register.

**Skills:** `superpowers:executing-plans` or `superpowers:subagent-driven-development`, with `superpowers:test-driven-development`. **Done when:** the whole suite passes, each fix with a test that failed first, and the vault's minor findings say "fixed".

## Phase 2: the app catches up

Each a spec of its own, designed step by step under Satwik's control. 2.1 is done (PR #2). 2.2 and 2.3 are reshaped by the easy-flow design, `docs/superpowers/specs/2026-12-03-easy-flow-quality-design.md`, which Satwik approved on 2026-12-19. Its first part, measuring, has its own design, `docs/superpowers/specs/2026-12-19-measuring-design.md` (approved 2026-12-22), and plan, `docs/superpowers/plans/2026-12-22-measuring.md`.

| Step | What | Skills |
|---|---|---|
| 2.1 | **The material list:** each file shows its kind; a file can be moved between Recording and Pictures or clips, or taken out. A clip with no talking, measured by the speech model, is offered as a clip. The biggest pain of run 11 | `superpowers:brainstorming`, `impeccable` (shape, then craft), `superpowers:writing-plans`, `frontend-ui-engineering`, checks in the real window (`run`) |
| 2.2 | **The direction in the app** (creative engine piece 6, part 1): pick a project on the prompt step; the hand as cards; choose, re-roll or pin | as 2.1 |
| 2.3 | **The eyes in the app:** the describe step's progress, and the look's verdict and findings beside the preview, a fix applied only on the creator's OK | as 2.1 |
| 2.4 | **A thinker through a key that sees:** send the sheets as images to a vision-capable API, so describing and looking work without Claude Code | `claude-api`, `security-and-hardening` (the key never logged or shown), `superpowers:brainstorming` |
| 2.5 | **The live check the app still lacks:** thinking with OpenCode and with a real key. Satwik enters his own key in Settings; the agent never types it | `run`, the app's own live check |

## Phase 3: the engine backlog

Each its own spec and plan, in Satwik's order (step 0.5): 3.1, 3.3, 3.2, 3.4.

| Step | What | Skills |
|---|---|---|
| 3.1 | **Punctuation on word timings**, so `edit` and `publish` break phrases at sentences, not every 20 words | `superpowers:brainstorming`, `superpowers:writing-plans`, `superpowers:test-driven-development` |
| 3.2 | **Cards that keep off faces:** a card or lower third moves clear of the face the picture check already finds | as 3.1 |
| 3.3 | **A limiter**, so speech reaches -14 LUFS, made by FFmpeg in Frameflow's renderer (R1), not OpenShot's Compressor. The exports carry the volume levels | as 3.1, plus `source-driven-development` for FFmpeg's loudness filters |
| 3.4 | **`edit` that keeps more:** reorder clips (`move`), remove or change a graphic or B-roll clip by instruction, working on the IR first. Reading hand edits back from OpenShot stays as it is, and keeps refusing what it can't read | as 3.1, plus `superpowers:systematic-debugging` |

## Phase 4: the creative engine, pieces 2 to 5

Piece 1, the taste engine, is built. The rest, from `docs/superpowers/specs/2026-11-22-creative-engine-research.md`:

| Step | What | Skills |
|---|---|---|
| 4.1 | **Piece 2, new kinds of edit,** in two parts. **Part 1, motion and type (built on `new-edits`, not committed):** punch-ins, push-ins, speed ramps and type placement, in the IR and the storyboard, written as OpenShot keyframes (`docs/superpowers/specs/2026-11-29-motion-and-type-design.md`). **Part 2, transitions and sound:** built on R1 and R2, not on OpenShot. Transitions are rendered by Frameflow and written as crossfades where an export can hold them. Sound effects come from a **sound library**: files with licences allowing commercial use and redistribution, tagged by use (whoosh, hit, riser, click). Only a clip with talking keeps its own sound, with the music ducked under it (decided 2026-11-29) | `superpowers:brainstorming`, `superpowers:writing-plans`, `superpowers:executing-plans` or `superpowers:subagent-driven-development` |
| 4.2 | **Piece 3, the craft playbooks:** from Satwik's four playbooks and the research list, written in Frameflow's own words into `creative/` as a technique library read on demand: how a hook works, cut rates by mode, safe zones, ducking music under speech. Nothing copied from the sources | `superpowers:brainstorming`, `anthropic-skills:deep-research` where a playbook needs checking |
| 4.3 | **Piece 4, checking the result against the direction:** three options of the key frames (the first, the signature moment, the last) approved before the build, then the built frames measured against them: title position and size, the grade sampled from the frame, text in the safe zones. A detector for spent moves (the same move on every cut, word captions over no speech, a default caption face) and for a look outside the project's catalog | `superpowers:brainstorming`, `superpowers:writing-plans`; builds on the eyes' look step |
| 4.4 | **Piece 5, refine commands:** punchier, calmer, tighten, retime, regrade, retype, resound, critique, polish, each scoped to what it names ("make scene 3 punchier" touches scene 3), through the `edit` skill | as 4.3 |

## Phase R: Frameflow's own engine (Satwik, 2026-12-07)

From `docs/superpowers/specs/2026-12-07-own-engine-and-exports-design.md`. Frameflow renders, checks and exports its videos itself, as Cardboard does, so OpenShot is no longer needed to make, check or watch a video. OpenShot and Shotcut stay as exports, frozen (fixes only). Live connections that drive Premiere or Resolve while they are open were checked and set aside. Each step has its own spec and plan.

| Step | What | Skills |
|---|---|---|
| R1 | **The renderer:** FFmpeg run from the IR. It makes the MP4, the 540 px preview, the frames the picture check reads and the sound the join check hears, covering everything IR 0.3.0 holds. Checked against OpenShot's render of a fixed set of IRs on this PC | `source-driven-development` (FFmpeg's filters), `superpowers:brainstorming`, `superpowers:writing-plans`, `superpowers:test-driven-development` |
| R2 | **The type library:** open-licence fonts, each with its licence file, and named text styles, drawn by Frameflow as transparent images. Replaces HyperFrames once it draws every card HyperFrames draws today. The brand kit's font still wins | as R1, plus `impeccable` (`typeset`) for the styles, with Satwik's confirm |
| R3 | **Exports to any editor:** FCP7 XML for Premiere and Resolve, FCPXML for Final Cut Pro and Resolve, OpenShot and Shotcut as today. Text, and anything a format can't hold, comes as rendered layers. Each export lists what it rendered or lost. Replaces 4.5.1; CapCut (4.5.2) stays later | `source-driven-development` (each XML format), `superpowers:brainstorming`, `superpowers:writing-plans`; checked by hand in each editor |
| R4 | **Frameflow as a connector:** a local MCP server so any agent can make, change, check, render and export a video. No API key | `superpowers:brainstorming`, `api-and-interface-design`, `superpowers:writing-plans` |
| R5 | **A timeline in the app** (piece 6) over the IR, playing the renderer's preview. Changes made there go to the IR, and scenes that changed are re-rendered | `superpowers:brainstorming`, `impeccable` (shape, then craft), `frontend-ui-engineering`, checks in the real window (`run`) |

## Phase 4.5: more editors (replaced by R3, 2026-12-07)

4.5.1, Premiere and Resolve through FCP7 XML, is now R3. 4.5.2, **CapCut** (writing its `draft_content.json` directly; it has no official format, so a CapCut update can break it), waits until R3 is in use. Reading back the XML Premiere or Resolve export is set aside for now.

## Phase 5: the eyes, stage 2

When a creator's library grows past what an agent can describe clip by clip, or describing costs too much: a shot index across the library, with CLIP search and Florence-2 descriptions (about 600 MB of models, each pinned and hash-checked like the speech model). **Skills:** `superpowers:brainstorming`, `security-and-hardening` for the downloads, `superpowers:writing-plans`.

## Phase 6: later, and outside this repository

A packaged app, its first run, a brand kit and MP4 export in the app (R1 makes the MP4; the app needs only the button); the optional Higgsfield connector; plugging Frameflow into Produk. Each waits for Satwik to start it.

---

## The suggested order

Done: 0 → 1 → 2.1 → 4.1 part 1 → R1 → R2. Next:

measuring → 4.1 part 2 → R3 → R4 → R5 with 2.2 and 2.3 → 4.3 → 4.2 (from the four playbooks) → 3.1, 3.3, 3.2, 3.4 → 4.4 → 2.4 and 2.5 → 5 → 6.

Why: motion and type is built and reviewed, so it lands first. The renderer comes next, because everything after it renders and checks through it. The type library is the last part of a build that needs a second engine. Transitions and sound then go straight onto Frameflow's own engine. The exports come after them, so each writer learns the full set of moves once, the reason 4.5 came after 4.1. The MCP server only wraps commands that exist by then. The timeline shares its screens with the easy-flow work (2.2 and 2.3). Checking against the direction needs the engine and the app both. The playbooks wait on material, and phase 3's order is Satwik's. The easy-flow design was approved after R1 and R2 had landed, so its measuring step goes next, before 4.1 part 2: transitions and sound, and everything after them, are then measured.
