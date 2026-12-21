# Measuring Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every video made through the app or the `produce` skill keeps a record of its run in its own folder, and one command runs ten test prompts and writes a summary that compares the run with the last one.

**Architecture:** A small module, `project/run_record.py`, appends one JSON line per event to `run.jsonl` in the video's folder. Two command lines open it once per job: `app_think.main` (the app's thinking jobs) and `produce.main` (the app's build and the skill's stages). Lines are added by the two `==>` printers, the thinkers' try loops, the build and the direction step. `project/testset.py` runs the prompts in `project/testset.json` through the app's own functions in-process, one job per call, then writes `summary.md` from the records.

**Tech Stack:** Python 3.13 standard library (`json`, `subprocess` for git, `statistics`, `datetime`), the existing `project.transcribe._download`, `unittest`.

**Spec:** `docs/superpowers/specs/2026-12-19-measuring-design.md`, which is part 1 of `docs/superpowers/specs/2026-12-03-easy-flow-quality-design.md`.

## Before Task 1

- Make a branch `measuring` from `master` (`9fe542d`).
- Commit the two approved specs, this plan, and the remaining-work plan brought up to date (measuring next, R1 and R2 done):

```bash
git add docs/superpowers/specs/2026-12-03-easy-flow-quality-design.md docs/superpowers/specs/2026-12-19-measuring-design.md docs/superpowers/plans/2026-12-22-measuring.md docs/superpowers/plans/2026-11-27-remaining-work.md
git commit -m "Design and plan measuring: a record of every run and a test set" -- docs/superpowers/specs/2026-12-03-easy-flow-quality-design.md docs/superpowers/specs/2026-12-19-measuring-design.md docs/superpowers/plans/2026-12-22-measuring.md docs/superpowers/plans/2026-11-27-remaining-work.md
```

## Global Constraints

- Any record or summary leaving the machine is an anti-goal: nothing uploads.
- No record line holds a key. An error is redacted with `thinkers.redact` before it is written.
- No record may change what a video is built from: nothing reads `run.jsonl` during a build.
- Test material is "public domain or CC0" only, each file with its licence page and credit. Nothing downloaded is committed, and nothing is downloaded without Satwik's OK.
- The repository is public: no personal path in code, tests, fixtures or commit messages.
- English only for now: the prompts and their material are in English.
- "CI has no Piper, no Pillow and no thinker." Tests use `StandInThinker` and hand-written records, and no test downloads anything or runs an agent.
- No real agent, model or key runs without Satwik's OK, and `FRAMEFLOW_LIVE_AGENT` is never set.
- Each edited file keeps its line endings, because the tree mixes CRLF and LF. New files are LF.
- Tests run as `python -m unittest discover -s tests -p "test_<name>.py"`, and the whole suite as `python -m unittest discover -s tests`. `tests` is not a package; tests import each other by module name (`from test_app_think import _main`), as `test_produce` does.
- Commits are made by path (`git commit -m "..." -- <paths>`), in the repository's plain style, with no Co-Authored-By or AI-credit line. No push.

## Review Focus

1. **A job killed from outside** (the app's Stop, a closed window) leaves no `end` line. Its last step must not be stretched to the next job's `begin`, and a record that ends without an `end` counts as stopped. (Task 5)
2. **Any script in a record on Windows**, such as a curly quote, a dash or an é in a problem line or a step's name, is written and read as UTF-8, whatever the code page. (Tasks 1 and 5)
3. **A line the reader doesn't know** is skipped, never an error. That covers an event kind a later part adds (`fix`, `suggestion`) and a last line half-written by a crash. (Tasks 1 and 5)
4. **No git** (Frameflow copied without `.git`, or git missing): `frameflow` is null, the run folder ends in `-no-git`, and the summary leaves out the changed files. (Tasks 1, 5 and 6)
5. **A rating typed wrong** (`4/5`, `six`, `0`) isn't counted, and stays as typed when the summary is written again. (Task 5)

---

### Task 1: The record

**Files:**
- Create: `project/run_record.py`
- Test: `tests/test_run_record.py` (new)

**Interfaces:**
- Produces:
  - `RECORD_FILE = "run.jsonl"`
  - `job(folder: Path, name: str, thinker: str | None = None, secret: str | None = None)`: a context manager, and the process's open record while it is open.
    - On entry it writes `begin`, with `job`, `frameflow` and `thinker` (only when given).
    - On exit it writes `end` (`{"ok": true}`) and opens again whatever record was open before (usually none).
    - When the job raises, it writes `{"ok": false, "error": line}` and re-raises. The line is the exception's text (its type's name when empty), redacted with `thinkers.redact(text, secret)` and cut to one line of at most 300 characters by `thinkers._line`.
  - `mark(name: str) -> None`: a `step` line with `name` in the open record. It does nothing with none open.
  - `event(kind: str, **fields) -> None`: a line `{"at", "event": kind, **fields}` in the open record. It does nothing with none open.
  - `read(folder: Path) -> list[dict]`: the record's lines. A line that isn't JSON is skipped, and with no file the result is `[]`.
  - `frameflow() -> dict | None`: `{"commit": <git rev-parse --short HEAD>, "changed": <git status --porcelain -- project creative is not empty>}`, both run in the repository root. It returns `None` when git is missing or fails.
- Rules:
  - `at` is `datetime.now().astimezone().isoformat(timespec="milliseconds")`.
  - Lines are appended as UTF-8 with `ensure_ascii=False`.
  - Lines wait in memory until the folder exists. When the job ends with its folder still missing, they are dropped and no folder is made.
  - Ruling against the design: the design has `produce --prepare` make its folder before it opens the record. Lines that wait in memory do the same job without that. A refused prepare then makes nothing, which keeps today's "refused before anything was made" (`test_produce.TestDirectionInProduce.test_an_unknown_project_is_refused_at_prepare`).
  - `run_record` imports nothing from `project` at the top, because `thinkers` will import it. It imports `thinkers` inside the error branch, with a one-line comment saying why.

- [ ] **Step 1: Write the failing tests**

`TestTheRecord` in `tests/test_run_record.py`. Its `setUp` makes a temporary folder, `self.folder`. `KEY = "sk-test-0123456789abcdef"` is defined at module level.

