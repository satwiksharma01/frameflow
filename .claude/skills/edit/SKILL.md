---
name: edit
description: Change a Frameflow project the user already has - including one they have edited by hand in OpenShot or Shotcut - acting as the editor yourself so no API key is needed. Use when the user asks to change, tighten, trim, put back, or remove something in an existing .osp or .mlt project, rather than cut a raw recording from scratch.
---

# Changing a project, with you as the editor

The first cut is made; the user may have changed it in their editor since - OpenShot for an `.osp` project, Shotcut for an `.mlt`. Frameflow reads the project as it is now, works out what the user changed by hand, and applies your changes without undoing theirs. You decide what to change.

1. **Prepare.** Run from the repository root, with the user's instruction in their own words:

   ```
   python -m project.edit "<project.osp>" --prepare "<instruction>"
   ```

   If it stops because the project has things an edit would lose - effects, speed changes, titles, transitions, hand-drawn keyframes (OpenShot's own Fade and Volume menus, and a look's Color Map LUT, are kept; in Shotcut, fades are not) - tell the user exactly what it listed and stop. Do not rerun with `--discard-unsupported` unless the user says to: it would remove their work from the project (the previous version is kept in `history/`, but they should choose that, not you).

2. **Edit.** Read `change_request.md` beside the project in full and follow it. It lists what the user changed by hand, the timeline in playing order, what was said (in or out of the cut), and the measured pauses. Write your operations to `operations.json` beside the project. Put every boundary in a measured pause. For a title, caption, lower third or product card, add an entry to `graphics` (see the schema in `change_request.md`): give its `text`, the moment of the recording it appears at, and how long it stays. A lower third or product card also takes its `kind`, a `subtitle` and, for a product, a `price`. For B-roll - the user's own images or clips shown while the recording keeps playing underneath - add an entry to `broll`: the file's full `path`, the moment of the recording it comes in at, how long it stays and, for a clip, where in it to start. Ask where their B-roll is if they have not said, and look at each image to match it to what is being said. Frameflow draws the text of each in a named style from its type library. For anything a text card cannot do, write a HyperFrames project folder (an `index.html` with a transparent background at the project's size) and give its path as `composition`. Do not undo the user's own edits unless their instruction explicitly asks; if it does, set `override_human_edit` saying which part asks.

3. **Apply.**

   ```
   python -m project.edit "<project.osp>" --apply --open
   ```

   If it reports problems, fix `operations.json` and run it again until it succeeds. It re-reads the project each time, so if the user saved in their editor meanwhile, the check is against what they have now.

4. **Report.** Tell the user what changed in their words, not in seconds - which part is now out, which is back. Lead with anything you marked `"confidence": "low"`, anything the apply step flagged with `!`, and anything in their instruction you could not do with remove and restore. Say where the previous version was kept.

5. **The video file.** Only when the user asks for the finished video (an MP4 to post or send), run `python -m project.render "<project.osp>"` and give them the MP4's path. It renders the project as it is now, with their changes in the editor, and lists with `!` anything it leaves out; tell them each one.
