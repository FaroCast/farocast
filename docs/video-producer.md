# The video producer

The video producer makes the parts of a video on this computer: pictures and B-roll with a clear licence, covers and
post images, motion graphics, a B-roll cut with music and subtitles, and checks of the sound and of your brand. Each
video gets one job folder (`<data folder>/producer/jobs/<job>`) that holds every file, its credits and a report.
Nothing is posted or uploaded. It is separate from the narrated screen recordings in docs/video.md.

It is off until you turn it on:

```yaml
videokit:
  enabled: true
```

It needs ffmpeg, Pillow and a headless Chromium from Playwright (`pip install playwright`, then `python -m playwright install chromium`). Your own
browser is never used for rendering.

## Asking for it

With the chief on (docs/chief.md), ask in plain words: "make the cover and B-roll for lesson 0.2", "clean the sound of
interview.m4a", "check my brand kit". The chief finds the lesson or script, runs the tools one at a time and reports
where the files are. A short skill for each kind of work (video editing, audio editing, branding) is read when the
request uses its words; your own skills in `chief.skills_dir` replace the shipped ones of the same name.

The tools the chief may use:

| Tool | What it does |
|---|---|
| `video.find` | Finds a lesson or video script by number or words (`videokit.find_globs` inside the content folder). |
| `video.assets` | Pictures and clips for a job, searched in words of what to show. |
| `video.design` | One cover, thumbnail, post image or quote card from a template, checked for text fit and contrast. |
| `video.covers` | The thumbnail, the short cover and the post images in one go. |
| `video.motion` | A motion graphic: a title, a lower third, a term box, a source slide, a closing slide. |
| `video.build` | The B-roll cut from a lesson, a narration or a screenplay: pictures placed by the words, music, subtitles, a closing slide. |
| `video.package` | All of the above for a named lesson or video, in one step. |
| `audio.measure` | Loudness, peak and pauses of a sound or video file. |
| `audio.clean` | Loudness to the target (-14 LUFS by default) and long pauses shortened; a video keeps its picture. |
| `brand.kit` | Your brand settings: colours that read too faintly, files and fonts that are missing. |
| `brand.check` | Whether an image has the right size for its format and enough of the brand colours. |

From a terminal: `python -m videokit --help` from `core/`. Every command prints one JSON answer.

## Where pictures come from

In the order of `videokit.sources`: the library (core/materials), your own photos (only the files you list under
`videokit.own_photos`, never a whole folder), then Openverse and Wikimedia Commons, and Pexels and Pixabay when
their keys are set in Settings > Keys. Only the licences in `videokit.licences_ok` are taken; ND and NC are left out
because covers crop and channels may earn money. Every source is saved before use and credited in the job's
`credits.md`.

## Your brand

Covers, motion graphics and closing slides take their look from `videokit.brand`. A neutral sample kit is in
`examples/brand-kit/`: a plain logo and a settings block to copy and change. Set `dir` to the full path of the folder
that holds your files; logo, portrait and fonts may then be given by file name. `brand.kit` reports what is missing
or faint, and `brand.check` checks a finished image against the kit.

## Checks

Every design checks that its text fits the safe area and reads against the picture, and darkens the picture behind
the text when it does not (`videokit.contrast_rounds`). A cut is checked for whole last words, a second of room after
the last word and loudness. `python -m videokit check <films>` tells whether common players can show a film. A look
you record with `python -m videokit look` marks a design or cut as seen; the work queue lists the ones still to look at.

## Checks on the finished film

These read the rendered file, never the plan: a plan can be right while the render is not (a picture placed between two
frames lets the layer under it show for one frame). They need ffmpeg and numpy; the on-screen text check needs tesseract.
Settings: `videokit.check`. Code: `core/videokit/check.py`.

