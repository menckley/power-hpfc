"""Lecture du spot archivé (hpfc.archive.load_spot), notamment avec un jour jamais publié par
ENTSO-E (cas réel : 21/11/2026, absent de l'archive de novembre)."""
from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

from hpfc import archive
from marketdata import DataNotFoundError
from marketdata.store import partition_dir, write_parquet

TZ = "Europe/Paris"


def _utc(start: date, end: date, freq: str) -> pd.DatetimeIndex:
    loc = pd.date_range(pd.Timestamp(start, tz=TZ), pd.Timestamp(end + timedelta(days=1), tz=TZ),
                        freq=freq, inclusive="left")
    return loc.tz_convert("UTC")


def _write(root, start: date, end: date, missing=(), freq="15min"):
    """Spot de [start, end] (un fichier par mois), sans les jours locaux `missing`."""
    idx = _utc(start, end, freq)
    idx = idx[~pd.Index(idx.tz_convert(TZ).date).isin(list(missing))]
    s = pd.Series(np.arange(len(idx), dtype=float), index=idx, name="price")
    for month, part in s.groupby(s.index.tz_convert(TZ).strftime("%Y-%m")):
        write_parquet(part, partition_dir(root, "entsoe/day_ahead", market="FR", month=month) / "day_ahead.parquet")


@pytest.fixture
def gap(tmp_path):
    pytest.importorskip("pyarrow")
    _write(tmp_path, date(2026, 10, 1), date(2026, 11, 30), missing=[date(2026, 11, 21)])
    return tmp_path


def test_strict_par_defaut(gap):
    with pytest.raises(DataNotFoundError):
        archive.load_spot("FR", date(2026, 11, 1), date(2026, 11, 30), TZ, root=gap)
    with pytest.raises(DataNotFoundError, match="96 pas manquants"):
        archive.load_spot("FR", date(2026, 11, 1), date(2026, 11, 30), TZ, hourly=False, root=gap)


def test_jour_non_publie_tolere_sans_interpolation(gap):
    s = archive.load_spot("FR", date(2026, 10, 1), date(2026, 11, 30), TZ, root=gap, max_gap_days=3)
    days = pd.Index(s.index.tz_convert(TZ).date)
    assert date(2026, 11, 21) not in set(days)                 # jour omis, jamais inventé
    assert len(s) == len(_utc(date(2026, 10, 1), date(2026, 11, 30), "h")) - 24
    assert (days.value_counts().drop(date(2026, 10, 25)) == 24).all()
    assert (days == date(2026, 10, 25)).sum() == 25            # changement d'heure intact
    assert s.index.is_unique and not s.isna().any()
    native = archive.load_spot("FR", date(2026, 11, 1), date(2026, 11, 30), TZ, hourly=False, root=gap,
                               max_gap_days=3)
    assert len(native) == 29 * 96


def test_periode_sans_trou_identique(gap):
    a = archive.load_spot("FR", date(2026, 11, 1), date(2026, 11, 20), TZ, root=gap)
    b = archive.load_spot("FR", date(2026, 11, 1), date(2026, 11, 20), TZ, root=gap, max_gap_days=3)
    pd.testing.assert_series_equal(a, b)


def test_trop_de_jours_manquants(tmp_path):
    pytest.importorskip("pyarrow")
    _write(tmp_path, date(2026, 11, 1), date(2026, 11, 30), missing=[date(2026, 11, d) for d in (3, 9, 15, 21)])
    with pytest.raises(DataNotFoundError, match="4 jour"):
        archive.load_spot("FR", date(2026, 11, 1), date(2026, 11, 30), TZ, root=tmp_path, max_gap_days=3)


def test_heure_incomplete_omise(tmp_path):
    pytest.importorskip("pyarrow")
    _write(tmp_path, date(2026, 11, 1), date(2026, 11, 30))
    path = partition_dir(tmp_path, "entsoe/day_ahead", market="FR", month="2026-11") / "day_ahead.parquet"
    s = pd.read_parquet(path)["price"]
    write_parquet(s.drop(s.index[40]), path)                   # un quart d'heure absent
    h = archive.load_spot("FR", date(2026, 11, 1), date(2026, 11, 30), TZ, root=tmp_path, max_gap_days=3)
    assert len(h) == 30 * 24 - 1 and s.index[40].floor("h") not in h.index


def test_toujours_strict_sur_les_doublons_et_mois_absents(gap):
    with pytest.raises(DataNotFoundError, match="non archivé"):
        archive.load_spot("FR", date(2026, 11, 1), date(2026, 12, 2), TZ, root=gap, max_gap_days=3)
    path = partition_dir(gap, "entsoe/day_ahead", market="FR", month="2026-11") / "day_ahead.parquet"
    s = pd.read_parquet(path)["price"]
    write_parquet(pd.concat([s, s.iloc[:1]]).sort_index(), path)
    with pytest.raises(DataNotFoundError, match="double"):
        archive.load_spot("FR", date(2026, 11, 1), date(2026, 11, 30), TZ, root=gap, max_gap_days=3)


def test_avant_le_pas_15_min(tmp_path):
    pytest.importorskip("pyarrow")
    _write(tmp_path, date(2025, 9, 1), date(2025, 10, 31), missing=[date(2025, 9, 10)], freq="h")
    # octobre 2025 doit être au quart d'heure : on le réécrit
    _write(tmp_path, date(2025, 10, 1), date(2025, 10, 31))
    s = archive.load_spot("FR", date(2025, 9, 1), date(2025, 10, 31), TZ, root=tmp_path, max_gap_days=3)
    assert len(s) == len(_utc(date(2025, 9, 1), date(2025, 10, 31), "h")) - 24
