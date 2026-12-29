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

## On a smaller computer

Renders run at a low priority (`videokit.nice`). With `machine_profile: light`, or `jobs.one_at_a_time: true`, a
render and an agent job wait for each other instead of running together.
