import csv
import os
import re
import sys
from datetime import datetime
from typing import Optional, Sequence, Set

import pandas as pd

# Ajusta o path para importar o pacote core a partir da raiz do projeto
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core.database import get_session
from core.leagues import ALL_LEAGUE_CODES, fbref_countries, parse_league_arg, resolve_leagues
from core.models import FbrefKeeperStat, FbrefOutfieldStat, FbrefPlayer, PlayerMapping, SofascorePlayer
from core.nationalities import normalize_nationality
from core.seasons import normalize_season_label
from core.settings import BASE_DIR, FBREF_DATA_DIR as DATA_DIR

KEYS = ['Season', 'Squad', 'Comp']
SEASON_RE = re.compile(r'^\d{4}(-\d{4})?$')  # descarta cabeçalhos repetidos, NaN e subtotais ("2 Seasons")

# Coluna do FBref (último segmento do cabeçalho achatado) -> coluna do banco.
# Contém APENAS as colunas exclusivas solicitadas para manter.
_PLAYING_TIME = {
    'Compl': 'matches_completed',
    'Subs': 'subs_in',
    'unSub': 'subs_unused',
    'PPM': 'team_ppm',
    'onG': 'team_goals_on',
    'onGA': 'team_goals_against_on',
    'On-Off': 'team_on_off',
}
OUTFIELD_MAPS = {
    'playing_time': _PLAYING_TIME,
}
KEEPER_MAPS = {
    'keeper': {
        'SoTA': 'shots_on_target_against',
        'W': 'wins',
        'D': 'draws',
        'L': 'losses',
        'PKA': 'pens_allowed',
        'PKm': 'pens_missed_gk',
    },
    'playing_time': _PLAYING_TIME,
}
FLOAT_COLS = {'team_ppm', 'team_on_off'}
SCOPES = {'expanded': False, 'nat_tm': True}  # scope -> is_national_team


def parse_info_txt(file_path):
    info = {}
    with open(file_path, 'r', encoding='utf-8') as f:
        for line in f:
            if ':' in line:
                key, val = line.split(':', 1)
                info[key.strip()] = val.strip()
    return info


def _to_number(series, as_float=False):
    cleaned = series.astype(str).str.replace(',', '', regex=False).str.replace('+', '', regex=False)
    num = pd.to_numeric(cleaned, errors='coerce')
    return num if as_float else num.round().astype('Int64')


def read_category(player_dir, cat, scope, col_map):
    """Lê um CSV do FBref e devolve DataFrame indexado pelas chaves, só com as colunas brutas mapeadas."""
    csv_path = os.path.join(player_dir, f"stats_{cat}_{scope}.csv")
    if not os.path.exists(csv_path):
        return None
    try:
        df = pd.read_csv(csv_path, dtype=str)
    except Exception as e:
        print(f"       [!] CSV ilegível {csv_path}: {e}")
        return None
    if df.empty or not all(k in df.columns for k in KEYS):
        return None

    # 1. Mantém só linhas reais de temporada (remove cabeçalhos repetidos, NaN e subtotais)
    df = df[df['Season'].astype(str).str.match(SEASON_RE) & df['Squad'].notna() & df['Comp'].notna()]
    if df.empty:
        return None

    # 2. Remove colunas "Per 90" antes de achatar (colidiriam com as colunas brutas de mesmo nome)
    df = df[[c for c in df.columns if 'Per 90' not in c]]

    # 3. Achata o cabeçalho ("Performance_Gls" -> "Gls"), mantendo a primeira ocorrência
    df.columns = [c if c in KEYS else c.rsplit('_', 1)[-1] for c in df.columns]
    df = df.loc[:, ~df.columns.duplicated()]

    out = df[KEYS].copy()
    out['Season'] = out['Season'].map(normalize_season_label)
    for src, dst in col_map.items():
        if src in df.columns:
            out[dst] = _to_number(df[src], as_float=dst in FLOAT_COLS)

    # Duplicatas reais (mesma temporada/clube/competição) seriam ambíguas: mantém a primeira
    out = out.drop_duplicates(subset=KEYS, keep='first')
    return out.set_index(KEYS)


def build_stats(player_dir, maps):
    """Une as categorias (outer join pelas chaves) por escopo (clube / seleção)."""
    frames = []
    for scope, is_national in SCOPES.items():
        merged = None
        for cat, col_map in maps.items():
            df = read_category(player_dir, cat, scope, col_map)
            if df is None:
                continue
            # combine_first faz o outer join e preenche valores ausentes com a categoria seguinte
            merged = df if merged is None else merged.combine_first(df)
        if merged is not None and not merged.empty:
            merged = merged.reset_index()
            merged['is_national_team'] = is_national
            frames.append(merged)
    if not frames:
        return None
    return pd.concat(frames, ignore_index=True)


def _clean(value):
    """NaN/NA -> None; numpy -> tipos nativos (NULL no banco = métrica não informada)."""
    if pd.isna(value):
        return None
    return value.item() if hasattr(value, 'item') else value


def stats_rows(df, model, player_id):
    columns = {c.name for c in model.__table__.columns}
    rows = []
    for record in df.to_dict(orient='records'):
        data = {'player_id': player_id}
        for key, val in record.items():
            col = {'Season': 'season', 'Squad': 'squad', 'Comp': 'comp'}.get(key, key)
            if col in columns:
                cleaned = _clean(val)
                data[col] = normalize_season_label(cleaned) if col == 'season' and cleaned is not None else cleaned
        rows.append(model(**data))
    return rows


