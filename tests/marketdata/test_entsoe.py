from datetime import date

import numpy as np
import pandas as pd
import pytest

from marketdata import DataNotFoundError
from marketdata.entsoe import fetch_day_ahead, load_day_ahead, load_day_ahead_hourly
from marketdata.grid import to_hourly

TZ = "Europe/Paris"


class FakeClient:
    """Imite entsoe-py : borne de fin incluse, pas imposé par `resolution`."""

    def __init__(self, drop=None):
        self.calls = 0
        self.drop = drop

    def query_day_ahead_prices(self, area, start, end, resolution="60min"):
        self.calls += 1
        freq = "15min" if resolution == "15min" else "h"
        idx = pd.date_range(start, end, freq=freq, inclusive="both").tz_convert("Europe/Brussels")
        s = pd.Series(np.arange(len(idx), dtype=float), index=idx)
        return s.drop(s.index[self.drop]) if self.drop is not None else s


def test_journee_15_min_borne_de_fin_retiree():
    s = fetch_day_ahead(FakeClient(), "FR", date(2026, 10, 4), date(2026, 10, 4), TZ)
    assert len(s) == 96


@pytest.mark.parametrize("day, n", [(date(2026, 10, 25), 100), (date(2026, 3, 29), 92)])
def test_changements_d_heure_15_min(day, n):
    assert len(fetch_day_ahead(FakeClient(), "FR", day, day, TZ)) == n


def test_changement_d_heure_horaire():
    assert len(fetch_day_ahead(FakeClient(), "FR", date(2024, 10, 27), date(2024, 10, 27), TZ)) == 25


def test_pas_manquant_refuse():
    with pytest.raises(DataNotFoundError):
        fetch_day_ahead(FakeClient(drop=10), "FR", date(2026, 10, 4), date(2026, 10, 4), TZ)


def test_bloc_a_cheval_sur_le_passage_au_15_min_refuse():
    with pytest.raises(ValueError):
        fetch_day_ahead(FakeClient(), "FR", date(2025, 9, 30), date(2025, 10, 1), TZ)


def test_agregation_horaire_par_moyenne():
    idx = pd.date_range("2026-10-04", periods=8, freq="15min", tz="UTC")
    h = to_hourly(pd.Series([1.0, 2.0, 3.0, 6.0, 0.0, 0.0, 0.0, 4.0], index=idx))
    assert list(h) == [3.0, 1.0]


def test_horaire_a_cheval_sur_le_passage_au_15_min():
    h = load_day_ahead_hourly(FakeClient(), "FR", date(2025, 9, 30), date(2025, 10, 1), TZ)
    assert len(h) == 48


def test_archive_mensuelle(tmp_path):
    pytest.importorskip("pyarrow")
    client = FakeClient()
    a = load_day_ahead(client, "FR", date(2026, 10, 1), date(2026, 10, 5), TZ, root=tmp_path, market="FR")
    assert client.calls == 1 and len(a) == 5 * 96
    assert (tmp_path / "entsoe/day_ahead/market=FR/month=2026-10/day_ahead.parquet").exists()
    b = load_day_ahead(client, "FR", date(2026, 10, 2), date(2026, 10, 3), TZ, root=tmp_path, market="FR")
    assert client.calls == 1 and len(b) == 2 * 96              # servi par le cache
    load_day_ahead(client, "FR", date(2026, 10, 1), date(2026, 10, 7), TZ, root=tmp_path, market="FR")
    assert client.calls == 2                                   # le mois s'allonge : rechargé


def test_une_requete_par_mois_manquant(tmp_path):
    pytest.importorskip("pyarrow")
    client = FakeClient()
    s = load_day_ahead(client, "FR", date(2024, 1, 1), date(2024, 3, 31), TZ, root=tmp_path, market="FR")
    assert client.calls == 3 and len(s) == (31 + 29 + 31) * 24 - 1
    months = sorted(p.name for p in (tmp_path / "entsoe/day_ahead/market=FR").iterdir())
    assert months == ["month=2024-01", "month=2024-02", "month=2024-03"]
    client2 = FakeClient()
    load_day_ahead(client2, "FR", date(2023, 12, 1), date(2024, 2, 29), TZ, root=tmp_path, market="FR")
    assert client2.calls == 1          # seul décembre 2023 manquait


