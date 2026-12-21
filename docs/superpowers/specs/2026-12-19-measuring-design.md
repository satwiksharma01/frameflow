# Measuring: a record of every run, and a test set

**Date:** 2026-12-19 · **Status:** approved by Satwik on 2026-12-22 ("Approve it") · **Part of:** the easy-flow design `docs/superpowers/specs/2026-12-03-easy-flow-quality-design.md`, part 1 ("Measuring"), approved 2026-12-19 · **Comes before:** master plan 4.1 part 2 (transitions and sound), so it and everything after it is measured · **Comes from:** that part's text, and Satwik's picks of 2026-12-19: measuring built in the engine ("Write it up"), the test set's material from public-domain clips ("Public-domain clips")

## Intent

Frameflow is about to change how its videos look and sound (4.1 part 2), then how a person picks a look, then what it checks and fixes. Each change is meant to make videos better. Today nothing can show whether one did. No step is timed except against a running agent's deadline, and nothing counts how often an answer needed fixing. Every video is also made from different material, so two videos can't be compared.

Measuring gives Frameflow two things. Every video keeps a record of how it was made. And a fixed set of ten test prompts, run by one command, turns a version of Frameflow into a page of counts and times that can be set beside the last one. Satwik adds his own 1 to 5 rating of each video, for what code can't measure.

## Goals

- Every video made through the app or the `produce` skill keeps a record of its run in its own folder: which Frameflow and which thinker made it, each step's start and end, each request to the thinker with its fix rounds and their problems, the look cards shown and the one picked, and the built video's checks.
- One command runs the ten test prompts the way the app makes a video. It writes a summary that compares this run with the last one, by counts across the set.
- Satwik rates each test video 1 to 5 in the summary, and the next summary shows that average beside its own.
- The first real run measures how long each step takes. That sizes the look cards' key frames and the fix rounds (easy-flow parts 2 and 4).

## Non-goals

- A screen in the app for the record or the summary.
- Running the test set in CI. It needs a thinker, the transcriber and the full render, and it spends the thinker's usage.
- Rating by code: taste is Satwik's rating.
- The checks, fixes and suggestions themselves (easy-flow parts 3 and 4). When they land, they add their own entries to the record and their own counts to the summary.
- Look cards in the app's flow (part 2). The test set reaches the direction step once the app does.
- Records for the first-cut, shorts and edit skills.
- Reading the creator's hand edits from the record.

## Anti-goals

- Any record or summary leaving the machine.
- A record that changes what a video is built from, or that slows a build noticeably.
- A record that holds a key.
- Test material in the repository, or any material file that isn't public domain or CC0.
- A test run with a real thinker that Satwik didn't start or OK.

## Constraints

- **The harness rule:** the model writes nothing; Frameflow writes every file (`project/thinkers.py`). The record is written by Frameflow's own code.
- **Separate processes:** the app runs each step as its own process. The steps that think run as `python -m project.app_think start|plan-change|answer|approve|change FOLDER`, and the build as `python -m project.produce FOLDER --build`. The `produce` skill runs `produce` stages one at a time, and the skill's agent writes the answers itself. So one video's record is written by several processes in turn, never two at once (the app runs one job per video).
- **Little is random:** the only random part of Frameflow is the direction's roll, which is seeded from the brief. A thinker can't be seeded, so its answers differ from run to run.
- **The repository is public:** the prompts are in Frameflow's own words. Each material file's address, checksum, licence page and credit are committed, but the files themselves are not. No personal path appears anywhere.
- **English only for now:** the ten prompts and their material are in English.
- **CI:** it has no Piper, no Pillow and no thinker, so tests use the stand-in thinker and hand-written records.

## Approaches considered

1. **In the engine (chosen).** Frameflow's own steps write the record as they run, and a test-set command drives the same functions the app's jobs call. The app and the `produce` skill both get the record, as the easy-flow design asks.
2. **In the app.** The Electron side already reads each job's `==>` lines and could time them. Rejected for two reasons: the `produce` skill would have no record, and the app can't see the fix rounds inside a job.
3. **An evaluation tool** (promptfoo and the like). Rejected: these are made for scoring a model's text answers, not for timing a video pipeline's steps and reading its build reports. One would add a dependency and still need this runner.

