"""The video producer's tools: find pictures and B-roll, design covers and post images, make motion graphics, and cut a
B-roll video with music, subtitles and a closing slide. Everything runs on this computer.

  jobs.py      a job's folder, its credits file, the light way to run heavy programs, headless Chromium, the play check
  assets.py    the asset finder: the library, your own photos (only those listed as you alone), then free sources with a
               clear licence; every source is saved before it is used and credited
  design.py    "local Canva": HTML templates rendered to PNG in headless Chromium, with text fit, safe areas and contrast
  motion.py    titles, lower thirds, jargon boxes, source slides and diagram reveals, rendered frame by frame to video
  edit.py      a screenplay (or a lesson, or a narration file) becomes a cut with B-roll, music, subtitles and a closing slide
  brief.py     finds a lesson or video in the content folder by its name or number, for the chief
  chief_tools.py  the chief's tools for all of the above

From a terminal: python -m videokit --help (run from core). Nothing here posts, uploads or publishes.
"""
