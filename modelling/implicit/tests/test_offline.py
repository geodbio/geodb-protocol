"""The offline promise the CI job makes is enforced, not assumed."""

import socket

import pytest

from conftest import NetworkUsed


def test_a_network_connection_is_refused():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(2)  # if the guard ever breaks, fail fast instead of hanging the job
        with pytest.raises(NetworkUsed):
            sock.connect(("192.0.2.1", 80))
        with pytest.raises(NetworkUsed):
            sock.connect_ex(("192.0.2.1", 80))


def test_a_name_lookup_is_refused():
    with pytest.raises(NetworkUsed):
        socket.getaddrinfo("pypi.org", 443)
