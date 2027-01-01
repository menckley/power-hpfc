"""Garde-fou sur l'audit des vulnérabilités de la CI."""

import re
from pathlib import Path

CI = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "ci.yml"

# Exceptions admises. CVE-2026-137940 (pillow) : à retirer avec le passage à pillow 13.1.0.
EXCEPTIONS_ADMISES = {"CVE-2026-137940"}


def test_audit_ignore_uniquement_les_exceptions_admises():
    texte = CI.read_text(encoding="utf-8")
    commandes = [
        ligne.strip() for ligne in texte.splitlines() if ligne.strip().startswith("run: pip-audit ")
    ]

    assert len(commandes) == 1
    # Un échec de l'audit doit rester bloquant.
    assert "||" not in commandes[0]
    assert "continue-on-error" not in texte
    assert set(re.findall(r"--ignore-vuln[ =](\S+)", texte)) <= EXCEPTIONS_ADMISES
