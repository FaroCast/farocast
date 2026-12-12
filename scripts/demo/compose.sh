#!/usr/bin/env bash
# Builds the demo video and README GIFs from a recording made by record.mjs.
#
#   scripts/demo/compose.sh <recording-dir> <music.wav> <desktop-window.png> <out-dir>
#
# <recording-dir> holds demo.webm and scenes.json. <music.wav> is any track at least as long as the video (music.py
# makes one; any other licensed track works). <desktop-window.png> is a screenshot of the desktop window. Writes
# farocast-demo.mp4 (1920x1080), demo-setup.gif and demo-write-approve.gif. Needs ffmpeg, ImageMagick and python3.
set -euo pipefail
REC="$1"; MUSIC="$2"; DESK="$3"; OUT="$4"
here="$(cd "$(dirname "$0")" && pwd)"; repo="$(cd "$here/../.." && pwd)"
work="$OUT/work"; mkdir -p "$work"
BOLD="$(fc-match 'Noto Sans:bold' file | sed 's/^:file=//')"
REG="$(fc-match 'Noto Sans' file | sed 's/^:file=//')"
VER="$(cat "$repo/VERSION")"
FPS=30; XF=0.6

# ---- background and cards (1920x1080) ----
convert -size 1920x1080 gradient:'#1A3150'-'#0C1828' \
  \( -size 1920x1080 radial-gradient:'rgba(95,193,185,0.22)'-'rgba(95,193,185,0)' -geometry +0-300 \) -compose screen -composite \
  "$work/bg.png"
inkscape "$repo/docs/assets/logo.svg" --export-type=png --export-filename="$work/logo.png" -w 168 -h 168 >/dev/null 2>&1

convert "$work/bg.png" "$work/logo.png" -gravity center -geometry +0-170 -composite \
  -font "$BOLD" -fill white -pointsize 96 -annotate +0+0 'Farocast' \
  -font "$REG" -fill '#C9D6E3' -pointsize 38 -annotate +0+92 'Plan, check, approve and track your writing on every platform,' \
  -annotate +0+144 'from your own computer, with local or hosted models.' \
  -font "$REG" -fill '#5FC1B9' -pointsize 28 -annotate +0+250 "Version $VER  ·  open source  ·  Linux and macOS" \
  "$work/title.png"

# the desktop window: rounded corners cleaned, a soft shadow, a caption
convert "$DESK" -shave 2x2 -resize 1180x "$work/win-raw.png"
read -r ww wh < <(identify -format '%w %h\n' "$work/win-raw.png")
convert -size "${ww}x${wh}" xc:black -fill white -draw "roundrectangle 0,0 $((ww-1)),$((wh-1)) 12,12" "$work/win-mask.png"
convert "$work/win-raw.png" "$work/win-mask.png" -alpha off -compose CopyOpacity -composite "$work/win.png"
convert "$work/win.png" \( +clone -background black -shadow 60x24+0+18 \) +swap -background none -layers merge +repage "$work/win-shadow.png"
convert "$work/bg.png" "$work/win-shadow.png" -gravity north -geometry +0+40 -composite \
  -font "$BOLD" -fill white -pointsize 40 -gravity south -annotate +0+78 'Prefer an app? ./farocast desktop' \
  -font "$REG" -fill '#C9D6E3' -pointsize 28 -annotate +0+34 'The same Studio in its own window, with a tray icon and a menu launcher. Web and desktop work side by side.' \
  "$work/desktop.png"

convert "$work/bg.png" "$work/logo.png" -gravity center -geometry +0-200 -composite \
  -font "$BOLD" -fill white -pointsize 64 -annotate +0-20 'github.com/FaroCast/farocast' \
  -font "$REG" -fill '#C9D6E3' -pointsize 34 -annotate +0+56 'git clone, ./install.sh, ./farocast start' \
  -font "$REG" -fill '#5FC1B9' -pointsize 28 -annotate +0+150 "Apache-2.0  ·  v$VER  ·  nothing goes live without your approval" \
  "$work/outro.png"

still() { ffmpeg -loglevel error -y -loop 1 -t "$2" -i "$1" -vf "fps=$FPS,format=yuv420p" -c:v libx264 -crf 18 -preset medium "$3"; }
still "$work/title.png" 4.5 "$work/s1.mp4"  # cheap; the framed recording below is reused when present
still "$work/desktop.png" 6 "$work/s3.mp4"
still "$work/outro.png" 6 "$work/s4.mp4"