def test_pas_manquants_completes_par_l_archive(tmp_path):
    pytest.importorskip("pyarrow")
    # Archive du mois complète, puis ENTSO-E « perd » la journée du 3 (96 pas) au téléchargement.
    first = load_day_ahead(FakeClient(), "FR", date(2026, 10, 1), date(2026, 10, 5), TZ,
                           root=tmp_path, market="FR")
    client = FakeClient(drop=slice(2 * 96, 3 * 96))
    s = load_day_ahead(client, "FR", date(2026, 10, 1), date(2026, 10, 6), TZ,
                       root=tmp_path, market="FR")
    assert client.calls == 1 and len(s) == 6 * 96
    day3 = s[(s.index >= pd.Timestamp("2026-10-03", tz=TZ)) & (s.index < pd.Timestamp("2026-10-04", tz=TZ))]
    assert (day3.values == first.loc[day3.index].values).all()   # valeurs archivées, rien d'inventé


def test_pas_manquants_sans_archive_refuses(tmp_path):
    pytest.importorskip("pyarrow")
    with pytest.raises(DataNotFoundError):
        load_day_ahead(FakeClient(drop=slice(10, 20)), "FR", date(2026, 10, 1), date(2026, 10, 5), TZ,
                       root=tmp_path, market="FR")


def test_pas_manquants_absents_aussi_de_l_archive_refuses(tmp_path):
    pytest.importorskip("pyarrow")
    load_day_ahead(FakeClient(), "FR", date(2026, 10, 1), date(2026, 10, 3), TZ, root=tmp_path, market="FR")
    with pytest.raises(DataNotFoundError):
        load_day_ahead(FakeClient(drop=slice(4 * 96, 5 * 96)), "FR", date(2026, 10, 1), date(2026, 10, 6),
                       TZ, root=tmp_path, market="FR")


def test_jour_non_publie_tolere_dans_le_dernier_mois_seulement(tmp_path):
    pytest.importorskip("pyarrow")
    client = FakeClient(drop=slice(2 * 96, 3 * 96))
    s = load_day_ahead(client, "FR", date(2026, 10, 1), date(2026, 10, 6), TZ,
                       root=tmp_path, market="FR", tolerate_last_month_gaps=True)
    assert len(s) == 5 * 96                       # rien d'inventé
    with pytest.raises(DataNotFoundError):        # mois antérieur : toujours strict
        load_day_ahead(FakeClient(drop=slice(2 * 96, 3 * 96)), "FR", date(2026, 9, 1),
                       date(2026, 10, 6), TZ, root=tmp_path / "b", market="FR",
                       tolerate_last_month_gaps=True)


def test_horaire_ecarte_les_heures_incompletes_du_dernier_mois():
    h = load_day_ahead_hourly(FakeClient(drop=slice(2 * 96, 3 * 96)), "FR", date(2026, 10, 1),
                              date(2026, 10, 6), TZ, tolerate_last_month_gaps=True)
    assert len(h) == 5 * 24
    with pytest.raises(DataNotFoundError):
        load_day_ahead_hourly(FakeClient(drop=slice(2 * 96, 3 * 96)), "FR", date(2026, 10, 1),
                              date(2026, 10, 6), TZ)


def test_jour_non_publie_mois_anterieur_tolere_si_borne():
    kw = dict(tolerate_last_month_gaps=True, max_past_gap_days=1)
    s = load_day_ahead(FakeClient(drop=slice(2 * 96, 3 * 96)), "FR", date(2026, 10, 1),
                       date(2026, 11, 5), TZ, **kw)
    # 25 oct : 100 pas ; le FakeClient retire un jour par requête mensuelle (octobre et novembre)
    assert len(s) == (31 + 5) * 96 + 4 - 2 * 96
    with pytest.raises(DataNotFoundError):            # au-delà du plafond : refusé
        load_day_ahead(FakeClient(drop=slice(2 * 96, 4 * 96)), "FR", date(2026, 10, 1),
                       date(2026, 11, 5), TZ, **kw)


def test_horaire_jour_non_publie_mois_anterieur():
    h = load_day_ahead_hourly(FakeClient(drop=slice(2 * 96, 3 * 96)), "FR", date(2026, 10, 1),
                              date(2026, 11, 5), TZ, tolerate_last_month_gaps=True,
                              max_past_gap_days=1)
    assert len(h) == (31 + 5) * 24 + 1 - 2 * 24


class DownClient:
    """ENTSO-E indisponible (HTTP 599)."""

    def query_day_ahead_prices(self, area, start, end, resolution="60min"):
        raise RuntimeError("599 Server Error")


