"""Testes da Etapa 2: parâmetros --league, --nationality e --refresh nos spiders e no orquestrador."""
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.leagues import ALL_LEAGUE_CODES
from core.nationalities import is_brazil, nationality_alpha2, nationality_pt, normalize_nationality
from core.scrape_options import (
    NAT_ALL,
    NAT_BR,
    ScrapeOptions,
    build_cli_args,
    keep_player,
    normalize_nationality_scope,
    parse_scrape_options,
    scope_satisfies,
)


def test_nationalities_normalization():
    assert normalize_nationality("Brasil") == "Brazil"
    assert normalize_nationality("BR") == "Brazil"
    assert normalize_nationality("BRA") == "Brazil"
    assert normalize_nationality("Brazil") == "Brazil"
    assert normalize_nationality("Inglaterra") == "England"
    assert normalize_nationality("ENG") == "England"
    assert normalize_nationality("Países Baixos") == "Netherlands"
    assert normalize_nationality("NED") == "Netherlands"
    assert normalize_nationality("Arábia Saudita") == "Saudi Arabia"
    assert normalize_nationality("KSA") == "Saudi Arabia"
    assert normalize_nationality("País Inventado") == "País Inventado"
    assert normalize_nationality(None) is None
    assert normalize_nationality("None") is None

    assert is_brazil("Brasil")
    assert is_brazil("BR")
    assert is_brazil("bra")
    assert not is_brazil("Argentina")

    assert nationality_pt("Brazil") == "Brasil"
    assert nationality_pt("AR") == "Argentina"
    assert nationality_alpha2("Brasil") == "BR"


def test_scrape_options_and_scopes():
    defaults = parse_scrape_options([])
    assert list(defaults.leagues) == ALL_LEAGUE_CODES
    assert defaults.nationality == NAT_BR
    assert defaults.br_only is True
    assert defaults.all_leagues is True
    assert defaults.refresh is False

    custom = parse_scrape_options(["--league", "ING, esp", "--nationality", "all", "--refresh"])
    assert custom.leagues == ("ING", "ESP")
    assert custom.nationality == NAT_ALL
    assert custom.br_only is False
    assert custom.all_leagues is False
    assert custom.refresh is True
    assert build_cli_args(custom) == ["--league", "ING,ESP", "--nationality", "all", "--refresh"]

    assert normalize_nationality_scope("brasil") == NAT_BR
    assert normalize_nationality_scope("todas") == NAT_ALL
    try:
        normalize_nationality_scope("ARG")
        raise AssertionError("Deveria rejeitar nacionalidade fora de BR/all")
    except ValueError:
        pass

    try:
        parse_scrape_options(["--league", "INVALIDA"])
        raise AssertionError("Deveria rejeitar liga desconhecida")
    except ValueError:
        pass

    assert scope_satisfies(None, NAT_BR) is True
    assert scope_satisfies(NAT_BR, NAT_BR) is True
    assert scope_satisfies(None, NAT_ALL) is False
    assert scope_satisfies(NAT_BR, NAT_ALL) is False
    assert scope_satisfies(NAT_ALL, NAT_BR) is True
    assert scope_satisfies(NAT_ALL, NAT_ALL) is True

    assert keep_player("Brasil", defaults) is True
    assert keep_player("Argentina", defaults) is False
    assert keep_player("Argentina", custom) is True


def test_sofascore_roster_matches():
    from scrapers.sofascore.stats_spider import roster_matches

    opt_br = ScrapeOptions(leagues=("ING",), nationality=NAT_BR)
    opt_all = ScrapeOptions(leagues=("ING",), nationality=NAT_ALL)
    selected = {"England"}

    p_br = {"id": 1, "league": "England", "nationality_code": "BR", "nationality": "Brazil"}
    p_ar = {"id": 2, "league": "England", "nationality_code": "AR", "nationality": "Argentina"}
    p_es = {"id": 3, "league": "Spain", "nationality_code": "BR", "nationality": "Brazil"}

    assert roster_matches(p_br, selected, opt_br) is True
    assert roster_matches(p_ar, selected, opt_br) is False
    assert roster_matches(p_es, selected, opt_br) is False
    assert roster_matches(p_ar, selected, opt_all) is True
    assert roster_matches(p_es, selected, opt_all) is False