## The design

### 1. The run record

**The file.** It's called `run.jsonl` and sits in the video's folder. It holds one JSON object per line, appended as each thing happens and never rewritten. Lines suit it better than one JSON document: each job is its own process and only adds what it did, so a job that crashes loses at most the line it was writing. No build reads the file: a build is made from the storyboard and the brief (`produce.source_digest`), so the record can't change what is built.

**Every line** has `at`, the local time with its offset, to the millisecond (ISO 8601), and `event`, one of these:

| `event` | Written when | Fields |
|---|---|---|
| `begin` | a job starts | `job`: its command and stage, as `app_think start` or `produce --choose c2`. `frameflow`: `{"commit": short hash, "changed": whether project/ or creative/ had uncommitted changes}`, or null without git. `thinker`, for a job that thinks: its name as Frameflow shows it, plus the agent's version, or the key's service and model |
| `step` | a `==>` line is printed | `name`: the line's words |
| `answer` | a request to the thinker ends | `attempts`: one `{"seconds", "problems"}` per try. The problems are as Frameflow sent them back, each line cut to 300 characters, and the accepted try's list is empty. `ok`: false when it ran out of fix rounds or stopped |
| `hand` | the direction's hand is checked and shown | `cards`: each card's id and name. `lead`: Frameflow's pick |
| `checks` | a build writes its report | `seconds` and `target_seconds`. `picture`: the problems' lines, or why the check was skipped. `joins`: how many were checked and how many are suspect, or why it was skipped |
| `end` | a job ends, however it ends | `ok`. `error`: the one plain line it ended with, when not ok |

A step lasts until the next line after it. An `answer` belongs to the step before it. A pick, a re-roll and a pin show in their job's `begin`. Fixes and suggestions get events of their own with parts 3 and 4.

**Who writes it.**
- `project/run_record.py` (new) holds the functions. A job opens the record for its folder. With none open, every function does nothing, so library calls, tests and the app's long-running `app_api` write nothing. A record is written only into a folder that exists. `produce --prepare` makes its folder before it opens the record, as `prepare` would make it anyway; the app makes a video's folder before its first job.
- `app_think.main` and `produce.main` open it, write `begin`, and write `end`.
- The two `==>` printers, `first_cut._step` and `app_think._step`, write `step`.
- `thinkers.py` writes `answer`, counting every try in the one loop each kind of thinker has: `_fix_rounds` for agents and the stand-in, and the `checked` callback for a key. Tries with no JSON, or that the schema refuses, count too.
- The direction step writes `hand`, and `produce._build` writes `checks` beside its report.

**The model.** For a key the model is known. An agent runs on its own default model, so Frameflow knows only the agent and its version. The record says exactly that and doesn't guess.

**The commit, in place of a hash per request.** The easy-flow design asked for a short hash of each request template, so that a prompt change shows. Frameflow's requests have no templates apart from code: each is written by a function from fixed wording plus the video's data. The commit pins all of that wording, and `changed` covers uncommitted work. The summary then names the files in `project/` and `creative/` that changed since the last run.

### 2. The test set

**The prompts.** `project/testset.json` holds ten prompts. Each has:
- an `id`;
- the prompt, in Frameflow's own words;
- the `shape`: 9:16, 16:9 or 1:1;
- what it is meant to be, a `mode` and a `format`, so the summary can show the mode the plan chose beside it;
- its material. For each file: its role (footage, asset or music), `url`, `sha256`, `licence` (the address of the page that says it is public domain or CC0) and `credit`.

The proposed ten. The builder picks the exact files, and Satwik corrects the prompts:

