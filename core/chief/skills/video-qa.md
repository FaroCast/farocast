---
name: video-qa
words: [qa, check, checks, review, flash, flashes, finished, subtitles, srt, proof, playable, broken]
tools: [video.qa, audio.check, video.plan_check]
---
Checking a finished film, in order.
1. Check the rendered file, never the plan: video.qa with the plan, the subtitles, the word times, OCR and the host of this version.
2. Check its sound too: audio.check with the plan.
3. Every shot under 0.5 s is looked at on its frame strip; a 1 to 3 frame flash fails unless it is in the plan's designed ranges.
4. OCR: no web address outside the allow list, no banned word, no file name, TODO or draft, no third-person label about the speaker.
4b. Visual checks, one line per insert: it relates to or explains the words 3 s either side (write the sentence); a personal photo matches that subject; count text boxes and cards over 12 words; every definition names its source and matches it; every quote is attributed or says "Proverb"; no unflattering photo of the speaker; no end-screen look before the last 20 s; the density checks pass; no kind repeats three times where the words change in kind.
5. Each of the writer's notes from every round is ticked with its time and frame.
6. A second check is made by another agent that did not make the film, with the same tools and steps, before the writer sees it.
7. The report says what was not checked (listening by ear, a real player, what OCR cannot see) and lists every problem with its time.
8. Old runs go only after a passed report (`python -m videokit clear`). Nothing is posted or uploaded.