def test_fbref_helpers_and_roster_parser():
    from scrapers.fbref import league_spider as fb_lg
    from scrapers.fbref import player_spider as fb_pl

    assert fb_lg.country_matches("eng ENG", ["ENG"]) is True
    assert fb_lg.country_matches("es ESP", ["ENG"]) is False

    existing = [
        {"country": "eng ENG", "team": "Old Arsenal", "url": "/old"},
        {"country": "es ESP", "team": "Real Madrid", "url": "/rm"},
    ]
    merged = fb_lg.merge_teams(
        existing,
        [{"country": "eng ENG", "team": "Arsenal", "url": "/new"}],
        ["ENG"],
    )
    assert [r["team"] for r in merged] == ["Real Madrid", "Arsenal"]

    selected = fb_pl.select_teams(merged, ["ENG"])
    assert len(selected) == 1 and selected[0]["team"] == "Arsenal"

    # Testa parser de elenco com HTML sintético (mockando safe_uc_open)
    sample_html = """
    <table class="stats_table">
      <tbody>
        <tr>
          <th data-stat="player"><a href="/en/players/aaa11111/Gabriel-Jesus">Gabriel Jesus</a></th>
          <td data-stat="nationality">br BRA</td>
        </tr>
        <tr>
          <th data-stat="player"><a href="/en/players/bbb22222/Bukayo-Saka">Bukayo Saka</a></th>
          <td data-stat="nationality">eng ENG</td>
        </tr>
      </tbody>
    </table>
    """
    orig_open = fb_pl.safe_uc_open
    try:
        fb_pl.safe_uc_open = lambda driver, url, reconnect_time=3.2: sample_html
        br_only, ok1 = fb_pl.extract_player_urls_from_team(None, "https://fbref.com/squads/x", nationality="BR")
        all_nat, ok2 = fb_pl.extract_player_urls_from_team(None, "https://fbref.com/squads/x", nationality="all")
    finally:
        fb_pl.safe_uc_open = orig_open

    assert ok1 is True and len(br_only) == 1 and br_only[0]["id"] == "aaa11111"
    assert ok2 is True and len(all_nat) == 2
    assert all_nat[1]["nationality_code"] == "ENG"

    # Testa load_ckpt legado (lista) e player_is_fresh com epoch
    with tempfile.TemporaryDirectory() as tmp:
        ckpt_path = os.path.join(tmp, "ckpt.json")
        with open(ckpt_path, "w", encoding="utf-8") as f:
            json.dump(["https://fbref.com/1"], f)
        orig_ckpt = fb_pl.TEAMS_CKPT_FILE
        try:
            fb_pl.TEAMS_CKPT_FILE = ckpt_path
            assert fb_pl.load_ckpt() == {"https://fbref.com/1": "BR"}
        finally:
            fb_pl.TEAMS_CKPT_FILE = orig_ckpt

        pdir = os.path.join(tmp, "player1")
        os.makedirs(pdir)
        info_path = os.path.join(pdir, "info.txt")
        with open(info_path, "w", encoding="utf-8") as f:
            f.write("Name: Test\n")
        assert fb_pl.player_is_fresh(pdir, None) is True
        future_epoch = os.path.getmtime(info_path) + 10.0
        assert fb_pl.player_is_fresh(pdir, future_epoch) is False