| id | format, shape | mode | the prompt, roughly | material |
|---|---|---|---|---|
| moon-steps | reel, 9:16 | stop | 15 s that stops the scroll: the first steps on the Moon | NASA's Apollo 11 film; public-domain music |
| sleep-in-space | reel, 9:16 | teach | 20 s: an astronaut's tip on sleeping in space | NASA video of an astronaut talking on the station |
| station-tour | YouTube, 16:9 | show | a 30 s opening: a look around the space station | NASA's clips of the station |
| winter-park | reel, 9:16 | persuade | 20 s to get people to visit Yellowstone in winter | National Park Service clips and photos; public-domain music |
| solar-co-op | pitch, 16:9 | persuade | a 30 s pitch for a town's solar co-op, for a council meeting | US Department of Energy photos |
| pen-shop | product ad, 1:1 | persuade | a 15 s ad for a fountain-pen shop | CC0 photos of pens from Wikimedia Commons; public-domain music |
| note-app | product ad, 9:16 | show | a 15 s ad for a note-taking app, in type only | none: Frameflow's own type, compositions and voice |
| blue-sky | YouTube, 16:9 | teach | 30 s: why the sky is blue, with a voiceover | none |
| first-flight | YouTube, 16:9 | tell | 30 s: the Wright brothers' first flight | Library of Congress photos marked public domain; archive film |
| moon-speech | reel, 9:16 | tell | the best 30 s of a speech | NASA's film of the 1962 "We choose to go to the Moon" speech |

Together they cover the five modes and the four formats. They include footage with talking (two), clips, stills and music, and two videos with no material at all.

**The material.**
- **Where it's kept:** each file is fetched on first use into `output/testset/material/` and kept there for later runs. `output/` is ignored by git. The download is the one the transcriber and the fonts already use, `transcribe._download`, which keeps a file only if its checksum matches.
- **Licences:** only files whose own page says public domain or CC0. Agency sites also carry other people's copyrighted work, so each file is checked on its own page, not trusted by its site.
- **Size:** the smallest copy that is at least 720 pixels on its short side, to keep the set small. Footage is a file of a few minutes at most (an excerpt where the full film is long), so transcribing it doesn't dominate a run.
- **Use:** the test videos stay on the machine, and none is published.

