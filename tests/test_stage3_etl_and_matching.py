"""Testes da Etapa 3: nacionalidades expandidas, ETL incremental (--league), matching e escala 6.500+."""
import csv
import datetime as dt
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.models import (
    Base,
    FbrefOutfieldStat,
    FbrefPlayer,
    SofascorePlayer,
    TransfermarktPlayer,
    WhoscoredPlayer,
    WhoscoredPlayerSeasonStat,
    WhoscoredTeam,
)
from core.nationalities import normalize_nationality
from load_sofascore import build_sofascore_db
from load_transfermarkt import load_transfermarkt_db
from load_whoscored import load_whoscored_db
from match_ids import _fbref_recent_teams_map, match_players, names_similarity
from pipelines.cleaner import process_players


def _make_temp_session(db_path: str):
    eng = create_engine(f"sqlite:///{db_path}")

    @event.listens_for(eng, "connect")
    def _fk(conn, _):
        cur = conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    Base.metadata.create_all(eng)
    Session = sessionmaker(bind=eng)
    return eng, Session()


def test_expanded_nationalities():
    cases = {
        "GB-ENG": "England",
        "GB-SCT": "Scotland",
        "GB-WLS": "Wales",
        "GB-NIR": "Northern Ireland",
        "Polónia": "Poland",
        "Lituânia": "Lithuania",
        "República Checa": "Czech Republic",
        "Curaçao": "Curacao",
        "Burkina Faso": "Burkina Faso",
        "Burquina Faso": "Burkina Faso",
        "LTU": "Lithuania",
        "BFA": "Burkina Faso",
    }
    for raw, expected in cases.items():
        got = normalize_nationality(raw)
        assert got == expected, f"normalize_nationality({raw!r}) = {got!r}, esperado {expected!r}"


