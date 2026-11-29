# The Material List Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The prompt step's material list shows each file's kind, moves a video between Recording and Pictures or clips, takes any file out, says when an added recording has no talking, and stays editable until the storyboard is written.

**Architecture:** The engine gains a speech check the app calls when a recording is added (`app_api.speech`, on a thread of its own), refuses a recording with no talking before transcribing it, reuses an unchanged recording's transcript, and tells the app each file's full path. The app's main process lets a video's own files be sent again and passes two new flags to the thinker. The renderer groups the list by kind with move and take-out controls, in a look Satwik confirms before it is built.

**Tech Stack:** Python 3.13 (`unittest`), Electron, React, TypeScript, Vitest with Testing Library.

**Spec:** `docs/superpowers/specs/2026-11-29-material-list-design.md`

## Global Constraints

- Work on the branch `material-list` (cut from `fix-pass` at `b3c20b8`).
- No commits without Satwik's word; then by path, no Co-Authored-By line. No push without Satwik's word.
- **The look is Satwik's:** Task 6 stops for Satwik's confirm; no renderer markup is written before it.
- Only files the creator picked, or files the video already holds, may be sent to the engine or checked: the window never names an arbitrary path.
- The speech check spends no tokens: the local speech model only. It never blocks adding a file, a change or a thumbnail.
- `MIN_AUDIBLE_SECONDS` (3.0, `project/editor_agent.py`) is the one threshold for "no talking", in the check and in the refusal.
- Copy fixed by the spec: "Listening…", "No talking", "Move to Pictures or clips", "Move to Recording", "Getting the speech model, 2.3 MB", "Nothing added. Frameflow makes it from titles, graphics and a voiceover.", "Write the plan again from this"; the take-out control's accessible name is "Take out <file name>". Task 6 may change these only with Satwik's confirm.
- Engine tests mock the speech model; CI has none. App checks: `npm run typecheck`, `npm run lint` and `npm test` in `app/`. Each file keeps its line endings.

## Review Focus

1. **Every file taken out after a restart:** writing the plan again prepares with no material, not the old files. Pinned in Task 4.
2. **The window asks to check a path nobody picked:** refused, as any unpicked path is. Pinned in Task 5.
3. **A check's answer arriving after its file was taken out or moved:** ignored; no "No talking" on the wrong row. Pinned in Task 7.
4. **A long recording's check while the creator changes the storyboard elsewhere:** the change is answered first. Pinned in Task 3.
5. **The speech model cannot be fetched (offline):** the check answers "not measured" and the row says nothing. Pinned in Task 3.

---

### Task 1: A recording with no talking is refused before it is transcribed

**Files:**
- Modify: `project/first_cut.py` (`prepare`)
- Test: `tests/test_first_cut.py` (a new class `TestNoTalkingFirst`)

**Interfaces:**
- Produces: in `first_cut.prepare`, with the model installed, `vad.speech(source)` runs before `transcribe`. Under `MIN_AUDIBLE_SECONDS` of speech it raises `NoSpeechError` with "no usable speech: <s>s of speech in the <d>s recording. If this clip has no talking, add it as a picture or clip, not as a recording." The measured regions become `transcript["speech"]` after transcription; the model is not run twice.

- [ ] **Step 1: Write the failing tests** (a 4 s red clip with a 330 Hz tone made with ffmpeg in a temporary folder)

```python
def test_a_recording_with_no_talking_is_refused_before_transcription(self):
    with mock.patch.object(first_cut.vad, "installed", return_value=True), \
         mock.patch.object(first_cut.vad, "speech", return_value=[{"start": 0.0, "end": 1.0}]), \
         mock.patch.object(first_cut, "transcribe") as heard, self.assertRaises(first_cut.NoSpeechError) as cm:
        first_cut.prepare(self.clip, self.out, "auto")
    heard.assert_not_called()
    self.assertIn("add it as a picture or clip", str(cm.exception))

def test_a_recording_with_talking_is_measured_once(self):
    talk = [{"start": 0.0, "end": 3.5}]
    with mock.patch.object(first_cut.vad, "installed", return_value=True), \
         mock.patch.object(first_cut.vad, "speech", return_value=talk) as measured, \
         mock.patch.object(first_cut, "transcribe", return_value=TRANSCRIPT), \
         mock.patch.object(first_cut, "ensure_speech"):
        found = first_cut.prepare(self.clip, self.out, "auto")
    self.assertEqual((measured.call_count, found["speech"]), (1, talk))
```

`TRANSCRIPT` is the smallest transcript the schema takes, with one segment over 0.5–3.0 s; check what `prepare` does after transcription (timing file) and stub it the same way if needed.