**The command:** `python -m project.testset run [--only ID ...]`
- It uses the thinker the environment names, as an app job does (`thinker_from_env`), and prints which one before it starts.
- It makes `output/testset/<date>-<time>-<commit>/`, and in it one video folder per prompt, named by the prompt's `id`. The app lists only the folders directly in `output/`, so test videos stay out of its list.
- For each prompt, it follows the app's own path in-process. Each call is wrapped in its own `begin` and `end`, as an app job would be:
  1. `app_think.start` with the prompt, the shape and the material. When the thinker can see, this looks at the clips first.
  2. The plan's open questions are counted, then removed, so the plan goes ahead on Frameflow's guesses. In the easy flow, that is what happens to every question Frameflow can guess.
  3. `app_think.approve`, which writes the storyboard.
  4. `produce.build`.
  5. `produce.render_video`, which makes the full-size MP4 to watch (the build's own preview is only 540 pixels on its short side).
  6. The look judge, when the thinker can see. The runner takes the request that `produce.look_at` writes and sends it to the thinker with one line asking for the answer as JSON, as the clips' look already does (`app_think._describe`). The answer is checked with `look_at`'s own checks and kept as `look/look.json`. With a thinker that can't see, the verdict reads "not judged".
- A prompt that stops records its line, and the set goes on.
- When the look cards join the app's flow (part 2), the test set will take Frameflow's pick, and each prompt will then get a fixed seed for the direction's roll.
- It runs only when Satwik runs it or OKs a run. It spends the thinker's usage, and with an agent a whole set probably takes an hour or more; the first run will say how long.
- It's run by hand before a creativity or quality piece merges, as the easy-flow design says, and the summary goes into that piece's progress notes.

### 3. The summary

The summary is `output/testset/<run>/summary.md`. It's written at the end of a run, from the run records, the build reports and the look judge's answers. `python -m project.testset summary [RUN]` writes it again, keeping any ratings already typed in; that's for a run that stopped part-way.

It holds, in order:
1. **The run:** the date, Frameflow's commit and whether it had changes, the thinker, and the run it's compared with (the newest earlier run that has a summary). It also lists the files in `project/` and `creative/` that changed between the two commits.
2. **This run against the last, across the set:**
   - thinker requests, fix rounds, answers that ran out of fix rounds, and prompts that stopped;
   - open questions, picture problems and suspect joins;
   - the look judge's `good` and `fix` verdicts;
   - built length against asked;
   - the median time for a prompt;
   - the average rating.

   Prompts that aren't in both runs (after `--only`) are left out of this comparison, and the summary says how many.
3. **Each video, this run only:**
   - its plan's mode beside the one meant;
   - seconds built and asked;
   - open questions, requests, fix rounds, picture problems and suspect joins;
   - the look verdict;
   - minutes spent thinking and building;
   - the paths of its MP4 and its folder.
4. **Time per step:** each step's median and longest time across the set.
5. **What stopped:** each prompt that didn't finish, with its line.
6. **Ratings:** one line per video, like `- moon-steps: _`. After watching, Satwik types 1 to 5 in place of the `_`, and the next run reads these lines for its average.

Counts are compared across the set, not video by video, because a thinker's answers differ from run to run (the easy-flow design). Today the build's sure problems are its picture problems: black frames, captions off screen and graphics over a face. With part 4, the summary counts them as found, fixed and left.

## Tests

- **The record:**
  - nothing is written when no record is open;
  - a job writes `begin`, its steps and `end`, and a failing job's `end` carries its line;
  - every one of the stand-in thinker's tries is counted, including one with no JSON and one the schema refuses;
  - no line holds the key a key thinker was given.
- **The summary,** from hand-written records and reports:
  - the counts and medians;
  - the comparison with an earlier run, including a prompt missing from one of them;
  - ratings kept when the summary is written again, and read from the earlier run.
- **`testset.json`:** the ids are unique, every `sha256` is 64 hex characters, every file has a licence page and a credit, and each of the five modes and four formats is covered.
- **One prompt end to end:** a run of one prompt with no material and the stand-in thinker writes a record and a summary. It is skipped where CI lacks what the build needs.
- No test downloads anything.

## How we know it worked

- A video made in the app has a `run.jsonl` holding every job, step and request, and the build's checks.
- The first real run of the set, with Satwik's OK, gives a summary with every count and time filled in, and Satwik types his ratings into it.
- The first run's times answer the two questions the easy-flow design left to measuring: how many key frames a card can carry, and how many fix rounds a build can afford.

## Left to the builder

- The exact files for each prompt, within the table above, and the prompts' final words, for Satwik to correct.
- The names inside `run_record.py`, and how the summary's tables are laid out.
- Reusing `look_at`'s two checks of a look answer (findings inside the video, scenes that exist) as one function, so the test set and `--look-at` share them.

## Frameflow's calls, for Satwik to check

- The record is appended one line per event, in `run.jsonl`.
- The commit stands in for a hash of each request template, because the requests have no templates apart from code.
- For an agent, the record names the agent and its version, not a model Frameflow can't know.
- Test runs remove the plan's open questions and go on with Frameflow's guesses, and the summary counts the questions.
- There's no seed per prompt until the look cards reach the app's flow: nothing else in Frameflow is random, and a thinker can't be seeded.
- The ten prompts above.
- The material is kept in `output/testset/material/`, beside the runs, rather than in the user's cache folder. Only the smallest copy of at least 720 pixels is taken, and footage is a few minutes at most.
- The full MP4 is rendered for watching. The look judge still looks at the preview, as it does today.
- Ratings are typed into the summary itself.
- `--only` runs part of the set, and a prompt that stops doesn't stop the set.
- The look judge runs only with a thinker that can see.
- The first-cut, shorts and edit skills keep no record yet.