def test_incremental_etl_by_league_preserves_other_leagues():
    with tempfile.TemporaryDirectory() as tmp:
        db_path = os.path.join(tmp, "etl_test.db")
        eng, session = _make_temp_session(db_path)

        # 1. SofaScore JSON com ING e ESP
        sofa_json = os.path.join(tmp, "sofa.json")
        with open(sofa_json, "w", encoding="utf-8") as f:
            json.dump([
                {
                    "id": 1001, "name": "Bukayo Saka", "position": "F",
                    "team": "Arsenal", "league": "England",
                    "nationality_code": "GB-ENG", "nationality": "England",
                    "characteristics": {"positions": ["RW"], "positive": [], "negative": []},
                    "statistics": {"seasons": [{"year": "2025/2026", "team": {"id": 42, "name": "Arsenal"},
                                                "uniqueTournament": {"id": 17, "name": "Premier League"},
                                                "season": {"id": 96668, "name": "25/26", "year": "25/26"},
                                                "statistics": {"goals": 12, "minutesPlayed": 1800}}]},
                },
                {
                    "id": 1002, "name": "Vinícius Júnior", "position": "F",
                    "team": "Real Madrid", "league": "Spain",
                    "nationality_code": "BR", "nationality": "Brazil",
                    "characteristics": {"positions": ["LW"], "positive": [], "negative": []},
                    "statistics": {"seasons": [{"year": "2025/2026", "team": {"id": 2829, "name": "Real Madrid"},
                                                "uniqueTournament": {"id": 8, "name": "LaLiga"},
                                                "season": {"id": 97268, "name": "25/26", "year": "25/26"},
                                                "statistics": {"goals": 15, "minutesPlayed": 2000}}]},
                },
            ], f)

        # 2. FBref pastas com Country (e legado sem Country via Club/CSV)
        fb_dir = os.path.join(tmp, "fbref_data")
        teams_csv = os.path.join(tmp, "fbref_teams.csv")
        with open(teams_csv, "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=["country", "team", "url"])
            w.writeheader()
            w.writerow({"country": "eng ENG", "team": "Arsenal", "url": "https://fbref.com/ars"})
            w.writerow({"country": "es ESP", "team": "Real Madrid", "url": "https://fbref.com/rm"})

        for fb_id, name, nat, country, club in (
            ("saka1", "Bukayo Saka", "England", "eng ENG", "Arsenal"),
            ("vini1", "Vinícius Júnior", "Brasil", "es ESP", "Real Madrid"),
        ):
            pdir = os.path.join(fb_dir, fb_id)
            os.makedirs(pdir)
            with open(os.path.join(pdir, "info.txt"), "w", encoding="utf-8") as f:
                f.write(f"Name: {name}\nID: {fb_id}\nBirthDate: 2001-09-05\nNationality: {nat}\nPosition: FW\nCountry: {country}\nClub: {club}\n")
            with open(os.path.join(pdir, "stats_playing_time_expanded.csv"), "w", encoding="utf-8") as f:
                f.write("Season,Squad,Comp,Playing Time_Compl,Team Success_PPM\n2025-2026,Arsenal,Premier League,18,2.1\n")

        # 3. Transfermarkt JSON
        tm_json = os.path.join(tmp, "tm.json")
        with open(tm_json, "w", encoding="utf-8") as f:
            json.dump([
                {"transfermarkt_id": 2001, "name": "Bukayo Saka", "url": "https://tm/2001", "position": "RW",
                 "birth_date": "2001-09-05", "age": 25, "nationality": "Inglaterra", "secondary_nationality": "Nigéria",
                 "current_club": "Arsenal", "league_code": "ING", "league_name": "Premier League", "market_value_eur": 120000000},
                {"transfermarkt_id": 2002, "name": "Vinícius Júnior", "url": "https://tm/2002", "position": "LW",
                 "birth_date": "2000-07-12", "age": 26, "nationality": "Brasil", "secondary_nationality": "Espanha",
                 "current_club": "Real Madrid", "league_code": "ESP", "league_name": "LaLiga", "market_value_eur": 130000000},
            ], f)

        # 4. WhoScored JSONs
        ws_teams = os.path.join(tmp, "ws_teams.json")
        ws_players = os.path.join(tmp, "ws_players.json")
        ws_stats = os.path.join(tmp, "ws_stats.json")
        with open(ws_teams, "w", encoding="utf-8") as f:
            json.dump([
                {"whoscored_team_id": 13, "team_name": "Arsenal", "team_url": "https://ws/13", "league_code": "ING", "league_name": "Inglaterra - Premier League"},
                {"whoscored_team_id": 52, "team_name": "Real Madrid", "team_url": "https://ws/52", "league_code": "ESP", "league_name": "Espanha - LaLiga"},
            ], f)
        with open(ws_players, "w", encoding="utf-8") as f:
            json.dump([
                {"whoscored_player_id": 3001, "name": "Bukayo Saka", "player_url": "https://ws/p/3001",
                 "birth_date": "2001-09-05", "nationality": "Inglaterra", "whoscored_team_id": 13,
                 "team_name": "Arsenal", "league_code": "ING", "league_name": "Inglaterra - Premier League"},
                {"whoscored_player_id": 3002, "name": "Vinícius Júnior", "player_url": "https://ws/p/3002",
                 "birth_date": "2000-07-12", "nationality": "Brasil", "whoscored_team_id": 52,
                 "team_name": "Real Madrid", "league_code": "ESP", "league_name": "Espanha - LaLiga"},
            ], f)
        with open(ws_stats, "w", encoding="utf-8") as f:
            json.dump([
                {"player_id": 3001, "season": "2025/2026", "team": "Arsenal", "competition": "Premier League", "minutes": 1800, "goals": 12},
                {"player_id": 3002, "season": "2025/2026", "team": "Real Madrid", "competition": "LaLiga", "minutes": 2000, "goals": 15},
            ], f)

        # Dia 1: Carrega apenas ING
        build_sofascore_db(league_codes=["ING"], json_path=sofa_json, db_session=session)
        process_players(league_codes=["ING"], data_dir=fb_dir, teams_csv=teams_csv, db_session=session)
        load_transfermarkt_db(league_codes=["ING"], json_path=tm_json, db_session=session)
        load_whoscored_db(
            league_codes=["ING"],
            teams_json=ws_teams, players_detailed_json=ws_players, players_basic_json=ws_players,
            season_stats_json=ws_stats, db_session=session,
        )

        assert [r[0] for r in session.query(SofascorePlayer.id).all()] == [1001]
        assert [r[0] for r in session.query(FbrefPlayer.fbref_id).all()] == ["saka1"]
        assert [r[0] for r in session.query(TransfermarktPlayer.id).all()] == [2001]
        assert [r[0] for r in session.query(WhoscoredPlayer.id).all()] == [3001]
        assert session.query(WhoscoredPlayerSeasonStat).filter_by(player_id=3001).first().season == "25/26"

        # Dia 2: Carrega apenas ESP -> ING deve permanecer intacta!
        build_sofascore_db(league_codes=["ESP"], json_path=sofa_json, db_session=session)
        process_players(league_codes=["ESP"], data_dir=fb_dir, teams_csv=teams_csv, db_session=session)
        load_transfermarkt_db(league_codes=["ESP"], json_path=tm_json, db_session=session)
        load_whoscored_db(
            league_codes=["ESP"],
            teams_json=ws_teams, players_detailed_json=ws_players, players_basic_json=ws_players,
            season_stats_json=ws_stats, db_session=session,
        )

        assert {r[0] for r in session.query(SofascorePlayer.id).all()} == {1001, 1002}
        assert {r[0] for r in session.query(FbrefPlayer.fbref_id).all()} == {"saka1", "vini1"}
        assert {r[0] for r in session.query(TransfermarktPlayer.id).all()} == {2001, 2002}
        assert {r[0] for r in session.query(WhoscoredPlayer.id).all()} == {3001, 3002}

        # Valida normalização de nacionalidades para inglês em todas as tabelas
        assert session.get(SofascorePlayer, 1001).nationality == "England"
        assert session.get(TransfermarktPlayer, 2001).nationality == "England"
        assert session.get(TransfermarktPlayer, 2001).secondary_nationality == "Nigeria"
        assert session.get(TransfermarktPlayer, 2002).nationality == "Brazil"
        assert session.get(WhoscoredPlayer, 3001).nationality == "England"
        assert session.query(FbrefPlayer).filter_by(fbref_id="vini1").first().nationality == "Brazil"

        session.close()
        eng.dispose()


def test_matching_homonyms_dual_nat_naturalized_chronology_and_initials():
    assert names_similarity("B. Fernandes", "Bruno Fernandes") >= 0.84

    with tempfile.TemporaryDirectory() as tmp:
        db_path = os.path.join(tmp, "match_cases.db")
        eng, s = _make_temp_session(db_path)

        # Caso 1: Homônimos de nacionalidades diferentes ("Danilo" BR no Botafogo vs PT no Al-Ittihad)
        # Apenas Danilo PT existe no FBref -> Danilo BR não pode receber fbref_db_id errado!
        s.add_all([
            SofascorePlayer(id=1, name="Danilo", position="M", current_team="Botafogo", nationality="Brazil"),
            SofascorePlayer(id=2, name="Danilo", position="M", current_team="Al-Ittihad", nationality="Portugal"),
            FbrefPlayer(id=10, fbref_id="fb10", name="Danilo", primary_position="MF", nationality="Portugal", birth_date=dt.date(1991, 9, 9)),
            FbrefOutfieldStat(player_id=10, season="25/26", squad="Al-Ittihad", comp="Saudi Pro League", is_national_team=False),
        ])

        # Caso 2: Dupla nacionalidade (Spain no SofaScore, Marrocos + Espanha no TM, Marrocos no WS)
        s.add_all([
            SofascorePlayer(id=3, name="Brahim Díaz", position="M", current_team="Real Madrid", nationality="Morocco"),
            TransfermarktPlayer(id=30, name="Brahim Díaz", url="u", position="AM", current_club="Real Madrid",
                                birth_date=dt.date(1999, 8, 3), nationality="Espanha", secondary_nationality="Marrocos"),
            WhoscoredPlayer(id=300, name="Brahim Díaz", player_url="u", current_team="Real Madrid", team_name="Real Madrid",
                            birth_date=dt.date(1999, 8, 3), nationality="Espanha"),
        ])

        # Caso 3: Naturalizado sem 2ª bandeira (Mateo Retegui: Italy vs Argentina, mesma data e clube)
        s.add_all([
            SofascorePlayer(id=4, name="Mateo Retegui", position="F", current_team="Atalanta", nationality="Italy"),
            TransfermarktPlayer(id=40, name="Mateo Retegui", url="u", position="CF", current_club="Atalanta",
                                birth_date=dt.date(1999, 4, 29), nationality="Argentina"),
            WhoscoredPlayer(id=400, name="Mateo Retegui", player_url="u", current_team="Atalanta", team_name="Atalanta",
                            birth_date=dt.date(1999, 4, 29), nationality="Argentina"),
        ])

        # Caso 4: Regressão cronológica do FBref ('21/22' > '2026' em ASCII!):
        # Dois atletas "Paulinho" (um Man Utd, outro Palmeiras); FBref jogou no Man Utd em 21/22 e hoje joga no Palmeiras (2026)
        s.add_all([
            SofascorePlayer(id=5, name="Paulinho", position="M", current_team="Manchester United", nationality="Brazil"),
            SofascorePlayer(id=6, name="Paulinho", position="M", current_team="Palmeiras", nationality="Brazil"),
            FbrefPlayer(id=50, fbref_id="fb50", name="Paulinho", primary_position="MF", nationality="Brazil"),
            FbrefOutfieldStat(player_id=50, season="21/22", squad="Manchester United", comp="Premier League", is_national_team=False),
            FbrefOutfieldStat(player_id=50, season="2026", squad="Palmeiras", comp="Serie A", is_national_team=False),
        ])

        # Caso 5: Iniciais + sobrenome internacional
        s.add_all([
            SofascorePlayer(id=7, name="B. Fernandes", position="M", current_team="Manchester United", nationality="Portugal"),
            TransfermarktPlayer(id=70, name="Bruno Fernandes", url="u", position="AM", current_club="Manchester United",
                                birth_date=dt.date(1994, 9, 8), nationality="Portugal"),
        ])

        s.commit()
        s.close()
        eng.dispose()

        # Confere resolução cronológica direta
        con = sqlite3.connect(db_path)
        fb_teams = _fbref_recent_teams_map(con.cursor())
        con.close()
        assert fb_teams[50][0] == "Palmeiras", f"Clube atual deveria ser Palmeiras, obteve {fb_teams[50]}"

        stats = match_players(db_path=db_path)
        assert stats["sofa_total"] == 7

        con = sqlite3.connect(db_path)
        rows = {
            r[0]: r[1:]
            for r in con.execute("SELECT sofascore_id, fbref_db_id, transfermarkt_id, whoscored_id FROM player_mapping")
        }
        fb_nat_kept = con.execute("SELECT nationality FROM fbref_players WHERE id = 10").fetchone()[0]
        con.close()

        # Caso 1: Danilo BR sem FBref; Danilo PT com FBref 10
        assert rows[1][0] is None, f"Danilo BR recebeu FBref indevido: {rows[1]}"
        assert rows[2][0] == 10, f"Danilo PT não vinculou ao FBref 10: {rows[2]}"
        assert fb_nat_kept == "Portugal", "fbref_players.nationality não deveria ser apagada pelo match_ids!"

        # Caso 2: Dupla nacionalidade vinculada nas 2 fontes
        assert rows[3][1] == 30 and rows[3][2] == 300, f"Dupla nacionalidade falhou: {rows[3]}"

        # Caso 3: Naturalizado sem 2ª bandeira vinculado nas 2 fontes
        assert rows[4][1] == 40 and rows[4][2] == 400, f"Naturalizado falhou: {rows[4]}"

        # Caso 4: Paulinho do Palmeiras (id=6) recebeu fbref 50 (não o de 21/22 id=5!)
        assert rows[6][0] == 50 and rows[5][0] is None, f"Ordenação cronológica FBref falhou: id5={rows[5]}, id6={rows[6]}"

        # Caso 5: Iniciais + sobrenome internacional
        assert rows[7][1] == 70, f"B. Fernandes -> Bruno Fernandes falhou: {rows[7]}"


def test_real_scout_db_copy_compatibility():
    real_db = ROOT / "scout.db"
    if not real_db.exists():
        print("  [SKIP] scout.db não encontrado.")
        return

    with tempfile.TemporaryDirectory() as tmp:
        copy_db = Path(tmp) / "scout_copy.db"
        shutil.copy2(real_db, copy_db)

        t0 = time.perf_counter()
        res = match_players(db_path=str(copy_db))
        elapsed = time.perf_counter() - t0

        con = sqlite3.connect(copy_db)
        sofa_cnt = con.execute("SELECT COUNT(*) FROM sofascore_players").fetchone()[0]
        fb_cnt = con.execute("SELECT COUNT(*) FROM fbref_players").fetchone()[0]
        tm_cnt = con.execute("SELECT COUNT(*) FROM transfermarkt_players").fetchone()[0]
        ws_cnt = con.execute("SELECT COUNT(*) FROM whoscored_players").fetchone()[0]
        fb_with_nat = con.execute("SELECT COUNT(*) FROM fbref_players WHERE nationality IS NOT NULL").fetchone()[0]
        con.close()

        assert res["sofa_total"] == sofa_cnt and sofa_cnt >= 100
        assert res["fbref_matched"] >= int(fb_cnt * 0.92), f"Regressão FBref: {res['fbref_matched']}/{fb_cnt}"
        assert res["tm_matched"] >= int(tm_cnt * 0.95), f"Regressão TM: {res['tm_matched']}/{tm_cnt}"
        assert res["ws_matched"] >= int(ws_cnt * 0.85), f"Regressão WS: {res['ws_matched']}/{ws_cnt}"
        assert fb_with_nat > 0, "fbref_players.nationality foi zerada"
        print(f"    [scout.db copy] {res} em {elapsed:.2f}s (fbref_nat preservados={fb_with_nat})")


def test_scale_benchmark_6500_players():
    with tempfile.TemporaryDirectory() as tmp:
        db_path = os.path.join(tmp, "scale_6500.db")
        eng, s = _make_temp_session(db_path)

        n_players = 6500
        nats = ["Brazil", "Argentina", "England", "Spain", "France", "Germany", "Italy", "Portugal", "Netherlands", "Colombia"]
        clubs = [f"Club {i:03d}" for i in range(220)]

        sofa_rows = []
        fb_rows = []
        tm_rows = []
        ws_rows = []
        fb_stats = []
        for i in range(1, n_players + 1):
            nat = nats[i % len(nats)]
            club = clubs[i % len(clubs)]
            bdate = dt.date(1990 + (i % 15), (i % 12) + 1, (i % 27) + 1)
            name = f"Player{i} Silva{i % 250}"
            sofa_rows.append(SofascorePlayer(id=i, name=name, position="M", current_team=club, nationality=nat))
            fb_rows.append(FbrefPlayer(id=i, fbref_id=f"fb{i}", name=name, primary_position="MF", nationality=nat, birth_date=bdate))
            fb_stats.append(FbrefOutfieldStat(player_id=i, season="25/26", squad=club, comp="League", is_national_team=False))
            tm_rows.append(TransfermarktPlayer(id=i, name=name, url=f"u/{i}", position="CM", current_club=club, birth_date=bdate, nationality=nat))
            ws_rows.append(WhoscoredPlayer(id=i, name=name, player_url=f"w/{i}", current_team=club, team_name=club, birth_date=bdate, nationality=nat))

        s.bulk_save_objects(sofa_rows)
        s.bulk_save_objects(fb_rows)
        s.bulk_save_objects(tm_rows)
        s.bulk_save_objects(ws_rows)
        s.commit()
        s.bulk_save_objects(fb_stats)
        s.commit()
        s.close()
        eng.dispose()

        t0 = time.perf_counter()
        res = match_players(db_path=db_path)
        elapsed = time.perf_counter() - t0

        assert res["sofa_total"] == n_players
        assert res["fbref_matched"] >= int(n_players * 0.95), res
        assert res["tm_matched"] >= int(n_players * 0.95), res
        assert res["ws_matched"] >= int(n_players * 0.95), res
        assert elapsed < 10.0, f"Matching para {n_players} atletas demorou {elapsed:.2f}s (>= 10s)"
        print(f"    [benchmark 6.500] {elapsed:.2f}s -> {res}")


def test_main_cli_load_league_flag():
    proc = subprocess.run(
        [sys.executable, str(ROOT / "main.py"), "load", "--help"],
        cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    assert proc.returncode == 0
    assert "--league" in proc.stdout

    bad = subprocess.run(
        [sys.executable, str(ROOT / "main.py"), "load", "sofascore", "--league", "INEXISTENTE"],
        cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    assert bad.returncode != 0
    assert "INEXISTENTE" in (bad.stdout + bad.stderr)


if __name__ == "__main__":
    for fn in (
        test_expanded_nationalities,
        test_incremental_etl_by_league_preserves_other_leagues,
        test_matching_homonyms_dual_nat_naturalized_chronology_and_initials,
        test_real_scout_db_copy_compatibility,
        test_scale_benchmark_6500_players,
        test_main_cli_load_league_flag,
    ):
        fn()
        print(f"  [OK] {fn.__name__}")
    print("\n>>> Todos os testes da Etapa 3 passaram! <<<")
