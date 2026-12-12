"""Testes da Etapa 4: API + Motor Analítico multi-nacionalidade e benchmark p/ 6.500 atletas."""
import base64
import csv
import datetime as dt
import io
import os
import sqlite3
import sys
import tempfile
import time
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import api.main as api_main
import explorer_engine
from analytics_engine import ScoutAnalyticsEngine
from core.database import init_db
from core.nationalities import nationality_alpha2, nationality_pt, nationality_variants, normalize_nationality
from explorer_engine import (
    ExplorerEngine,
    ExplorerQuery,
    IdentityFilter,
    ScopeSpec,
    StatFilter,
)


def _auth_headers() -> dict:
    user = getattr(api_main.SECURITY, "basic_auth_user", None) or os.getenv("BASIC_AUTH_USER")
    pwd = getattr(api_main.SECURITY, "basic_auth_password", None) or os.getenv("BASIC_AUTH_PASSWORD")
    if user and pwd:
        token = base64.b64encode(f"{user}:{pwd}".encode()).decode()
        return {"Authorization": f"Basic {token}"}
    return {}


def _create_isolated_db(db_path: str):
    eng = create_engine(f"sqlite:///{db_path}")

    @event.listens_for(eng, "connect")
    def _fk(conn, _):
        cur = conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    init_db(target_engine=eng)
    eng.dispose()


def test_nationality_variants_and_helpers():
    assert normalize_nationality("GB-ENG") == "England"
    assert nationality_pt("GB-ENG") == "Inglaterra"
    assert nationality_alpha2("Brasil") == "BR"

    br_vars = nationality_variants("BR")
    assert {"Brazil", "Brasil", "BR", "BRA"}.issubset(set(br_vars))

    en_vars = nationality_variants("Inglaterra")
    assert {"England", "Inglaterra", "ENG", "GB-ENG"}.issubset(set(en_vars))
    print("[OK] Helpers e variantes de nacionalidade validados.")


