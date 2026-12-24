# Transitions, sound, and free online sources

**Date:** 2026-12-24 · **Status:** approved by Satwik on 2026-12-24 ("Approve it") · **Master plan:** step 4.1, part 2 of 2, of `docs/superpowers/plans/2026-11-27-remaining-work.md` (part 1: motion and type) · **Builds on:** the renderer (R1), the type library (R2) and the test set (measuring)

## Intent

Frameflow's videos join every scene with a plain cut and carry no sound effects. Satwik wants more to work with, at high quality: "we have no library for sound, filters, presets and many more. we have less tools compared to what a quality video needs". It is for Satwik's own workflow as well as for others, so it has to work out of the box and also let people bring in more (2026-12-24: "we need to add online connections and opensourced libraries too and give people option").

Tools alone are not enough. Part 1 gave the storyboard punches, pushes and speed ramps, and **none of the 12 storyboards on this PC uses one** (2026-12-24). Two instructions explain it. The storyboard request says "without a direction, no moves unless the brief asks for them", and the test set has no direction step. The direction request still says "No zooms, ramps, transitions or sound effects yet". So this design covers both the tools and how they come to be used.

## What Satwik decided

| Decision | When |
|---|---|
| Transitions are "editorial plus styled": crossfades, dips and cuts on the beat, plus styled ones a world picks (whip, zoom-through, slide, light leak) | 2026-12-19 |
| Only a clip with talking keeps its own sound, with the music ducked under it; a clip with no talking is turned down under the music | 2026-11-29 |
| The storyboard always chooses what happens at each cut ("The storyboard, always") | 2026-12-24 |
| Use an open-source transition library | 2026-12-24 |
| Online sources are part of this piece, and people get to choose | 2026-12-24 |

Everything else here is a proposal. The ones most worth checking are listed under "My calls".

## Goals

- Every cut in a new storyboard has a chosen transition, and "plain cut" is a valid choice.
- Whips, zoom-throughs, slides and light effects look the same in the preview, the MP4 and the OpenShot project.
- A set of sound effects ships with Frameflow, and an effect lands on its cut to the frame.
- Music drops under any talking and comes back smoothly.
- It all works offline, with no key and no account. Online sources only add to it.
- A person can change or switch off any of it: for the video, or for one cut.
- The test set shows whether videos got better.

## Non-goals

- Generated music, voices or sound effects.
- Reading transitions a creator adds in OpenShot back into Frameflow. They are reported as today.
- Transitions inside a scene, at first-cut's jump cuts, or on B-roll.
- New work on the Shotcut export. It is frozen, and refuses what it can't hold, as it does with speed.
- Text in other scripts.
- Letting the app's thinker use a person's own MCP connectors. It runs with them switched off on purpose, for safety.

## Anti-goals

- A styled transition on every cut, or the same one again and again.
- A video that fails to build because of its transitions. A plain cut or a simple fade is always there to fall back on.
- A file used without its licence known, or a credit that is owed and not given.
- A search that sends anything but the search words, or a key that reaches a log, a record or the window.

## Approaches

**How a transition is made.** Picked: 1, as the recommendation Satwik went forward with.

1. **A short clip laid over each cut**, made by Frameflow as titles are. Scene lengths, narration and beat cuts don't move, the renderer doesn't change, and every editor plays it. In another editor it can be moved, trimmed or deleted, but not restyled. Changing a scene makes its transitions again.
2. **Drawn live by the renderer.** Cleaner for a timeline in the app, but the renderer and every export would each have to learn every style, and no other editor can play these effects.
3. **Overlapping the scenes.** Ruled out: the video gets shorter, and every narration line and beat after a transition moves.

**Where the styles come from.** Picked: 1.

