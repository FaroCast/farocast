# The recording studio for demo videos: a terminal, a code editor and a browser on a virtual 1920x1080 screen, and ffmpeg
# to record it. Nothing on your own desktop is recorded, and nothing here can reach your files except the video's folder.
#   - ttyd serves the terminal, code-server (the open-source build of VS Code) the editor, both shown in Chromium;
#   - Playwright drives the keyboard and mouse;
#   - with video.docker on, the studio also runs its own Docker engine, so a demo may start containers without touching yours.
FROM mcr.microsoft.com/playwright/python:v1.49.1-noble
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
      xvfb ffmpeg ttyd jq curl git sudo less nano tree python3-venv iptables docker.io docker-compose-v2 \
      fonts-jetbrains-mono fonts-noto-core \
    && rm -rf /var/lib/apt/lists/*
ARG CODE_SERVER=4.96.4
RUN curl -fsSL -o /tmp/cs.deb "https://github.com/coder/code-server/releases/download/v${CODE_SERVER}/code-server_${CODE_SERVER}_$(dpkg --print-architecture).deb" \
    && apt-get install -y /tmp/cs.deb && rm /tmp/cs.deb
RUN pip install --no-cache-dir --break-system-packages playwright==1.49.1 pyyaml==6.0.2
# The person on screen. Uid 1000, so files shared with containers stay readable.
RUN userdel ubuntu && useradd -u 1000 -m -s /bin/bash -G sudo demo && echo 'demo ALL=(ALL) NOPASSWD:ALL' > /etc/sudoers.d/demo
COPY home/ /home/demo/
RUN chown -R demo:demo /home/demo
COPY entry.sh record.py /studio/
ENTRYPOINT ["bash", "/studio/entry.sh"]