def test_multi_nationality_api_end_to_end():
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = os.path.join(tmpdir, "stage4_multi.db")
        _create_isolated_db(db_path)

        conn = sqlite3.connect(db_path)
        conn.execute("PRAGMA foreign_keys=ON")

        # 6 atletas em múltiplas nacionalidades e ligas (inclui 'Brasil' vs 'Brazil' para testar deduplicação)
        sofascore_rows = [
            (101, "Bukayo Saka", "RW", "Arsenal", "Premier League", "England", "Left", 178, 72),
            (102, "Declan Rice", "DM", "Arsenal", "Premier League", "England", "Right", 185, 80),
            (103, "Raphinha", "RW", "Barcelona", "LaLiga", "Brasil", "Left", 176, 68),
            (104, "Gabriel Martinelli", "LW", "Arsenal", "Premier League", "Brazil", "Right", 178, 75),
            (105, "Julián Álvarez", "ST", "Atlético Madrid", "LaLiga", "Argentina", "Right", 170, 71),
            (106, "Bruno Fernandes", "AM", "Manchester United", "Premier League", "Portugal", "Right", 179, 69),
        ]
        conn.executemany(
            """
            INSERT INTO sofascore_players (id, name, position, current_team, current_league, nationality, footed, height, weight)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            sofascore_rows,
        )

        # Dupla nacionalidade via Transfermarkt para Bukayo Saka
        conn.execute(
            """
            INSERT INTO transfermarkt_players (
                id, name, url, position, birth_date, age, nationality, secondary_nationality,
                current_club, league_code, league_name, market_value_raw, market_value_eur
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                433177, "Bukayo Saka", "https://www.transfermarkt.com/bukayo-saka/profil/spieler/433177",
                "RW", "2001-09-05", 25, "Inglaterra", "Nigéria",
                "Arsenal", "ING", "Premier League", "€ 140,00 mi.", 140000000,
            ),
        )
        tm_rest = [
            (357662, "Declan Rice", "https://tm/2", "DM", "1999-01-14", 27, "England", None, "Arsenal", "ING", "Premier League", "€ 120,00 mi.", 120000000),
            (411295, "Raphinha", "https://tm/3", "RW", "1996-12-14", 29, "Brazil", None, "Barcelona", "ESP", "LaLiga", "€ 80,00 mi.", 80000000),
            (655488, "Gabriel Martinelli", "https://tm/4", "LW", "2001-06-18", 25, "Brazil", None, "Arsenal", "ING", "Premier League", "€ 70,00 mi.", 70000000),
            (576024, "Julián Álvarez", "https://tm/5", "ST", "2000-01-31", 26, "Argentina", None, "Atlético Madrid", "ESP", "LaLiga", "€ 90,00 mi.", 90000000),
            (240306, "Bruno Fernandes", "https://tm/6", "AM", "1994-09-08", 32, "Portugal", None, "Manchester United", "ING", "Premier League", "€ 65,00 mi.", 65000000),
        ]
        conn.executemany(
            """
            INSERT INTO transfermarkt_players (
                id, name, url, position, birth_date, age, nationality, secondary_nationality,
                current_club, league_code, league_name, market_value_raw, market_value_eur
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            tm_rest,
        )

        mappings = [
            (101, 433177, "Bukayo Saka"),
            (102, 357662, "Declan Rice"),
            (103, 411295, "Raphinha"),
            (104, 655488, "Gabriel Martinelli"),
            (105, 576024, "Julián Álvarez"),
            (106, 240306, "Bruno Fernandes"),
        ]
        for idx, (sid, tid, mname) in enumerate(mappings, 1):
            conn.execute(
                "INSERT INTO player_mapping (id, sofascore_id, transfermarkt_id, merged_name) VALUES (?, ?, ?, ?)",
                (idx, sid, tid, mname),
            )

        stats_rows = [
            (101, 17, 7001, 42, "25/26", "Premier League", "Arsenal", 2500, 30, 14, 10, 12.1, 8.9, 90, 45, 72, 1100, 1300, 52, 80, 140),
            (102, 17, 7001, 42, "25/26", "Premier League", "Arsenal", 2600, 31, 6, 7, 4.2, 5.1, 40, 15, 42, 1650, 1800, 22, 95, 190),
            (103, 8, 7002, 2817, "25/26", "LaLiga", "Barcelona", 2400, 29, 16, 11, 13.5, 9.4, 98, 49, 78, 980, 1180, 58, 40, 110),
            (104, 17, 7001, 42, "25/26", "Premier League", "Arsenal", 1900, 26, 8, 5, 8.3, 4.2, 55, 22, 34, 620, 770, 38, 35, 95),
            (105, 8, 7002, 2836, "25/26", "LaLiga", "Atlético Madrid", 2200, 28, 15, 4, 14.0, 3.8, 82, 39, 31, 590, 740, 29, 32, 90),
            (106, 17, 7001, 43, "25/26", "Premier League", "Manchester United", 2700, 32, 10, 12, 9.8, 11.2, 84, 34, 96, 1520, 1850, 31, 70, 160),
        ]
        conn.executemany(
            """
            INSERT INTO sofascore_stats (
                player_id, tournament_id, season_id, team_id, season, competition, squad,
                minutes_played, appearances, goals, assists, expected_goals, expected_assists,
                total_shots, shots_on_target, key_passes, accurate_passes, total_passes,
                successful_dribbles, tackles, ball_recovery
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            stats_rows,
        )
        conn.commit()
        conn.close()

        orig_db = api_main.DB_PATH
        orig_eng = explorer_engine._ENGINE
        orig_ana = api_main.engine_analytics
        try:
            api_main.DB_PATH = db_path
            explorer_engine._ENGINE = ExplorerEngine(db_path=db_path)
            api_main.engine_analytics = ScoutAnalyticsEngine(db_path=db_path)

            client = TestClient(api_main.app, headers=_auth_headers())

            # 1) /explorer/schema
            r_schema = client.get("/explorer/schema")
            assert r_schema.status_code == 200, r_schema.text
            nats = {n["value"]: n for n in r_schema.json()["nationalities"]}
            assert nats["Brazil"]["players"] == 2
            assert nats["Brazil"]["label"] == "Brasil"
            assert nats["Brazil"]["code"] == "BR"
            assert nats["England"]["players"] == 2
            assert nats["England"]["label"] == "Inglaterra"

            # 2) /explorer/search com nationalities aceitando EN, PT e ISO
            r_br = client.post("/explorer/search", json={
                "scope": {"season_mode": "latest", "min_minutes": 450},
                "identity": {"nationalities": ["Brasil"]},
            })
            assert r_br.status_code == 200
            br_items = r_br.json()["items"]
            assert r_br.json()["total"] == 2
            assert {i["name"] for i in br_items} == {"Raphinha", "Gabriel Martinelli"}
            assert all(i["nationality"] == "Brazil" and i["nationality_label"] == "Brasil" for i in br_items)

            r_multi = client.post("/explorer/search", json={
                "scope": {"season_mode": "latest", "min_minutes": 450},
                "identity": {"nationalities": ["ENG", "Argentina"]},
            })
            assert r_multi.status_code == 200
            assert r_multi.json()["total"] == 3
            saka_item = next(i for i in r_multi.json()["items"] if i["name"] == "Bukayo Saka")
            assert saka_item["secondary_nationality"] == "Nigeria"
            assert saka_item["secondary_nationality_label"] == "Nigéria"

            # 3) /explorer/export inclui nationality no CSV
            r_exp = client.post("/explorer/export", json={
                "scope": {"season_mode": "latest", "min_minutes": 450},
                "identity": {"nationalities": ["Portugal"]},
            })
            assert r_exp.status_code == 200
            csv_text = r_exp.content.decode("utf-8-sig")
            rows = list(csv.DictReader(io.StringIO(csv_text)))
            assert len(rows) == 1
            assert rows[0]["nationality"] == "Portugal"
            assert rows[0]["name"] == "Bruno Fernandes"

            # 4) /explorer/players sem filtros + com q/limit/include_ids/nationality
            r_dir_all = client.get("/explorer/players")
            assert r_dir_all.status_code == 200
            assert r_dir_all.json()["total"] == 6
            assert r_dir_all.json()["returned"] == 6

            r_dir_lim = client.get(
                "/explorer/players",
                params=[("q", "arsenal"), ("limit", 1), ("include_ids", 105)],
            )
            assert r_dir_lim.status_code == 200
            d_lim = r_dir_lim.json()
            assert d_lim["total"] == 3  # todos os 3 do Arsenal antes do limit
            assert d_lim["returned"] == 2  # top 1 (Saka) + mapping_id=105 (Alvarez)
            assert {p["mapping_id"] for p in d_lim["players"]} == {101, 105}

            r_dir_nat = client.get("/explorer/players", params={"nationality": "Inglaterra"})
            assert r_dir_nat.status_code == 200
            assert r_dir_nat.json()["total"] == 2
            assert {p["name"] for p in r_dir_nat.json()["players"]} == {"Bukayo Saka", "Declan Rice"}

            # 5) /metadata e /players?nationality=...
            r_meta = client.get("/metadata")
            assert r_meta.status_code == 200
            meta_nats = {n["value"]: n for n in r_meta.json()["nationalities"]}
            assert meta_nats["Brazil"]["players"] == 2  # deduplicado Brasil + Brazil

            r_pl_br = client.get("/players", params={"nationality": "BR"})
            assert r_pl_br.status_code == 200
            assert r_pl_br.json()["total"] == 2
            assert all(p["nationality"] == "Brazil" and p["nationality_label"] == "Brasil" for p in r_pl_br.json()["items"])

            r_pl_en = client.get("/players", params={"nationality": "Inglaterra"})
            assert r_pl_en.status_code == 200
            assert r_pl_en.json()["total"] == 2

            # 6) /players/{id} e /players/{id}/dossier
            r_prof = client.get("/players/101")
            assert r_prof.status_code == 200
            assert r_prof.json()["nationality"] == "England"
            assert r_prof.json()["nationality_label"] == "Inglaterra"

            r_dos = client.get("/players/101/dossier")
            assert r_dos.status_code == 200
            prof = r_dos.json()["profile"]
            assert prof["nationality"] == "England"
            assert prof["nationality_label"] == "Inglaterra"
            assert prof["secondary_nationality"] == "Nigeria"

            # 7) /players/{id}/similar?nationality=Brazil
            r_sim = client.get("/players/101/similar", params={"nationality": "Brazil", "top_n": 5})
            assert r_sim.status_code == 200
            sim_players = r_sim.json()["similar_players"]
            assert len(sim_players) == 2
            assert {s["player_name"] for s in sim_players} == {"Raphinha", "Gabriel Martinelli"}
            assert all(s["nationality"] == "Brazil" for s in sim_players)

            # 8) /analytics/rankings?metric=goals&nationality=ENG
            r_rk = client.get("/analytics/rankings", params={"metric": "goals", "nationality": "ENG", "mode": "total"})
            assert r_rk.status_code == 200
            rk = r_rk.json()
            assert rk["nationality"] == "England"
            assert rk["eligible_players"] == 2
            assert [row["name"] for row in rk["rankings"]] == ["Bukayo Saka", "Declan Rice"]

            # 9) ScoutAnalyticsEngine.get_gold_dataset com nationality sem distorcer percentil do papel
            df_all = api_main.engine_analytics.get_gold_dataset(scout_role="WNG")
            df_br = api_main.engine_analytics.get_gold_dataset(scout_role="WNG", nationality="Brasil")
            assert len(df_all) == 3
            assert len(df_br) == 2
            raph_all = float(df_all[df_all["player_name"] == "Raphinha"]["goals_pct"].iloc[0])
            raph_br = float(df_br[df_br["player_name"] == "Raphinha"]["goals_pct"].iloc[0])
            assert abs(raph_all - raph_br) < 1e-6
        finally:
            api_main.DB_PATH = orig_db
            explorer_engine._ENGINE = orig_eng
            api_main.engine_analytics = orig_ana

    print("[OK] Todos os endpoints multi-nacionalidade validados ponta a ponta.")


def test_6500_player_api_scalability_benchmark():
    n_players = 6500
    leagues = [
        ("Premier League", "Arsenal"),
        ("LaLiga", "Barcelona"),
        ("Serie A", "Inter"),
        ("Bundesliga", "Bayern Munich"),
        ("Ligue 1", "PSG"),
        ("Brasileirão", "Flamengo"),
        ("Saudi Pro League", "Al-Hilal"),
        ("Eredivisie", "Ajax"),
        ("Liga Portugal", "Benfica"),
        ("MLS", "Inter Miami"),
        ("Liga MX", "Club América"),
    ]
    nats = [
        "Brazil", "England", "Argentina", "France", "Spain",
        "Germany", "Italy", "Portugal", "Netherlands", "Colombia",
        "Uruguay", "Belgium", "Japan", "Morocco", "Nigeria",
    ]
    roles = [("ST", "ST"), ("LW", "WNG"), ("MC", "CM_AM"), ("DM", "DM"), ("DR", "FB"), ("DC", "CB"), ("GK", "GK")]

    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = os.path.join(tmpdir, "bench_6500.db")
        _create_isolated_db(db_path)

        conn = sqlite3.connect(db_path)
        conn.execute("PRAGMA journal_mode=OFF")
        conn.execute("PRAGMA synchronous=OFF")

        sofa_players = []
        tm_players = []
        mappings = []
        stats_rows = []

        for i in range(1, n_players + 1):
            lg, club = leagues[i % len(leagues)]
            nat = nats[i % len(nats)]
            pos, _role = roles[i % len(roles)]
            name = f"Silva Jr {i}" if i % 25 == 0 else f"Atleta Modelo {i}"
            val_eur = (n_players - i + 1) * 10000
            sofa_players.append((i, name, pos, club, lg, nat, "Right" if i % 3 else "Left", 175 + (i % 15), 72 + (i % 12)))
            tm_players.append((i, name, f"https://tm/{i}", pos, f"199{i % 10}-05-12", 25, nat, None, club, "L", lg, f"€ {val_eur/1e6:.2f} mi.", val_eur))
            mappings.append((i, i, i, name))
            for s_idx, (season_str, sid) in enumerate((("25/26", 8001), ("24/25", 8000))):
                stats_rows.append((
                    i, 100 + (i % 11), sid + s_idx * 10, 500 + (i % 40), season_str, lg, club,
                    1800 + (i % 900), 22 + (i % 12), 2 + (i % 14), 1 + (i % 8),
                    1.5 + (i % 10), 1.2 + (i % 7), 20 + (i % 40), 10 + (i % 20), 15 + (i % 30),
                    700 + (i % 600), 900 + (i % 700), 12 + (i % 30), 20 + (i % 40), 60 + (i % 90),
                ))

        conn.executemany(
            "INSERT INTO sofascore_players (id, name, position, current_team, current_league, nationality, footed, height, weight) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            sofa_players,
        )
        conn.executemany(
            "INSERT INTO transfermarkt_players (id, name, url, position, birth_date, age, nationality, secondary_nationality, current_club, league_code, league_name, market_value_raw, market_value_eur) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            tm_players,
        )
        conn.executemany(
            "INSERT INTO player_mapping (id, sofascore_id, transfermarkt_id, merged_name) VALUES (?, ?, ?, ?)",
            mappings,
        )
        conn.executemany(
            """
            INSERT INTO sofascore_stats (
                player_id, tournament_id, season_id, team_id, season, competition, squad,
                minutes_played, appearances, goals, assists, expected_goals, expected_assists,
                total_shots, shots_on_target, key_passes, accurate_passes, total_passes,
                successful_dribbles, tackles, ball_recovery
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            stats_rows,
        )
        conn.commit()
        conn.close()

        eng = ExplorerEngine(db_path=db_path)

        t_load0 = time.perf_counter()
        sch = eng.schema()
        load_ms = (time.perf_counter() - t_load0) * 1000.0
        assert sch["total_players"] == 6500
        assert len(sch["nationalities"]) == 15

        # Diretório rápido com busca + limit + include_ids
        t_dir0 = time.perf_counter()
        d_res = eng.query_players_directory(q="silva", limit=60, include_ids=[1, 6500])
        dir_ms = (time.perf_counter() - t_dir0) * 1000.0
        assert d_res["total"] == 260  # 6500 / 25
        assert d_res["returned"] == 62  # top 60 Silva + id 1 + id 6500 (menor valuation)
        returned_ids = {p["mapping_id"] for p in d_res["players"]}
        assert 1 in returned_ids and 6500 in returned_ids
        assert dir_ms < 50.0, f"query_players_directory levou {dir_ms:.1f}ms (esperado < 50ms)"

        # Busca paginada com filtro de nacionalidade + P90 + percentil (frio + aquecido)
        t_sr0 = time.perf_counter()
        sr = eng.search(ExplorerQuery(
            scope=ScopeSpec(season_mode="latest", min_minutes=450),
            identity=IdentityFilter(nationalities=["Brazil", "England"]),
            stats=[StatFilter(key="goals", mode="p90", min=0.1)],
            page=1,
            page_size=24,
        ))
        sr_cold_ms = (time.perf_counter() - t_sr0) * 1000.0
        assert sr["players_in_scope"] == 6500
        assert sr["total"] > 0
        assert sr_cold_ms < 500.0, f"search frio sobre 6.500 atletas levou {sr_cold_ms:.1f}ms (esperado < 500ms)"

        t_sr1 = time.perf_counter()
        sr_warm = eng.search(ExplorerQuery(
            scope=ScopeSpec(season_mode="latest", min_minutes=450),
            identity=IdentityFilter(nationalities=["Argentina", "Portugal"]),
            stats=[StatFilter(key="goals", mode="p90", min=0.2)],
            page=1,
            page_size=24,
        ))
        sr_warm_ms = (time.perf_counter() - t_sr1) * 1000.0
        assert sr_warm["total"] > 0
        assert sr_warm_ms < 80.0, f"search aquecido sobre 6.500 atletas levou {sr_warm_ms:.1f}ms (esperado < 80ms)"

        # Cache de bounds
        _ = eng.bounds(ScopeSpec(season_mode="latest", min_minutes=450))
        t_b0 = time.perf_counter()
        _ = eng.bounds(ScopeSpec(season_mode="latest", min_minutes=450))
        b_ms = (time.perf_counter() - t_b0) * 1000.0
        assert b_ms < 5.0, f"bounds cacheado levou {b_ms:.2f}ms (esperado < 5ms)"

        print(
            f"[OK] Benchmark 6.500 atletas: load+schema={load_ms:.0f}ms | "
            f"dir(limit=60)={dir_ms:.2f}ms | search_cold={sr_cold_ms:.1f}ms | "
            f"search_warm={sr_warm_ms:.1f}ms | bounds_cache={b_ms:.3f}ms"
        )


if __name__ == "__main__":
    test_nationality_variants_and_helpers()
    test_multi_nationality_api_end_to_end()
    test_6500_player_api_scalability_benchmark()
    print("\n>>> SUCESSO: Etapa 4 (API, Engine Multi-Nacionalidade & Escala 6.500+) 100% validada! <<<")