def test_transfermarkt_club_parser_nationality_rules():
    from scrapers.transfermarkt.players_spider import extract_players_from_club

    html = """
    <table class="items"><tbody>
      <tr class="odd">
        <td><div class="rn_nummer">7</div></td>
        <td><table class="inline-table">
          <tr><td><a href="/vinicius-junior/profil/spieler/371998">Vinícius Júnior</a></td></tr>
          <tr><td>Ponta Esquerda</td></tr>
        </table></td>
        <td class="zentriert">12/07/2000 (26)</td>
        <td class="zentriert">
          <img class="flaggenrahmen" title="Brasil" />
          <img class="flaggenrahmen" title="Espanha" />
        </td>
        <td class="rechts">€130,00 mi.</td>
      </tr>
      <tr class="even">
        <td><div class="rn_nummer">27</div></td>
        <td><table class="inline-table">
          <tr><td><a href="/matheus-nunes/profil/spieler/601883">Matheus Nunes</a></td></tr>
          <tr><td>Meia Central</td></tr>
        </table></td>
        <td class="zentriert">27/08/1998 (28)</td>
        <td class="zentriert">
          <img class="flaggenrahmen" title="Portugal" />
          <img class="flaggenrahmen" title="Brasil" />
        </td>
        <td class="rechts">€45,00 mi.</td>
      </tr>
      <tr class="odd">
        <td><div class="rn_nummer">9</div></td>
        <td><table class="inline-table">
          <tr><td><a href="/julian-alvarez/profil/spieler/576024">Julián Álvarez</a></td></tr>
          <tr><td>Centroavante</td></tr>
        </table></td>
        <td class="zentriert">31/01/2000 (26)</td>
        <td class="zentriert">
          <img class="flaggenrahmen" title="Argentina" />
        </td>
        <td class="rechts">€80,00 mi.</td>
      </tr>
    </tbody></table>
    """

    class _FakeFetcher:
        def fetch_page(self, _url):
            return html

    club = {"club_name": "Demo FC", "club_url": "https://tm/demo", "league_code": "ING", "league_name": "Premier League"}
    br_list, ok1 = extract_players_from_club(_FakeFetcher(), club, nationality="BR")
    assert ok1 is True
    assert [p["name"] for p in br_list] == ["Vinícius Júnior"]
    assert br_list[0]["secondary_nationality"] == "Espanha"

    all_list, ok2 = extract_players_from_club(_FakeFetcher(), club, nationality="all")
    assert ok2 is True
    assert [p["name"] for p in all_list] == ["Vinícius Júnior", "Matheus Nunes", "Julián Álvarez"]
    assert all_list[1]["nationality"] == "Portugal" and all_list[1]["secondary_nationality"] == "Brasil"
    assert all_list[2]["nationality"] == "Argentina" and all_list[2]["secondary_nationality"] is None


