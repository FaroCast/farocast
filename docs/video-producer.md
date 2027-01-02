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

## Choosing the visual for each moment

The stage skills of the chief (video planning, asset research, motion design, video QA) choose a visual in this order:

1. Write the film's purpose, its audience and the tone of each section.
2. For each moment, read the words 3 s either side and name what is said: a claim, number, comparison, process, place,
   person, event, term, quote, feeling, joke or list.
3. Take the first type that fits. A claim gets the source page; numbers get a chart chosen by their relation (time: line;
   size: bar from zero; parts: stacked bar; two variables: scatter); a process gets a moving diagram or a drawing built step
   by step; a place or journey a photo or a map; a person their own photo; a term a definition card from a named reference;
   a quote the clip or a card with its author; a feeling the speaker's face; a list of roles or tools icons with one to
   three words each.
4. Break ties by: real before generated, the speaker's own before others', pictures before text, motion for a process or
   comparison, the face for heartfelt moments.
5. Keep it only if one sentence says what a stranger learns from it about those words. No picture is better than an
   unrelated one.

Words on screen stay short: key words beside the part of a picture they name, never the sentence being spoken. The
research behind this: unrelated interesting material lowers understanding (Mayer, Heiser and Lonn 2001,
https://doi.org/10.1037/0022-0663.93.1.187; Rey 2012, https://doi.org/10.1016/j.edurev.2012.05.003); two or three key
words beside a diagram help while repeated sentences hurt (Mayer and Johnson 2008, https://doi.org/10.1037/0022-0663.100.2.380;
Adesope and Nesbit 2012, https://doi.org/10.1037/a0026147); signalling helps (Alpizar, Adesope and Wong 2020,
https://doi.org/10.1007/s11423-020-09748-7); animations are cut at idea units (Castro-Alonso et al. 2021,
https://doi.org/10.1007/s10648-021-09606-9); watching a drawing being made helps (Fiorella and Mayer 2016,
https://doi.org/10.1037/edu0000065); charts use the judgements people make most accurately (Cleveland and McGill 1984,
https://doi.org/10.1080/01621459.1984.10478080) and follow the relation in the data (Financial Times Visual Vocabulary).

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
python -m videokit qa film.mp4 --out qa/ --plan film-plan.json --host vimeo         # frame count, first frames, cuts, end boxes
python -m videokit retime film-plan.json --id card3 --from 1200 --to 1290 --why "room for the title" --step turns
python -m videokit replace film-plan.json --id card3 --file card3-v2.mp4 --why "the title was wrong"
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
  leaves the speaker visible. A show clip (kind `show`) needs `host: true` (the host with the guest), `logo: true` and
  `source`. A piece that starts later than its first frame (`trim`) needs `trim_why`. End-screen boxes
  (`end_screen.boxes`) need `fill` when the plan's `hosts` include one in `check.no_end_screens`. Every entry of `changes`
  names its step and reason. Effects chosen on purpose stand in `designed` (frame ranges).
- **Why each picture is there** (`plan`, off until `videokit.check.visual_rules` is true). Each insert may carry `why` (the
  spoken words it relates to or explains), `text` (its words on screen) and `source`. A `definition` or `quote` without
  `source` fails ("Proverb" or "Old saying" for a saying with no author found). An insert without `why`, a plain text box
  (kind `text`) and a card over `text_words` (12) words, or `long_words` (30) for a definition or quote, are flagged.
- **One timing authority** (`retime`, `replace`). A step changes a time or a piece only through these, which write it back
  into the plan with the step and the reason; `replace` keeps the old piece in `shorts-pieces/` with an index. `qa --plan`
  fails when the film's frame count differs from the plan's.
- **Pieces from their first frame** (`qa --plan`). Each full-frame motion piece (kind `motion` or `full_frame: true`) is
  compared at its `from` frame with its own first frame (or `trim`).
- **Every cut by ear** (`qa --plan` with `cuts` in frames). The cut must sit at the quietest moment within 150 ms, and, when
  faster-whisper is installed (`check.whisper_model`), no word runs across it and no word is said twice over it. Without it
  only the level is checked, and the report says `whisper: false`.
- **End boxes on the film** (`qa --plan --host vimeo`). Each box is read one second into the end screen; a flat box is empty.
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

## Sound, music and a voice model

Code: `core/videokit/finish.py` (sound, repair, music) and `core/videokit/voice.py`; settings in `videokit.music` and
`videokit.voice`. With `videokit.enabled`, the chief has `audio.check`, `audio.repair`, `music.pick`, `video.qa` and
`video.plan_check`, and stage skills in `core/chief/skills/` (video-planning, screenplay, asset-research, motion-design,
video-qa, music-and-voice).

```bash
python -m videokit sound raw.wav --out sound/ --raw                  # a raw recording, before the first cut
python -m videokit repair raw.wav --out raw-fixed.wav --fix dropouts,declip,declick,denoise,ride
python -m videokit sound film.mp4 --out sound/ --plan film-plan.json  # the finished film, with level jumps at its cuts
python -m videokit music pick --text script.md --seconds 90          # mood from the words, least used cleared track
python -m videokit music check --plan film-plan.json --voice voice.wav --music bed.wav
python -m videokit voice list
python -m videokit voice gather --recording raw-fixed.wav --words words.json --out set/ --language en --speaker Sam
python -m videokit voice manifest --folder set/clips --out voice/sam-en-2027-01.jsonl --language en
python -m videokit voice promote --id sam-en-v2                      # only when it scores better than the current one
python -m videokit patch film.mp4 --at 612.40 --to 613.10 --words "the ship" --said words.json --why "clipped" --out p1.wav
```

- **Sound check** (`sound`). Clipping, dropouts to digital silence inside sound, clicks and pops, hum at 50 or 60 Hz, the
  noise floor (raw recordings only), level jumps at a cut, a breath right at a cut, loudness and true peak. Each fault has
  its time, a short clip in `clips/` and a fix step.
- **Repair** (`repair`). A new file, never over the original. Short holes are filled with the length kept; longer ones are
  listed in `lost_sound_at`. Then declip, declick, light denoise and a slow level ride.
- **Music** (`music`). Tracks come only from your cleared list (`videokit.music.library`, a JSON of your own folder and its
  tracks with their credits); fixed tracks by kind of episode go in `videokit.music.themes`, empty by default. The mood comes
  from the words (`mood_words`). `check` fails a track outside the list, a comic track under another mood, the same track
  twice in a row, a bed less than 18 dB under the voice, and music under ten seconds of speech without a pause.
- **Voice model registry** (`voice`). Off until `videokit.voice.registry` is set. One entry per version: data manifests
  (paths and SHA-256, never audio), language (each code, and mixed speech, kept apart), base model, date, where it lives and
  its scores (similarity, word or letter error rate, the test script, a note). `promote` needs a better score on the same
  script. `train` only prints `train_command`.
- **Correction clips** (`patch`). For your own voice, or one whose owner agreed in writing. Only the words said in that slot
  (checked against `--said`), fitted to the slot, brought to the loudness around it, heard back by Whisper and scored by
  `similarity_command`. Each clip is logged; a job's `edit/patches.json` makes the description inputs ask for the voice note
  and set `synthetic`, which a YouTube upload sends as the altered or synthetic content flag.

## On a smaller computer

Renders run at a low priority (`videokit.nice`). With `machine_profile: light`, or `jobs.one_at_a_time: true`, a
render and an agent job wait for each other instead of running together.
