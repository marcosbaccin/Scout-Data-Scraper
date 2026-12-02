"""
Carga dos dados do WhoScored no banco único (scout.db).

Lê:
- scrapers/whoscored/data/teams_with_characteristics.json -> whoscored_teams
- scrapers/whoscored/data/brazilian_players.json -> whoscored_players

Pipeline idempotente (upsert por ID).
"""
import datetime as dt
import json
import os
import sys
from typing import Optional, Sequence

sys.path.append(os.path.dirname(os.path.abspath(__file__)))
from core.database import get_session, init_db
from core.leagues import ALL_LEAGUE_CODES, parse_league_arg, resolve_leagues
from core.models import WhoscoredPlayer, WhoscoredPlayerSeasonStat, WhoscoredTeam
from core.nationalities import normalize_nationality
from core.seasons import normalize_season_label

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
TEAMS_JSON = os.path.join(BASE_DIR, "scrapers", "whoscored", "data", "teams_with_characteristics.json")
PLAYERS_DETAILED_JSON = os.path.join(BASE_DIR, "scrapers", "whoscored", "data", "players_detailed.json")
PLAYERS_BASIC_JSON = os.path.join(BASE_DIR, "scrapers", "whoscored", "data", "brazilian_players.json")
SEASON_STATS_JSON = os.path.join(BASE_DIR, "scrapers", "whoscored", "data", "players_season_stats.json")


