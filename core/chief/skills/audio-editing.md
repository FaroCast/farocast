---
name: audio-editing
words: [audio, sound, voice, narration, podcast, loudness, loud, quiet, lufs, silence, silences, pause, pauses, noise, music, mix]
tools: [audio.check, audio.measure, audio.clean, audio.repair, video.build]
---
Audio editing, in order. Code measures; the writer listens before anything goes out.
1. Measure first: audio.check on the file (raw true for a recording) finds clipping, dropouts, clicks, hum, noise and level jumps, each with a clip and a fix; audio.measure gives the loudness (LUFS), the peak and the long pauses. Repair what the check found with audio.repair (a new file; the original stays), then check again.
2. Clean only what the numbers ask for: audio.clean cuts a pause longer than max_pause down to max_pause (shorter pauses stay as they are, so speech never runs together) and brings the loudness to the target (-14 LUFS for most platforms, peak at most -1.5 dBTP).
3. A video file keeps its picture as it is: only its loudness changes, never its timing, so lips stay in sync. Cutting pauses out of a film is a video edit (video.build).
4. Never cut inside a word. A pause that carries meaning stays.
5. Music sits under the voice, never over it, and only tracks with saved terms are used, each credited.
6. Measure the result again and report before and after, with the new file's path.
