#!/usr/bin/env python3
"""Tailscale tunnel lifecycle manager for Cradlepoint containers."""

import os
import subprocess
import time
import signal
import sys
import logging

from csclient import CSClient

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s',
    stream=sys.stdout
)
log = logging.getLogger(__name__)

cs = CSClient("tailscale-tunnel")

STATE_DIR = '/var/lib/tailscale'

_running = True
_socat = None


def stop(signum, frame):
    global _running
    log.info("Signal %s received, shutting down", signum)
    _running = False


signal.signal(signal.SIGTERM, stop)
signal.signal(signal.SIGINT, stop)


def cfg(key, env_fallback=None, default=None):
    """Read from SDK config store, fall back to env var, then default."""
    try:
        if cs.ON_DEVICE:
            val = cs.get_appdata(f"tailscale-tunnel.{key}")
            if val is not None:
                return val
    except Exception as e:
        log.warning("Config store read failed for %s: %s", key, e)
    return os.environ.get(env_fallback or '', default)


def run(cmd, check=True):
    log.info("$ %s", ' '.join(cmd))
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.stdout:
        log.info(result.stdout.strip())
    if result.stderr:
        log.warning(result.stderr.strip())
    if check and result.returncode != 0:
        raise RuntimeError(f"Command failed: {' '.join(cmd)}")
    return result


def start_tailscaled():
    os.makedirs(STATE_DIR, exist_ok=True)
    proc = subprocess.Popen(
        ['tailscaled', '--statedir', STATE_DIR, '--tun', 'userspace-networking'],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT
    )
    log.info("tailscaled started (pid=%s)", proc.pid)
    time.sleep(2)
    return proc


def tailscale_up():
    authkey = cfg('authkey', 'TAILSCALE_AUTHKEY')
    if not authkey:
        log.warning("tailscale-tunnel.authkey not set — skipping tailscale up")
        return False

    cmd = ['tailscale', 'up', '--authkey', authkey, '--accept-routes']

    hostname = cfg('hostname', 'TAILSCALE_HOSTNAME')
    if hostname:
        cmd += ['--hostname', hostname]

    tags = cfg('advertise_tags', 'TAILSCALE_ADVERTISE_TAGS')
    if tags:
        cmd += ['--advertise-tags', tags]

    run(cmd)
    log.info("Tailscale connected")
    return True


def get_tailscale_ip():
    result = run(['tailscale', 'ip', '-4'], check=False)
    ip = result.stdout.strip()
    return ip if result.returncode == 0 and ip else None


def start_socat(ts_ip):
    global _socat

    local_host = cfg('local_host', 'TUNNEL_LOCAL_HOST', '127.0.0.1')
    local_port = cfg('local_port', 'TUNNEL_LOCAL_PORT')
    ts_port    = cfg('tailscale_port', 'TUNNEL_TAILSCALE_PORT')

    if not local_port or not ts_port:
        log.warning("local_port or tailscale_port not configured — skipping port forward")
        return

    # Terminate existing socat if running
    if _socat and _socat.poll() is None:
        log.info("Stopping existing socat")
        _socat.terminate()
        try:
            _socat.wait(timeout=5)
        except subprocess.TimeoutExpired:
            _socat.kill()

    # fork: each new connection spawns a child — supports multiple simultaneous connections
    cmd = [
        'socat',
        f'TCP-LISTEN:{ts_port},bind={ts_ip},reuseaddr,fork',
        f'TCP:{local_host}:{local_port}'
    ]
    log.info("socat: %s:%s -> %s:%s", ts_ip, ts_port, local_host, local_port)
    _socat = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)


def tailscale_status():
    return run(['tailscale', 'status'], check=False).returncode == 0


def main():
    log.info("Starting tailscale-tunnel")

    daemon = start_tailscaled()
    tailscale_up()

    ts_ip = None
    for _ in range(10):
        ts_ip = get_tailscale_ip()
        if ts_ip:
            log.info("Tailscale IP: %s", ts_ip)
            break
        time.sleep(2)

    if ts_ip:
        start_socat(ts_ip)
    else:
        log.error("Could not obtain Tailscale IP — port forward not started")

    while _running:
        if daemon.poll() is not None:
            log.error("tailscaled exited (rc=%s), restarting", daemon.returncode)
            daemon = start_tailscaled()
            tailscale_up()

        if not tailscale_status():
            log.warning("Tailscale not connected, reconnecting")
            tailscale_up()
            ts_ip = get_tailscale_ip()
            if ts_ip:
                start_socat(ts_ip)

        if _socat and _socat.poll() is not None:
            log.warning("socat exited (rc=%s), restarting", _socat.returncode)
            ts_ip = ts_ip or get_tailscale_ip()
            if ts_ip:
                start_socat(ts_ip)

        time.sleep(30)

    log.info("Shutting down")
    if _socat and _socat.poll() is None:
        _socat.terminate()
    run(['tailscale', 'down'], check=False)
    daemon.terminate()
    daemon.wait(timeout=5)
    log.info("Done")


if __name__ == '__main__':
    main()
