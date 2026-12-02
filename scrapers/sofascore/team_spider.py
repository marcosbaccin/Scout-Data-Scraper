import json
import os
import sys
import time
from bs4 import BeautifulSoup

# Permite importar o pacote core ao rodar o script a partir da raiz do projeto
sys.path.append(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from core.browser import new_chrome
from core.leagues import sofascore_leagues_config
from core.scrape_options import ScrapeOptions, load_json, parse_scrape_options

# Catálogo completo (fonte única: core/leagues.py). A seleção efetiva vem de --league.
LEAGUES_CONFIG = sofascore_leagues_config()

OUTPUT_DIR = "data/sofascore"
OUTPUT_FILE = os.path.join(OUTPUT_DIR, "sofascore_teams.json")


def scrape_leagues(options: ScrapeOptions = None):
    options = options or parse_scrape_options()
    selected = sofascore_leagues_config(options.leagues)
    os.makedirs(OUTPUT_DIR, exist_ok=True)

    # Mescla com o arquivo existente: coletar a liga Y amanhã não apaga a liga X de hoje.
    all_teams = load_json(OUTPUT_FILE, {})
    if not isinstance(all_teams, dict):
        all_teams = {}

    print(f"[*] Mapeando clubes no SofaScore via Chrome. {options.describe()}")

    # Rodamos sem modo headless (oculto) para garantir aprovação no Cloudflare.
    driver = new_chrome()

    for league_name, ids in selected.items():
        print(f"\n    -> Mapeando: {league_name}")
        t_id = ids["t_id"]
        s_id = ids["s_id"]

        url = f"https://www.sofascore.com/api/v1/unique-tournament/{t_id}/season/{s_id}/standings/total"

        try:
            driver.get(url)
            time.sleep(3)  # Aguarda o desafio anti-bot passar e o JSON carregar

            soup = BeautifulSoup(driver.page_source, 'html.parser')
            # O navegador injeta o JSON puro dentro de uma tag <pre>
            pre_tag = soup.find('pre')

            if pre_tag:
                data = json.loads(pre_tag.text)
                league_teams = []

                for standing in data.get("standings", []):
                    for row in standing.get("rows", []):
                        team = row.get("team", {})
                        team_name = team.get("name")
                        team_id = team.get("id")

                        if team_id and team_name:
                            league_teams.append({"id": team_id, "name": team_name})

                # Remove duplicatas
                unique_teams = {t['id']: t for t in league_teams}.values()
                all_teams[league_name] = list(unique_teams)

                print(f"       [+] {len(unique_teams)} clubes capturados.")
            else:
                if "Not Found" in driver.page_source or "error" in driver.page_source.lower():
                    print("       [!] Erro na API: s_id incorreto para esta liga.")
                else:
                    print("       [!] Erro: Tag <pre> com JSON não encontrada. Bloqueio ativo.")

        except Exception as e:
            print(f"       [!] Falha de conexão/processamento: {e}")

    driver.quit()

    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        json.dump(all_teams, f, ensure_ascii=False, indent=4)

    print(f"\n[+] Extração concluída! Matriz de IDs salva em: {OUTPUT_FILE}")


if __name__ == "__main__":
    scrape_leagues()
