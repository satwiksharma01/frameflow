---
name: first-cut
description: Make a first cut of a raw video recording with Frameflow, acting as the editor yourself so no API key is needed. Use when the user asks to edit, cut, trim, or make a first cut of a video file in this repository.
---

# First cut, with you as the editor

Frameflow handles the mechanical work (frame-rate normalization, transcription, silence measurement, validation, building the OpenShot project). You make the editorial decisions. If the user asks for a Shotcut project, add `--editor shotcut` to both commands. If they ask for captions or subtitles, add `--captions` to both: what is said pops in word by word on a Captions track. If they ask for a reel, a Short, a TikTok or a vertical video, add `--vertical` to both: the recording fills a 9:16 frame, framed on their face, and they can move the crop in OpenShot. If they recorded their screen and their face as two files for a builder video, give the face recording as `<video>` and add `--screen "<screen recording>"` to both: the screen fills a 16:9 frame with their face small in its corner, lined up by the voice both files recorded. If they want several shorts or clips picked out of a long recording, use the `shorts` skill instead.

1. **Prepare.** Run from the repository root:

   ```
   python -m project.first_cut "<video>" --prepare [--brief "<what the user wants>"]
   ```

   If it stops with "no usable speech", tell the user the measured numbers from the message and stop — there is nothing to edit. With the speech model installed the count is of actual talking, not sound, so a clip of music or ambience is refused too, and the message says so; otherwise the likely cause is the recording's microphone input.

2. **Edit.** Read `output/<video name>/edit_request.md` in full and follow it. It contains the editing guidance, the transcript, the measured silences, and the plan schema. Decide keep or remove for every span and write the plan to `output/<video name>/edit_plan.json`. Place cut points inside measured silences; the transcript's segment boundaries include surrounding pauses and are not cut points.

3. **Build.**

   ```
   python -m project.first_cut "<video>" --build --open
   ```

   If it reports problems with the plan, fix `edit_plan.json` and run the build again until it succeeds.

4. **Report.** Tell the user the kept duration against the original, and list each removed span with its reason, so they know what to review in OpenShot. Lead with the decisions you marked `"confidence": "low"` - those are what they should check first, and the build prints them back for the same reason - and anything the build flagged with `!`: a join that doesn't sound clean, a black frame, a caption off the screen or a graphic over a face.

5. **The video file.** Only when the user asks for the finished video (an MP4 to post or send), run `python -m project.render "<project>"` on the project the build made and give them the MP4's path. It renders the project as it is now, with their changes in the editor, and lists with `!` anything it leaves out; tell them each one.