- [ ] **Step 2: Run `test_first_cut.py`, expect FAIL** (transcribe is called first).
- [ ] **Step 3: Move the check before transcription as the Interfaces block says.**
- [ ] **Step 4: Run `test_first_cut.py`, `test_produce.py` and `test_shorts.py`, expect PASS.**

---

### Task 2: An unchanged recording keeps its transcript

**Files:**
- Modify: `project/produce.py` (`prepare`)
- Test: `tests/test_produce.py` (class `TestEyesInProduce`)

**Interfaces:**
- Produces: `produce.prepare` reads the folder's previous `inputs.json` (if any, before writing the new one). A recording listed there with the same `stamp`, whose `footage/<name>/` still holds `first_cut.TRANSCRIPT_FILE` and `first_cut.TIMING_FILE`, is not prepared again. Its transcript is read from that folder, its entry kept as it was.

- [ ] **Step 1: Write the failing tests**

```python
def _transcribed(self, calls):
    """first_cut.prepare stood in for: it writes the transcript and timing files and counts its calls."""
    def prepare(video, out, language):
        calls.append(video)
        out.mkdir(parents=True, exist_ok=True)
        (out / produce.first_cut.TRANSCRIPT_FILE).write_text("{}", encoding="utf-8")
        (out / produce.first_cut.TIMING_FILE).write_text("{}", encoding="utf-8")
        return {"source": video.as_posix()}
    return prepare

def test_an_unchanged_recording_keeps_its_transcript(self):
    talk, calls = self.clip("talk.mp4", ["color=red:s=180x320:d=1"]), []
    with mock.patch.object(produce.first_cut, "prepare", side_effect=self._transcribed(calls)):
        produce.prepare(self.video, "a reel", None, [talk], [], [])
        produce.prepare(self.video, "a reel", None, [talk], [self.red], [])     # a clip added, the recording kept
    self.assertEqual(len(calls), 1)

def test_a_changed_recording_is_transcribed_again(self):
    talk, calls = self.clip("talk.mp4", ["color=red:s=180x320:d=1"]), []
    with mock.patch.object(produce.first_cut, "prepare", side_effect=self._transcribed(calls)):
        produce.prepare(self.video, "a reel", None, [talk], [], [])
        self.clip("talk.mp4", ["color=blue:s=180x320:d=2"])                   # the creator replaced it
        produce.prepare(self.video, "a reel", None, [talk], [], [])
    self.assertEqual(len(calls), 2)
```

- [ ] **Step 2: Run, expect FAIL** (2 calls in the first test).
- [ ] **Step 3: Implement as the Interfaces block says;** a previous `inputs.json` that cannot be read counts as none.
- [ ] **Step 4: Run `test_produce.py` and `test_app_think.py`, expect PASS.**

---

### Task 3: The engine checks a file for talking, and tells the app each file's path

**Files:**
- Modify: `project/app_api.py` (`_answer`, `serve`, `_given`)
- Test: `tests/test_app_api.py`

**Interfaces:**
- Produces:
  - Method `speech` (`{"path"}`). It answers `{"measured": True, "seconds": float, "talking": bool}`, `talking` meaning `seconds >= MIN_AUDIBLE_SECONDS`. When the model is missing it is fetched first (`vad.install()`); if that fails for any reason, the answer is `{"measured": False}`.
  - Method `speech_ready` answers `vad.installed()`.
  - In `serve`, `speech` requests run on an executor of one worker of their own; every other request keeps its order, thumbnails their two threads.
  - `describe`'s `material` gains `paths`, as `{"footage": [...], "assets": [...], "music": [...], "looks": [...]}`. A recording's path is its stamp's `path`, or its `source` when it has no stamp. It also gains `gone`: the recordings whose original path no longer exists.

- [ ] **Step 1: Write the failing tests**

