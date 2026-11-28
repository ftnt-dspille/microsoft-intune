"""Offline fixtures for the Microsoft Intune connector (v2).

Stubs the FortiSOAR SDK, registers the repo as package ``intune_v2``, and runs
tests/fake_graph.py on loopback. constant.GRAPH_BASE and LOGIN_BASE point at it,
so every call goes over real HTTP.
"""
from __future__ import annotations

import logging
import sys
import types
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))


class ConnectorError(Exception):
    pass


class Connector:
    pass


def get_logger(name):
    return logging.getLogger(name)


for name, attrs in {
    "connectors": {},
    "connectors.core": {},
    "connectors.core.connector": {"ConnectorError": ConnectorError, "get_logger": get_logger, "Connector": Connector},
}.items():
    mod = types.ModuleType(name)
    mod.__dict__.update(attrs)
    sys.modules.setdefault(name, mod)

pkg = types.ModuleType("intune_v2")
pkg.__path__ = [str(REPO)]
sys.modules["intune_v2"] = pkg


@pytest.fixture(scope="session")
def graph():
    from fake_graph import start
    from intune_v2 import constant
    server, base = start(REPO)
    old = (constant.GRAPH_BASE, constant.LOGIN_BASE)
    constant.GRAPH_BASE = base
    constant.LOGIN_BASE = base
    constant.FORBIDDEN_RETRY_SECONDS = 0
    yield server
    constant.GRAPH_BASE, constant.LOGIN_BASE = old
    server.shutdown()


@pytest.fixture(autouse=True)
def _fresh(graph):
    from fake_graph import STATE, reset
    from intune_v2 import auth
    reset(REPO)
    auth._cache.clear()
    yield
    STATE.clear()


@pytest.fixture
def cfg():
    from intune_v2 import constant
    return {"resource": constant.GRAPH_BASE, "tenant_id": "tenant-test", "client_id": "client-test",
            "client_secret": "secret-test", "verify_ssl": False}
