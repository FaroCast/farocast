# Videos: a script becomes a narrated demo

You write what is said. The model suggests what to show. You approve, and Farocast records it with real tools: a
terminal, a code editor and a browser on a virtual screen, explained by a voice. Videos are off until you turn them on:

```yaml
video:
  enabled: true
```

You need Docker and ffmpeg. The recording studio is a container image you build once.

## Try it

```bash
farocast video studio                  # builds the recording studio, once (Docker; downloads about 2 GB)
farocast video new ~/demos/todo        # a small sample: script, project and notes
farocast video plan ~/demos/todo       # the model chooses the actions; the check prints what is wrong
farocast video approve ~/demos/todo    # after you have read plan.yaml
farocast video build ~/demos/todo      # voice, record, join, verify; the result is todo.mp4
```

Studio > Videos does the same with buttons. It finds every `<project>/videos/<name>/script.md` in the content folder
(`video.folder_glob`). The plan is made by the `video_plan` job in `models.yaml`, on the strong slot.

## The script

```markdown
# Title of the video

## Open the project
[SHOW: the editor with app.py]
> Here is the whole app. It is one file.

## Clip: outro.mp4
```

- Lines that start with `> ` are spoken, word for word.
- `[SHOW: ...]` tells the model what the viewer should see. It is never spoken.
- `## Clip: name.mp4` puts a finished clip there, such as slides or an intro.
- The files the demo opens and runs go in `project/`. A copy of it goes into the studio. Files named `.env` are left
  out.
- `notes.md` is for the model. Write one fact per line, above all the exact form of each command. Small models invent
  commands when nobody tells them the right ones.

Editing the script or the plan removes the approval.

## The voice

Set `video.voice.engine` in the settings. Farocast ships no voice and no voice model of its own.

| Engine | What it is |
|---|---|
| `piper` | A free voice on this computer. `pip install piper-tts`, then `python -m piper.download_voices en_US-lessac-medium --data-dir ~/.local/share/piper-voices`. Each Piper voice has its own licence; check it before you publish. |
| `command` | Your own program, such as another text-to-speech engine or service. `video.voice.command` must hold `{text}` (a text file) and `{wav}` (the sound to write). Clone only your own voice, or one whose owner agreed in writing. |
| `recorded` | You read it. Put `voice/01.wav`, `voice/02.wav` and so on in the video's folder, one per line of the plan. |

### How words are said

Write terms in the script the way people type them (`SSH`, `uname`, `NVMe`): the captions and the plan keep that form.
Before speaking, each word is looked up in `core/video/pronounce.yaml`, a shipped list of computing terms, and in your
own `video.voice.say_as`, which wins (`{JSON: "Jason"}`). The list has four parts:

| Part | What it holds | Example |
|---|---|---|
| `spell` | acronyms said letter by letter, written with spaces | `SSH: S S H` |
| `mixed` | partly letters, partly a word or a number, and commands as a teacher reads them aloud | `IPv6: I P v six`, `chmod: C H mod` |
| `words` | terms said as a word, written the way they sound | `SCSI: scuzzy` |
| `heard` | how a speech checker writes a word the voice said rightly | `colonel: kernel` |

The swap is word by word, so `IP` inside `SHIP` is left alone, and a plural adds "s" to the last letter (`SSDs`
becomes `S S Ds`). Set `video.voice.pronounce: false` to use only your own list.

Why spell at all: a voice's text cleaner leaves acronyms as written and the model guesses ("you knew" for "GNU").
Spelled letters still flow: about 0.13 s between letters against 0.06 s between words with a neural voice, so a
three-letter acronym takes under half a second.

`farocast video check` warns about two things: a capitalised term that is in neither list (decide once how it is said
and add it to `say_as`), and "a" right before spelled letters, which voices run together ("a T T Y" came out as
"ATTY"; write "the" or "one"). Avoid ending a sentence on an acronym, and write versions as words ("TPM two", not
"TPM 2.0").

### Checking what the voice said

A speech checker such as Whisper writes some rightly spoken words its own way ("colonel" for kernel, "to" for two,
"organized" for organised, "notes dot text" for "notes.txt"). `voice.letter_error(said, heard)` puts both sides through
the same mapping (the `heard` part of the list, plus your own dictionary passed to `voice.heard_list`) before it counts
wrong letters, so only real slips count; above about 0.03 a take is worth making again. A small local model that writes
or checks narration should use `voice.spoken()` for the voice, `voice.pronounce_warnings()` before voicing and
`voice.letter_error()` after, and reword a piece that still fails after new takes instead of asking for more takes.

## What is checked, and what is not

Before recording: the narration equals the script, every file and highlighted line exists, no running command is left
in the way, no page outside this computer is opened, and nothing that could show a key is typed. After recording:
every awaited text appeared, no error text is on the terminal, the highlighted lines are on screen, and the format,
length and loudness (`video.loudness`) are right.

No check can tell whether the picture fits the sentence. In tests some weak choices passed every check, such as
running two steps at once. Read the plan before you approve it, and watch the video before you use it.

## Safety

The recording happens in a container with its own screen, and only the video's folder is shared with it (read-only).
Commands in the plan run inside that container, not on your computer. `video.docker: true` lets a demo start
containers of its own. It needs a privileged container, which has far more rights on this computer, so leave it off
unless you need it.

The studio image is built from the Playwright image and adds code-server (the open-source build of VS Code), ttyd,
ffmpeg and the JetBrains Mono font, all downloaded when you build it; none of them is shipped with Farocast. It needs
processor power and about 3 GB of disk.