```python
def test_speech_says_whether_someone_talks(self):
    with mock.patch.object(app_api.vad, "installed", return_value=True), \
         mock.patch.object(app_api.vad, "speech", return_value=[{"start": 0.0, "end": 1.5}]):
        self.assertEqual(app_api._answer("speech", {"path": "x.mp4"}), {"measured": True, "seconds": 1.5, "talking": False})

def test_speech_without_the_model_and_no_way_to_fetch_it_is_not_measured(self):      # Review Focus 5
    with mock.patch.object(app_api.vad, "installed", return_value=False), \
         mock.patch.object(app_api.vad, "install", side_effect=OSError("offline")):
        self.assertEqual(app_api._answer("speech", {"path": "x.mp4"}), {"measured": False})

def test_a_slow_speech_check_does_not_hold_up_other_requests(self):                  # Review Focus 4
    release, answers = threading.Event(), []
    def answer(method, params):
        if method == "speech":
            release.wait(5)
        return method
    lines = [json.dumps({"id": 1, "method": "speech", "params": {"path": "x"}}) + "\n",
             json.dumps({"id": 2, "method": "thinkers", "params": {}}) + "\n"]
    out = _Recorder(on_write=lambda line: (answers.append(json.loads(line)["id"]), release.set()))
    with mock.patch.object(app_api, "_answer", side_effect=answer):
        app_api.serve(lines, out)
    self.assertEqual(answers, [2, 1])

def test_describe_gives_each_files_path_and_the_recordings_gone(self):
    # a video folder whose inputs.json has one recording whose original is gone, and one asset
    material = app_api.describe(self.folder)["material"]
    self.assertEqual(material["paths"]["assets"], [self.asset.as_posix()])
    self.assertEqual(material["gone"], [self.gone.as_posix()])
```

`_Recorder` is a small test class with a `write(line)` that calls `on_write` and a no-op `flush`. Build the folder for the last test the way the file's existing `describe` tests do.

- [ ] **Step 2: Run `test_app_api.py`, expect FAIL.**
- [ ] **Step 3: Implement the two methods, the executor and the two fields.**
- [ ] **Step 4: Run `test_app_api.py`, expect PASS.**

---

### Task 4: The thinker takes the material as given, and keeps a prepared script

**Files:**
- Modify: `project/app_think.py` (`start` and its command line)
- Test: `tests/test_app_think.py`

**Interfaces:**
- Produces:
  - `start(..., exact: bool = False, keep_script: bool = False)`, with command-line flags `--exact` and `--keep-script`.
  - With `exact`, no files means no material. It does not mean "keep what the folder holds", so a video whose every file was taken out is prepared with none.
  - With `keep_script` and no `script` path, the prepared script's text is carried into the new `inputs.json`, and compared as the kept script.