def load_whoscored_db(
    league_codes: Optional[Sequence[str]] = None,
    teams_json: str = TEAMS_JSON,
    players_detailed_json: str = PLAYERS_DETAILED_JSON,
    players_basic_json: str = PLAYERS_BASIC_JSON,
    season_stats_json: str = SEASON_STATS_JSON,
    db_session=None,
):
    codes = resolve_leagues(league_codes)
    all_leagues = set(codes) == set(ALL_LEAGUE_CODES)
    selected_codes = set(codes)

    owns_session = db_session is None
    if owns_session:
        init_db()
    session = db_session or get_session()

    scope_desc = "todas as ligas" if all_leagues else ", ".join(codes)
    print(f"[*] Iniciando carga de dados do WhoScored no scout.db ({scope_desc})...")

    # 1. Carga de Clubes
    if os.path.exists(teams_json):
        with open(teams_json, "r", encoding="utf-8") as f:
            teams_data = json.load(f)

        if not all_leagues:
            teams_data = [t for t in teams_data if not t.get("league_code") or t.get("league_code") in selected_codes]

        t_loaded = t_updated = 0
        for t in teams_data:
            t_id = t.get("whoscored_team_id")
            if not t_id:
                continue

            fields = dict(
                team_name=t.get("team_name"),
                team_url=t.get("team_url"),
                league_code=t.get("league_code"),
                league_name=t.get("league_name"),
                strengths=json.dumps(t.get("strengths", []), ensure_ascii=False),
                weaknesses=json.dumps(t.get("weaknesses", []), ensure_ascii=False),
                style=json.dumps(t.get("style", []), ensure_ascii=False),
            )

            existing = session.get(WhoscoredTeam, t_id)
            if existing:
                for k, v in fields.items():
                    setattr(existing, k, v)
                t_updated += 1
            else:
                session.add(WhoscoredTeam(id=t_id, **fields))
                t_loaded += 1

        session.commit()
        print(f"    [+] Clubes WhoScored: {t_loaded} inseridos, {t_updated} atualizados.")
    else:
        print(f"    [!] Arquivo de clubes {teams_json} não encontrado.")

    # 2. Carga de Jogadores (Prioriza detalhados se existir)
    allowed_player_ids = None
    players_file = players_detailed_json if os.path.exists(players_detailed_json) else players_basic_json
    if os.path.exists(players_file):
        with open(players_file, "r", encoding="utf-8") as f:
            players_data = json.load(f)

        if not all_leagues:
            players_data = [
                p for p in players_data
                if not p.get("league_code") or p.get("league_code") in selected_codes
            ]
            allowed_player_ids = {p.get("whoscored_player_id") for p in players_data if p.get("whoscored_player_id")}

        existing_team_ids = {r[0] for r in session.query(WhoscoredTeam.id).all()}
        p_loaded = p_updated = 0
        for p in players_data:
            p_id = p.get("whoscored_player_id")
            if not p_id:
                continue

            birth = None
            raw_b = p.get("birth_date")
            if raw_b:
                try:
                    birth = dt.date.fromisoformat(raw_b)
                except Exception:
                    birth = None

            ws_team_id = p.get("whoscored_team_id")
            if ws_team_id not in existing_team_ids:
                ws_team_id = None

            nat = normalize_nationality(p.get("nationality") or p.get("nationality_code")) or "Brazil"
            fields = dict(
                name=p.get("name"),
                full_name=p.get("full_name"),
                player_url=p.get("player_url"),
                current_team=p.get("current_team"),
                shirt_number=p.get("shirt_number"),
                age=p.get("age"),
                birth_date=birth,
                height=p.get("height"),
                nationality=nat,
                position=p.get("position"),
                strengths=json.dumps(p.get("strengths", []), ensure_ascii=False) if p.get("strengths") else None,
                weaknesses=json.dumps(p.get("weaknesses", []), ensure_ascii=False) if p.get("weaknesses") else None,
                style_of_play=json.dumps(p.get("style_of_play", []), ensure_ascii=False) if p.get("style_of_play") else None,
                whoscored_team_id=ws_team_id,
                team_name=p.get("team_name"),
                league_code=p.get("league_code"),
                league_name=p.get("league_name"),
            )

            existing = session.get(WhoscoredPlayer, p_id)
            if existing:
                for k, v in fields.items():
                    setattr(existing, k, v)
                p_updated += 1
            else:
                session.add(WhoscoredPlayer(id=p_id, **fields))
                p_loaded += 1

        session.commit()
        print(f"    [+] Jogadores WhoScored: {p_loaded} inseridos, {p_updated} atualizados.")

    # 3. Carga em bloco de Estatísticas de Temporada (desduplicada + substituição limpa por player_id)
    if os.path.exists(season_stats_json):
        with open(season_stats_json, "r", encoding="utf-8") as f:
            stats_data = json.load(f)

        existing_player_ids = {r[0] for r in session.query(WhoscoredPlayer.id).all()}
        deduped = {}
        for s in stats_data:
            pid = s.get("player_id")
            if pid not in existing_player_ids:
                continue
            if allowed_player_ids is not None and pid not in allowed_player_ids:
                continue
            season = normalize_season_label(s.get("season"))
            team = s.get("team")
            comp = s.get("competition")
            if not pid or not season or not team or not comp:
                continue

            deduped[(pid, season, team, comp)] = dict(
                matches=s.get("matches"),
                minutes=s.get("minutes"),
                goals=s.get("goals"),
                assists=s.get("assists"),
                motm=s.get("motm"),
                rating=s.get("rating"),
                through_balls_per_game=s.get("through_balls_per_game"),
                dispossessed_per_game=s.get("dispossessed_per_game"),
                unsuccessful_touches_per_game=s.get("unsuccessful_touches_per_game"),
            )

        pids_to_replace = sorted({k[0] for k in deduped})
        if pids_to_replace:
            for i in range(0, len(pids_to_replace), 500):
                batch_ids = pids_to_replace[i:i + 500]
                session.query(WhoscoredPlayerSeasonStat).filter(
                    WhoscoredPlayerSeasonStat.player_id.in_(batch_ids)
                ).delete(synchronize_session=False)

            session.add_all([
                WhoscoredPlayerSeasonStat(player_id=pid, season=season, team=team, competition=comp, **fields)
                for (pid, season, team, comp), fields in deduped.items()
            ])
            session.commit()
        print(f"    [+] Estatísticas de Temporada WhoScored: {len(deduped)} registros gravados ({len(pids_to_replace)} atletas).")

    if owns_session:
        session.close()
    print("[+] Carga do WhoScored concluída no scout.db!")


if __name__ == "__main__":
    load_whoscored_db(league_codes=parse_league_arg())