def test_whoscored_parser_and_safe_merge_export():
    from scrapers.whoscored import club_and_players_spider as ws_cp

    assert ws_cp.flag_code(["country", "flg-br"]) == "BR"
    assert ws_cp.flag_code(["ui-icon", "flg-eng"]) == "ENG"
    assert ws_cp.flag_code([]) is None

    html = """
    <table id="top-player-stats-summary-grid">
      <tbody>
        <tr>
          <td>
            <a class="player-link" href="/players/111/show/gabriel">
              <span class="ui-icon country flg-br"></span>
              <span class="iconize">1Gabriel</span>
            </a>
            <span class="player-meta-data">26,</span>
            <span class="player-meta-data">, D(C)</span>
          </td>
        </tr>
        <tr>
          <td>
            <a class="player-link" href="/players/222/show/saka">
              <span class="ui-icon country flg-eng"></span>
              <span class="iconize">7Bukayo Saka</span>
            </a>
            <span class="player-meta-data">25,</span>
            <span class="player-meta-data">, M(D)</span>
          </td>
        </tr>
      </tbody>
    </table>
    """
    soup = BeautifulSoup(html, "html.parser")
    team_info = {
        "whoscored_team_id": 13,
        "team_name": "Arsenal",
        "league_code": "ING",
        "league_name": "Inglaterra - Premier League",
        "team_url": "https://br.whoscored.com/teams/13/show/arsenal",
    }

    br_only = ws_cp.parse_players(soup, team_info, nationality="BR")
    assert len(br_only) == 1
    assert br_only[0]["whoscored_player_id"] == 111
    assert br_only[0]["nationality"] == "Brazil"

    all_p = ws_cp.parse_players(soup, team_info, nationality="all")
    assert len(all_p) == 2
    assert {p["nationality"] for p in all_p} == {"Brazil", "England"}

    # Testa que export_data não perde ligas existentes em teams_to_scrape.json e não falha por campos extras no CSV
    with tempfile.TemporaryDirectory() as tmp:
        orig_paths = (
            ws_cp.DATA_DIR,
            ws_cp.TEAMS_JSON_OUT,
            ws_cp.TEAMS_CSV_OUT,
            ws_cp.TEAMS_TO_SCRAPE_JSON,
            ws_cp.TEAMS_TO_SCRAPE_CSV,
            ws_cp.PLAYERS_JSON_OUT,
            ws_cp.PLAYERS_CSV_OUT,
        )
        try:
            ws_cp.DATA_DIR = tmp
            ws_cp.TEAMS_JSON_OUT = os.path.join(tmp, "teams_with_characteristics.json")
            ws_cp.TEAMS_CSV_OUT = os.path.join(tmp, "teams_with_characteristics.csv")
            ws_cp.TEAMS_TO_SCRAPE_JSON = os.path.join(tmp, "teams_to_scrape.json")
            ws_cp.TEAMS_TO_SCRAPE_CSV = os.path.join(tmp, "teams_to_scrape.csv")
            ws_cp.PLAYERS_JSON_OUT = os.path.join(tmp, "brazilian_players.json")
            ws_cp.PLAYERS_CSV_OUT = os.path.join(tmp, "brazilian_players.csv")

            with open(ws_cp.TEAMS_TO_SCRAPE_JSON, "w", encoding="utf-8") as f:
                json.dump([
                    {
                        "whoscored_team_id": 52,
                        "league_code": "ESP",
                        "league_name": "Espanha - LaLiga",
                        "team_name": "Real Madrid",
                        "team_url": "https://br.whoscored.com/teams/52/show/real-madrid",
                    },
                    {
                        "whoscored_team_id": 13,
                        "league_code": "ING",
                        "league_name": "Inglaterra - Premier League",
                        "team_name": "Arsenal",
                        "team_url": "https://br.whoscored.com/teams/13/show/arsenal",
                    },
                ], f)

            teams_batch = [{**team_info, "strengths": [{"name": "Ataque", "level": "Forte"}], "weaknesses": [], "style": []}]
            ws_cp.export_data(teams_batch, all_p)

            with open(ws_cp.TEAMS_TO_SCRAPE_JSON, "r", encoding="utf-8") as f:
                merged_teams = json.load(f)
            assert len(merged_teams) == 2
            by_id = {t["whoscored_team_id"]: t for t in merged_teams}
            assert 52 in by_id and by_id[52]["league_code"] == "ESP"
            assert by_id[13]["strengths"] == [{"name": "Ataque", "level": "Forte"}]
            assert os.path.isfile(ws_cp.PLAYERS_CSV_OUT)
        finally:
            (
                ws_cp.DATA_DIR,
                ws_cp.TEAMS_JSON_OUT,
                ws_cp.TEAMS_CSV_OUT,
                ws_cp.TEAMS_TO_SCRAPE_JSON,
                ws_cp.TEAMS_TO_SCRAPE_CSV,
                ws_cp.PLAYERS_JSON_OUT,
                ws_cp.PLAYERS_CSV_OUT,
            ) = orig_paths


def test_main_cli_scrape_flags():
    help_proc = subprocess.run(
        [sys.executable, str(ROOT / "main.py"), "scrape", "--help"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    assert help_proc.returncode == 0
    for flag in ("--league", "--nationality", "--refresh"):
        assert flag in help_proc.stdout, f"Flag {flag} ausente em `main.py scrape --help`"

    bad_proc = subprocess.run(
        [sys.executable, str(ROOT / "main.py"), "scrape", "sofascore", "--league", "LIGA_INEXISTENTE"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    assert bad_proc.returncode != 0
    assert "LIGA_INEXISTENTE" in (bad_proc.stdout + bad_proc.stderr)


if __name__ == "__main__":
    for fn in (
        test_nationalities_normalization,
        test_scrape_options_and_scopes,
        test_sofascore_roster_matches,
        test_fbref_helpers_and_roster_parser,
        test_transfermarkt_club_parser_nationality_rules,
        test_whoscored_parser_and_safe_merge_export,
        test_main_cli_scrape_flags,
    ):
        fn()
        print(f"  [OK] {fn.__name__}")
    print("\n>>> Todos os testes da Etapa 2 passaram! <<<")
