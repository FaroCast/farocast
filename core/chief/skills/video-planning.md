---
name: video-planning
words: [plan, planning, brief, timeline, frames, retime, episode, length, chapters, opener, splash]
tools: [video.find, video.plan_check, music.pick]
---
Planning a film, in order. Tick a step only with a tool's answer; a step that cannot be done is a question to the writer.
1. Find the video and its sources first (video.find). Read every earlier round of the writer's notes, not only the newest.
2. Name the kind of episode (standard, motivational, serious, a person's story, lesson, short): the opener and music follow from it. When unclear, ask.
3. All times live in one film plan, in whole frames. A step changes a time only by `python -m videokit retime` with the step and the reason; a piece is swapped only by `replace`, which keeps the old one for shorts.
4. Effects chosen on purpose (a dissolve, a flash) go into the plan's "designed" frame ranges, so every check passes them alike.
5. Lengths are aims. No thought is cut short to reach one; each section ends on a whole thought.
6. Plan in small steps, one input and one output each, so each can be run and checked alone.
7. Choose every visual in order (docs/video-producer.md, "Choosing the visual for each moment"): write the film's purpose, audience and each section's tone; for each moment read the words 3 s either side and name what is said (claim, number, comparison, process, place, person, event, term, quote, feeling, joke, list); take the first fitting type (real before generated, the speaker's own before others', pictures before text, motion for a process or comparison, the face for heartfelt moments); keep it only if one sentence says what a stranger learns from it about those words, else keep the face. No picture is better than an unrelated one.
8. Every plan row carries kind, why (the words it belongs to and that sentence) and text; a definition or quote carries source ("Proverb" for a saying with no author found).
9. Run video.plan_check before any render. Fix every problem, and cover each flagged stretch of the speaker alone with a picture unless the writer wants the face there.
