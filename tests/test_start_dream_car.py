import importlib.util
import socket
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / 'scripts/start-dream-car.py'
spec = importlib.util.spec_from_file_location('launcher', SCRIPT)
launcher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(launcher)
PORT = next(iter(launcher.PORTS.values()))


class PortTests(unittest.TestCase):
    def test_own_ports_are_not_probed(self):
        with patch.object(launcher.socket, 'socket', side_effect=AssertionError):
            launcher.require_free_ports((PORT,), {PORT}, {PORT})

    def test_foreign_docker_port_fails_naming_it(self):
        with patch.object(launcher.socket, 'socket'):
            with self.assertRaisesRegex(RuntimeError, rf'busy: {PORT}\.'):
                launcher.require_free_ports((PORT,), {PORT})

    def test_busy_socket_fails_naming_it(self):
        with socket.socket() as busy:
            busy.bind(('127.0.0.1', 0))
            port = busy.getsockname()[1]
            with self.assertRaisesRegex(RuntimeError, f'busy: {port}'):
                launcher.require_free_ports((port,))


class TimeWaitTests(unittest.TestCase):
    def test_lingering_closed_connection_does_not_count_as_busy(self):
        server = socket.socket()
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server.bind(('127.0.0.1', 0))
        server.listen()
        port = server.getsockname()[1]
        client = socket.create_connection(('127.0.0.1', port))
        connection, _ = server.accept()
        connection.close()
        client.close()
        server.close()
        launcher.require_free_ports((port,))


class DeployTests(unittest.TestCase):
    def deploy(self, **overrides):
        patches = {
            'pull_sources': None, 'prepare_env': None, 'before_stop': None, 'after_up': None,
            'build_environment': {}, 'own_ports': set(), 'docker_reserved_ports': set(),
            'wait_ports_released': None, 'restore_previous': None, 'compose': None,
        }
        patches.update(overrides)
        stack = [patch.object(launcher, name, **self.kwargs(value)) for name, value in patches.items()]
        mocks = {}
        for name, item in zip(patches, stack):
            mocks[name] = item.start()
            self.addCleanup(item.stop)
        file_check = patch.object(launcher.Path, 'is_file', return_value=True)
        file_check.start()
        self.addCleanup(file_check.stop)
        return mocks

    @staticmethod
    def kwargs(value):
        if isinstance(value, Exception):
            return {'side_effect': value}
        return {'return_value': value}

    def stopped(self, mocks):
        return any(call.args and call.args[0] == 'stop' for call in mocks['compose'].call_args_list)

    def test_busy_port_aborts_before_stopping_the_app(self):
        mocks = self.deploy(docker_reserved_ports={PORT})
        with self.assertRaisesRegex(RuntimeError, 'busy'):
            launcher.deploy()
        self.assertFalse(self.stopped(mocks))
        mocks['restore_previous'].assert_not_called()

    def test_port_not_released_restores_the_previous_containers(self):
        mocks = self.deploy(require_free_ports=None, wait_ports_released=RuntimeError('still busy'))
        with self.assertRaisesRegex(RuntimeError, 'still busy'):
            launcher.deploy()
        self.assertTrue(self.stopped(mocks))
        mocks['restore_previous'].assert_called_once()


if __name__ == '__main__':
    unittest.main()
