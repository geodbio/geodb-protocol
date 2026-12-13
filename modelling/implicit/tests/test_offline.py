"""The offline promise the CI job makes is enforced, not assumed."""

import socket

import pytest

from conftest import NetworkUsed


def test_a_network_connection_is_refused():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        with pytest.raises(NetworkUsed):
            sock.connect(("192.0.2.1", 80))
