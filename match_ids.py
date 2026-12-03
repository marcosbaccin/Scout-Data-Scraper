"""
Algoritmo Determinístico e Multi-Estágio de Resolução de Identidades (Entity Matching) nas 4 Fontes.

Arquitetura:
- SofaScore é a FONTE PRIMÁRIA (todos os 874 atletas do SofaScore compõem a espinha dorsal da player_mapping).
- Vincula 1-para-1 sem colisões com:
  1. FBref (fbref_players)
  2. Transfermarkt (transfermarkt_players)
  3. WhoScored (whoscored_players)
- Combina normalização semântica de nomes, tradução/limpeza canônica de clubes, compatibilidade posicional
  multilíngue (PT/EN via core.scouting_roles) e validação cruzada exata de data de nascimento (birth_date).
"""
import datetime as dt
import os
import re
import sqlite3
import sys
import unicodedata
from collections import Counter, defaultdict
from difflib import SequenceMatcher
from functools import lru_cache
from typing import Dict, Iterable, List, Optional, Set, Tuple

sys.path.append(os.path.dirname(os.path.abspath(__file__)))
from core.database import init_db
from core.nationalities import normalize_nationality
from core.scouting_roles import classify_position
from core.seasons import season_year
from core.settings import DB_PATH

CLUB_STOPWORDS = {
    "fc", "cf", "sc", "ec", "ac", "cr", "se", "afc", "bc", "sfc", "ud", "cd",
    "rcd", "rc", "fk", "sv", "vfb", "tsg", "1", "04", "05", "07", "1899", "1907",
    "1913", "29", "de", "da", "do", "clube", "club", "calcio", "balompie", "futebol",
}

CLUB_SYNONYMS = {
    "marselha": "marseille",
    "olympique marselha": "marseille",
    "olympique marseille": "marseille",
    "paris sg": "paris saint germain",
    "psg": "paris saint germain",
    "manchester utd": "manchester united",
    "newcastle": "newcastle united",
    "tottenham": "tottenham hotspur",
    "brighton": "brighton hove albion",
    "nottingham": "nottingham forest",
    "wolves": "wolverhampton",
    "inter milao": "inter",
    "internazionale": "inter",
    "bayern munique": "bayern munich",
    "bayern munchen": "bayern munich",
    "colonia": "koln",
    "union berlim": "union berlin",
    "gladbach": "monchengladbach",
    "borussia mgladbach": "monchengladbach",
    "sporting kc": "sporting kansas city",
    "nycfc": "new york city",
    "rb new york": "new york red bulls",
    "red bull new york": "new york red bulls",
    "ne revolution": "new england revolution",
    "sj earthquakes": "san jose earthquakes",
    "lafc": "los angeles",
    "dc united": "d c united",
    "atlanta utd": "atlanta united",
    "minnesota utd": "minnesota united",
    "st louis": "st louis city",
    "atletico mg": "atletico mineiro",
    "athletico pr": "athletico paranaense",
    "athletico": "athletico paranaense",
    "botafogo rj": "botafogo",
    "rb bragantino": "bragantino",
    "red bull bragantino": "bragantino",
    "vit guimaraes": "vitoria sc",
    "vitoria guimaraes": "vitoria sc",
    "acad viseu": "academico viseu",
    "estrela": "estrela amadora",
    "sparta r": "sparta rotterdam",
    "dep a coruna": "deportivo coruna",
    "deportivo a coruna": "deportivo coruna",
    "racing sant": "racing",
    "racing santander": "racing",
    "real racing": "racing",
    "celta vigo": "celta",
    "unam": "pumas unam",
    "club universidad nacional": "pumas unam",
    "uanl": "tigres",
    "tigres uanl": "tigres",
}


@lru_cache(maxsize=8192)
def normalize(text) -> str:
    """Remove acentos, pontuação e converte para minúsculo."""
    if not text:
        return ""
    text = unicodedata.normalize("NFKD", str(text))
    clean = "".join(c for c in text if not unicodedata.combining(c)).lower()
    clean = re.sub(r"[^a-z0-9\s]", " ", clean)
    return " ".join(clean.split())


@lru_cache(maxsize=4096)
def canonical_club(team_name) -> str:
    """Normaliza nomes de clubes entre PT/EN/ES/DE/FR para comparação robusta."""
    raw = normalize(team_name)
    if not raw:
        return ""
    for k, v in CLUB_SYNONYMS.items():
        if raw == k:
            raw = v
            break
    tokens = [t for t in raw.split() if t not in CLUB_STOPWORDS]
    joined = " ".join(tokens) if tokens else raw
    return CLUB_SYNONYMS.get(joined, joined)


@lru_cache(maxsize=16384)
def clubs_match(t1, t2) -> bool:
    c1, c2 = canonical_club(t1), canonical_club(t2)
    if not c1 or not c2:
        return False
    if c1 == c2 or c1 in c2 or c2 in c1:
        return True
    s1, s2 = set(c1.split()), set(c2.split())
    # Evita colisão entre Manchester City e Manchester United ou Los Angeles FC e LA Galaxy
    distinct_modifiers = {"city", "united", "galaxy", "real", "atletico", "inter", "milan"}
    if (s1 ^ s2) & distinct_modifiers and len(s1 & s2) <= 1:
        return False
    return bool(s1 & s2) and SequenceMatcher(None, c1, c2).ratio() >= 0.72


