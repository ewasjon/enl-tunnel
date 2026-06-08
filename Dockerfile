ARG TARGETARCH=arm64

FROM --platform=linux/${TARGETARCH} ubuntu:25.04

ARG TAILSCALE_TUNNEL_VERSION=0.0.0

ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y \
    tini supervisor python3 python3-pip curl socat \
    && ln -s /usr/bin/python3 /usr/bin/python \
    && rm -rf /var/lib/apt/lists/*

# Install tailscale
RUN curl -fsSL https://pkgs.tailscale.com/stable/ubuntu/noble.noarmor.gpg \
      | tee /usr/share/keyrings/tailscale-archive-keyring.gpg >/dev/null \
    && curl -fsSL https://pkgs.tailscale.com/stable/ubuntu/noble.tailscale-keyring.list \
      | tee /etc/apt/sources.list.d/tailscale.list \
    && apt-get update && apt-get install -y tailscale \
    && rm -rf /var/lib/apt/lists/*

RUN pip3 install --no-cache-dir --break-system-packages requests

RUN mkdir /tailscale-tunnel

COPY ./main.py ./csclient.py ./cp.py /tailscale-tunnel/
COPY ./package_application.py /package_application.py
COPY ./package.ini /tailscale-tunnel/package.ini
COPY ./start.sh /tailscale-tunnel/start.sh

RUN version_minor=$(echo ${TAILSCALE_TUNNEL_VERSION} | cut -d'.' -f2) && \
    sed -i "s/version_minor = 0/version_minor = ${version_minor}/" /tailscale-tunnel/package.ini

COPY <<EOF /tailscale-tunnel/.env
TAILSCALE_TUNNEL_VERSION=${TAILSCALE_TUNNEL_VERSION}
EOF

RUN python3 /package_application.py tailscale-tunnel

COPY <<EOF /etc/supervisord.conf
[supervisord]
nodaemon=true
user=root

[program:main]
directory=/tailscale-tunnel
command=python main.py
autostart=true
autorestart=true
environment=TAILSCALE_AUTHKEY=%(ENV_TAILSCALE_AUTHKEY)s,TAILSCALE_HOSTNAME=%(ENV_TAILSCALE_HOSTNAME)s,TAILSCALE_ADVERTISE_TAGS=%(ENV_TAILSCALE_ADVERTISE_TAGS)s,TAILSCALE_TUNNEL_VERSION=%(ENV_TAILSCALE_TUNNEL_VERSION)s,TUNNEL_LOCAL_HOST=%(ENV_TUNNEL_LOCAL_HOST)s,TUNNEL_LOCAL_PORT=%(ENV_TUNNEL_LOCAL_PORT)s,TUNNEL_TAILSCALE_PORT=%(ENV_TUNNEL_TAILSCALE_PORT)s
stdout_logfile=/dev/fd/1
stderr_logfile=/dev/fd/2
stdout_logfile_maxbytes=0
stderr_logfile_maxbytes=0
EOF

ENV TAILSCALE_AUTHKEY=""
ENV TAILSCALE_HOSTNAME=""
ENV TAILSCALE_ADVERTISE_TAGS=""
ENV TAILSCALE_TUNNEL_VERSION=${TAILSCALE_TUNNEL_VERSION}
ENV TUNNEL_LOCAL_HOST=""
ENV TUNNEL_LOCAL_PORT=""
ENV TUNNEL_TAILSCALE_PORT=""

ENTRYPOINT ["/usr/bin/tini", "--"]
CMD ["supervisord", "-c", "/etc/supervisord.conf"]