```bash
cd core
python -m videokit qa film.mp4 --out qa/ --srt film.srt --words words.json --ocr --allow news.example.tv   # qa/report.json
python -m videokit plan film-plan.json                                               # before the render
python -m videokit splice film.mp4 --change 1200:1290:new-card.mp4 --dry-run          # what a smart render would encode
python -m videokit splice film.mp4 --change 1200:1290:new-card.mp4 --out film-run2.mp4
python -m videokit clear renders/ --keep film-run2.mp4 --report qa/report.json        # a list first; --yes removes
python -m videokit describe my-job --chapters chapters.json --voice-note "The voice is synthetic."
```

- **Short shots and flashes.** Every frame is decoded and every change of shot found, whatever the picture shows. Each shot
  under `short_shot` seconds is shown on a frame strip (each frame with its number and time). One to three frames unlike both
  neighbours, and no blend of them, is a flash and fails, as does a one- or two-frame shot that is not a blend. Longer short
  shots, fades and wipes are listed to look at. `--designed 100-130` passes an effect chosen on purpose.
- **Subtitles.** Numbering, order, overlaps, a cue that ends before it starts (players refuse the file), shown too briefly or
  too long, too many lines, lines over 42 characters, over 20 characters a second, and less than two frames between cues. With
  the word times of the finished film (`--words`), a cue whose words are said elsewhere, or that ends before its last word is
  said. A cut's own subtitles go through the same check.
- **On-screen text** (`--ocr`). One frame every `ocr.every` seconds is read. A web address fails unless it is in
  `ocr.allow_addresses` or the show's own `--allow`; so do the words in `ocr.banned`, internal words (file names, TODO, draft,
  placeholder) and labels that speak of the speaker in the third person ("<name>'s", "as <name> remembers", "his own words";
  names in `ocr.speaker`). Each hit keeps its frame, and frames already read are not read again.
- **The plan.** A recording with pictures over it, in whole frames:
  `{"fps": 30, "frames": 5400, "inserts": [{"from": 0, "to": 90, "kind": "photo", "file": "...", "source": "..."}]}`. A time
  that is not a whole frame fails. A stretch of the speaker alone for `face_only` seconds is flagged for a picture, and the
  speaker coming back between two pictures for less than `face_between` seconds fails. An insert of kind `film` or `game`
  fails when it plays its own sound (unless `exception` gives the reason), when the line it stands for is not on screen as
  text (`line`), without its `source`, or when it is sped up, mirrored or pitch-shifted. `"overlay": true` (a lower third)
  leaves the speaker visible.
- **Smart render** (`splice`). Only the groups of pictures that hold a change are encoded again; the rest of the film is
  copied. The sound stays the film's own, or the new mix from the first changed second (`--sound`, `--sound-from`; the dry
  run gives that second). The result takes its name only after its frame count, a clean decode, the play check and equal
  picture and sound lengths pass. Its scratch sits beside the film, not in `/tmp`, and a stopped splice picks up where it was.
- **Whole frames.** `to_frame`, `seek` (decoding starts on frame n exactly) and `frame_count` in `core/videokit/jobs.py`. A
  cut's rows are placed on frame boundaries counted from the start, so rounding never drifts against the words.
- **Description inputs.** With every cut (and `describe`): `edit/description-inputs.md` with chapters checked against
  YouTube's rules, a credit line for every third-party source with its owner, a note for each AI-made picture (credit
  `ai: true`) and `videokit.voice_note`.
- **After a stop.** A cut's parts stay in `edit/parts/` with a key each until the cut passes, so a stopped run renders only
  what is missing; films and parts are written under a `.part` name and renamed when whole.
- **Old runs** (`clear`). Once the current run's `report.json` says ok and carries that film's SHA-256, older runs named like
  it (`film-run1.mp4`, `film-run1.srt`, `film-run0/`) can go; the current run and `--inputs` stay.

## On a smaller computer

Renders run at a low priority (`videokit.nice`). With `machine_profile: light`, or `jobs.one_at_a_time: true`, a
render and an agent job wait for each other instead of running together.