# ---- the recording, framed, with one caption per scene ----
python3 - "$REC/scenes.json" "$work" <<'PY'
import json, sys, pathlib
d = json.load(open(sys.argv[1])); work = pathlib.Path(sys.argv[2])
sc = d["scenes"]; end = d["duration"]
parts = []
for i, s in enumerate(sc):
    a = max(0.0, s["at"] - 0.2); b = sc[i + 1]["at"] - 0.2 if i + 1 < len(sc) else end
    (work / f"cap{i}.txt").write_text(s["caption"])
    parts.append(f"drawtext=fontfile='{{REG}}':textfile='{work}/cap{i}.txt':fontsize=31:fontcolor=white:"
                 f"x=(w-text_w)/2:y=1018:enable='between(t,{a:.2f},{b:.2f})':alpha='min(1,(t-{a:.2f})*4)'")
(work / "captions.txt").write_text(",".join(parts))
PY
CAPS="$(sed "s|{REG}|$REG|g" "$work/captions.txt")"
convert -size 1548x972 xc:none -fill 'rgba(0,0,0,0.45)' -draw 'roundrectangle 0,0 1547,971 14,14' -blur 0x10 "$work/frame-shadow.png"
[ -s "$work/s2.mp4" ] && [ "$work/s2.mp4" -nt "$REC/demo.webm" ] || ffmpeg -loglevel error -y -loop 1 -i "$work/bg.png" -i "$work/frame-shadow.png" -i "$REC/demo.webm" -filter_complex "\
  [2:v]fps=$FPS,scale=1536:960:flags=lanczos,format=rgba[rec];\
  [0:v][1:v]overlay=186:26[b];\
  [b][rec]overlay=192:24:shortest=1,$CAPS,format=yuv420p[v]" \
  -map '[v]' -c:v libx264 -crf 18 -preset medium "$work/s2.mp4"

# ---- join with crossfades, add music ----
dur() { ffprobe -v error -show_entries format=duration -of csv=p=0 "$1"; }
d1=$(dur "$work/s1.mp4"); d2=$(dur "$work/s2.mp4"); d3=$(dur "$work/s3.mp4"); d4=$(dur "$work/s4.mp4")
o1=$(python3 -c "print($d1-$XF)"); o2=$(python3 -c "print($d1+$d2-2*$XF)"); o3=$(python3 -c "print($d1+$d2+$d3-3*$XF)")
total=$(python3 -c "print(round($d1+$d2+$d3+$d4-3*$XF,2))")
ffmpeg -loglevel error -y -i "$work/s1.mp4" -i "$work/s2.mp4" -i "$work/s3.mp4" -i "$work/s4.mp4" -i "$MUSIC" -filter_complex "\
  [0:v]fps=$FPS,settb=AVTB[v0];[1:v]fps=$FPS,settb=AVTB[v1];[2:v]fps=$FPS,settb=AVTB[v2];[3:v]fps=$FPS,settb=AVTB[v3];\
  [v0][v1]xfade=transition=fade:duration=$XF:offset=$o1[a];\
  [a][v2]xfade=transition=fade:duration=$XF:offset=$o2[b];\
  [b][v3]xfade=transition=fade:duration=$XF:offset=$o3,format=yuv420p[v];\
  [4:a]atrim=0:$total,asetpts=PTS-STARTPTS,loudnorm=I=-18:TP=-2:LRA=11,aresample=48000,afade=t=in:d=1.5,afade=t=out:st=$(python3 -c "print($total-3.5)"):d=3.5[m]" \
  -map '[v]' -map '[m]' -c:v libx264 -crf 20 -preset slow -c:a aac -b:a 160k -movflags +faststart "$OUT/farocast-demo.mp4"

# ---- GIFs for the README (from the framed recording, half size, a little faster) ----
gif() { # start end name
  ffmpeg -loglevel error -y -ss "$1" -to "$2" -i "$work/s2.mp4" -vf "setpts=PTS/1.25,fps=12,scale=960:-1:flags=lanczos,split[x][y];[x]palettegen=max_colors=128:stats_mode=diff[p];[y][p]paletteuse=dither=bayer:bayer_scale=4:diff_mode=rectangle" "$OUT/$3"
}
read -r w0 w1 a0 a1 < <(python3 -c "
import json; s=json.load(open('$REC/scenes.json'))['scenes']
f=lambda k: next(x['at'] for x in s if x['caption'].startswith(k))
print(0, f('Home'), f('Write'), f('Projects'))")
gif "$w0" "$w1" demo-setup.gif
gif "$a0" "$a1" demo-write-approve.gif
echo "video: $OUT/farocast-demo.mp4 (${total}s)"; ls -la "$OUT"/*.gif "$OUT"/*.mp4
