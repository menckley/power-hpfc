"""Contrôle de santé de l'application : ouvre chaque page sans navigateur, sur les vraies données.

Chaque page est exécutée avec l'outil de test de Streamlit (AppTest), exactement comme quand on
ouvre l'application : même point d'entrée, mêmes données (data/), même paquet `pricer`. Le contrôle
échoue si une page plante ou affiche un message d'erreur (st.error), par exemple « Market data
unavailable » ou « pas de temps inattendu ».

Utilisé par le workflow « Santé de l'application » : un échec est traité par le Réparateur (et, au
besoin, le Développeur) comme toute autre panne.

    python app/health_check.py            # toutes les pages
    python app/health_check.py hpfc_page  # une seule page
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

from streamlit.testing.v1 import AppTest

APP = Path(__file__).resolve().parent
ENTRY = APP / "streamlit_app.py"
PAGES = {                       # fichier de page → titre affiché dans l'application
    "pricer_page.py": "Pricer",
    "history_page.py": "Pricing history",
    "hpfc_page.py": "HPFC curves",
    "accuracy_page.py": "HPFC accuracy",
}
TIMEOUT_S = 600                 # le premier chargement (historique, courbes) peut être long


def problems_on(page: str) -> list[str]:
    """Exécute l'application sur la page donnée ; renvoie les erreurs constatées."""
    at = AppTest.from_file(str(ENTRY), default_timeout=TIMEOUT_S)
    at.run()
    if page != next(iter(PAGES)):           # la première page est la page d'accueil
        at.switch_page(page)
        at.run()
    found = [f"exception : {e.value}" for e in at.exception]
    found += [f"erreur affichée : {e.value}" for e in at.error]
    return found


def main(selection: list[str]) -> int:
    pages = [p if p.endswith(".py") else f"{p}.py" for p in selection] or list(PAGES)
    failed = False
    lines = ["## Santé de l'application", "", "| Page | Résultat | Durée |", "|---|---|---|"]
    for page in pages:
        start = time.monotonic()
        try:
            found = problems_on(page)
        except Exception as exc:  # noqa: BLE001 — l'outil de test lui-même a échoué : c'est une panne
            found = [f"échec de l'exécution : {type(exc).__name__} : {exc}"]
        took = f"{time.monotonic() - start:.0f} s"
        title = PAGES.get(page, page)
        if found:
            failed = True
            print(f"✗ {title} ({page}) :")
            for problem in found:
                print(f"    {problem}")
            lines.append(f"| {title} | ❌ " + "<br>".join(p.replace("|", "\\|") for p in found) + f" | {took} |")
        else:
            print(f"✓ {title} ({page}) : OK en {took}")
            lines.append(f"| {title} | ✅ OK | {took} |")
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        Path(summary).write_text("\n".join(lines) + "\n", encoding="utf-8")
    if failed:
        print("##[error]L'application ne s'ouvre pas correctement : voir les pages en échec ci-dessus.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
