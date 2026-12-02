import json
import os
import time
import sys
from bs4 import BeautifulSoup

# Permite importar o pacote core ao rodar o script a partir da raiz do projeto
sys.path.append(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from core.browser import new_chrome
from core.leagues import sofascore_leagues_config
from core.scrape_options import (
    ScrapeOptions,
    keep_player,
    load_json,
    parse_scrape_options,
    save_json,
    scope_satisfies,
)

DATA_DIR = "data/sofascore"
TEAMS_FILE = os.path.join(DATA_DIR, "sofascore_teams.json")
PLAYERS_FILE = os.path.join(DATA_DIR, "sofascore_players.json")
# team_id -> escopo de nacionalidade com que o elenco foi coletado ('BR' ou 'all')
SCOPES_FILE = os.path.join(DATA_DIR, "sofascore_players_scope.json")


def scrape_squads(options: ScrapeOptions = None):
    options = options or parse_scrape_options()

    if not os.path.exists(TEAMS_FILE):
        print(f"[!] Arquivo de times não encontrado em {TEAMS_FILE}. Rode o team_spider.py primeiro.")
        return

    with open(TEAMS_FILE, "r", encoding="utf-8") as f:
        leagues_data = json.load(f)

    selected_names = set(sofascore_leagues_config(options.leagues).keys())

    all_players = load_json(PLAYERS_FILE, {})
    if not isinstance(all_players, dict):
        all_players = {}
    scopes = load_json(SCOPES_FILE, {})
    if all_players:
        print(f"[*] Retomando checkpoint existente com {len(all_players)} clubes já processados.")

    if options.refresh:
        dropped = 0
        for league_name in selected_names:
            for team in leagues_data.get(league_name) or []:
                if str(team["id"]) in all_players:
                    all_players.pop(str(team["id"]), None)
                    scopes.pop(str(team["id"]), None)
                    dropped += 1
        print(f"[*] --refresh: {dropped} clubes das ligas selecionadas serão recoletados.")

    total_players_found = sum(len(v) for v in all_players.values())

    print(f"[*] Iniciando a extração de elencos via __NEXT_DATA__. {options.describe()}")
    driver = new_chrome()

    for league_name, teams in leagues_data.items():
        if league_name not in selected_names or not teams:
            continue

        print(f"\n--- Processando Liga: {league_name} ({len(teams)} times) ---")

        for team in teams:
            team_id = str(team["id"])
            team_name = team["name"]

            if team_id in all_players and scope_satisfies(scopes.get(team_id), options.nationality):
                print(f"    [>] {team_name} (ID: {team_id}): Já coletado ({len(all_players[team_id])} atletas).")
                continue

            url = f"https://www.sofascore.com/pt/football/team/team/{team_id}"

            try:
                driver.get(url)
                time.sleep(3)

                html_source = driver.page_source
                soup = BeautifulSoup(html_source, 'html.parser')
                script_tag = soup.find('script', id='__NEXT_DATA__')

                if script_tag:
                    data = json.loads(script_tag.string)
                    players_array = data.get('props', {}).get('pageProps', {}).get('players', {}).get('players', [])

                    team_roster = []
                    for p in players_array:
                        player_info = p.get('player', {})
                        p_id = player_info.get('id')
                        name = player_info.get('name')
                        pos = player_info.get('position')

                        # Sigla do país (ex.: 'BR', 'AR', 'ES')
                        country_obj = player_info.get('country') or {}
                        country = country_obj.get('alpha2')

                        # Filtro de nacionalidade: 'BR' (padrão) só salva brasileiros; 'all' salva todos
                        if p_id and name and keep_player(country, options):
                            team_roster.append({
                                "id": p_id,
                                "name": name,
                                "position": pos,
                                "team": team_name,
                                "league": league_name,
                                "nationality": country_obj.get("name") or ("Brazil" if country == 'BR' else None),
                                "nationality_code": country,
                                "preferredFoot": player_info.get("preferredFoot"),
                                "height": player_info.get("height"),
                            })

                    all_players[team_id] = team_roster
                    scopes[team_id] = options.nationality
                    total_players_found += len(team_roster)
                    print(f"    [+] {team_name} (ID: {team_id}): {len(team_roster)} atletas mapeados.")

                else:
                    print(f"    [!] {team_name}: Tag __NEXT_DATA__ não encontrada.")

            except Exception as e:
                print(f"    [!] {team_name}: Falha ao processar página. Erro: {e}")

        # Salva checkpoint ao fim de cada liga
        save_json(PLAYERS_FILE, all_players)
        save_json(SCOPES_FILE, scopes)

    driver.quit()

    save_json(PLAYERS_FILE, all_players)
    save_json(SCOPES_FILE, scopes)

    print(f"\n[+] Extração Finalizada! {total_players_found} atletas salvos em: {PLAYERS_FILE}")


if __name__ == "__main__":
    scrape_squads()