def _split_positions(pos_str: str) -> List[str]:
    """Separa múltiplas posições de alto nível (ex.: WhoScored 'Zagueiro (...),Meio Campo (...),Atacante')."""
    parts: List[str] = []
    depth = 0
    buf: List[str] = []
    for ch in str(pos_str):
        if ch == "(":
            depth += 1
            buf.append(ch)
        elif ch == ")":
            depth = max(0, depth - 1)
            buf.append(ch)
        elif ch == "," and depth == 0:
            seg = "".join(buf).strip()
            if seg:
                parts.append(seg)
            buf = []
        else:
            buf.append(ch)
    tail = "".join(buf).strip()
    if tail:
        parts.append(tail)
    return parts or [str(pos_str)]


def _single_pos_compatible(p1: str, p2: str) -> bool:
    role1, cat1 = classify_position(p1)
    role2, cat2 = classify_position(p2)
    if "GK" in (cat1, cat2):
        return cat1 == cat2
    if cat1 == cat2 or {role1, role2} == {"FB", "WNG"}:
        return True
    adjacent = {("MID", "ATT"), ("ATT", "MID"), ("DEF", "MID"), ("MID", "DEF")}
    return (cat1, cat2) in adjacent


@lru_cache(maxsize=4096)
def pos_compatible(pos1, pos2) -> bool:
    """Verifica compatibilidade posicional multilíngue (PT/EN), suportando atletas polivalentes."""
    if not pos1 or not pos2:
        return True
    parts1 = _split_positions(str(pos1))
    parts2 = _split_positions(str(pos2))
    return any(_single_pos_compatible(a, b) for a in parts1 for b in parts2)


@lru_cache(maxsize=4096)
def _parse_iso_date(val) -> Optional[dt.date]:
    if not val or str(val).strip().lower() in ("none", "nan", ""):
        return None
    try:
        return dt.date.fromisoformat(str(val).strip()[:10])
    except ValueError:
        return None


def dates_compatible(d1, d2) -> Tuple[bool, bool]:
    """
    Valida compatibilidade entre duas datas de nascimento.
    Retorna (is_compatible, is_strong_match):
    - Hard Veto (False, False) se ambas existirem e pertencerem claramente a atletas distintos.
    - Strong Match (True, True) para data idêntica ou inversão DD/MM vs MM/DD no mesmo ano.
    """
    dt1, dt2 = _parse_iso_date(d1), _parse_iso_date(d2)
    if not dt1 or not dt2:
        return True, False
    if dt1 == dt2:
        return True, True
    # Inversão clássica DD/MM vs MM/DD entre portais internacionais (ex: 1992-12-03 vs 1992-03-12)
    if dt1.year == dt2.year and dt1.month == dt2.day and dt1.day == dt2.month:
        return True, True
    # Diferença de fuso/registro de até 5 dias (ex: 1994-09-30 vs 1994-10-01)
    if abs((dt1 - dt2).days) <= 5:
        return True, False
    # Erro de digitação de 1 campo dentro do mesmo ano
    if dt1.year == dt2.year and (dt1.month == dt2.month or dt1.day == dt2.day):
        return True, False
    # Erro de 1 ano com mesmo dia e mês exatos (ex: 2006-05-08 vs 2007-05-08)
    if abs(dt1.year - dt2.year) == 1 and dt1.month == dt2.month and dt1.day == dt2.day:
        return True, False
    return False, False


def names_similarity(n1: str, n2: str, min_threshold: float = 0.0) -> float:
    """Pontua similaridade entre nomes esportivos internacionais (apelido, inicial + sobrenome e nome composto)."""
    a, b = normalize(n1), normalize(n2)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    if min_threshold >= 0.99 and len(a) < 80 and len(b) < 80:
        return 0.0
    ta, tb = a.split(), b.split()
    # Um nome é prefixo/subconjunto de tokens do outro (ex: "Pedro" vs "Pedro Guilherme", "Bremer" vs "Gleison Bremer")
    if set(ta).issubset(set(tb)) or set(tb).issubset(set(ta)):
        shortest = min(len(a), len(b))
        if shortest >= 4:
            return 0.92 if ta[0] == tb[0] or ta[-1] == tb[-1] else 0.86
    # Inicial + sobrenome idêntico (ex: "B. Fernandes" vs "Bruno Fernandes")
    if len(ta) >= 2 and len(tb) >= 2 and ta[-1] == tb[-1] and len(ta[-1]) >= 5 and ta[0][0] == tb[0][0]:
        sm = SequenceMatcher(None, a, b)
        if sm.quick_ratio() <= 0.84:
            return 0.84
        return max(0.84, sm.ratio())
    # Primeiro nome igual + algum sobrenome/inicial compatível
    if ta[0] == tb[0] and len(ta[0]) >= 4:
        sm = SequenceMatcher(None, a, b)
        if sm.quick_ratio() <= 0.78:
            return 0.78
        return max(0.78, sm.ratio())
    sm = SequenceMatcher(None, a, b)
    if min_threshold > 0.0 and (sm.real_quick_ratio() < min_threshold or sm.quick_ratio() < min_threshold):
        return 0.0
    return sm.ratio()


