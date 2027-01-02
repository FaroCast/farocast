---
name: music-and-voice
words: [music, track, mood, theme, distorted, distortion, clipping, clipped, dropout, dropouts, click, clicks, hum, repair, revoice, patch, model]
tools: [audio.check, audio.repair, music.pick, audio.measure]
---
Music, repair and the voice model, in order.
1. Check the raw recording before the first cut: audio.check with raw true. Every fault comes with its time, a clip and a fix.
2. Repair into a new file (audio.repair); the original stays. Check the repaired file again and listen to each mended word.
3. A hole too long to fill, or a word still torn, is left out if the sentence stands without it, taken from elsewhere in the same recording, or revoiced.
4. Revoicing is for the speaker's own voice only, with their written consent: a correction clip of exactly the words they said, never new words, made with `python -m videokit patch` and the current model in the registry (`voice list`). Each clip is logged; the description then carries the voice note and the upload the synthetic flag. Tell the writer which words were revoiced.
5. Music is its own step: music.pick with a fixed theme (videokit.music.themes, empty until the writer sets it), else the mood from what is said. Only tracks in the writer's cleared list (videokit.music.library).
6. No music under heavy speech; the bed sits 18 to 22 LU under the voice. Check it with `python -m videokit music check`.
7. A voice model is retrained from new clean speech (`voice gather`, `voice due`) only while the machine is idle; a new version is promoted only when it scores better. The writer starts training, never while a render runs.
8. Check the finished film's sound again (audio.check with the plan): -14 LUFS, true peak at most -1 dBTP.
