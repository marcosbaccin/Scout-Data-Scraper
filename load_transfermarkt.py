"""
Carga do Transfermarkt no banco único (scout.db).

Lê scrapers/transfermarkt/data/brazilian_players.json e persiste na tabela:
- transfermarkt_players (dados cadastrais + valor de mercado atual em euros)

O pipeline é idempotente (upsert por transfermarkt_id).
"""
import datetime as dt
import json
import os
import sys
from typing import Optional, Sequence

sys.path.append(os.path.dirname(os.path.abspath(__file__)))
from core.database import get_session, init_db
from core.leagues import ALL_LEAGUE_CODES, parse_league_arg, resolve_leagues
from core.models import TransfermarktPlayer
from core.nationalities import normalize_nationality

JSON_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "scrapers", "transfermarkt", "data", "brazilian_players.json")


def load_transfermarkt_db(
    league_codes: Optional[Sequence[str]] = None,
    json_path: str = JSON_PATH,
    db_session=None,
):
    if not os.path.exists(json_path):
        print(f"[!] Erro: Arquivo {json_path} não encontrado.")
        return

    codes = resolve_leagues(league_codes)
    all_leagues = set(codes) == set(ALL_LEAGUE_CODES)
    selected_codes = set(codes)

    owns_session = db_session is None
    if owns_session:
        init_db()  # Garante tabelas e views atualizadas
    session = db_session or get_session()

    scope_desc = "todas as ligas" if all_leagues else ", ".join(codes)
    print(f"[*] Iniciando carga do Transfermarkt no scout.db ({scope_desc})...")

    with open(json_path, "r", encoding="utf-8") as f:
        players_data = json.load(f)

    if not all_leagues:
        players_data = [
            p for p in players_data
            if not p.get("league_code") or p.get("league_code") in selected_codes
        ]

    loaded = updated = 0

    for p in players_data:
        p_id = p.get("transfermarkt_id")
        if not p_id:
            continue

        raw_birth = p.get("birth_date")
        birth = None
        if raw_birth:
            try:
                birth = dt.date.fromisoformat(raw_birth)
            except Exception:
                birth = None

        fields = dict(
            name=p.get("name"),
            url=p.get("url"),
            shirt_number=p.get("shirt_number"),
            position=p.get("position"),
            birth_date=birth,
            age=p.get("age"),
            nationality=normalize_nationality(p.get("nationality")) or "Brazil",
            secondary_nationality=normalize_nationality(p.get("secondary_nationality")),
            current_club=p.get("current_club"),
            league_code=p.get("league_code"),
            league_name=p.get("league_name"),
            market_value_raw=p.get("market_value_raw"),
            market_value_eur=p.get("market_value_eur"),
        )

        player = session.get(TransfermarktPlayer, p_id)
        if player is None:
            player = TransfermarktPlayer(id=p_id, **fields)
            session.add(player)
            loaded += 1
        else:
            for k, v in fields.items():
                setattr(player, k, v)
            updated += 1

        if (loaded + updated) % 100 == 0:
            session.commit()

    session.commit()
    if owns_session:
        session.close()

    print(f"\n[+] Carga do Transfermarkt concluída com sucesso!")
    print(f"    -> {loaded} novos jogadores inseridos.")
    print(f"    -> {updated} jogadores atualizados.")
    print(f"    -> Total no lote: {loaded + updated} atletas.")


if __name__ == "__main__":
    load_transfermarkt_db(league_codes=parse_league_arg())
