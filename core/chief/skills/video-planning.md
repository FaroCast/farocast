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
7. Run video.plan_check before any render. Fix every problem, and cover each flagged stretch of the speaker alone with a picture unless the writer wants the face there.
