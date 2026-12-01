#!/usr/bin/env python3
"""Start Dream Car on fixed host ports: frontend 5004, api 5005."""
import argparse
import json
import os
from pathlib import Path
import pwd
import re
import socket
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parent.parent
TUNNEL_UNIT = 'dream-car-tunnel.service'
FRONTEND_PORT = 5004
BACKEND_PORT = 5005


def git_command(repository):
    command = ['git', '-C', str(repository)]
    owner = repository.stat().st_uid
    if os.geteuid() == 0 and owner != 0:
        command = ['runuser', '-u', pwd.getpwuid(owner).pw_name, '--', *command]
    return command


def build_environment():
    commit = lambda repository: subprocess.check_output(
        [*git_command(repository), 'rev-parse', '--short', 'HEAD'], text=True).strip()
    return {**os.environ,
            'GIT_COMMIT': commit(ROOT),
            'FRONTEND_GIT_COMMIT': commit(ROOT.parent / 'dream-car-v2-front-end'),
            'BUILT_AT': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}


def pull_sources():
    repositories = [ROOT, ROOT.parent / 'dream-car-v2-front-end']
    commands = []
    for repository in repositories:
        command = git_command(repository)
        commands.append(command)
    for command in commands:
        git_env = {**os.environ, 'GIT_TERMINAL_PROMPT': '0'}
        subprocess.run([*command, 'fetch', '--prune', 'origin'], check=True, env=git_env)
        subprocess.run([*command, 'checkout', '--force', '-B', 'main', 'origin/main'], check=True, env=git_env)
        subprocess.run([*command, 'reset', '--hard', 'origin/main'], check=True, env=git_env)


def require_free_ports(ports, reserved=(), owned=()):
    busy = []
    for port in ports:
        if port in owned:
            continue
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            try:
                sock.bind(('127.0.0.1', port))
            except OSError:
                busy.append(port)
                continue
        if port in reserved:
            busy.append(port)
    if busy:
        raise RuntimeError('Required port(s) busy: ' + ', '.join(map(str, busy))
                           + '. Ports are fixed and no other port will be used.')


def container_ports(ids):
    if not ids:
        return set()
    containers = json.loads(subprocess.check_output(['docker', 'inspect', *ids], text=True))
    return {int(binding['HostPort']) for container in containers
            for bindings in (container.get('NetworkSettings', {}).get('Ports') or {}).values()
            for binding in (bindings or []) if binding.get('HostPort')}


def docker_reserved_ports():
    # Docker can reserve ports through NAT even when no socket listener is visible.
    return container_ports(subprocess.check_output(['docker', 'ps', '-q'], text=True).split())


def own_ports():
    ids = subprocess.check_output(['docker', 'compose', 'ps', '-q'], text=True).split()
    return container_ports(ids)


def wait_ports_released(ports, timeout=20):
    deadline = time.time() + timeout
    while True:
        try:
            require_free_ports(ports)
            return
        except RuntimeError:
            if time.time() >= deadline:
                raise
            time.sleep(1)


def restore_previous():
    print('Restoring the previous Dream Car containers.', file=sys.stderr)
    subprocess.run(['docker', 'compose', 'start', 'frontend', 'api'], check=False)


def wait_tunnel_url(timeout=30):
    deadline = time.monotonic() + timeout
    try:
        # Read only this service invocation, never URLs from earlier launches.
        invocation = subprocess.check_output([
            'systemctl', 'show', TUNNEL_UNIT, '--property=InvocationID', '--value',
        ], text=True, timeout=3).strip()
        if not re.fullmatch(r'[0-9a-f]{32}', invocation):
            return None
        while time.monotonic() < deadline:
            logs = subprocess.check_output([
                'journalctl', '-b', '--no-pager', '-o', 'cat',
                '_SYSTEMD_INVOCATION_ID=' + invocation,
            ], text=True, timeout=max(0.1, min(3, deadline - time.monotonic())))
            urls = re.findall(r'https://[a-z0-9-]+\.trycloudflare\.com\b', logs)
            if urls:
                return urls[-1]
            time.sleep(max(0, min(1, deadline - time.monotonic())))
    except (OSError, subprocess.SubprocessError):
        return None
    return None


