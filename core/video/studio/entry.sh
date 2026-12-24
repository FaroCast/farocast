#!/usr/bin/env bash
# Start the on-screen tools, then record one plan: entry.sh PLAN.yaml BEATS.json OUT_DIR (paths inside /video and /out).
set -e
if [ "${STUDIO_DOCKER:-0}" = 1 ]; then          # only with video.docker on; needs docker run --privileged
  dockerd > /var/log/dockerd.log 2>&1 &
  for _ in $(seq 60); do docker info > /dev/null 2>&1 && break; sleep 1; done
  chmod 666 /var/run/docker.sock
fi
rm -rf /home/demo/project
if [ -d "/video/${STUDIO_PROJECT:-project}" ]; then cp -r "/video/${STUDIO_PROJECT:-project}" /home/demo/project; else mkdir /home/demo/project; fi
find /home/demo/project -name '.env*' -type f -delete     # keys never reach the screen
chown -R demo:demo /home/demo
sudo -u demo -H bash -lc 'cd ~ && ttyd -p 7681 -W -t fontSize=18 -t fontFamily="JetBrains Mono" -t "theme={\"background\":\"#1e1e1e\"}" -t disableLeaveAlert=true bash -l > /tmp/ttyd.log 2>&1 &'
sudo -u demo -H bash -lc 'code-server --bind-addr 127.0.0.1:8080 --auth none --disable-telemetry --disable-update-check --disable-workspace-trust ~ > /tmp/code-server.log 2>&1 &'
for port in 7681 8080; do
  for _ in $(seq 60); do curl -sf -o /dev/null "http://127.0.0.1:$port" && break; sleep 1; done
done
exec python3 /studio/record.py "$@"
