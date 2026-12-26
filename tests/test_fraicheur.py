"""Contrôle de fraîcheur de l'archive : les scripts du workflow, exécutés avec un faux `gh`."""
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="script du runner Linux (date -d)")

WORKFLOW = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "fraicheur.yml"
RUN_STEP, COMMIT_STEP = 0, 1


def check(tmp_path, step, age_h=None, gh_status=0):
    """Exécute une étape ; `gh` répond une date vieille de `age_h` heures (None : réponse vide)."""
    answer = "" if age_h is None else f"{datetime.now(UTC) - timedelta(hours=age_h):%Y-%m-%dT%H:%M:%SZ}"
    gh = tmp_path / "gh"
    gh.write_text(f"#!/bin/sh\necho '{answer}'\nexit {gh_status}\n", encoding="utf-8")
    gh.chmod(0o755)
    script = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]["fraicheur"]["steps"][step]["run"]
    env = {**os.environ, "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}"}
    return subprocess.run(["bash", "-e", "-c", script], env=env, capture_output=True, text=True)


@pytest.mark.parametrize("step, age_h", [
    (RUN_STEP, 10),
    (COMMIT_STEP, 56),       # Noël 2026 : aucune séance nouvelle depuis le commit du 24/12
    (COMMIT_STEP, 130),      # longue fermeture de fin d'année
])
def test_recent_passes(tmp_path, step, age_h):
    res = check(tmp_path, step, age_h)
    assert res.returncode == 0, res.stdout + res.stderr


@pytest.mark.parametrize("step, age_h, message", [
    (RUN_STEP, 36, "Collecte en panne"),
    (COMMIT_STEP, 144, "Archive périmée"),
    (RUN_STEP, None, "introuvable"),
    (COMMIT_STEP, None, "introuvable"),
])
def test_stale_or_missing_fails(tmp_path, step, age_h, message):
    res = check(tmp_path, step, age_h)
    assert res.returncode == 1
    assert message in res.stdout


@pytest.mark.parametrize("step", [RUN_STEP, COMMIT_STEP])
def test_api_error_fails(tmp_path, step):
    assert check(tmp_path, step, age_h=1, gh_status=1).returncode != 0
