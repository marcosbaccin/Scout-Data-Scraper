"""Testes da Etapa 1 (fundação): backups automáticos, padronização de temporadas e catálogo de ligas."""
import os
import sqlite3
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.backup import backup_database, list_backups, restore_database
from core.leagues import (
    ALL_LEAGUE_CODES,
    fbref_countries,
    resolve_league_code,
    resolve_leagues,
    sofascore_leagues_config,
    transfermarkt_leagues,
    whoscored_leagues,
)
from core.seasons import (
    audit_database_seasons,
    is_canonical_season,
    normalize_database_seasons,
    normalize_season_label,
    season_year,
)


def test_season_normalization_variants():
    cases = {
        "2026/2027": "26/27",
        "2026-2027": "26/27",
        " 2026 / 2027 ": "26/27",
        "2026 - 2027": "26/27",
        "2026/27": "26/27",
        "2026-27": "26/27",
        "26-27": "26/27",
        "26/27": "26/27",
        "2023-2025": "23/25",
        "23/25": "23/25",
        "2026": "2026",
        " 2025 ": "2025",
        "": "",
        None: "",
    }
    for raw, expected in cases.items():
        got = normalize_season_label(raw)
        assert got == expected, f"normalize_season_label({raw!r}) = {got!r}, esperado {expected!r}"

    assert is_canonical_season("26/27")
    assert is_canonical_season("2026")
    assert not is_canonical_season("2026-2027")
    assert not is_canonical_season("2026/2027")
    assert not is_canonical_season("26-27")

    assert season_year("2026-2027") == 2027
    assert season_year("2026/2027") == 2027
    assert season_year("26/27") == 2027
    assert season_year("2026") == 2026
    assert season_year("23/25") == 2025


def test_database_season_audit_and_migration_with_collision():
    with tempfile.TemporaryDirectory() as tmp:
        db_path = os.path.join(tmp, "test.db")
        conn = sqlite3.connect(db_path)
        conn.executescript(
            """
            CREATE TABLE fbref_outfield_stats (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                player_id INTEGER NOT NULL,
                season TEXT NOT NULL,
                squad TEXT NOT NULL,
                comp TEXT NOT NULL,
                is_national_team INTEGER NOT NULL DEFAULT 0,
                UNIQUE(player_id, season, squad, comp, is_national_team)
            );
            CREATE TABLE whoscored_player_season_stats (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                player_id INTEGER NOT NULL,
                season TEXT NOT NULL,
                team TEXT NOT NULL,
                competition TEXT NOT NULL,
                UNIQUE(player_id, season, team, competition)
            );
            INSERT INTO fbref_outfield_stats (player_id, season, squad, comp, is_national_team) VALUES
                (1, '2026-2027', 'Arsenal', 'Premier League', 0),
                (1, '26/27', 'Arsenal', 'Premier League', 0),
                (2, '2025-2026', 'Flamengo', 'Serie A', 0),
                (2, '2026', 'Flamengo', 'Serie A', 0);
            INSERT INTO whoscored_player_season_stats (player_id, season, team, competition) VALUES
                (10, '2026/2027', 'Real Madrid', 'LaLiga'),
                (10, '2025', 'Palmeiras', 'Brasileirao');
            """
        )
        conn.commit()
        conn.close()

        audit = audit_database_seasons(db_path)
        assert audit["fbref_outfield_stats"]["non_canonical_rows"] == 2
        assert audit["whoscored_player_season_stats"]["non_canonical_rows"] == 1

        # Dry run não altera nada
        dry = normalize_database_seasons(db_path, dry_run=True)
        assert dry["fbref_outfield_stats"]["updated"] == 2
        assert audit_database_seasons(db_path)["fbref_outfield_stats"]["non_canonical_rows"] == 2

        # Migração real trata colisão de UNIQUE em (1, '26/27')
        res = normalize_database_seasons(db_path, dry_run=False)
        assert res["fbref_outfield_stats"]["deduped"] == 1
        assert res["fbref_outfield_stats"]["updated"] == 1
        assert res["whoscored_player_season_stats"]["updated"] == 1

        # Auditoria pós-migração deve dar zero linhas fora do padrão
        post = audit_database_seasons(db_path)
        assert post["fbref_outfield_stats"]["non_canonical_rows"] == 0
        assert post["whoscored_player_season_stats"]["non_canonical_rows"] == 0