def nationality_compatibility(
    rec_primary: Optional[str],
    rec_nats: Set[str],
    cand_primary: Optional[str],
    cand_nats: Set[str],
    *,
    allow_naturalized: bool = False,
) -> Tuple[bool, float]:
    """Avalia compatibilidade de nacionalidade entre fontes.

    - Se um dos lados for nulo (`not rec_nats` ou `not cand_nats`): neutro `(True, 0.0)`.
    - Mesma nacionalidade principal: bônus `+12.0`.
    - Interseção com nacionalidade secundária: bônus `+6.0`.
    - Disjuntas: Hard Veto `(False, 0.0)`, exceto se `allow_naturalized=True` (data exata + clube + nome).
    """
    if not rec_nats or not cand_nats:
        return True, 0.0
    if rec_primary and cand_primary and rec_primary == cand_primary:
        return True, 12.0
    if rec_nats & cand_nats:
        return True, 6.0
    if allow_naturalized:
        return True, -10.0
    return False, 0.0


def can_allow_naturalized(
    rec_name: str,
    rec_birth: Optional[str],
    cand_birth,
    b_strong: bool,
    t_ok: bool,
    nsim: float,
) -> bool:
    """Autoriza mismatch de nacionalidade apenas para provável naturalização (mesmo clube e nome).

    Quando ambas as datas existem, exige `b_strong` + clube + `nsim >= 0.85`.
    Quando falta data em um dos lados, exige clube + nome composto quase idêntico (`>= 0.95` e >= 2 tokens).
    """
    has_both_dates = bool(_parse_iso_date(rec_birth) and _parse_iso_date(cand_birth))
    if has_both_dates:
        return bool(b_strong and t_ok and nsim >= 0.85)
    return bool(t_ok and nsim >= 0.95 and len(normalize(rec_name).split()) >= 2)


def _fbref_birth_tolerable(rec_birth: Optional[str], other_birth) -> bool:
    """O FBref ocasionalmente registra data de nascimento imprecisa (+-1 ano civil).
    Quando a data do registro veio apenas do FBref, tolera diferença de até 1 ano civil
    se nome único, clube, posição e nacionalidade coincidirem."""
    dt1, dt2 = _parse_iso_date(rec_birth), _parse_iso_date(other_birth)
    if not dt1 or not dt2:
        return True
    return abs(dt1.year - dt2.year) <= 1


def player_clubs_match(rec_team: Optional[str], cand_teams: Iterable[str]) -> bool:
    if not rec_team:
        return False
    return any(clubs_match(rec_team, ct) for ct in cand_teams if ct)


def _fbref_recent_teams_map(cursor: sqlite3.Cursor) -> Dict[int, List[str]]:
    """Calcula os clubes mais recentes no FBref usando ordenação cronológica real (`season_year`)."""
    best_yr: Dict[int, int] = {}
    best_pair: Dict[int, Tuple[int, int, str]] = {}
    teams_by_yr: Dict[Tuple[int, int], List[str]] = defaultdict(list)

    for tbl in ("fbref_outfield_stats", "fbref_keeper_stats"):
        try:
            rows = cursor.execute(
                f"SELECT player_id, id, season, squad FROM {tbl} WHERE COALESCE(is_national_team, 0) = 0"
            ).fetchall()
        except sqlite3.OperationalError:
            continue
        for pid, row_id, season, squad in rows:
            if not squad:
                continue
            yr = season_year(season)
            if yr > best_yr.get(pid, -1):
                best_yr[pid] = yr
            prev = best_pair.get(pid)
            if prev is None or (yr, row_id) > (prev[0], prev[1]):
                best_pair[pid] = (yr, row_id, squad)
            if squad not in teams_by_yr[(pid, yr)]:
                teams_by_yr[(pid, yr)].append(squad)

    out: Dict[int, List[str]] = {}
    for pid, yr in best_yr.items():
        latest = best_pair[pid][2]
        ordered = [latest] + [t for t in teams_by_yr[(pid, yr)] if t != latest]
        out[pid] = ordered
    return out


class _CandidateIndex:
    """Índice invertido leve (blocking) para evitar varredura O(N^2) mantendo 100% de recall."""

    def __init__(self, items, get_names, get_clubs, get_birth):
        self.items = items
        self.by_norm_name: Dict[str, List[int]] = defaultdict(list)
        self.by_name_tok: Dict[str, List[int]] = defaultdict(list)
        self.by_club_tok: Dict[str, List[int]] = defaultdict(list)
        self.by_birth_exact: Dict[Tuple[int, int, int], List[int]] = defaultdict(list)

        for idx, item in enumerate(items):
            for nm in get_names(item):
                nn = normalize(nm)
                if not nn:
                    continue
                self.by_norm_name[nn].append(idx)
                for tok in nn.split():
                    if len(tok) >= 4:
                        self.by_name_tok[tok].append(idx)
            for cl in get_clubs(item):
                cc = canonical_club(cl)
                if not cc:
                    continue
                for tok in cc.split():
                    if len(tok) >= 2:
                        self.by_club_tok[tok].append(idx)
                if len(cc) >= 4:
                    self.by_club_tok[f"__p:{cc[:4]}"].append(idx)
            dt_val = _parse_iso_date(get_birth(item))
            if dt_val is not None:
                self.by_birth_exact[(dt_val.year, dt_val.month, dt_val.day)].append(idx)

    def query(self, rec_name: str, rec_team: Optional[str], rec_birth: Optional[str]) -> Set[int]:
        hits: Set[int] = set()
        nn = normalize(rec_name)
        if nn:
            hits.update(self.by_norm_name.get(nn, ()))
            for tok in nn.split():
                if len(tok) >= 4:
                    hits.update(self.by_name_tok.get(tok, ()))
        cc = canonical_club(rec_team)
        if cc:
            for tok in cc.split():
                if len(tok) >= 2:
                    hits.update(self.by_club_tok.get(tok, ()))
            if len(cc) >= 4:
                hits.update(self.by_club_tok.get(f"__p:{cc[:4]}", ()))
        dt_val = _parse_iso_date(rec_birth)
        if dt_val is not None:
            hits.update(self.by_birth_exact.get((dt_val.year, dt_val.month, dt_val.day), ()))
            hits.update(self.by_birth_exact.get((dt_val.year, dt_val.day, dt_val.month), ()))
        return hits


