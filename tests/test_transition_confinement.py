import ast
from pathlib import Path

import pytest

from conftest import make_job

ALL_STATUSES = ("queued", "running", "interrupted", "done", "failed")


def _status_write_owners(source_path):
    tree = ast.parse(Path(source_path).read_text())
    owners = set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            owner = node.name
        else:
            owner = "<module>"
        for sub in ast.walk(node):
            if isinstance(sub, ast.Assign):
                targets = sub.targets
            elif isinstance(sub, ast.AnnAssign):
                targets = [sub.target]
            else:
                continue
            for target in targets:
                if (isinstance(target, ast.Subscript)
                        and isinstance(target.slice, ast.Constant)
                        and target.slice.value == "status"):
                    owners.add(owner)
    return owners


def test_status_writes_confined_to_validated_update_job(env):
    owners = _status_write_owners(env.server.__file__)
    assert owners == {"update_job"}, (
        f"job status written outside update_job by: {sorted(owners)}")


def test_update_job_rejects_every_invalid_transition_pair(env):
    transitions = env.server.JOB_TRANSITIONS
    env.seed_jobs([make_job(job_id=status, status=status)
                   for status in ALL_STATUSES])
    rejected = 0
    for from_status in ALL_STATUSES:
        for to_status in ALL_STATUSES:
            if to_status == from_status or to_status in transitions[from_status]:
                continue
            with pytest.raises(ValueError):
                env.server.update_job(from_status, status=to_status)
            rejected += 1
    assert rejected > 0
    for status in ALL_STATUSES:
        assert env.server.get_job(status)["status"] == status