- [ ] **Step 1: Write the failing tests** (the file's existing `preparing()` stand-ins and `_studied`)

```python
def test_with_every_file_taken_out_the_material_is_none(self):                     # Review Focus 1
    # a folder prepared from talk.mp4; then start(..., exact=True) with no files
    inputs = json.loads((self.folder / produce.INPUTS_FILE).read_text(encoding="utf-8"))
    self.assertEqual((inputs["footage"], inputs["assets"]), ([], []))

def test_a_kept_script_is_carried_without_its_file(self):
    # a folder prepared with a script; then start(..., exact=True, keep_script=True) with a new asset
    inputs = json.loads((self.folder / produce.INPUTS_FILE).read_text(encoding="utf-8"))
    self.assertEqual(inputs["script"], SCRIPT_TEXT)
```

- [ ] **Step 2: Run `test_app_think.py`, expect FAIL.**
- [ ] **Step 3: Implement as the Interfaces block says.**
- [ ] **Step 4: Run `test_app_think.py` and `test_produce.py`, expect PASS.**

---

### Task 5: The app passes the checks and the flags through, and lets a video's own files be sent

**Files:**
- Modify: `app/src/shared/types.ts`, `app/src/preload/index.ts`, `app/src/main/ipc.ts`, `app/src/main/engine.ts` (`thinkArgs`)
- Test: `app/src/main/engine.test.ts`, `app/src/main/chosen.test.ts` (or the main test that covers `ff:describe`)

**Interfaces:**
- Consumes: Task 3's `speech`, `speech_ready`, `paths`, `gone`; Task 4's `--exact`, `--keep-script`.
- Produces:
  - `Speech = { measured: boolean; seconds?: number; talking?: boolean }`.
  - `Described.material.paths?: { footage: string[]; assets: string[]; music: string[]; looks: string[] }` and `gone?: string[]`.
  - The start request gains `exact?: boolean` and `keepScript?: boolean`. `thinkArgs` adds `--exact` and `--keep-script`.
  - `window.frameflow.speech(path): Promise<Speech>` (IPC `ff:speech`, refused for a path not in `chosen`).
  - `window.frameflow.speechReady(): Promise<boolean>` (`ff:speech-ready`).
  - `ff:describe` adds every path in `material.paths` to `chosen`, so a video's own files can be sent again.

- [ ] **Step 1: Write the failing tests**

```ts
it('thinkArgs passes the material as given, and a kept script', () => {
  const args = thinkArgs('v', { kind: 'start', prompt: 'p', footage: [], assets: [], music: [], looks: [], exact: true, keepScript: true }, [])
  expect(args).toContain('--exact')
  expect(args).toContain('--keep-script')
})
```

And beside the existing `ff:describe` and `chosen` tests: a path listed in a described video's `material.paths` may then be sent by `thinkArgs`. A path in neither is refused by `ff:speech` with "was not picked" (Review Focus 2).

- [ ] **Step 2: Run `npm test` in `app/`, expect FAIL.**
- [ ] **Step 3: Implement as the Interfaces block says.**
- [ ] **Step 4: Run `npm run typecheck` and `npm test` in `app/`, expect PASS.**

---

### Task 6: Satwik shapes the list's look (no code)

**Files:**
- Modify: repo `.impeccable/surfaces/app.md` (this PC only, git-ignored), the prompt step's "02 Your material" section
- Create: a sketch in repo `.impeccable/mocks/decision/` (this PC only)

- [ ] **Step 1: Load `impeccable` (shape) with the app's brief,** and draw the list in its five states: nothing added; files of three kinds; a recording "Listening…"; one with "No talking" and the move; read-only after the storyboard. Draw them in the app's own type and tokens, at the 420 px column.
- [ ] **Step 2: Show Satwik, and change it as Satwik asks.** **Stop here until Satwik confirms the look.**
- [ ] **Step 3: Write the confirmed look and any changed copy into the brief's "02 Your material" section,** and note the confirm in the ledger.

---

### Task 7: The list, grouped by kind, with move, take out and the check

**Files:**
- Modify: `app/src/renderer/src/prompt/PromptStep.tsx` (a new `MaterialList` component in its own file if the list grows past about 120 lines: `app/src/renderer/src/prompt/MaterialList.tsx`)
- Test: `app/src/renderer/src/prompt/PromptStep.test.tsx`

**Interfaces:**
- Consumes: Task 5's `speech`, `speechReady`, `paths`, `gone`, `exact`, `keepScript`; Task 6's confirmed look.
- Produces: the list as the spec and Task 6 describe.
  - Editable while `described.no_storyboard` (or before a video is read).
  - After a restart, `asked` is seeded from `material.paths`, and a kept script as `keepScript: true`.
  - Every plan request from a video that has material carries `exact: true`.
  - A check runs for each file that enters Recording (added or moved in), once per path per run; an answer is used only while that path is still in Recording.

- [ ] **Step 1: Write the failing tests** (in the file's style: `api(...)`, `button(...)`, `render(<PromptStep …/>)`)

```tsx
it('the list shows each kind under its name, and a file is taken out', ...)
  // pick a recording and a picture; headings "Recording" and "Pictures or clips"; button "Take out desk.png" removes it
it('a video moves between Recording and Pictures or clips, and a picture never offers it', ...)
it('an added recording is checked: Listening, then No talking with the move', ...)
  // speech resolves { measured: true, seconds: 0.4, talking: false }; then "Move to Pictures or clips" moves it
it('a check that cannot run says nothing', ...)                // { measured: false }
it('a late answer for a file taken out is ignored', ...)        // Review Focus 3: resolve after taking it out
it('the first check says the model is being fetched', ...)      // speechReady false → "Getting the speech model, 2.3 MB"
it('after a restart, a video without a storyboard is editable and sends its kept files', ...)
  // material.paths given; Write the plan again from this sends them with exact: true, and keepScript for a kept script
it('a recording whose original is gone can be taken out, not moved', ...)
```

The existing test "after a restart, a video shows the idea and the material it was prepared from, as they are" changes. It now describes a video **with** a storyboard: read-only, as before. Its expectation of a flat list becomes the grouped one.

- [ ] **Step 2: Run `npm test` in `app/`, expect FAIL.**
- [ ] **Step 3: Implement to Task 6's confirmed look.**
- [ ] **Step 4: Run `npm run typecheck`, `npm run lint` and `npm test` in `app/`, expect PASS.**

---

### Task 8: The checks, and a look in the real window

- [ ] **Step 1: Run the whole engine suite,** `python -m unittest discover -s tests`, and in `app/`: `npm run typecheck`, `npm run lint`, `npm test`. Expect all to pass.
- [ ] **Step 2: In the real window** (the app's dev build, driven over CDP on port 9333; restart it after the engine and main changes), make a scratch video from the four outfit clips added under Recording. Expect:
  - WA0020, WA0021 and WA0023 say "No talking" within seconds;
  - moving them to Pictures or clips works;
  - taking one out works;
  - Write the plan prepares without transcribing the moved clips.

  Read the clips only, and delete the scratch video afterwards.
- [ ] **Step 3: Show Satwik the list in the window** (a screenshot), and record the result in the ledger. The vault and the commit wait for Satwik's word.
