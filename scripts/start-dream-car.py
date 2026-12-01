#!/usr/bin/env python3
"""Dream Car launcher: start | restart | stop | status | logs."""
import fcntl
import json
import os
import pwd
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# ---- App configuration ----
NAME = 'Dream Car'
SLUG = 'dream-car'
PUBLIC_URL = 'https://dream-car.sanea.dev'
REPOS = [ROOT, ROOT.parent / 'dream-car-v2-front-end']
ENV_FILE = ROOT / '.env'
COMPOSE_ARGS = []
BUILD = ['migrate', 'api', 'frontend']
SERVICES = ['frontend', 'api']
PORTS = {'FRONTEND_PORT': 5004, 'BACKEND_PORT': 5005}
HEALTH_URL = None


def build_environment():
    return {**os.environ,
            'GIT_COMMIT': commit(ROOT),
            'FRONTEND_GIT_COMMIT': commit(REPOS[1]),
            'BUILT_AT': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}


def prepare_env(ports):
    pass


def before_stop(env):
    pass


def after_up(env):
    # Nginx resolves the API container address at startup; refresh after recreation.
    compose('restart', 'frontend', env=env)


def after_stop():
    pass


def after_status():
    pass


EXTRA_ACTIONS = {}


# ---- Shared launcher core (identical in every app) ----
ACTIONS = ('start', 'restart', 'stop', 'status', 'logs', *EXTRA_ACTIONS)


def compose(*args, env=None, capture=False):
    command = ['docker', 'compose', *COMPOSE_ARGS, *args]
    if capture:
        return subprocess.check_output(command, cwd=ROOT, env=env, text=True)
    subprocess.run(command, cwd=ROOT, env=env, check=True)


def git_command(repository):
    command = ['git', '-C', str(repository)]
    owner = repository.stat().st_uid
    if os.geteuid() == 0 and owner != 0:
        command = ['runuser', '-u', pwd.getpwuid(owner).pw_name, '--', *command]
    return command


def commit(repository):
    return subprocess.check_output(
        [*git_command(repository), 'rev-parse', '--short', 'HEAD'], text=True).strip()


def pull_sources():
    env = {**os.environ, 'GIT_TERMINAL_PROMPT': '0'}
    for repository in REPOS:
        git = git_command(repository)
        subprocess.run([*git, 'fetch', '--prune', 'origin'], check=True, env=env)
        subprocess.run([*git, 'checkout', '--force', '-B', 'main', 'origin/main'], check=True, env=env)
        subprocess.run([*git, 'reset', '--hard', 'origin/main'], check=True, env=env)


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
    return container_ports(compose('ps', '-q', capture=True).split())


def busy_ports(ports, reserved=(), owned=()):
    busy = []
    for port in ports:
        if port in owned:
            continue
        if port in reserved:
            busy.append(port)
            continue
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            # Ignore TIME_WAIT leftovers from the app we just stopped; a live listener still fails.
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                sock.bind(('127.0.0.1', port))
            except OSError:
                busy.append(port)
    return busy


def require_free_ports(ports, reserved=(), owned=()):
    busy = busy_ports(ports, reserved, owned)
    if busy:
        raise RuntimeError('Required port(s) busy: ' + ', '.join(map(str, busy))
                           + '. Ports are fixed and no other port will be used.')


def wait_ports_released(ports, timeout=20):
    deadline = time.monotonic() + timeout
    while busy_ports(ports):
        if time.monotonic() >= deadline:
            require_free_ports(ports)
        time.sleep(1)


def wait_health(url, timeout=180):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=5) as response:
                if response.status == 200:
                    return
        except OSError:
            pass
        time.sleep(2)
    raise RuntimeError(f'Health check failed: {url}')


def restore_previous():
    print(f'Restoring the previous {NAME} containers.', file=sys.stderr)
    subprocess.run(['docker', 'compose', *COMPOSE_ARGS, 'start', *SERVICES], cwd=ROOT, check=False)


def deploy():
    if not ENV_FILE.is_file():
        raise RuntimeError(f'Configure {ENV_FILE.name} before starting {NAME}')
    pull_sources()
    ports = {key: int(os.environ.get(key, default)) for key, default in PORTS.items()}
    prepare_env(ports)
    build_env = build_environment()
    env = {**build_env, **{key: str(port) for key, port in ports.items()}}
    # Validate and build before stopping the current application.
    compose('config', '--quiet', env=env)
    compose('build', *BUILD, env=env)
    before_stop(env)
    # Abort with the old app still running if another process holds a port.
    owned = own_ports()
    require_free_ports(ports.values(), docker_reserved_ports() - owned, owned)
    compose('stop', *SERVICES)
    try:
        wait_ports_released(ports.values())
        compose('up', '-d', '--wait', '--wait-timeout', '180', env=env)
        after_up(env)
        if HEALTH_URL:
            wait_health(HEALTH_URL.format(**ports))
    except BaseException:
        restore_previous()
        raise
    print(f'{NAME}: {PUBLIC_URL}')


def main():
    action = sys.argv[1] if len(sys.argv) > 1 else 'start'
    if action not in ACTIONS:
        sys.exit(f'Usage: {Path(sys.argv[0]).name} [{"|".join(ACTIONS)}]')
    if os.geteuid() != 0:
        os.execvp('sudo', ['sudo', '--', sys.executable, str(Path(__file__).resolve()), *sys.argv[1:]])
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(1))
    subprocess.run(['systemctl', 'start', 'docker'], check=False)
    os.chdir(ROOT)
    if action == 'logs':
        compose('logs', '--follow' if sys.stdout.isatty() else '--tail=100')
        return
    lock = open(f'/run/lock/{SLUG}-start.lock', 'w')
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise RuntimeError(f'{NAME} startup is already running.')
    if action in ('start', 'restart'):
        deploy()
    elif action == 'stop':
        compose('stop')
        after_stop()
    elif action in EXTRA_ACTIONS:
        EXTRA_ACTIONS[action]()
    else:
        compose('ps')
        after_status()
        print(PUBLIC_URL)


if __name__ == '__main__':
    try:
        main()
    except (RuntimeError, OSError, subprocess.CalledProcessError) as error:
        print(f'{NAME} failed: {error}', file=sys.stderr)
        sys.exit(1)