```python
def test_nothing_is_written_without_a_job(self):
    run_record.mark("Preparing the material")
    run_record.event("answer", attempts=[], ok=True)
    self.assertEqual(list(self.folder.iterdir()), [])

def test_a_job_writes_its_begin_its_steps_and_its_end(self):
    with run_record.job(self.folder, "app_think start", thinker="Stand-in thinker"):
        run_record.mark("Preparing the material")
    lines = run_record.read(self.folder)
    self.assertEqual([l["event"] for l in lines], ["begin", "step", "end"])
    self.assertEqual((lines[0]["job"], lines[0]["thinker"]), ("app_think start", "Stand-in thinker"))
    self.assertIn("frameflow", lines[0])
    self.assertEqual(lines[1]["name"], "Preparing the material")
    self.assertEqual(lines[2], {"at": lines[2]["at"], "event": "end", "ok": True})
    self.assertTrue(all(datetime.fromisoformat(l["at"]).tzinfo for l in lines))

def test_a_failing_job_ends_with_its_line_and_still_fails(self):
    with self.assertRaises(ValueError), run_record.job(self.folder, "produce --build"):
        raise ValueError("the storyboard\nneeds fixing")
    end = run_record.read(self.folder)[-1]
    self.assertEqual((end["event"], end["ok"], end["error"]), ("end", False, "the storyboard needs fixing"))

def test_the_end_never_holds_the_key(self):
    with self.assertRaises(RuntimeError), run_record.job(self.folder, "app_think start", secret=KEY):
        raise RuntimeError(f"401 for {KEY}: invalid x-api-key ...{KEY[8:]}")
    text = (self.folder / run_record.RECORD_FILE).read_text(encoding="utf-8")
    self.assertNotIn(KEY, text)
    self.assertNotIn("0123456789", text)

def test_lines_wait_until_the_folder_exists(self):
    later = self.folder / "video"
    with run_record.job(later, "produce --prepare"):
        run_record.mark("Preparing the material")
        self.assertFalse(later.exists())
        later.mkdir()
        run_record.mark("Transcribing")
    self.assertEqual([l["event"] for l in run_record.read(later)], ["begin", "step", "step", "end"])

def test_a_job_whose_folder_never_appears_makes_nothing(self):
    never = self.folder / "refused"
    with self.assertRaises(ValueError), run_record.job(never, "produce --prepare"):
        raise ValueError("no such project")
    self.assertFalse(never.exists())

def test_any_script_is_kept_as_written(self):                                      # Review Focus 2
    with run_record.job(self.folder, "j"):
        run_record.mark("Writing “Café — naïve” ✓")
    self.assertEqual(run_record.read(self.folder)[1]["name"], "Writing “Café — naïve” ✓")

def test_a_half_written_line_is_skipped(self):                                     # Review Focus 3
    with run_record.job(self.folder, "j"):
        pass
    with open(self.folder / run_record.RECORD_FILE, "a", encoding="utf-8") as f:
        f.write('{"at": "2026-12-2')
    self.assertEqual(len(run_record.read(self.folder)), 2)

@unittest.skipUnless(shutil.which("git"), "needs git")
def test_frameflow_is_the_commit(self):
    found = run_record.frameflow()
    self.assertRegex(found["commit"], "^[0-9a-f]{7,}$")
    self.assertIsInstance(found["changed"], bool)

def test_without_git_frameflow_is_nothing(self):                                   # Review Focus 4
    with mock.patch.object(run_record.subprocess, "run", side_effect=FileNotFoundError):
        self.assertIsNone(run_record.frameflow())
```

- [ ] **Step 2: Run the tests to watch them fail**

Run: `python -m unittest discover -s tests -p "test_run_record.py"`
Expected: an ERROR that it cannot import `run_record`.

- [ ] **Step 3: Implement `project/run_record.py` as its Interfaces say**

- [ ] **Step 4: Run the tests to watch them pass**

Run: `python -m unittest discover -s tests -p "test_run_record.py"`
Expected: OK, 10 tests.

- [ ] **Step 5: Commit**

```bash
git add project/run_record.py tests/test_run_record.py
git commit -m "Keep a record of each job in the video's folder" -- project/run_record.py tests/test_run_record.py
```

### Task 2: Each answer's tries in the record

**Files:**
- Modify: `project/thinkers.py` (`_fix_rounds`, `KeyThinker.answer`, `found_agents`; add `label` and `_version`)
- Test: `tests/test_run_record.py` (add `TestAnswersInTheRecord`)