def test_backup_retention_and_restore():
    with tempfile.TemporaryDirectory() as tmp:
        db_path = os.path.join(tmp, "scout.db")
        bdir = os.path.join(tmp, "backups")

        # Banco inexistente -> retorna None sem erro
        assert backup_database(tag="empty", db_path=db_path, backup_dir=bdir, verbose=False) is None

        conn = sqlite3.connect(db_path)
        conn.execute("CREATE TABLE items (id INTEGER PRIMARY KEY, label TEXT)")
        conn.execute("INSERT INTO items (label) VALUES ('v1')")
        conn.commit()
        conn.close()

        b1 = backup_database(tag="run1", db_path=db_path, backup_dir=bdir, max_backups=2, verbose=False)
        assert b1 and os.path.isfile(b1)
        time.sleep(0.02)

        # Modifica banco para v2 e cria mais 2 backups com retenção=2
        conn = sqlite3.connect(db_path)
        conn.execute("UPDATE items SET label = 'v2'")
        conn.commit()
        conn.close()

        b2 = backup_database(tag="run2", db_path=db_path, backup_dir=bdir, max_backups=2, verbose=False)
        time.sleep(0.02)
        b3 = backup_database(tag="run3", db_path=db_path, backup_dir=bdir, max_backups=2, verbose=False)
        listed = list_backups(bdir)
        assert len(listed) == 2, f"Esperava 2 backups após retenção, encontrou {len(listed)}"
        assert not os.path.exists(b1)

        # Altera para v3 e restaura b2 (v2)
        conn = sqlite3.connect(db_path)
        conn.execute("UPDATE items SET label = 'v3'")
        conn.commit()
        conn.close()

        restore_database(b2, db_path=db_path, backup_dir=bdir, verbose=False)
        conn = sqlite3.connect(db_path)
        val = conn.execute("SELECT label FROM items").fetchone()[0]
        conn.close()
        assert val == "v2", f"Esperava 'v2' restaurado, obteve {val!r}"
        # Deve ter criado backup pre-restore
        assert any("pre-restore" in item["filename"] for item in list_backups(bdir))


def test_league_catalog_resolution():
    assert len(ALL_LEAGUE_CODES) == 11
    assert resolve_leagues(None) == ALL_LEAGUE_CODES
    assert resolve_leagues("all") == ALL_LEAGUE_CODES
    assert resolve_league_code("eng") == "ING"
    assert resolve_league_code("GER") == "ALE"
    assert resolve_league_code("ksa") == "ARA"
    assert resolve_league_code("ned") == "HOL"
    assert resolve_league_code("USA") == "EUA"
    assert resolve_leagues("ING, eng, BRA, premier league") == ["ING", "BRA"]

    assert set(sofascore_leagues_config(["ING", "BRA"]).keys()) == {"England", "Brazil"}
    assert fbref_countries(["ING", "ALE", "ARA"]) == ["ENG", "GER", "KSA"]
    assert list(transfermarkt_leagues(["ESP", "POR"]).keys()) == ["ESP", "POR"]
    assert list(whoscored_leagues(["ITA", "FRA"]).keys()) == ["ITA", "FRA"]

    try:
        resolve_leagues("ING,INVALIDA")
        raise AssertionError("Deveria falhar para liga desconhecida")
    except ValueError as exc:
        assert "INVALIDA" in str(exc)


if __name__ == "__main__":
    for fn in (
        test_season_normalization_variants,
        test_database_season_audit_and_migration_with_collision,
        test_backup_retention_and_restore,
        test_league_catalog_resolution,
    ):
        fn()
        print(f"  [OK] {fn.__name__}")
    print("\n>>> Todos os testes da Etapa 1 (fundação) passaram! <<<")