def test_panne_entsoe_mois_passe_repris_de_l_archive(tmp_path):
    kw = dict(root=str(tmp_path), market="FR", tolerate_last_month_gaps=True, max_past_gap_days=1)
    args = ("FR", date(2026, 10, 1), date(2026, 12, 5), TZ)
    class PastGapClient(FakeClient):
        def query_day_ahead_prices(self, area, start, end, resolution="60min"):
            s = super().query_day_ahead_prices(area, start, end, resolution)
            return s if start.month == 12 else s.drop(s.index[2 * 96:3 * 96])

    ok = load_day_ahead(PastGapClient(), *args, **kw)
    # Octobre et novembre archivés avec un jour non publié (décembre complet) : la panne
    # d'ENTSO-E ne bloque plus, le dernier mois étant complet dans l'archive
    again = load_day_ahead(DownClient(), *args, **kw)
    assert len(again) == len(ok)


def test_panne_entsoe_sans_archive_reste_une_erreur(tmp_path):
    with pytest.raises(DataNotFoundError):
        load_day_ahead(DownClient(), "FR", date(2026, 10, 1), date(2026, 12, 5), TZ,
                       root=str(tmp_path), market="FR", tolerate_last_month_gaps=True,
                       max_past_gap_days=1)


def test_panne_entsoe_dernier_mois_partiel_repris_de_l_archive(tmp_path):
    kw = dict(root=str(tmp_path), market="FR", tolerate_last_month_gaps=True, max_past_gap_days=3)
    load_day_ahead(FakeClient(), "FR", date(2026, 11, 1), date(2026, 12, 8), TZ, **kw)
    # ENTSO-E en panne (400) alors qu'un jour de plus est demandé : le dernier jour manque, toléré
    out = load_day_ahead_hourly(DownClient(), "FR", date(2026, 11, 1), date(2026, 12, 9), TZ, **kw)
    assert len(out) == (30 + 8) * 24


def test_panne_entsoe_dernier_mois_trop_ancien_reste_une_erreur(tmp_path):
    kw = dict(root=str(tmp_path), market="FR", tolerate_last_month_gaps=True, max_past_gap_days=3)
    load_day_ahead(FakeClient(), "FR", date(2026, 11, 1), date(2026, 12, 3), TZ, **kw)
    with pytest.raises(DataNotFoundError):
        load_day_ahead(DownClient(), "FR", date(2026, 11, 1), date(2026, 12, 9), TZ, **kw)


def test_panne_entsoe_dernier_mois_strict_sans_tolerance(tmp_path):
    load_day_ahead(FakeClient(), "FR", date(2026, 12, 1), date(2026, 12, 8), TZ,
                   root=str(tmp_path), market="FR")
    with pytest.raises(DataNotFoundError):
        load_day_ahead(DownClient(), "FR", date(2026, 12, 1), date(2026, 12, 9), TZ,
                       root=str(tmp_path), market="FR", max_past_gap_days=3)


def test_seance_passee_conserve_les_jours_posterieurs_de_l_archive(tmp_path):
    pytest.importorskip("pyarrow")
    kw = dict(root=tmp_path, market="FR", tolerate_last_month_gaps=True)
    path = tmp_path / "entsoe/day_ahead/market=FR/month=2026-11/day_ahead.parquet"
    # Archive du mois jusqu'au 30, avec un jour non publié (le 21).
    load_day_ahead(FakeClient(drop=slice(20 * 96, 21 * 96)), "FR", date(2026, 11, 1),
                   date(2026, 11, 30), TZ, **kw)
    before = pd.read_parquet(path)["price"]
    # Séance passée (le 25) : le mois est retéléchargé du 1er au 25 seulement.
    client = FakeClient(drop=slice(20 * 96, 21 * 96))
    s = load_day_ahead(client, "FR", date(2026, 11, 1), date(2026, 11, 25), TZ, **kw)
    assert client.calls == 1
    assert len(s) == 24 * 96                                   # borné à la séance : 25 jours - le 21
    assert s.index.max() < pd.Timestamp("2026-11-26", tz=TZ)
    after = pd.read_parquet(path)["price"]
    assert after.index.equals(before.index)                    # du 26 au 30 conservés, sans doublon
    tail = after.index >= pd.Timestamp("2026-11-26", tz=TZ)
    assert tail.sum() == 5 * 96
    assert (after[tail].values == before[tail].values).all()
