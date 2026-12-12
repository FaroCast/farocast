# Demo video

How `docs/assets/farocast-demo.mp4` and the README GIFs are made, so they can be made again after the UI changes.

1. Start Farocast from a fresh data folder, with setup not finished and a model server the wizard can find
   (the recording picks `gemma3:4b` from Ollama):

   ```bash
   export FAROCAST_HOME=/tmp/farocast-video HOME=/tmp/demo-home   # a throwaway home, so ~ paths stay out of yours
   mkdir -p $FAROCAST_HOME $HOME && printf 'studio:\n  api_port: 8799\n' > $FAROCAST_HOME/config.yaml
   ./farocast start
   ```

2. Record the walkthrough (headless Chromium from the browser worker's Playwright, about 80 seconds):
   `FAROCAST_URL=http://127.0.0.1:8799 node scripts/demo/record.mjs /tmp/rec`
3. Pick the music. The published video uses *Technology Innovation Motivational* by cleanmindsounds, which the
   composer offers for free use in videos (YouTube 5Ba440lx4_U); compose.sh levels any track to -18 LUFS. For an
   original track built from code, run `python3 scripts/demo/music.py /tmp/music.wav 100` (numpy and scipy).
4. Take a screenshot of the desktop window (`./farocast desktop`) as `desktop.png`.
5. Put it together: `scripts/demo/compose.sh /tmp/rec /tmp/music.wav desktop.png /tmp/demo-out`
   (ffmpeg, ImageMagick, Inkscape).