**Interfaces:**
- Consumes: `run_record.job`, `run_record.event`, `run_record.read` from Task 1.
- Produces:
  - **The `answer` line:** each `Thinker.answer` call writes one, through `run_record.event("answer", attempts=[...], ok=bool)`, in a `finally`, so it is written however the call ends.
    - Each try is `{"seconds": <rounded to 2 places>, "problems": [<each problem cut by _line>]}`, and the accepted try's list is empty.
    - A try that raises is recorded with its seconds, and its one problem is the error's line, then `ok` is false. For an agent or the stand-in, that line is `_line(str(e))`. For a key it is the line of the `ThinkError` that `KeyThinker.answer` raises, which is already redacted, never the raw SDK error.
    - Running out of fix rounds adds no try of its own. The last try already holds its problems, so an answer out of rounds has `MAX_FIX_ROUNDS + 1` tries. For a key, that is the provider's "valid submission" error, which `KeyThinker.answer` already tells apart.
  - **`label(thinker: Thinker) -> str`:** for an `AgentThinker`, its name and the version its command gives (`"Fake agent 2.1.0"`), or just the name when it gives none. For any other thinker, its `name` (a key's name already says its service and model).
  - **`_version(path: str) -> str | None`:** `found_agents`' own reading of `--version`, moved out so that `found_agents` and `label` share it.
- Rules:
  - `thinkers` imports `run_record` at the top.
  - For a key, a try is one submission that the `checked` callback sees. Put a `ponytail:` comment saying that a reply with no tool call is retried inside the provider, so it shows as a longer try rather than a try of its own.

- [ ] **Step 1: Write the failing tests**

`TestAnswersInTheRecord` in `tests/test_run_record.py` imports `SCHEMA`, `refuse_zero`, `_FakeClaude` and `KEY` from `test_thinkers`.

```python
def answered(self, thinker):
    with run_record.job(self.folder, "j"), contextlib.suppress(ThinkError):
        thinker.answer("system", "request", SCHEMA, refuse_zero)
    return [l for l in run_record.read(self.folder) if l["event"] == "answer"]

def test_every_try_is_counted_with_its_problems(self):
    [line] = self.answered(StandInThinker(["no json here", {"a": "one"}, {"a": 0}, {"a": 1}]))
    problems = [t["problems"] for t in line["attempts"]]
    self.assertEqual(len(problems), 4)
    self.assertIn("json block", problems[0][0])
    self.assertIn("is not of type 'integer'", problems[1][0])
    self.assertEqual(problems[2:], [["a must not be 0"], []])
    self.assertTrue(line["ok"])
    self.assertTrue(all(t["seconds"] >= 0 for t in line["attempts"]))

def test_an_answer_out_of_fix_rounds_is_not_ok(self):
    [line] = self.answered(StandInThinker([{"a": 0}] * (MAX_FIX_ROUNDS + 1)))
    self.assertEqual((len(line["attempts"]), line["ok"]), (MAX_FIX_ROUNDS + 1, False))

def test_a_try_that_stops_is_recorded_with_its_line(self):
    [line] = self.answered(StandInThinker([]))
    self.assertEqual(line["attempts"][0]["problems"], ["The stand-in thinker has no answers left."])
    self.assertFalse(line["ok"])

def test_a_key_thinkers_tries_are_counted(self):
    with mock.patch("anthropic.Anthropic", return_value=_FakeClaude({"a": 0}, {"a": 1})):
        thinker = KeyThinker("anthropic", KEY)
    [line] = self.answered(thinker)
    self.assertEqual([t["problems"] for t in line["attempts"]], [["a must not be 0"], []])

def test_a_thinker_is_named_with_its_version(self):
    self.assertEqual(thinkers.label(StandInThinker([])), "Stand-in thinker")
    agent = AgentThinker(Agent("fake", "Fake agent", "fake"))
    with mock.patch.object(thinkers, "_version", return_value="2.1.0"):
        self.assertEqual(thinkers.label(agent), "Fake agent 2.1.0")
    with mock.patch.object(thinkers, "_version", return_value=None):
        self.assertEqual(thinkers.label(agent), "Fake agent")
```

- [ ] **Step 2: Run the tests to watch them fail**

Run: `python -m unittest discover -s tests -p "test_run_record.py"`
Expected: FAIL. No `answer` lines are written, so the unpacking raises `ValueError`, and `thinkers.label` doesn't exist.

- [ ] **Step 3: Record each try in `_fix_rounds` and `KeyThinker.answer`, and add `label` and `_version` to `project/thinkers.py`**

- [ ] **Step 4: Run these tests and the thinker tests to watch them pass**

Run: `python -m unittest discover -s tests -p "test_run_record.py"`, then `python -m unittest discover -s tests -p "test_thinkers.py"`
Expected: OK both times.

- [ ] **Step 5: Commit**

```bash
git add project/thinkers.py tests/test_run_record.py
git commit -m "Record each answer's tries and their problems" -- project/thinkers.py tests/test_run_record.py
```

### Task 3: Each job, build check and shown hand in the record

**Files:**
- Modify: `project/app_think.py` (`main`, `_step`), `project/produce.py` (`main`, `_build`), `project/first_cut.py` (`_step`), `project/direction.py` (`advance`)
- Test: `tests/test_run_record.py` (add `TestJobsInTheRecord`), `tests/test_produce.py` (`TestBuildingTheProject`), `tests/test_direction.py` (`TestDirectionStep`)

**Interfaces:**
- Consumes: `run_record.job`, `mark`, `event` and `read` (Task 1), and `thinkers.label` (Task 2).
- Produces:
  - **`app_think.main`:** every command except `test` is one job. It is named `"app_think <command>"`, with `thinker=label(thinker)` and `secret=env.get("FRAMEFLOW_KEY")`, and it opens once the thinker is chosen. A failure to choose a thinker writes no record, because nothing was thought or made.
  - **`produce.main`:** every stage is one job named `"produce --<stage>"`. Only `--concept`, `--choose` and `--reroll` add their value (`"produce --choose c2"`). `--prepare`'s prompt and `--pin`'s words are left out, because they can be long and the folder keeps them. With no stage it is `"produce --build"`. The job wraps the dispatch inside the existing `try`, so its `end` is written before the error is printed.
  - **The step printers:** `first_cut._step(message)` and `app_think._step(text)` also call `run_record.mark` with the same words.
  - **`produce._build`:** after the report's first write, it calls `run_record.event("checks", seconds=report["seconds"], target_seconds=report["target_seconds"], picture=report["picture"], joins=report["joins"])`.
  - **`direction.advance`:** before it returns a checked hand's text, it calls `run_record.event("hand", cards=[{"id": c["id"], "kind": c["kind"], "name": c["name"]} for c in hand["cards"]])`.
- Ruling against the design's table: the `hand` line carries each card's `kind` (lead, challenger, pick or standard) in place of a separate `lead` field. That keeps both the rolled lead and Frameflow's pick, with one field fewer.

- [ ] **Step 1: Write the failing tests**

`TestJobsInTheRecord(test_app_think._Plan)` in `tests/test_run_record.py`, which uses `_main`, `PROMPT` and `DRAFT` from `test_app_think`:

```python
def test_an_app_job_is_recorded(self):
    code, _, _ = _main(self.root, "start", self.folder, "--prompt", PROMPT, answers=[DRAFT])
    self.assertEqual(code, 0)
    lines = run_record.read(self.folder)
    self.assertEqual((lines[0]["event"], lines[0]["job"], lines[0]["thinker"]),
                     ("begin", "app_think start", "Stand-in thinker"))
    steps = [l["name"] for l in lines if l["event"] == "step"]
    self.assertEqual(steps[:2], ["Preparing the material", "Writing the plan with Stand-in thinker"])
    self.assertEqual([l["ok"] for l in lines if l["event"] == "answer"], [True])
    self.assertEqual((lines[-1]["event"], lines[-1]["ok"]), ("end", True))

def test_no_line_holds_the_key(self):
    client = _FakeClaude(RuntimeError(f"401 for {KEY}: invalid x-api-key ...{KEY[8:]}"))
    with mock.patch("anthropic.Anthropic", return_value=client):
        code, _, _ = _main(self.root, "start", self.folder, "--prompt", PROMPT,
                           FRAMEFLOW_THINKER="key", FRAMEFLOW_SERVICE="anthropic", FRAMEFLOW_KEY=KEY)
    self.assertEqual(code, 1)
    text = (self.folder / run_record.RECORD_FILE).read_text(encoding="utf-8")
    self.assertNotIn(KEY, text)
    self.assertNotIn("0123456789", text)

def test_a_produce_stage_is_recorded_by_its_name(self):
    self.folder.mkdir()
    for args, name in ((["--render"], "produce --render"), (["--choose", "c2"], "produce --choose c2")):
        with mock.patch("sys.argv", ["produce", str(self.folder), *args]), self.assertRaises(SystemExit), \
                contextlib.redirect_stdout(io.StringIO()):
            produce.main()
        begin, end = [l for l in run_record.read(self.folder) if l["event"] in ("begin", "end")][-2:]
        self.assertEqual((begin["job"], end["ok"]), (name, False))
```

Add to `TestBuildingTheProject` in `tests/test_produce.py`, with the inputs and board of `test_a_build_with_no_recording_heard_does_not_listen`:

```python
def test_a_build_records_its_checks(self):
    with run_record.job(self.folder, "produce --build"):
        self._built(inputs, board)
    report = json.loads((self.folder / produce.REPORT_FILE).read_text())
    lines = run_record.read(self.folder)
    [checks] = [l for l in lines if l["event"] == "checks"]
    keys = ("seconds", "target_seconds", "picture", "joins")
    self.assertEqual({k: checks[k] for k in keys}, {k: report[k] for k in keys})
    self.assertIn("Building the project", [l["name"] for l in lines if l["event"] == "step"])
```

Add to `TestDirectionStep` in `tests/test_direction.py`:

```python
def test_a_shown_hand_is_recorded(self):
    _, hand = self._to_hand()
    with run_record.job(self.video, "produce --direction"):
        direction.advance(self.video, BRIEF, self.inputs)
    [shown] = [l for l in run_record.read(self.video) if l["event"] == "hand"]
    self.assertEqual(shown["cards"], [{"id": c["id"], "kind": c["kind"], "name": c["name"]} for c in hand["cards"]])
```

- [ ] **Step 2: Run the tests to watch them fail**

Run: `python -m unittest discover -s tests -p "test_run_record.py"`, then `-p "test_produce.py"` and `-p "test_direction.py"`
Expected: FAIL. No `run.jsonl` is written by the mains, and no `checks` or `hand` lines exist.

- [ ] **Step 3: Open the jobs in both mains, mark the steps in both printers, and write `checks` and `hand`, as the Interfaces say**

- [ ] **Step 4: Run the whole suite to watch it pass**

Run: `python -m unittest discover -s tests`
Expected: OK, with the usual skips and no new failures.

- [ ] **Step 5: Commit**

```bash
git add project/app_think.py project/produce.py project/first_cut.py project/direction.py tests/test_run_record.py tests/test_produce.py tests/test_direction.py
git commit -m "Record each app job, produce stage, build's checks and shown hand" -- project/app_think.py project/produce.py project/first_cut.py project/direction.py tests/test_run_record.py tests/test_produce.py tests/test_direction.py
```

### Task 4: The test set's file and its material

**Files:**
- Create: `project/testset.py`
- Test: `tests/test_testset.py` (new)

**Interfaces:**
- Produces:
  - **Locations:** `SET_FILE = Path(__file__).with_name("testset.json")`, `RUNS = REPO_ROOT / "output" / "testset"` and `MATERIAL = RUNS / "material"`.
  - **Allowed values:** `MODES = ("stop", "show", "persuade", "teach", "tell")`, `FORMATS = ("reel", "youtube", "pitch", "product-ad")`, `ROLES = ("footage", "asset", "music")` and `SHAPES = ("9:16", "16:9", "1:1")`.
  - **`testset.json`'s shape:** `{"prompts": [{"id", "prompt", "shape", "mode", "format", "material": [{"role", "url", "sha256", "licence", "credit"}]}]}`.
  - **`TestsetError(Exception)`:** one plain line for Satwik to read.
  - **`load() -> list[dict]`:** `SET_FILE`'s `prompts`, read as UTF-8.
  - **`check_set(prompts: list[dict]) -> list[str]`:** one plain line per problem:
    - an id that isn't lowercase letters, digits and dashes;
    - an id used twice (`"<id> is used twice"`);
    - a shape, mode or format that isn't one of the allowed values;
    - for a material file: a role that isn't one of `ROLES`, a `url` or `licence` that isn't `https://`, a `sha256` that isn't 64 lowercase hex characters, a `url` with no file name at its end, or an empty `credit`;
    - then, exactly, `"no prompt's mode is <mode>"` for each mode no prompt has, and `"no prompt's format is <format>"` for each format no prompt has.
  - **`fetch(entry: dict) -> Path`:** the file at `MATERIAL / entry["sha256"][:12] / <the url's last path part, unquoted>`. When it's missing, `fetch` downloads it with `_download(url, dest, sha256)`, which is `project.transcribe._download` imported into `testset`, so tests patch `testset._download`. A file already there is used as it is.

- [ ] **Step 1: Write the failing tests**

In `tests/test_testset.py`, whose class for these tests has a `setUp` that makes a temporary folder, `self.root`:

```python
GOOD = {"id": "moon-steps", "prompt": "15 seconds that stop the scroll: the first steps on the Moon",
        "shape": "9:16", "mode": "stop", "format": "reel", "material": [
            {"role": "footage", "url": "https://images-assets.nasa.gov/video/x/x~small.mp4", "sha256": "a" * 64,
             "licence": "https://www.nasa.gov/nasa-brand-center/images-and-media/", "credit": "NASA"}]}


def covering() -> list[dict]:
    """A sound set: GOOD, then one prompt for each other mode, so every mode and every format is covered."""
    return [GOOD] + [dict(GOOD, id=f"p-{mode}", mode=mode, format=fmt) for mode, fmt in
                     zip(("show", "persuade", "teach", "tell"), ("youtube", "pitch", "product-ad", "reel"))]

def test_a_sound_set_has_no_problems(self):
    self.assertEqual(testset.check_set(covering()), [])

def test_a_broken_set_says_what_is_wrong(self):
    bad_file = dict(GOOD["material"][0], sha256="xyz", credit="", url="http://example.com/")
    problems = testset.check_set(covering() + [dict(GOOD), dict(GOOD, id="Bad Id", shape="4:3", material=[bad_file])])
    for words in ("moon-steps is used twice", "Bad Id", "4:3", "sha256", "credit", "https"):
        self.assertTrue(any(words in p for p in problems), (words, problems))

def test_a_set_that_leaves_out_a_mode_or_a_format_says_which(self):
    self.assertIn("no prompt's mode is teach", testset.check_set([p for p in covering() if p["mode"] != "teach"]))
    self.assertIn("no prompt's format is pitch", testset.check_set([p for p in covering() if p["format"] != "pitch"]))

def test_material_is_fetched_once_and_checked(self):
    entry = GOOD["material"][0]

    def download(url, dest, sha256):
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"video")
        return dest
    with mock.patch.object(testset, "MATERIAL", self.root), \
            mock.patch.object(testset, "_download", side_effect=download) as got:
        first, second = testset.fetch(entry), testset.fetch(entry)
    self.assertEqual(first, self.root / ("a" * 12) / "x~small.mp4")
    self.assertEqual(second, first)
    got.assert_called_once_with(entry["url"], first, entry["sha256"])
```

- [ ] **Step 2: Run the tests to watch them fail**

Run: `python -m unittest discover -s tests -p "test_testset.py"`
Expected: an ERROR that it cannot import `testset`.

- [ ] **Step 3: Implement `project/testset.py`'s constants, `TestsetError`, `load`, `check_set` and `fetch`**

- [ ] **Step 4: Run the tests to watch them pass**

Run: `python -m unittest discover -s tests -p "test_testset.py"`
Expected: OK, 4 tests.

- [ ] **Step 5: Commit**

```bash
git add project/testset.py tests/test_testset.py
git commit -m "Check the test set's file, and fetch its material once" -- project/testset.py tests/test_testset.py
```

### Task 5: Counting each test video and writing the summary

**Files:**
- Modify: `project/testset.py` (add `counts`, `totals`, `ratings`, `summary`)
- Test: `tests/test_testset.py` (add `TestCounts`, `TestSummary`)

**Interfaces:**
- Consumes: `run_record.read` (Task 1), `testset.load` (Task 4), `produce.BRIEF_FILE`, `produce.LOOK_DIR` and `produce.project_path`.
- Produces:
  - **`counts(folder: Path) -> dict`**, with exactly these keys. A line of an unknown kind is ignored.
    - `requests`: the number of `answer` lines.
    - `fix_rounds`: across answers, the sum of `len(attempts) - 1`.
    - `out_of_rounds`: the answers that aren't `ok`.
    - `questions`: the length of the `questions` line's `removed`, or `0` without one.
    - `picture_problems`: the length of the last `checks` line's `picture["problems"]`. `None` when the picture check was skipped, or there's no `checks` line.
    - `suspect_joins`: the length of `joins["suspect"]`, `0` when `joins` is null, and `None` when the check was skipped or there's no `checks` line.
    - `seconds` and `target_seconds`: the last `checks` line's values, else `None`.
    - `verdict`: `look/look.json`'s verdict, else `None`.
    - `mode`: `brief.json`'s mode, else `None`.
    - `stopped`: the last `end`'s `error` when that `end` isn't ok. Exactly `"it stopped before its job ended"` when the last line isn't an `end`. `None` otherwise, so a job that failed and was then tried again successfully doesn't count.
    - `thinking`: the seconds of every try, added up.
    - `building`: the seconds from `begin` to `end` of the jobs `"testset build"` and `"testset render"`.
    - `total`: the seconds from the first line to the last.
    - `steps`: `{name: [seconds, ...]}`. A step lasts until the next line, unless that line is a `begin`; then its time is unknown and left out.
  - **`totals(each: dict[str, dict], rated: dict[str, int]) -> dict`:**
    - sums, with `None` counted as 0, of `requests`, `fix_rounds`, `out_of_rounds`, `questions`, `picture_problems` and `suspect_joins`;
    - sums of `seconds` and `target_seconds` over the videos that were built (whose `seconds` isn't `None`), so a video that stopped early doesn't make the set look short;
    - `stopped`, `good` and `fix`: how many videos stopped, and how many got each verdict;
    - `median_total`: `statistics.median` of `total`;
    - `rating`: the mean of the ratings of the ids in `each`, or `None` when there are none;
    - `steps`: for each step's name, `{"median": ..., "longest": ...}` over every video's times for it.
  - **`ratings(text: str) -> dict[str, int]`:** for each line `- <id>: <1 to 5>`, the id and its number. Any other line is unrated.
  - **`summary(run_dir: Path) -> Path`:** writes `run_dir / "summary.md"` as UTF-8 and returns its path.
    - **What it counts:** each subfolder of `run_dir` that holds a record.
    - **Sections, in this order:** `## The run`, `## This run against the last`, `## Each video`, `## Time per step`, `## What stopped`, `## Ratings`. Each holds what the design's section 3 says. Table layout is the builder's choice.
    - **Ratings section:** the line `Type 1 to 5 in place of each _ after watching the video.`, then one line per video: `- <id>: _` for a new one, or the line exactly as it was typed when the file already had it.
    - **The last run:** the newest sibling folder whose name sorts before `run_dir`'s and that has a `summary.md`. Its ratings are read from that `summary.md`. It's compared over the ids in both runs, and the comparison says how many it left out, and which, exactly: `Left out of this comparison, not in both runs: <how many> (<ids, comma-separated>).`
    - **The comparison's table:** the columns are `| | <the last run's folder name> | this run |`, with one row per measure. The ratings' row reads `| Average rating | <last> | <this> |`, each to one decimal place, or `–` with no ratings.
    - **Each video:** a missing verdict reads `not judged`, and its MP4 is `produce.project_path(folder, brief).with_suffix(".mp4")`.
    - **Changed files:** the output of `git diff --name-only <last run's commit> <this run's commit> -- project creative`, with the commits taken from each run's first `begin`. It's left out when either commit is unknown or git fails.
    - **Meant mode and format:** from `load()`, by id.

- [ ] **Step 1: Write the failing tests**

A helper `_record(folder, *lines)` makes the folder if needed and writes `run.jsonl` afresh, putting `at`, a base time plus `t` seconds, in place of each line's `t`. `TestCounts.setUp` names `self.video`, a folder inside a temporary one.

```python
def test_a_finished_video_is_counted(self):
    _record(self.video,
            {"t": 0, "event": "begin", "job": "testset start"}, {"t": 0, "event": "step", "name": "Writing the plan"},
            {"t": 50, "event": "answer", "ok": True, "attempts": [{"seconds": 30.0, "problems": ["x"]},
                                                                 {"seconds": 20.0, "problems": []}]},
            {"t": 50, "event": "questions", "removed": ["Q1", "Q2"]}, {"t": 51, "event": "end", "ok": True},
            {"t": 60, "event": "begin", "job": "testset build"}, {"t": 60, "event": "step", "name": "Building the project"},
            {"t": 80, "event": "checks", "seconds": 14.5, "target_seconds": 15,
             "picture": {"looked": 5, "problems": [{"at": 2.0, "what": "black"}]},
             "joins": {"checked": 2, "suspect": [{"at": 4.0}]}},
            {"t": 90, "event": "end", "ok": True})
    (self.video / "brief.json").write_text(json.dumps({"mode": "stop"}), encoding="utf-8")
    (self.video / "look").mkdir()
    (self.video / "look" / "look.json").write_text(json.dumps({"verdict": "fix", "findings": []}), encoding="utf-8")
    c = testset.counts(self.video)
    self.assertEqual({k: c[k] for k in ("requests", "fix_rounds", "out_of_rounds", "questions", "picture_problems",
                                        "suspect_joins", "seconds", "target_seconds", "verdict", "mode", "stopped")},
                     {"requests": 1, "fix_rounds": 1, "out_of_rounds": 0, "questions": 2, "picture_problems": 1,
                      "suspect_joins": 1, "seconds": 14.5, "target_seconds": 15, "verdict": "fix", "mode": "stop",
                      "stopped": None})
    self.assertEqual((c["thinking"], c["building"], c["total"]), (50.0, 30.0, 90.0))
    self.assertEqual(c["steps"], {"Writing the plan": [50.0], "Building the project": [20.0]})

def test_a_failed_job_is_where_it_stopped(self):
    _record(self.video, {"t": 0, "event": "begin", "job": "testset approve"},
            {"t": 5, "event": "end", "ok": False, "error": "The plan's facts need fixing"})
    self.assertEqual(testset.counts(self.video)["stopped"], "The plan's facts need fixing")

def test_a_job_killed_from_outside_does_not_run_on_into_the_next(self):              # Review Focus 1
    _record(self.video, {"t": 0, "event": "begin", "job": "app_think start"}, {"t": 0, "event": "step", "name": "A"},
            {"t": 100, "event": "begin", "job": "app_think start"}, {"t": 100, "event": "step", "name": "B"},
            {"t": 110, "event": "end", "ok": True})
    c = testset.counts(self.video)
    self.assertEqual((c["steps"], c["stopped"]), ({"B": [10.0]}, None))
    _record(self.video, {"t": 0, "event": "begin", "job": "testset build"}, {"t": 0, "event": "step", "name": "A"})
    self.assertEqual(testset.counts(self.video)["stopped"], "it stopped before its job ended")

def test_lines_from_later_parts_are_left_alone(self):                                # Review Focus 3
    _record(self.video, {"t": 0, "event": "begin", "job": "testset build"},
            {"t": 1, "event": "fix", "what": "moved the title"}, {"t": 2, "event": "end", "ok": True})
    self.assertEqual(testset.counts(self.video)["requests"], 0)

def test_the_set_is_added_up(self):
    each = {"a": {"requests": 2, "fix_rounds": 1, "out_of_rounds": 0, "questions": 1, "picture_problems": None,
                  "suspect_joins": 0, "seconds": 14.0, "target_seconds": 15, "verdict": "good", "stopped": None,
                  "total": 60.0, "steps": {"Building the project": [10.0, 30.0]}},
            "b": {"requests": 3, "fix_rounds": 0, "out_of_rounds": 1, "questions": 0, "picture_problems": 2,
                  "suspect_joins": None, "seconds": None, "target_seconds": 20, "verdict": None,
                  "stopped": "it broke", "total": 120.0, "steps": {"Building the project": [20.0]}}}
    t = testset.totals(each, {"a": 4, "b": 2, "z": 5})
    keys = ("requests", "fix_rounds", "out_of_rounds", "questions", "picture_problems", "suspect_joins",
            "seconds", "target_seconds", "stopped", "good", "fix")
    self.assertEqual({k: t[k] for k in keys},
                     {"requests": 5, "fix_rounds": 1, "out_of_rounds": 1, "questions": 1, "picture_problems": 2,
                      "suspect_joins": 0, "seconds": 14.0, "target_seconds": 15, "stopped": 1, "good": 1, "fix": 0})
    self.assertEqual((t["median_total"], t["rating"]), (90.0, 3.0))
    self.assertEqual(t["steps"], {"Building the project": {"median": 20.0, "longest": 30.0}})
```

In `TestSummary`, `setUp` makes `self.runs`, and `load` is patched to return prompts `a`, `b` and `c` (made with `dict(GOOD, id=...)`). A helper `_video(run_dir, id, commit)` writes a finished record whose first `begin` has `"frameflow": {"commit": commit, "changed": False}`, or `None` when `commit` is `None`.

```python
def test_a_summary_compares_with_the_last_run_and_keeps_ratings(self):
    old, new = self.runs / "2026-12-20-100000-aaaaaaa", self.runs / "2026-12-21-100000-bbbbbbb"
    for run, ids in ((old, "ab"), (new, "ac")):
        for id in ids:
            _video(run, id, run.name[-7:])
    rated = testset.summary(old)
    rated.write_text(rated.read_text(encoding="utf-8").replace("- a: _", "- a: 4").replace("- b: _", "- b: 2"),
                     encoding="utf-8")
    old_ratings = testset.ratings(rated.read_text(encoding="utf-8"))
    self.assertEqual(testset.totals({"a": testset.counts(old / "a")}, old_ratings)["rating"], 4.0)
    with mock.patch.object(testset.subprocess, "run", return_value=mock.Mock(returncode=0, stdout="")):
        text = testset.summary(new).read_text(encoding="utf-8")
        self.assertIn("2026-12-20-100000-aaaaaaa", text)
        self.assertIn("Left out of this comparison, not in both runs: 2 (b, c).", text)
        self.assertIn("| Average rating | 4.0 | – |", text)        # the last run's, read from its summary
        self.assertIn("- a: _", text)
        path = new / "summary.md"
        path.write_text(text.replace("- a: _", "- a: 5").replace("- c: _", "- c: six"), encoding="utf-8")
        again = testset.summary(new).read_text(encoding="utf-8")
    self.assertIn("| Average rating | 4.0 | 5.0 |", again)
    self.assertIn("- a: 5", again)
    self.assertIn("- c: six", again)                                                   # Review Focus 5
    self.assertEqual(testset.ratings(again), {"a": 5})

def test_any_script_in_a_record_reaches_the_summary(self):                             # Review Focus 2
    _record(self.runs / "r" / "a", {"t": 0, "event": "begin", "job": "testset start"},
            {"t": 0, "event": "step", "name": "Writing “Café” — naïve"}, {"t": 3, "event": "end", "ok": True})
    self.assertIn("Writing “Café” — naïve", testset.summary(self.runs / "r").read_text(encoding="utf-8"))

def test_without_git_the_summary_leaves_out_the_changed_files(self):                   # Review Focus 4
    for run in ("2026-12-20-100000-no-git", "2026-12-21-100000-no-git"):
        _video(self.runs / run, "a", None)
    testset.summary(self.runs / "2026-12-20-100000-no-git")
    with mock.patch.object(testset.subprocess, "run") as git:
        testset.summary(self.runs / "2026-12-21-100000-no-git")
    git.assert_not_called()
```

- [ ] **Step 2: Run the tests to watch them fail**

Run: `python -m unittest discover -s tests -p "test_testset.py"`
Expected: FAIL with AttributeError: there is no `counts` or `summary`.

- [ ] **Step 3: Implement `counts`, `totals`, `ratings` and `summary` in `project/testset.py`**

- [ ] **Step 4: Run the tests to watch them pass**

Run: `python -m unittest discover -s tests -p "test_testset.py"`
Expected: OK.

- [ ] **Step 5: Commit**

```bash
git add project/testset.py tests/test_testset.py
git commit -m "Count each test video and write the set's summary" -- project/testset.py tests/test_testset.py
```

### Task 6: Running the set

**Files:**
- Modify: `project/produce.py` (move `look_at`'s two checks into `check_look`), `project/testset.py` (add `LOOK_LAST_STEP`, `look`, `run_one`, `run`, `main`, and `if __name__ == "__main__"`, reconfiguring stdout and stderr to UTF-8 as `app_think` does)
- Test: `tests/test_produce.py` (`TestLook`), `tests/test_testset.py` (add `TestARun`, `TestTheCommandLine`)

**Interfaces:**
- Consumes:
  - from `app_think`: `start`, `edit_plan`, `approve`, `_draft`, `_step` and `SYSTEM`;
  - from `produce`: `build`, `render_video`, `look_at`, `project_path`, `REPORT_FILE` and `LOOK_DIR`;
  - from `thinkers`: `thinker_from_env` and `label`;
  - `validate.load_schema`;
  - `run_record.job`, `event` and `frameflow`;
  - `check_set`, `load`, `fetch` and `summary` (Tasks 4 and 5).
- Produces:
  - **`produce.check_look(doc: dict, seconds: float, scenes: int) -> list[str]`:** `look_at`'s two checks of a look answer, with its lines unchanged. `look_at` uses it too.
  - **`LOOK_LAST_STEP`**, exactly: `"\n## Answer with the look\n\nFrameflow keeps it with the video itself. Open the sheet as asked, but skip the steps above that write a file or run a command, and answer with the look.\n"`.
  - **`look(folder: Path, thinker: Thinker) -> dict`:**
    - the request is the text of the file that `produce.look_at(folder)` returns (`look/request.md`), plus `LOOK_LAST_STEP`, sent with `app_think.SYSTEM`;
    - it's answered against `load_schema("look")` and checked with `check_look(answer, report["seconds"], len(report["scenes"]))`, with `material=[folder / produce.LOOK_DIR]`;
    - the answer is written to `look/look.json` and returned.
  - **`run_one(folder: Path, prompt: dict, thinker: Thinker, label: str, secret: str | None = None) -> None`:** it makes `folder` first, so that the fetch job's lines have somewhere to go. Then each step below is its own `run_record.job`, with these names, in this order. The jobs that think carry `thinker=label` and `secret`. A job that raises ends `run_one` with that error.
    1. `"testset fetch"`: fetches every material file.
    2. `"testset start"`:
       - calls `app_think.start` with the prompt, its shape, its files by role (`footage=`, `assets=`, `music=`) and `step=app_think._step`;
       - then reads the draft with `app_think._draft(folder)`, records its `open_questions` with `run_record.event("questions", removed=<them>)`, and removes them all with `app_think.edit_plan(folder, {"open_questions": []})`.
    3. `"testset approve"`: calls `app_think.approve(folder, thinker, app_think._step)`.
    4. `"testset build"`: calls `produce.build(folder)`.
    5. `"testset render"`: calls `produce.render_video(folder)`.
    6. `"testset look"`: calls `look(folder, thinker)`, only when `thinker.can_see`.
  - **`run(only: Sequence[str] = (), env: Mapping[str, str] = os.environ) -> Path`:**
    - raises `TestsetError` when `check_set(load())` finds problems, or when an id in `only` isn't in the set. Both happen before a thinker is chosen.
    - chooses the thinker with `thinker_from_env(env)` and prints `Using <label>`.
    - makes the run folder `RUNS / f"{now:%Y-%m-%d-%H%M%S}-{commit or 'no-git'}"`, with the commit from `run_record.frameflow()`.
    - for each prompt, prints `==> <id> (<n> of <count>)` and calls `run_one` into `run_folder / <id>`. An exception prints its line, and the set goes on.
    - then calls `summary(run_folder)`, prints its path, and returns the run folder.
  - **`main(argv: list[str], env: Mapping[str, str] = os.environ) -> int`:**
    - takes two commands: `run [--only ID ...]` and `summary [RUN]`. Without `RUN`, `summary` uses the newest folder in `RUNS` other than `material`.
    - an error is one line on stderr, and the exit code is 1.

- [ ] **Step 1: Write the failing tests**

Add to `TestLook` in `tests/test_produce.py`:

```python
def test_a_looks_findings_are_checked_in_one_place(self):
    self.assertEqual(produce.check_look({"verdict": "good", "findings": []}, 9.0, 3), [])
    finding = {"at": 30.0, "scene": 4, "what": "x", "fix": "y"}
    self.assertEqual(produce.check_look({"verdict": "fix", "findings": [finding]}, 9.0, 3),
                     ["finding 1: at 30.0 s is outside the video, which is 9.00 s long",
                      "finding 1: there is no scene 4; the video has 3"])
```

`TestARun` in `tests/test_testset.py` is skipped unless `shutil.which("ffmpeg")`. Its `setUp` makes `self.runs`, a temporary folder, and `self.video`, a built folder made the way `test_produce.TestLook.setUp` makes one (a brief, a storyboard, a 9-second preview made by FFmpeg, and its report). This storyboard's whole path, from plan to MP4, took about 13 seconds when tried on 2026-12-22.

```python
PLAN = {"title": "Notes ad", "format": "product ad", "aspect": "9:16", "target_seconds": 4, "audience": "students",
        "tone": "bright", "summary": "A type-only ad.", "mode": "show", "open_questions": ["What is the app called?"]}
TITLES = {"script": "s", "scenes": [{"visual": {"type": "title", "text": "Notes, fast"}, "duration": 2.0, "reason": "r"},
                                    {"visual": {"type": "title", "text": "Try it today"}, "duration": 2.0, "reason": "r"}]}
NOTE_APP = dict(GOOD, id="note-app", prompt="A 4-second ad for a note-taking app, in type only", mode="show",
                format="product-ad", material=[])

def test_one_prompt_runs_the_apps_way(self):
    folder = self.runs / "r" / "note-app"
    with contextlib.redirect_stdout(io.StringIO()):
        testset.run_one(folder, NOTE_APP, StandInThinker([PLAN, TITLES]), "Stand-in thinker")
    self.assertEqual([l["job"] for l in run_record.read(folder) if l["event"] == "begin"],
                     ["testset fetch", "testset start", "testset approve", "testset build", "testset render"])
    c = testset.counts(folder)
    self.assertEqual((c["requests"], c["questions"], c["stopped"], c["mode"]), (2, 1, None, "show"))
    brief = json.loads((folder / "brief.json").read_text(encoding="utf-8"))
    self.assertTrue(produce.project_path(folder, brief).with_suffix(".mp4").is_file())
    with mock.patch.object(testset, "load", return_value=[NOTE_APP]):
        self.assertIn("note-app", testset.summary(folder.parent).read_text(encoding="utf-8"))

def test_the_look_judge_answers_as_json_and_is_checked(self):
    late = {"verdict": "fix", "findings": [{"at": 30.0, "what": "x", "fix": "y"}]}
    thinker = StandInThinker([late, {"verdict": "good", "findings": []}], can_see=True)
    self.assertEqual(testset.look(self.video, thinker)["verdict"], "good")
    self.assertTrue(thinker.asked[0][1].endswith(testset.LOOK_LAST_STEP))
    self.assertEqual(thinker.material, [[self.video / "look"]])          # the sheet's folder, for its eyes
    self.assertIn("outside the video", thinker.asked[1][1])
    self.assertEqual(json.loads((self.video / "look" / "look.json").read_text(encoding="utf-8"))["verdict"], "good")
```

`TestTheCommandLine`:

```python
def test_an_unknown_prompt_is_refused_before_any_thinking(self):
    err = io.StringIO()
    with mock.patch.object(testset, "load", return_value=covering()), \
            mock.patch.object(testset, "thinker_from_env") as chosen, contextlib.redirect_stderr(err):
        self.assertEqual(testset.main(["run", "--only", "nope"]), 1)
    self.assertIn("nope", err.getvalue())
    chosen.assert_not_called()

def test_a_prompt_that_stops_does_not_stop_the_set(self):
    calls = []

    def run_one(folder, prompt, thinker, label, secret=None):
        calls.append(prompt["id"])
        if len(calls) == 1:
            raise RuntimeError("it broke")
    out = io.StringIO()
    with mock.patch.object(testset, "load", return_value=covering()), mock.patch.object(testset, "RUNS", self.runs), \
            mock.patch.object(testset, "thinker_from_env", return_value=StandInThinker([])), \
            mock.patch.object(testset, "run_one", side_effect=run_one), \
            mock.patch.object(testset, "summary", return_value=self.runs / "summary.md"), \
            mock.patch.object(testset.run_record, "frameflow", return_value=None), contextlib.redirect_stdout(out):
        made = testset.run()
    self.assertEqual(len(calls), len(covering()))
    self.assertIn("it broke", out.getvalue())
    self.assertTrue(made.name.endswith("-no-git"))                                     # Review Focus 4
```

- [ ] **Step 2: Run the tests to watch them fail**

Run: `python -m unittest discover -s tests -p "test_testset.py"`, then `-p "test_produce.py"`
Expected: FAIL with AttributeError: there is no `check_look`, `run_one`, `look`, `run` or `main`.

- [ ] **Step 3: Implement `produce.check_look`, and in `testset` add `LOOK_LAST_STEP`, `look`, `run_one`, `run` and `main`**

- [ ] **Step 4: Run the whole suite to watch it pass**

Run: `python -m unittest discover -s tests`
Expected: OK, with the usual skips. `TestARun` runs wherever FFmpeg is found, CI included.

- [ ] **Step 5: Commit**

```bash
git add project/produce.py project/testset.py tests/test_produce.py tests/test_testset.py
git commit -m "Run the test set the app's way, one job per step" -- project/produce.py project/testset.py tests/test_produce.py tests/test_testset.py
```

### Task 7: The ten prompts and their material

**Files:**
- Create: `project/testset.json`
- Test: `tests/test_testset.py` (add `test_the_committed_set_is_sound` to the class of Task 4's set tests)

**Interfaces:**
- Consumes: `check_set`, `load` and `MATERIAL` (Task 4).
- Produces: the ten prompts of the spec's table, in Frameflow's own words, each with its material.

- [ ] **Step 1: Find each prompt's files**
  - **Where:** use the sources the spec names: NASA's image and video library, the National Park Service, the US Department of Energy, the Library of Congress, Wikimedia Commons, and public-domain music (FreePD, Musopen).
  - **Licence:** each file's own page must say "public domain" or "CC0"; a site's general policy isn't enough.
  - **Size:** take the smallest copy at least 720 pixels on its short side. Footage is a few minutes at most, so use an excerpt where the full film is long.
  - **Note for each file:** its `url` (a direct file address ending in its file name), its licence page, its credit and its size.

- [ ] **Step 2: Stop and ask Satwik**

Show him the list: each file, its source page, its size and the total. Wait for his OK before downloading anything.

- [ ] **Step 3: Download each file and record its checksum**

Use a script kept in the scratchpad, not in the repository. It streams each `url` to a temporary name, computes the SHA-256 while downloading, and then moves the file to `MATERIAL / <sha256[:12]> / <file name>`, where `fetch` will find it. Write each `sha256` into `project/testset.json`.

- [ ] **Step 4: Write the ten prompts**

Use the spec's ids, formats, shapes and modes, in Frameflow's own words, for Satwik to correct.

- [ ] **Step 5: Write the failing test, then make it pass**

```python
def test_the_committed_set_is_sound(self):
    self.assertEqual(testset.check_set(testset.load()), [])
    self.assertEqual(len(testset.load()), 10)
```

Run: `python -m unittest discover -s tests -p "test_testset.py"`
Expected: an ERROR before `project/testset.json` exists, and OK once it's written.

- [ ] **Step 6: Run the whole suite**

Run: `python -m unittest discover -s tests`
Expected: OK, with the usual skips.

- [ ] **Step 7: Commit**

```bash
git add project/testset.json tests/test_testset.py
git commit -m "Add the ten test prompts and where their material comes from" -- project/testset.json tests/test_testset.py
```

## After Task 7

- The first real run, `python -m project.testset run`, uses the connected agent and probably takes an hour or more. It needs Satwik's OK, like every real run.
- From then on, the set is run by hand before a creativity or quality piece merges (4.1 part 2 first), as the easy-flow design says.
- Its summary goes into the progress note, together with the times the easy-flow design is waiting for: how many key frames a card can carry, and how many fix rounds a build can afford.