def parse_player_info(info, is_keeper):
    position = info.get('Position')
    if not position or position == 'None':
        position = "GK" if is_keeper else "Outfield"

    birth = None
    raw_birth = info.get('BirthDate')
    if raw_birth and raw_birth != 'None':
        try:
            birth = datetime.strptime(raw_birth, '%Y-%m-%d').date()
        except ValueError:
            birth = None

    # Normaliza nacionalidade mantendo NULL se a página não informou cidadania
    # (pastas antigas já possuem Nationality: Brazil gravado no info.txt).
    nationality = normalize_nationality(info.get('Nationality'))

    foot = info.get('Footed')
    foot = foot if foot and foot != 'None' else None

    def _num(key):
        raw = info.get(key)
        return int(raw) if raw and raw.isdigit() else None

    return dict(
        name=info.get('Name', 'Unknown'), birth_date=birth, nationality=nationality,
        primary_position=position, footed=foot, height=_num('Height'), weight=_num('Weight'),
    )


def _load_target_clubs(target_countries: Sequence[str], teams_csv: Optional[str] = None) -> Set[str]:
    csv_path = teams_csv or os.path.join(BASE_DIR, "scrapers", "fbref", "teams_to_scrape.csv")
    if not os.path.exists(csv_path):
        return set()
    clubs: Set[str] = set()
    with open(csv_path, "r", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            country = row.get("country") or ""
            team = (row.get("team") or "").strip()
            if team and any(c in country for c in target_countries):
                clubs.add(team.casefold())
    return clubs


def _country_matches(country_val: Optional[str], target_countries: Sequence[str]) -> bool:
    if not country_val or country_val == "None":
        return False
    return any(c in country_val for c in target_countries)


def process_players(
    league_codes: Optional[Sequence[str]] = None,
    data_dir: str = DATA_DIR,
    teams_csv: Optional[str] = None,
    db_session=None,
):
    codes = resolve_leagues(league_codes)
    all_leagues = set(codes) == set(ALL_LEAGUE_CODES)
    target_countries = [] if all_leagues else fbref_countries(codes)
    target_clubs = set() if all_leagues else _load_target_clubs(target_countries, teams_csv=teams_csv)

    owns_session = db_session is None
    session = db_session or get_session()
    scope_desc = "todas as ligas" if all_leagues else ", ".join(codes)
    print(f"[*] Iniciando o Pipeline de Limpeza e Carga de Dados (FBref - {scope_desc})...")
    loaded = skipped = filtered_out = 0

    # Cache de jogadores do Sofascore mapeados para respeitar a regra de fallback demográfico
    # (mantém fbref_players.nationality intacta para o entity matching incremental).
    sofa_lookup = {}
    try:
        mappings = session.query(PlayerMapping).all()
        for m in mappings:
            if m.sofascore_id:
                sp = session.get(SofascorePlayer, m.sofascore_id)
                if sp:
                    sofa_lookup[m.fbref_db_id] = sp
    except Exception:
        pass

    for player_id in sorted(os.listdir(data_dir)):
        player_dir = os.path.join(data_dir, player_id)
        info_file = os.path.join(player_dir, 'info.txt')
        if not os.path.isdir(player_dir) or not os.path.exists(info_file):
            continue

        info = parse_info_txt(info_file)
        is_keeper = (
            info.get('Position', '').startswith('GK')
            or any(os.path.exists(os.path.join(player_dir, f"stats_keeper_{s}.csv")) for s in SCOPES)
        )
        model = FbrefKeeperStat if is_keeper else FbrefOutfieldStat
        maps = KEEPER_MAPS if is_keeper else OUTFIELD_MAPS

        prefetched_df = None
        if not all_leagues:
            info_country = info.get('Country')
            if info_country and info_country != 'None':
                if not _country_matches(info_country, target_countries):
                    filtered_out += 1
                    continue
            elif target_clubs:
                info_club = info.get('Club')
                if info_club and info_club != 'None':
                    if info_club.strip().casefold() not in target_clubs:
                        filtered_out += 1
                        continue
                else:
                    prefetched_df = build_stats(player_dir, maps)
                    if prefetched_df is None:
                        filtered_out += 1
                        continue
                    squads = {str(sq).strip().casefold() for sq in prefetched_df['Squad'].dropna().unique()}
                    if not (squads & target_clubs):
                        filtered_out += 1
                        continue

        fields = parse_player_info(info, is_keeper)

        # Upsert: recarrega jogador e estatísticas (pipeline idempotente)
        player = session.query(FbrefPlayer).filter_by(fbref_id=player_id).first()

        # Se já mapeado no Sofascore e o Sofascore possui a coluna física/pé, não duplica no FBref
        if player and player.id in sofa_lookup:
            sp = sofa_lookup[player.id]
            if sp.footed:
                fields['footed'] = None
            if sp.height is not None:
                fields['height'] = None
            if sp.weight is not None:
                fields['weight'] = None

        if player is None:
            player = FbrefPlayer(fbref_id=player_id, **fields)
            session.add(player)
        else:
            for key, val in fields.items():
                setattr(player, key, val)
            player.outfield_stats.clear()
            player.keeper_stats.clear()
        session.flush()

        df = prefetched_df if prefetched_df is not None else build_stats(player_dir, maps)

        if df is None:
            skipped += 1
            print(f"    [!] Sem estatísticas utilizáveis: {fields['name']} ({player_id})")
        else:
            session.add_all(stats_rows(df, model, player.id))
            loaded += 1

        if (loaded + skipped) % 100 == 0:
            session.commit()

    session.commit()
    if owns_session:
        session.close()
    print(f"\n[+] Pipeline finalizado! {loaded} jogadores com estatísticas, {skipped} sem estatísticas"
          f"{f', {filtered_out} de outras ligas ignorados' if filtered_out else ''}.")


if __name__ == "__main__":
    process_players(league_codes=parse_league_arg())