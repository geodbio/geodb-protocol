"""Fixtures: one answer of the structural-model-inputs read on the SIMULATED
Kestrel faulted fold (geoDB's synthetic test set: six units, three faults, an
open plunging anticline; no customer data), and a model built from it once."""

import gzip
import json
import os

import pytest

HERE = os.path.dirname(__file__)
ORDER = ["KSL", "KSS", "KLS", "KSH", "KCG", "BSM"]


@pytest.fixture(scope="session")
def answer():
    with gzip.open(os.path.join(HERE, "data", "kestrel_inputs.json.gz"), "rt", encoding="utf-8") as handle:
        return json.load(handle)


@pytest.fixture(scope="session")
def data(answer):
    from geodb_implicit import inputs
    return inputs.from_answer(answer, {"project": 7716, "family": "lithology", "set": "Core logging"},
                              pulled_at="2026-12-12T00:00:00Z")


@pytest.fixture(scope="session")
def model(data):
    from geodb_implicit import build
    return build.build(data, ORDER, nelements=30_000)


@pytest.fixture(scope="session")
def grid(model):
    from geodb_implicit import partition
    return partition.label_grid(model, cell=25.0)