1. **[gl-transitions](https://github.com/gl-transitions/gl-transitions)**, an open collection of 501 small drawing programs (shaders). 499 are marked MIT and 2 BSD.
2. **FFmpeg's built-in 58.** Crossfades, dips and slides are fine. There is no whip pan or light effect. Kept as the fallback.
3. **Write our own.** Slower to get to, and no better.

**Where sounds and clips come from.** Picked: a shipped set plus online sources. A shipped set alone was my first recommendation; Satwik asked for both.

## What was checked (2026-12-24, this PC)

- With only light automatic changes, 497 of the 501 transitions compile in Skia, the library that already draws Frameflow's text (`skia-python` 138). Source: gl-transitions at commit `938f483`.
- At 1080x1920 on this PC's graphics card (an RTX 3050 laptop), the 22 timed took 3 to 6 ms a frame. On the processor alone, 1 to 6 s a frame for six of them, and more than the 14 s limit for others.
- Twelve were drawn on real frames. Whip pan, cross zoom, lens flare and bokeh dissolve look good. Slipstream turns the picture into flat shapes, and glitch bands look messy. The library needs choosing from by eye.
- One way of handing pictures to Skia crashed Python outright. The way that works is Skia's `RuntimeEffectBuilder`.
- Openverse answers searches with no key: 240 CC0 results for "whoosh" from Freesound, and CC BY music from Jamendo. Without a key it allows 10 searches a day.

---

# Part A: transitions

## The library

`library/transitions/` holds the collection the way `library/type/` holds fonts:

- **`shaders/`**: every transition that compiles, pinned to one commit, with the MIT licence and the two BSD notices.
- **`catalog.json`**: the **checked set**, about 40 transitions. Each has a plain name, a line on what it looks like, tags (calm, energetic, playful, tech, cinematic), a group, a default length, a fallback, and the kind of sound that suits it.

The groups are **simple** (crossfade, dip to black, dip to white, blur) and **styled** (whip, zoom, slide, light, texture).

Satwik confirms the checked set by eye from sheets drawn on real frames, as with the type styles. The storyboard is offered only the checked set. Any other transition in the collection can be used by name when a person asks for it. A person can also put their own `.glsl` file in their project's `transitions/` folder.

## How one is made

A transition is centred on its cut, so on a beat-cut video its middle falls on the beat.

```
Text          [ caption ]      [ card ]
Transitions            [whip]           [fade]
B-roll                       [ clip ]
Picture       [ scene 1 ][ scene 2     ][ scene 3 ]
Effects               [whoosh]
```

1. **Both sides are drawn by Frameflow's own renderer**, with each scene's own framing, colour grade and moves, so nothing jumps where the transition starts or ends.
2. **Each side needs a little more picture than its scene shows.** The outgoing scene plays on for half the transition, and the incoming one starts that much early. Where the source has no more, or the study of the clip shows a cut there, the edge frame is held still. A transition never shows a shot nobody chose.
3. **The shader blends the two**, frame by frame, on the graphics card.
4. **The result is a short silent clip**, kept in the video's folder under a name made from everything that shaped it, so building again costs nothing.

It goes on a `Transitions` track above the picture and B-roll and below every title, label and caption, so text never smears.

**A scene that is itself a title or a composition** is the exception. Today its picture sits on the `Graphics` track, which would cover the transition. It moves to a track of its own below `Transitions`, and counts as that scene's picture, so a video can dissolve from a title into a shot. Cards and lower thirds stay above.

The IR's clip gets the generator `transition`, with the style and length in its `generator_params`. R3 can then write a real crossfade where an editor has one, and R5 can offer the choice on a timeline.

**Length.** The style's own (0.3 to 0.8 s), unless the storyboard says. Never more than a third of the shorter scene beside it.

**No graphics card, or the drawing fails.** Drawing runs in a process of its own with a time limit, so a crash or a hang can't take the build down. The build then uses the style's FFmpeg fallback and says so in the build report. CI runs this way.

## How they come to be used

**The storyboard must answer for every cut.** Each scene after the first gets a `transition`: either `cut`, or a style with an optional length and sound. A new storyboard with one missing goes back to the thinker as a problem to fix. An older storyboard, saved before this, builds with plain cuts.

**Moves get the same treatment.** The rule that forbids moves without a direction goes. Every scene showing footage, a clip or an image must give its `moves`, and an empty list means "hold still".

**The direction request** drops its line saying these things don't exist, and says what does.

**Limits**, checked with the storyboard, each with a plain message:

- At most one styled transition for every four cuts, and always at least one allowed.
- At most two different styled ones in a video, so it feels like one hand made it.
- None where B-roll plays across the cut, and none where a word being said on camera crosses the cut.
- When the chosen direction names a transition as its signature move, that one may go past the first limit.

The request also explains when each earns its place: a crossfade for time passing, a dip for a new chapter, a whip or a zoom for a burst of energy, and a plain cut for nearly everything else.

---

# Part B: sound

## The effects library

`library/sounds/` holds about 60 short files, all CC0: whooshes, hits, risers, clicks and a few textures. `catalog.json` gives each its name, tags, length, author, source page, licence, sha256, and **the moment it lands** (a whoosh's peak, a hit's start, a riser's end).

Each file's licence is read on its own source page before it goes in. Satwik OKs the list before anything is downloaded, and listens to the set before it ships.

## Placing effects

- A transition can carry a sound. The sound's landing moment is put on the cut, to the frame.
- A scene can also carry `effects`: a sound at a moment in the scene, or on a word that is said, as cards already work.
- They are normal clips on an `Effects` audio track, so an editor can move or mute each one.
- Every effect is levelled to sit under the voice, and lower still while someone is talking.
- Limits: at most one effect every two seconds, and the same file no more than twice in a video.

## A clip's own sound, and the music

| What plays | Its own sound | The music |
|---|---|---|
| A clip with talking | Kept, at the platforms' level | Ducked while they talk |
| A clip with no talking, in a video with music | Turned right down | Plays |
| A clip with no talking, in a video with no music | Kept, quietly, so the video isn't silent | – |
| A scene with narration | Turned right down, as today | Ducked under the narration |

"Talking" is the speech model's measure the app already uses.

**Ducking.** Today music plays at -18 dB for the whole video if there is any narration, and at -6 dB otherwise. Now it plays at -6 dB, drops to -18 dB while someone talks, and comes back. It goes down over 0.3 s, starting before the first word, and comes up over 0.8 s. It stays down through gaps shorter than 1.5 s, so it doesn't pump. A `volume_db` the storyboard gives is the level it plays at between the talking.

It is written as volume points on the music clip. For that, the IR's `volume_db` takes keyframes, as `scale` and `speed` do. The renderer and the OpenShot export and its reader learn them; Shotcut refuses them, as it does speed.

---

# Part C: online sources

## What is offered

| Source | For | Needs | Licences used |
|---|---|---|---|
| **Openverse** | Sounds and music | Nothing (10 searches a day) | CC0, public domain, CC BY |
| **Freesound** | More sounds | The person's own free key | CC0, CC BY |
| **Pexels** | Video clips, light leaks and film burns included | The person's own free key | Pexels' licence |

Each is a small file behind one interface with two calls, search and fetch, so another source can be added later. Pixabay offers much the same as Pexels, so it waits until someone needs it.

**Anything else, connectors included.** `python -m project.sources add FILE --licence … --credit … --page URL` takes a file from anywhere and keeps its credit with it. An agent with an MCP connector to another library can fetch a file there and hand it to Frameflow this way. R4 makes Frameflow itself a connector, with these same calls.

## How a file is chosen

1. A person searches, or the storyboard says what it's missing ("a soft page turn", "slow piano").
2. Frameflow shows up to five results: name, length, author, licence, and a link to its page.
3. **The person picks one.** Nothing is downloaded into a video until they do. The video builds without it if they don't.
4. The file is kept with its author, licence and page, and used like any file they added.

**Credits.** Any file that needs a credit, and anything from Pexels, is written into the description `publish` makes, and into a `credits.txt` beside the video.

**Licences.** NonCommercial, NoDerivatives and ShareAlike files are left out, because they limit what a creator may do with the finished video. Openverse says it doesn't verify licences, so each result links to its source page.

**Freesound without its paid agreement.** Its terms want a key per application, and an agreement for commercial use of the API. Settings says this beside the key box. A key alone gives the high-quality MP3 previews, not the original files, which need a Freesound sign-in; the previews are what Frameflow uses.

## Safety

- Keys are kept as the thinking key is: encrypted by Windows, passed only in one job's environment, never shown again and never logged. Satwik or the user types them; an agent never does.
- Only the search words and filters leave the PC, with the plain client name `Frameflow`.
- Downloads come only from the source's own hosts, over https, with a size limit, and must open as the sound or video they claim to be.
- Offline, over a limit or refused, a source says so in one line and the build goes on.
- The app and README say it uses Openverse and is not endorsed by it, as its terms ask, and show the link to Pexels its terms ask for.

---

# Part D: the choices people get

| Choice | Where | Default |
|---|---|---|
| Transitions: the storyboard's pick, simple ones only, or none | Per video | The storyboard's pick |
| Sound effects: on or off | Per video | On |
| One cut: another transition, its length, its sound, or a plain cut | On the storyboard | – |
| Online sources, each on or off, and its key | Settings | Openverse on; the others off until a key is added |

These work from the command line and the `produce` skill first, as Parts A to C land. The app's screens for them are designed one at a time with Satwik, through `impeccable`, with nothing built before Satwik confirms it.

---

# Checking it

**By tests.** Each written to fail first. The ones that matter most:

- The first and last frames of a transition match the scenes beside them closely enough that no jump shows.
- A transition moves no scene, voice line, caption or beat.
- A source with nothing left past its end holds its frame; one with a cut there does not show the next shot.
- A sound's landing moment is on the cut, measured in the finished MP4.
- Music is down under every word and up again after, measured in the finished MP4.
- With no graphics card, and when the drawing process crashes or hangs, the video still builds.
- No key appears in a record, a log or an error.
- Online sources are tested against saved answers. CI never goes online.

**By the test set.** Its ten prompts have only three with music, and none of those has talking, so it can't show ducking. Two prompts are added: narration over music, and a talking clip over music. The summary gains counts of styled and simple transitions, scenes with a move, effects used, and fallbacks.

**By eye and ear.** Satwik confirms the transition set, listens to the sound set, and rates the test videos. **None of the ten videos of 2026-12-22 has a rating yet.** Rating them before Part A lands is what makes "better" measurable.

**Done when** a full test set run makes every video, transitions and moves are used where they help, and Satwik's average rating is higher than it was before.

# Order

Four pieces, each with its own plan, tests, review and landing. Each is useful without the next.

1. **A, transitions**, with the change to how moves are asked for.
2. **B, sound.**
3. **C, online sources.**
4. **D, the app's screens.**

# My calls

Satwik hasn't decided these. The ones most likely to be wrong come first:

1. **A person picks every online file.** Frameflow never downloads one on its own.
2. **One styled transition in four cuts, and two kinds in a video.** The numbers are a starting point, for Satwik to judge by eye.
3. **About 40 transitions and 60 sounds** in the checked sets.
4. **Moves are now allowed without a direction.** This reverses a rule from part 1.
5. **The ducking levels and times**, and keeping a clip's own quiet sound when there is no music.
6. **ShareAlike files are left out**, which loses some good music.
7. **Pexels rather than Pixabay** as the first clip source.
8. **`glfw`**, a small open-source package, to reach the graphics card on Windows, Linux and Mac. It was not tested: the timing above used Windows directly. If it doesn't work out, the plan picks another way to the same end.

# Left to the builder

How the shaders are adapted for Skia; file and function names; the encoding settings that keep a transition's edges invisible; how search results are kept so the daily limit goes further; the exact wording of messages and requests; whether the sounds ship as Ogg or FLAC.