def start_tunnel(frontend):
    cloudflared = shutil.which('cloudflared')
    if not cloudflared:
        print('App is running; install cloudflared to enable the public tunnel.', file=sys.stderr)
        return
    # A separate systemd unit survives logout and the end of the boot launcher.
    # Restart only our own tunnel, leaving other Cloudflare services untouched.
    subprocess.run(['systemctl', 'stop', TUNNEL_UNIT], check=False,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        subprocess.run([
            'systemd-run', '--unit=' + TUNNEL_UNIT, '--collect',
            '--property=Restart=on-failure', '--property=RestartSec=5',
            '--', cloudflared, 'tunnel', '--url', f'http://127.0.0.1:{frontend}',
        ], check=True)
    except subprocess.CalledProcessError:
        print('App is running, but its Cloudflare tunnel could not start. Check systemd logs.', file=sys.stderr)
        return
    print('Public tunnel started in the background. Its temporary URL may change after restart.')
    print('Waiting up to 30 seconds for the public URL...', flush=True)
    url = wait_tunnel_url()
    if url:
        print(f'Public website: {url}', flush=True)
        return
    print('The public URL is not available yet. Check the tunnel logs for connection errors.', file=sys.stderr)
    print('Find the public URL: sudo journalctl -u dream-car-tunnel -b --no-pager -o cat | '
          "grep -oE 'https://[a-z0-9-]+\\.trycloudflare\\.com' | tail -1")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--frontend-port', type=int, default=FRONTEND_PORT,
                        help=f'fixed frontend port (default: {FRONTEND_PORT})')
    parser.add_argument('--backend-port', type=int, default=BACKEND_PORT,
                        help=f'fixed api port (default: {BACKEND_PORT})')
    args = parser.parse_args()
    for port in (args.frontend_port, args.backend_port):
        if not 1 <= port <= 65535:
            parser.error('ports must be between 1 and 65535')
    if args.frontend_port == args.backend_port:
        parser.error('frontend and api ports must differ')
    if not (ROOT / '.env').is_file():
        raise RuntimeError('Configure the backend .env before starting Dream Car')
    os.chdir(ROOT)
    pull_sources()
    # Validate and build before stopping the current application.
    subprocess.run(['docker', 'compose', 'config', '--quiet'], check=True)
    build_env = build_environment()
    subprocess.run(['docker', 'compose', 'build', 'migrate', 'api', 'frontend'], env=build_env, check=True)
    frontend, backend = args.frontend_port, args.backend_port
    ports = (frontend, backend)
    # Abort while the old app is still running if another process holds a port.
    owned = own_ports()
    require_free_ports(ports, docker_reserved_ports() - owned, owned)
    env = {**build_env, 'FRONTEND_PORT': str(frontend), 'BACKEND_PORT': str(backend)}
    subprocess.run(['docker', 'compose', 'stop', 'frontend', 'api'], check=True)
    try:
        wait_ports_released(ports)
        subprocess.run(['docker', 'compose', 'up', '-d', '--wait', '--wait-timeout', '180'], env=env, check=True)
        # Nginx resolves the API container address at startup; refresh after recreation.
        subprocess.run(['docker', 'compose', 'restart', 'frontend'], env=env, check=True)
    except BaseException:
        restore_previous()
        raise
    # start_tunnel(frontend)  # Temporary quick tunnel; replaced by the named tunnel.
    print('Dream Car: https://dream-car.sanea.dev')


if __name__ == '__main__':
    try:
        main()
    except (RuntimeError, OSError, subprocess.CalledProcessError) as error:
        print(f'Dream Car startup failed: {error}', file=sys.stderr)
        sys.exit(1)