def ensure_mapping_schema(cursor: sqlite3.Cursor):
    """Garante que player_mapping suporta sofascore_id como fonte primária (fbref_db_id opcional)."""
    cols = cursor.execute("PRAGMA table_info(player_mapping)").fetchall()
    col_names = [c[1] for c in cols]
    fbref_pk = any(c[1] == "fbref_db_id" and c[5] == 1 for c in cols)
    if "id" not in col_names or fbref_pk:
        cursor.execute("DROP TABLE IF EXISTS player_mapping")
        cursor.execute("""
            CREATE TABLE player_mapping (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sofascore_id INTEGER UNIQUE REFERENCES sofascore_players(id),
                fbref_db_id INTEGER UNIQUE REFERENCES fbref_players(id),
                transfermarkt_id INTEGER UNIQUE REFERENCES transfermarkt_players(id),
                whoscored_id INTEGER UNIQUE REFERENCES whoscored_players(id),
                merged_name VARCHAR
            )
        """)


def match_players(db_path: Optional[str] = None) -> Dict[str, int]:
    target_db = db_path or DB_PATH
    conn = sqlite3.connect(target_db)
    cursor = conn.cursor()
    ensure_mapping_schema(cursor)
    conn.commit()
    conn.close()

    if target_db == DB_PATH:
        init_db()  # Recria views apontando para o schema atualizado
    conn = sqlite3.connect(target_db)
    cursor = conn.cursor()
    cursor.execute("DELETE FROM player_mapping")

    print("[*] Carregando registros das 4 fontes (SofaScore como Fonte Primária)...")

    # 1. SofaScore (Fonte Primária)
    cursor.execute("""
        SELECT sp.id, sp.name,
               COALESCE(
                   (SELECT spp.position FROM sofascore_player_positions spp WHERE spp.player_id = sp.id ORDER BY spp.ordinal ASC LIMIT 1),
                   sp.position
               ) AS pos,
               sp.current_team, sp.nationality, sp.footed, sp.height, sp.weight
        FROM sofascore_players sp
    """)
    sofa_players = cursor.fetchall()

    # 2. FBref (clubes resolvidos em ordem cronológica real via season_year)
    cursor.execute("SELECT p.id, p.name, p.primary_position, p.birth_date, p.nationality FROM fbref_players p")
    fbref_raw = cursor.fetchall()
    fb_teams_map = _fbref_recent_teams_map(cursor)
    fbref_players = []
    for fb_id, fb_name, fb_pos, fb_birth, fb_nat in fbref_raw:
        c_nat = normalize_nationality(fb_nat)
        fbref_players.append((
            fb_id, fb_name, fb_pos, fb_birth,
            fb_teams_map.get(fb_id, []),
            c_nat,
            {c_nat} if c_nat else set(),
            normalize(fb_name),
        ))

    # 3. Transfermarkt
    cursor.execute(
        "SELECT id, name, position, current_club, birth_date, nationality, secondary_nationality FROM transfermarkt_players"
    )
    tm_players = []
    for tm_id, tm_name, tm_pos, tm_club, tm_birth, tm_nat, tm_sec_nat in cursor.fetchall():
        p_nat = normalize_nationality(tm_nat)
        s_nat = normalize_nationality(tm_sec_nat)
        nats = {n for n in (p_nat, s_nat) if n}
        tm_players.append((tm_id, tm_name, tm_pos, tm_club, tm_birth, p_nat, nats, normalize(tm_name)))

    # 4. WhoScored
    cursor.execute(
        "SELECT id, name, full_name, position, COALESCE(team_name, current_team), birth_date, nationality FROM whoscored_players"
    )
    ws_players = []
    for ws_id, ws_name, ws_full, ws_pos, ws_team, ws_birth, ws_nat in cursor.fetchall():
        c_nat = normalize_nationality(ws_nat)
        ws_players.append((
            ws_id, ws_name, ws_full, ws_pos, ws_team, ws_birth,
            c_nat,
            {c_nat} if c_nat else set(),
            normalize(ws_name),
            normalize(ws_full) if ws_full else "",
        ))

    # Espinha dorsal: todos os atletas do SofaScore
    records = {}
    for s_id, s_name, s_pos, s_team, s_nat, s_foot, s_h, s_w in sofa_players:
        p_nat = normalize_nationality(s_nat)
        records[s_id] = {
            "sofascore_id": s_id,
            "name": s_name,
            "norm_name": normalize(s_name),
            "pos": s_pos,
            "team": s_team,
            "birth_date": None,
            "birth_source": None,
            "primary_nat": p_nat,
            "nats": {p_nat} if p_nat else set(),
            "fbref_db_id": None,
            "transfermarkt_id": None,
            "whoscored_id": None,
            "demographics": (s_nat, s_foot, s_h, s_w),
        }

    # Contagem O(1) de homônimos nos 2 lados
    sofa_name_counts = Counter(rec["norm_name"] for rec in records.values() if rec["norm_name"])
    fb_name_counts = Counter(row[7] for row in fbref_players if row[7])
    tm_name_counts = Counter(row[7] for row in tm_players if row[7])
    ws_name_counts = Counter(row[8] for row in ws_players if row[8])

    # Índices invertidos para escala de ~6.500+ atletas
    fb_index = _CandidateIndex(
        fbref_players,
        get_names=lambda r: (r[1],),
        get_clubs=lambda r: r[4],
        get_birth=lambda r: r[3],
    )
    tm_index = _CandidateIndex(
        tm_players,
        get_names=lambda r: (r[1],),
        get_clubs=lambda r: (r[3],),
        get_birth=lambda r: r[4],
    )
    ws_index = _CandidateIndex(
        ws_players,
        get_names=lambda r: (r[1], r[2]),
        get_clubs=lambda r: (r[4],),
        get_birth=lambda r: r[5],
    )

    # -------------------------------------------------------------------------
    # ETAPA 1: SOFASCORE <-> FBREF (1-para-1 por maior score global)
    # -------------------------------------------------------------------------
    print("[*] Etapa 1: Vinculando FBref à base primária SofaScore...")
    used_sofa, used_fb = set(), set()
    fb_matches = 0

    # Fast-pass exato (score máximo teórico = 147.0): reduz em >80% o trabalho do loop fuzzy em escala
    for s_id, rec in records.items():
        nn = rec["norm_name"]
        if not nn or sofa_name_counts[nn] != 1 or fb_name_counts[nn] != 1 or not rec["primary_nat"]:
            continue
        for idx in fb_index.by_norm_name.get(nn, ()):
            fb_id, fb_name, fb_pos, fb_birth, fb_teams, fb_pri_nat, fb_nats, fb_norm = fbref_players[idx]
            if fb_id in used_fb or fb_pri_nat != rec["primary_nat"]:
                continue
            if not pos_compatible(rec["pos"], fb_pos):
                continue
            if player_clubs_match(rec["team"], fb_teams):
                used_sofa.add(s_id)
                used_fb.add(fb_id)
                records[s_id]["fbref_db_id"] = fb_id
                if fb_birth and fb_birth != "None":
                    records[s_id]["birth_date"] = fb_birth
                    records[s_id]["birth_source"] = "fbref"
                records[s_id]["nats"].add(fb_pri_nat)
                fb_matches += 1
                break

    pair_candidates = []
    for s_id, rec in records.items():
        if s_id in used_sofa:
            continue
        rec_nats = rec["nats"]
        rec_toks = len(rec["norm_name"].split())
        for idx in fb_index.query(rec["name"], rec["team"], rec["birth_date"]):
            fb_id, fb_name, fb_pos, fb_birth, fb_teams, fb_pri_nat, fb_nats, fb_norm = fbref_players[idx]
            if fb_id in used_fb or not pos_compatible(rec["pos"], fb_pos):
                continue
            t_ok = player_clubs_match(rec["team"], fb_teams)
            if not t_ok and rec["norm_name"] != fb_norm and len(rec["norm_name"]) < 80:
                continue
            disjoint_nat = bool(rec_nats and fb_nats and not (rec_nats & fb_nats))
            _, b_strong_fb = dates_compatible(rec["birth_date"], fb_birth)
            if disjoint_nat:
                has_both = bool(_parse_iso_date(rec["birth_date"]) and _parse_iso_date(fb_birth))
                if not t_ok:
                    continue
                if has_both and not b_strong_fb:
                    continue
                if not has_both and rec_toks < 2:
                    continue
                min_t = 0.85 if has_both else 0.95
            else:
                min_t = 0.74 if t_ok else 0.99
            nsim = names_similarity(rec["name"], fb_name, min_threshold=min_t)
            if nsim < 0.74:
                continue
            allow_nat = can_allow_naturalized(rec["name"], rec["birth_date"], fb_birth, b_strong_fb, t_ok, nsim)
            nat_ok, nat_bonus = nationality_compatibility(
                rec["primary_nat"], rec_nats, fb_pri_nat, fb_nats, allow_naturalized=allow_nat
            )
            if not nat_ok:
                continue
            score = nsim * 100.0 + (35.0 if t_ok else 0.0) + nat_bonus
            # Exige clube compatível quando o nome não é idêntico (evita homônimos)
            if t_ok or nsim >= 0.99:
                pair_candidates.append((score, s_id, fb_id, fb_birth, t_ok, fb_norm, fb_pri_nat))

    pair_candidates.sort(key=lambda x: x[0], reverse=True)
    for score, s_id, fb_id, fb_birth, t_ok, fb_norm, fb_pri_nat in pair_candidates:
        if s_id in used_sofa or fb_id in used_fb:
            continue
        # Se o clube não bateu, exige unicidade em AMBOS os lados para evitar colisões entre homônimos
        if not t_ok:
            norm_n = records[s_id]["norm_name"]
            if sofa_name_counts[norm_n] > 1 or fb_name_counts[fb_norm] > 1:
                continue
        used_sofa.add(s_id)
        used_fb.add(fb_id)
        records[s_id]["fbref_db_id"] = fb_id
        if fb_birth and fb_birth != "None":
            records[s_id]["birth_date"] = fb_birth
            records[s_id]["birth_source"] = "fbref"
        if fb_pri_nat:
            records[s_id]["nats"].add(fb_pri_nat)
        fb_matches += 1

    # -------------------------------------------------------------------------
    # ETAPA 2: VINCULAÇÃO COM TRANSFERMARKT (usa birth_date + clube + nome + nacionalidade)
    # -------------------------------------------------------------------------
    print("[*] Etapa 2: Vinculando Transfermarkt (Valuation & Data de Nascimento)...")
    used_sofa_tm, used_tm = set(), set()
    tm_matches = 0

    for s_id, rec in records.items():
        nn = rec["norm_name"]
        if not nn or sofa_name_counts[nn] != 1 or tm_name_counts[nn] != 1 or not rec["primary_nat"]:
            continue
        for idx in tm_index.by_norm_name.get(nn, ()):
            tm_id, tm_name, tm_pos, tm_club, tm_birth, tm_pri_nat, tm_nats, tm_norm = tm_players[idx]
            if tm_id in used_tm or tm_pri_nat != rec["primary_nat"]:
                continue
            if not pos_compatible(rec["pos"], tm_pos):
                continue
            if rec["birth_date"] and tm_birth:
                _, b_strong = dates_compatible(rec["birth_date"], tm_birth)
                if not b_strong and not (
                    rec.get("birth_source") == "fbref"
                    and _fbref_birth_tolerable(rec["birth_date"], tm_birth)
                ):
                    continue
            if clubs_match(rec["team"], tm_club):
                used_sofa_tm.add(s_id)
                used_tm.add(tm_id)
                records[s_id]["transfermarkt_id"] = tm_id
                if tm_birth and (not records[s_id]["birth_date"] or records[s_id].get("birth_source") == "fbref"):
                    records[s_id]["birth_date"] = tm_birth
                    records[s_id]["birth_source"] = "tm"
                if tm_nats:
                    records[s_id]["nats"].update(tm_nats)
                tm_matches += 1
                break

    tm_candidates = []
    for s_id, rec in records.items():
        if s_id in used_sofa_tm:
            continue
        rec_nats = rec["nats"]
        rec_toks = len(rec["norm_name"].split())
        for idx in tm_index.query(rec["name"], rec["team"], rec["birth_date"]):
            tm_id, tm_name, tm_pos, tm_club, tm_birth, tm_pri_nat, tm_nats, tm_norm = tm_players[idx]
            if tm_id in used_tm or not pos_compatible(rec["pos"], tm_pos):
                continue
            b_compat, b_strong = dates_compatible(rec["birth_date"], tm_birth)
            t_ok = clubs_match(rec["team"], tm_club)
            disjoint_nat = bool(rec_nats and tm_nats and not (rec_nats & tm_nats))
            if not b_compat:
                if (
                    rec.get("birth_source") == "fbref"
                    and t_ok
                    and not disjoint_nat
                    and sofa_name_counts[rec["norm_name"]] == 1
                    and tm_name_counts[tm_norm] == 1
                    and _fbref_birth_tolerable(rec["birth_date"], tm_birth)
                ):
                    b_compat = True
                    b_strong = False
                else:
                    continue
            if not b_strong and not t_ok and rec["norm_name"] != tm_norm and len(rec["norm_name"]) < 80:
                continue
            if disjoint_nat:
                has_both = bool(_parse_iso_date(rec["birth_date"]) and _parse_iso_date(tm_birth))
                if not t_ok:
                    continue
                if has_both and not b_strong:
                    continue
                if not has_both and rec_toks < 2:
                    continue
                min_t = 0.85 if has_both else 0.95
            elif b_strong and t_ok:
                min_t = 0.0
            elif b_strong:
                min_t = 0.60
            elif t_ok:
                min_t = 0.78
            else:
                min_t = 0.99
            nsim = names_similarity(rec["name"], tm_name, min_threshold=min_t)
            allow_nat = can_allow_naturalized(rec["name"], rec["birth_date"], tm_birth, b_strong, t_ok, nsim)
            nat_ok, nat_bonus = nationality_compatibility(
                rec["primary_nat"], rec_nats, tm_pri_nat, tm_nats, allow_naturalized=allow_nat
            )
            if not nat_ok:
                continue

            if b_strong and (nsim >= 0.60 or t_ok):
                score = 160.0 + nsim * 50.0 + (25.0 if t_ok else 0.0) + nat_bonus
                tm_candidates.append((score, s_id, tm_id, tm_birth, tm_pri_nat, tm_nats))
            elif t_ok and nsim >= 0.78:
                score = 100.0 + nsim * 50.0 + nat_bonus
                tm_candidates.append((score, s_id, tm_id, tm_birth, tm_pri_nat, tm_nats))
            elif nsim >= 0.99 and not (rec["birth_date"] and tm_birth):
                if sofa_name_counts[rec["norm_name"]] == 1 and tm_name_counts[tm_norm] == 1:
                    tm_candidates.append((95.0 + nat_bonus, s_id, tm_id, tm_birth, tm_pri_nat, tm_nats))

    tm_candidates.sort(key=lambda x: x[0], reverse=True)
    for score, s_id, tm_id, tm_birth, tm_pri_nat, tm_nats in tm_candidates:
        if s_id in used_sofa_tm or tm_id in used_tm:
            continue
        used_sofa_tm.add(s_id)
        used_tm.add(tm_id)
        records[s_id]["transfermarkt_id"] = tm_id
        if tm_birth and (not records[s_id]["birth_date"] or records[s_id].get("birth_source") == "fbref"):
            records[s_id]["birth_date"] = tm_birth
            records[s_id]["birth_source"] = "tm"
        # Enriquece o conjunto de nacionalidades com a 1ª e 2ª bandeira do Transfermarkt
        if tm_nats:
            records[s_id]["nats"].update(tm_nats)
            if not records[s_id]["primary_nat"] and tm_pri_nat:
                records[s_id]["primary_nat"] = tm_pri_nat
        tm_matches += 1

    # Segunda passagem FBref usando birth_date e dupla nacionalidade recém-descobertos via Transfermarkt!
    fb_pass2_candidates = []
    for s_id, rec in records.items():
        if rec["fbref_db_id"] is not None or not rec["birth_date"]:
            continue
        for idx in fb_index.query(rec["name"], rec["team"], rec["birth_date"]):
            fb_id, fb_name, fb_pos, fb_birth, fb_teams, fb_pri_nat, fb_nats, _ = fbref_players[idx]
            if fb_id in used_fb or not fb_birth:
                continue
            b_compat, b_strong = dates_compatible(rec["birth_date"], fb_birth)
            if not b_strong:
                continue
            if not pos_compatible(rec["pos"], fb_pos):
                continue
            nsim = names_similarity(rec["name"], fb_name)
            t_ok = player_clubs_match(rec["team"], fb_teams)
            if nsim < 0.55 and not t_ok:
                continue
            allow_nat = can_allow_naturalized(rec["name"], rec["birth_date"], fb_birth, b_strong, t_ok, nsim)
            nat_ok, nat_bonus = nationality_compatibility(
                rec["primary_nat"], rec["nats"], fb_pri_nat, fb_nats, allow_naturalized=allow_nat
            )
            if not nat_ok:
                continue
            score = 150.0 + nsim * 50.0 + (25.0 if t_ok else 0.0) + nat_bonus
            fb_pass2_candidates.append((score, s_id, fb_id))

    fb_pass2_candidates.sort(key=lambda x: x[0], reverse=True)
    for score, s_id, fb_id in fb_pass2_candidates:
        if records[s_id]["fbref_db_id"] is not None or fb_id in used_fb:
            continue
        used_fb.add(fb_id)
        records[s_id]["fbref_db_id"] = fb_id
        fb_matches += 1

    # -------------------------------------------------------------------------
    # ETAPA 3: VINCULAÇÃO COM WHOSCORED (usa birth_date + full_name + clube + nacionalidade)
    # -------------------------------------------------------------------------
    print("[*] Etapa 3: Vinculando WhoScored (Características & Histórico)...")
    used_sofa_ws, used_ws = set(), set()
    ws_matches = 0

    for s_id, rec in records.items():
        nn = rec["norm_name"]
        if not nn or sofa_name_counts[nn] != 1 or ws_name_counts[nn] != 1 or not rec["primary_nat"]:
            continue
        for idx in ws_index.by_norm_name.get(nn, ()):
            ws_id, ws_name, ws_full, ws_pos, ws_team, ws_birth, ws_pri_nat, ws_nats, ws_norm, ws_full_norm = ws_players[idx]
            if ws_id in used_ws or ws_pri_nat != rec["primary_nat"]:
                continue
            if not pos_compatible(rec["pos"], ws_pos):
                continue
            if rec["birth_date"] and ws_birth:
                _, b_strong = dates_compatible(rec["birth_date"], ws_birth)
                if not b_strong and not (
                    rec.get("birth_source") == "fbref"
                    and _fbref_birth_tolerable(rec["birth_date"], ws_birth)
                ):
                    continue
            if clubs_match(rec["team"], ws_team):
                used_sofa_ws.add(s_id)
                used_ws.add(ws_id)
                records[s_id]["whoscored_id"] = ws_id
                ws_matches += 1
                break

    ws_candidates = []
    for s_id, rec in records.items():
        if s_id in used_sofa_ws:
            continue
        rec_nats = rec["nats"]
        rec_toks = len(rec["norm_name"].split())
        for idx in ws_index.query(rec["name"], rec["team"], rec["birth_date"]):
            ws_id, ws_name, ws_full, ws_pos, ws_team, ws_birth, ws_pri_nat, ws_nats, ws_norm, ws_full_norm = ws_players[idx]
            if ws_id in used_ws or not pos_compatible(rec["pos"], ws_pos):
                continue
            b_compat, b_strong = dates_compatible(rec["birth_date"], ws_birth)
            t_ok = clubs_match(rec["team"], ws_team)
            disjoint_nat = bool(rec_nats and ws_nats and not (rec_nats & ws_nats))
            if not b_compat:
                if (
                    rec.get("birth_source") == "fbref"
                    and t_ok
                    and not disjoint_nat
                    and sofa_name_counts[rec["norm_name"]] == 1
                    and ws_name_counts[ws_norm] <= 1
                    and _fbref_birth_tolerable(rec["birth_date"], ws_birth)
                ):
                    b_compat = True
                    b_strong = False
                else:
                    continue
            if (
                not b_strong
                and not t_ok
                and rec["norm_name"] != ws_norm
                and rec["norm_name"] != ws_full_norm
                and len(rec["norm_name"]) < 80
            ):
                continue
            if disjoint_nat:
                has_both = bool(_parse_iso_date(rec["birth_date"]) and _parse_iso_date(ws_birth))
                if not t_ok:
                    continue
                if has_both and not b_strong:
                    continue
                if not has_both and rec_toks < 2:
                    continue
                min_t = 0.85 if has_both else 0.95
            elif b_strong and t_ok:
                min_t = 0.0
            elif b_strong:
                min_t = 0.55
            elif t_ok:
                min_t = 0.78
            else:
                min_t = 0.99
            nsim = names_similarity(rec["name"], ws_name, min_threshold=min_t)
            if ws_full:
                nsim = max(nsim, names_similarity(rec["name"], ws_full, min_threshold=min_t))
            allow_nat = can_allow_naturalized(rec["name"], rec["birth_date"], ws_birth, b_strong, t_ok, nsim)
            nat_ok, nat_bonus = nationality_compatibility(
                rec["primary_nat"], rec_nats, ws_pri_nat, ws_nats, allow_naturalized=allow_nat
            )
            if not nat_ok:
                continue

            if b_strong and (nsim >= 0.55 or t_ok):
                score = 160.0 + nsim * 50.0 + (25.0 if t_ok else 0.0) + nat_bonus
                ws_candidates.append((score, s_id, ws_id))
            elif t_ok and nsim >= 0.78:
                score = 100.0 + nsim * 50.0 + nat_bonus
                ws_candidates.append((score, s_id, ws_id))
            elif nsim >= 0.99 and not (rec["birth_date"] and ws_birth):
                if sofa_name_counts[rec["norm_name"]] == 1 and ws_name_counts[ws_norm] <= 1:
                    ws_candidates.append((95.0 + nat_bonus, s_id, ws_id))

    ws_candidates.sort(key=lambda x: x[0], reverse=True)
    for score, s_id, ws_id in ws_candidates:
        if s_id in used_sofa_ws or ws_id in used_ws:
            continue
        used_sofa_ws.add(s_id)
        used_ws.add(ws_id)
        records[s_id]["whoscored_id"] = ws_id
        ws_matches += 1

    # Persiste todos os atletas na player_mapping
    cleared_demographics = 0
    for s_id, rec in records.items():
        cursor.execute(
            """
            INSERT INTO player_mapping (sofascore_id, fbref_db_id, transfermarkt_id, whoscored_id, merged_name)
            VALUES (?, ?, ?, ?, ?)
            """,
            (rec["sofascore_id"], rec["fbref_db_id"], rec["transfermarkt_id"], rec["whoscored_id"], rec["name"]),
        )

        # Regra de fallback demográfico: SofaScore primário -> limpa redundância física/pé no FBref se SofaScore já tiver
        # (mantém fbref_players.nationality preservada para futuras reconciliações incrementais).
        if rec["fbref_db_id"] is not None:
            _s_nat, s_foot, s_h, s_w = rec["demographics"]
            updates = []
            if s_foot and str(s_foot).strip() and str(s_foot).lower() != "none":
                updates.append("footed = NULL")
            if s_h is not None:
                updates.append("height = NULL")
            if s_w is not None:
                updates.append("weight = NULL")
            if updates:
                cursor.execute(f"UPDATE fbref_players SET {', '.join(updates)} WHERE id = ?", (rec["fbref_db_id"],))
                cleared_demographics += 1

    conn.commit()
    conn.close()

    print(f"\n[+] Tabela 'player_mapping' (Camada Gold) atualizada com sucesso!")
    print(f"    -> {len(records)} atletas na base Gold (SofaScore Primária: 100%).")
    print(f"    -> {fb_matches}/{len(fbref_players)} atletas do FBref vinculados 1-para-1 ({fb_matches*100/max(len(fbref_players),1):.1f}%).")
    print(f"    -> {tm_matches}/{len(tm_players)} atletas do Transfermarkt vinculados 1-para-1 ({tm_matches*100/max(len(tm_players),1):.1f}%).")
    print(f"    -> {ws_matches}/{len(ws_players)} atletas do WhoScored vinculados 1-para-1 ({ws_matches*100/max(len(ws_players),1):.1f}%).")
    print(f"    -> Regra de governança demográfica aplicada em {cleared_demographics} registros do FBref.")

    return {
        "sofa_total": len(records),
        "fbref_matched": fb_matches,
        "tm_matched": tm_matches,
        "ws_matched": ws_matches,
    }


if __name__ == "__main__":
    match_players()
