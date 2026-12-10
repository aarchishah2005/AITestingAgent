import asyncio
import re

import pytest

from app.core.config import Settings
from app.services.features import FeatureDetector
from app.services.parser import build_codemap
from app.services.uml import class_diagram, component_diagram, sequence_diagrams
from tests.fixture_app import FULLSTACK_APP


@pytest.fixture
def ctx(tmp_path, write_tree):
    write_tree(tmp_path, FULLSTACK_APP)
    cm = build_codemap("proj", tmp_path)
    resp = asyncio.run(FeatureDetector(None, Settings(_env_file=None)).detect(cm))
    return cm, {f.id: f for f in resp.features}


def test_class_diagram(ctx):
    cm, feats = ctx
    text = class_diagram(cm, feats["user"]).mermaid
    assert text.startswith("classDiagram")
    assert "class User {" in text and "<<Controller>>" in text and "<<Service>>" in text
    assert "+List~String~ tags" in text and "+String email" in text
    assert "User --> User : manager" in text
    assert 'User --> "*" Order : orders' in text  # Order is a stub from another feature
    assert "class users {" in text and "<<Table>>" in text
    assert "userController ..> userService : uses" in text
    assert "userService ..> users : SQL" in text


def test_component_diagram(ctx):
    cm, feats = ctx
    d = component_diagram(cm, feats["user"])
    assert d.mermaid.startswith("flowchart LR")
    assert "C_UserList --> C_UserCard" in d.mermaid
    assert "C_UserList -->|uses| H_useUsers" in d.mermaid
    assert "GET /api/users" in d.mermaid and "-->|HTTP|" in d.mermaid
    assert "DELETE /api/users/:id" in d.mermaid and "-.->|HTTP|" in d.mermaid  # no such route exists
    assert d.notes


def test_sequence_diagram_resolves_controller_service_and_db(ctx):
    cm, feats = ctx
    seqs = {d.title: d for d in sequence_diagrams(cm, feats["user"])}
    text = seqs["Sequence: GET /api/users"].mermaid
    assert text.startswith("sequenceDiagram")
    for expected in ("actor", "useUsers", "userController", "userService", "listUsers()", "SELECT users", "MySQL", "MongoDB"):
        assert expected in text
    assert "middleware: requireAuth" in seqs["Sequence: POST /api/users"].mermaid


def test_diagrams_contain_no_statement_breakers(ctx):
    cm, feats = ctx
    for feat in feats.values():
        for d in [class_diagram(cm, feat), component_diagram(cm, feat), *sequence_diagrams(cm, feat)]:
            if d is not None:
                assert ";" not in d.mermaid and not re.search(r"<script", d.mermaid, re.I)


def test_health_feature_has_no_class_or_component_diagram(ctx):
    cm, feats = ctx
    assert class_diagram(cm, feats["health"]) is None and component_diagram(cm, feats["health"]) is None
    assert len(sequence_diagrams(cm, feats["health"])) == 1