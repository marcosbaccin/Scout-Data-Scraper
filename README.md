---
title: Scout Data Intelligence
emoji: ⚽
colorFrom: green
colorTo: blue
sdk: docker
app_port: 8000
---

# ⚽ Scout Data Scraper & Analytics Platform

Plataforma profissional de engenharia de dados e scouting esportivo para extração, unificação, modelagem analítica e visualização de jogadores brasileiros nas **11 principais ligas do futebol mundial**.

---

## 🏛️ Visão Geral da Arquitetura

O sistema opera com um pipeline de dados convergente em 4 fontes complementares de dados, sem duplicação ou redundância de métricas, elegendo o **SofaScore** como autoridade primária de métricas volumétricas:

```mermaid
flowchart TD
    subgraph Fontes_Scraping ["Camada de Extração (Scrapers)"]
        SS["🟢 SofaScore<br/>(Fonte Primária: Métricas volumétricas & físicas)"]
        FB["🔵 FBref<br/>(Exclusivas: PPM, On-Pitch Goals, Subs)"]
        TM["🔴 Transfermarkt<br/>(Exclusivas: Valor de Mercado & Nacionalidade)"]
        WS["🟠 WhoScored<br/>(Exclusivas: Pontos Fortes/Fracos, Estilos, Domínio Err., B. Enfiadas)"]
    end

    subgraph Camada_ETL ["Camada de Normalização & Carga (ETL)"]
        L_SS["load_sofascore.py"]
        L_FB["load_fbref.py / pipelines.cleaner"]
        L_TM["load_transfermarkt.py"]
        L_WS["load_whoscored.py"]
    end

    subgraph Banco_Dados ["Banco de Dados Unificado (scout.db)"]
        MAPPING["player_mapping<br/>(Entidade Unificadora de IDs)"]
        TABLES["Tabelas Fato e Dimensão<br/>(sofascore_*, fbref_*, transfermarkt_*, whoscored_*)"]
        VIEWS["Views Analíticas SQL<br/>(v_player_profiles, v_sofascore_stats_derived, etc.)"]
    end

    subgraph Servicos ["Consumo & Visualização"]
        API["FastAPI REST API<br/>(Endpoints de Scouting, Filtros & Radars)"]
        ENGINE["Analytics Engine<br/>(Cálculo P90 & Percentis por Posição)"]
        UI["Dashboard de Scouting<br/>(Busca, Radares & Tabelas Comparativas)"]
    end

    SS --> L_SS --> TABLES
    FB --> L_FB --> TABLES
    TM --> L_TM --> TABLES
    WS --> L_WS --> TABLES

    TABLES --> MAPPING
    TABLES --> VIEWS
    VIEWS --> ENGINE --> API --> UI
```

---

## 🎯 Escopo de Ligas Alvo (11 Ligas)

A coleta abrange exclusivamente atletas de **nacionalidade brasileira** pertencentes ao elenco principal de clubes participantes das seguintes ligas:

| Código | Liga | País | URL Transfermarkt |
| :--- | :--- | :--- | :--- |
| **ING** | Premier League | Inglaterra | [GB1](https://www.transfermarkt.com.br/premier-league/startseite/wettbewerb/GB1) |
| **ESP** | LaLiga | Espanha | [ES1](https://www.transfermarkt.com.br/laliga/startseite/wettbewerb/ES1) |
| **ITA** | Serie A | Itália | [IT1](https://www.transfermarkt.com.br/serie-a/startseite/wettbewerb/IT1) |
| **ALE** | Bundesliga | Alemanha | [L1](https://www.transfermarkt.com.br/bundesliga/startseite/wettbewerb/L1) |
| **FRA** | Ligue 1 | França | [FR1](https://www.transfermarkt.com.br/ligue-1/startseite/wettbewerb/FR1) |
| **BRA** | Brasileirão Série A | Brasil | [BRA1](https://www.transfermarkt.com.br/campeonato-brasileiro-serie-a/startseite/wettbewerb/BRA1) |
| **ARA** | Saudi Pro League | Arábia Saudita | [SA1](https://www.transfermarkt.com.br/saudi-professional-league/startseite/wettbewerb/SA1) |
| **HOL** | Eredivisie | Países Baixos | [NL1](https://www.transfermarkt.com.br/eredivisie/startseite/wettbewerb/NL1) |
| **POR** | Liga Portugal | Portugal | [PO1](https://www.transfermarkt.com.br/liga-portugal/startseite/wettbewerb/PO1) |
| **EUA** | Major League Soccer | Estados Unidos | [MLS1](https://www.transfermarkt.com.br/major-league-soccer/startseite/wettbewerb/MLS1) |
| **MEX** | Liga MX (Ape./Clau.) | México | [MEXA](https://www.transfermarkt.com.br/liga-mx-apertura/startseite/wettbewerb/MEXA) |

### Regras de Negócio e Governança de Dados
1. **Filtro Estrito de Nacionalidade**: Apenas atletas cuja nacionalidade primária (seleção elegível) seja o Brasil. Casos de dupla nacionalidade onde o atleta optou por outra seleção (ex: Matheus Nunes / Portugal no Manchester City) são descartados automaticamente na camada de ingestão.
2. **SofaScore como Fonte Primária**: Todas as estatísticas cumulativas e volumétricas por jogo (passes certos, finalizações, interceptações, desarmes, xG, xA) originam-se do SofaScore.
3. **Apenas Métricas Objetivas (sem Ratings)**: Notas subjetivas de plataformas (rating SofaScore / WhoScored) **não são expostas** na API nem no dashboard. O sistema trabalha com 141 estatísticas objetivas de desempenho, tática e físico, e o frontend não menciona as fontes de origem.
4. **Métricas Sem Sobreposição (Exclusividade)**:
   - **FBref**: Apenas dados não cobertos pelo Sofascore: PPM (*Points Per Match* quando o atleta esteve em campo), gols a favor/contra *on-pitch* (`onG`, `onGA`), substituições (`subs_in`, `subs_unused`) e métricas específicas de pênaltis para goleiros.
   - **Transfermarkt**: Valor de mercado monetário atual (`market_value_raw`), link do perfil e dados contratuais.
   - **WhoScored**: Características táticas qualitativas do time e do atleta (`strengths`, `weaknesses`, `style_of_play`), contagem de homem do jogo (`motm`), bolas enfiadas por jogo (`through_balls_per_game`), perdas de controle de bola (`dispossessed_per_game`) e toques mal-sucedidos (`unsuccessful_touches_per_game`).

---

## 📁 Estrutura do Projeto

```text
Scout-Data-Scraper/
│
├── api/                          # Camada de API RESTful
│   ├── main.py                   # FastAPI: endpoints de busca, dossiê, rankings, /health e dashboard
│   └── explorer.py               # Router /explorer/*: schema, bounds, search, ficha e exportação CSV
│
├── core/                         # Núcleo da arquitetura
│   ├── browser.py                # Wrapper com stealth anti-bot e headers
│   ├── database.py               # Configuração SQLAlchemy, engine e FKs SQLite
│   ├── explorer_catalog.py       # Catálogo único das 141 estatísticas (12 categorias, perfis prontos)
│   ├── models.py                 # Schemas ORM das 4 fontes e da player_mapping
│   ├── security.py               # Autenticação, rate limit, anti-força-bruta, headers e CORS
│   ├── seasons.py                # Normalização de temporadas e recortes
│   ├── settings.py               # Variáveis de ambiente e caminhos centrais
│   ├── sofascore_metrics.py      # Dicionário de normalização de métricas SofaScore
│   └── views.py                  # DDL de Views SQL consolidadas (Gold Layer)
│
├── frontend/                     # Dashboard estático servido pela própria API
│   ├── index.html
│   ├── css/style.css
│   └── js/                       # app.js (Raio-X, Radar, Rankings) e explorer.js (Explorador)
│
├── tests/                        # Testes automatizados (API, segurança, navegador e modo produção)
│
├── pipelines/                    # Pipelines ETL especializados
│   └── cleaner.py                # Processamento, desduplicação e carga do FBref
│
├── scrapers/                     # Motores de web scraping por fonte
│   ├── fbref/                    # Spiders FBref (ligas e páginas de jogadores)
│   ├── sofascore/                # Spiders SofaScore (clubes, elencos e estatísticas)
│   ├── transfermarkt/            # Spiders Transfermarkt (elencos e valores de mercado)
│   └── whoscored/                # Spiders WhoScored (clubes, características e detalhes)
│
├── scripts/                      # Utilitários de diagnóstico e validação
│   ├── inspect_fbref.py          # Dossiê de validação individual FBref
│   ├── inspect_sofascore.py      # Dossiê de validação individual SofaScore
│   └── test_gold.py              # Teste de junção e integridade multi-fontes
│
├── analytics_engine.py           # Motor estatístico P90 e percentis por posição
├── explorer_engine.py            # Motor do Explorador: agregação (total, p90, percentil) e filtros
├── load_fbref.py                 # Loader do FBref para o scout.db
├── load_sofascore.py             # Loader do SofaScore para o scout.db
├── load_transfermarkt.py         # Loader do Transfermarkt para o scout.db
├── load_whoscored.py             # Loader do WhoScored para o scout.db
├── match_ids.py                  # Algoritmo de resolução de identidades (Entity Matching)
├── main.py                       # Orquestrador geral do pipeline
├── requirements.txt              # Dependências completas (scraping + ETL + API)
├── requirements-api.txt          # Dependências enxutas de runtime (imagem Docker)
├── Dockerfile                    # Imagem de produção da API + dashboard
├── docker-compose.yml            # Execução em produção (banco somente leitura, porta em localhost)
├── .env.example                  # Template de configuração de variáveis
└── .gitignore                    # Regras de exclusão de dados e binários
```

---

## 🗄️ Esquema de Dados e Resolução de Entidades

A unificação dos registros em diferentes plataformas é centralizada na tabela `player_mapping`:

```sql
CREATE TABLE player_mapping (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    merged_name VARCHAR(150) NOT NULL,
    birth_date DATE,
    position VARCHAR(50),
    sofascore_id INTEGER REFERENCES sofascore_players(id),
    fbref_db_id INTEGER REFERENCES fbref_players(id),
    transfermarkt_id INTEGER REFERENCES transfermarkt_players(id),
    whoscored_id INTEGER REFERENCES whoscored_players(id),
    confidence_score FLOAT,
    match_method VARCHAR(50),
    created_at DATETIME
);
```

### 🧠 Padronização Posicional de Scouting (`core/scouting_roles.py`)
Para comparações estatísticas justas, as nomenclaturas de posições das 4 fontes são padronizadas em **7 Funções Táticas Principais** e **4 Macro-Categorias**:

| Função Tática (`scout_role`) | Macro-Categoria (`scout_category`) | Descrição e Exemplos Mapeados |
| :--- | :--- | :--- |
| **GK** | `GK` | Goleiro (*Goalkeeper, Guarda-redes*) |
| **CB** | `DEF` | Zagueiro Central (*Centre-Back, Líbero, D(C)*) |
| **FB** | `DEF` | Lateral / Ala Direito ou Esquerdo (*Full-Back, Wing-Back, LB, RB, D(D), D(E)*) |
| **DM** | `MID` | Volante / Meio-Campo Defensivo (*Defensive Midfielder, DM*) |
| **CM_AM** | `MID` | Meia Central / Ofensivo / Armador (*Central/Attacking Midfield, CM, AM, M(C)*) |
| **WNG** | `ATT` | Ponta / Extremo / Atacante de Lado (*Winger, M(D), M(E), A(D), A(E)*) |
| **ST** | `ATT` | Centroavante / Homem de Área (*Striker, Centre-Forward, PL, A(C)*) |

### 🏆 Camada Gold e Motor Analítico (`v_player_gold_analytics`)
A View analítica consolida:
1. **Perfil Unificado** (`v_player_profiles`): Dossiê cadastral, valor de mercado em euros (Transfermarkt), URLs de perfis e características qualitativas (WhoScored).
2. **Métricas Primárias (SofaScore)**: Minutos jogados, Gols, Assistências, xG, xA, Finalizações, Passes Chave, Dribles Certos %, Duelos Ganhos %, Desarmes e Interceptações.
3. **Métricas Exclusivas (FBref)**: Pontos por Partida (PPM), Saldo de Gols On-Pitch, Jogos Completos e Substituições.
4. **Métricas Exclusivas (WhoScored)**: Homem do Jogo (MOTM), Bolas Enfiadas por Jogo, Perda de Posse por Jogo e Domínios Errados por Jogo.
5. **Cálculo P90 e Percentis por Posição**: Percentis calculados comparando apenas atletas que compartilham o mesmo `scout_role` com filtro de minutos mínimos (ex: $\ge 450$ min).
6. **Similaridade de Atletas**: Motor vetorial de distância Euclidiana/Cosseno no espaço de percentis para encontrar os jogadores mais similares na base.

### Algoritmo Determinístico de Matching (`match_ids.py`)
1. **Passo 1 (Exato)**: Normalização semântica (remoção de acentos e casing) + Data de nascimento exata (`birth_date`).
2. **Passo 2 (Ano & Posição)**: Nome normalizado idêntico + Ano de nascimento idêntico + compatibilidade posicional.
3. **Passo 3 (Fuzzy Levenshtein)**: Similaridade de nome $\ge 0.88$ + Clube atual coincidente + Data de nascimento idêntica.

---

## 💡 Estratégia de Infraestrutura 100% Gratuita (Zero Gastos)

O projeto foi projetado para operar com **custo zero** de ponta a ponta:

1. **Scraping Anti-Bot Local**: Utiliza `seleniumbase` com modo Undetected Chromedriver (`uc=True`) diretamente no IP residencial do operador, contornando Cloudflare Turnstile e captchas sem a necessidade de proxys pagos.
2. **Armazenamento de Alta Performance**: Banco de dados SQLite embarcado com modo WAL (*Write-Ahead Logging*), oferecendo centenas de milhares de leituras por segundo sem custos de hosting de banco de dados.
3. **API e Servidor**: FastAPI de baixíssima latência executável localmente ou em *free tiers* (Render, Fly.io ou Vercel Serverless).
4. **Deploy de Frontend**: Compatível com Streamlit Community Cloud (gratuito via GitHub) ou SPA React hospedada na Vercel.

---

## 🚀 Instalação e Configuração

### Pré-requisitos
- Python 3.10 ou superior
- Google Chrome instalado no sistema

### 1. Clonar o Repositório
```bash
git clone https://github.com/SEU_USUARIO/Scout-Data-Scraper.git
cd Scout-Data-Scraper
```

### 2. Criar e Ativar o Ambiente Virtual
No Windows (PowerShell):
```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
```

### 3. Instalar Dependências
```bash
pip install -r requirements.txt
```

### 4. Configurar Variáveis de Ambiente
Copie o modelo de configuração:
```bash
copy .env.example .env
```

---

## ⚙️ Execução e Orquestração do Pipeline

O projeto dispõe do orquestrador central [main.py](file:///c:/Users/Marcos/Scout-Data-Scraper/main.py) com CLI interativa para controle completo do ciclo de vida dos dados:

### 1. Diagnóstico e Telemetria dos Dados
Exibe o volume de dados coletados e contagem de registros em cada tabela do SQLite:
```powershell
python main.py status
```

### 2. Backups Automáticos, Ligas e Padronização de Temporadas
Antes de qualquer operação destrutiva ou carga (`reset`, `load`, `match`, `run-all` e `normalize-seasons`), o orquestrador cria automaticamente um backup consistente via `sqlite3.backup()` em `backups/` (com retenção dos 15 mais recentes):
```powershell
python main.py backup --tag antes-da-atualizacao   # cria backup manual
python main.py backups                             # lista backups em backups/
python main.py restore scout_20261202_...db        # restaura backup (fazendo backup prévio)

python main.py leagues                             # lista os códigos canônicos das 11 ligas
python main.py normalize-seasons --dry-run         # audita formatos de temporada no scout.db
```

### 3. Higienização e Reset Geral (Do Zero)
Para realizar uma nova coleta limpa descartando dados legados e recriando o schema do banco (use `--scrapers-only` para manter `scout.db` intacto):
```powershell
python main.py reset --force
python main.py reset --scrapers-only --force
```

### 4. Coleta de Dados Particionada por Liga e Nacionalidade
Os comandos `scrape` e `run-all` aceitam:
- `--league <COD[,COD...]>`: coleta uma ou mais ligas (`ING`, `ESP`, `ITA`, `ALE`, `FRA`, `BRA`, `ARA`, `HOL`, `POR`, `EUA`, `MEX` ou `all`), mesclando os dados sem apagar ligas já coletadas.
- `--nationality BR|all`: `BR` (padrão, somente brasileiros) ou `all` (todas as nacionalidades).
- `--refresh`: descarta apenas os checkpoints das ligas selecionadas para recoletá-las na atualização mensal sem resetar o banco.

```powershell
# Coleta individual (ex.: apenas Premier League hoje, LaLiga amanhã)
python main.py scrape all --league ING --nationality all --refresh
python main.py scrape sofascore --league ESP,ITA --nationality BR

# Coleta global padrão (todas as 11 ligas, somente brasileiros)
python main.py scrape all
```

### 5. Carga no Banco de Dados (ETL)
Processa os dumps brutos e persiste (via upsert idempotente e incremental por liga) nas tabelas fato/dimensão:
```powershell
python main.py load all
python main.py load all --league ING
# ou individualmente: python main.py load sofascore / fbref / transfermarkt / whoscored
```

### 6. Resolução e Cruzamento de Identidades
Executa o algoritmo determinístico de matching para unificar os 4 IDs em `player_mapping` (com desempate por nacionalidade normalizada, dupla nacionalidade e indexação em bloco para escalar a milhares de atletas):
```powershell
python main.py match
```

### 7. Execução End-to-End Automática
Executa o fluxo completo (`Backup ➔ Scrape ➔ Carga ETL ➔ Matching ➔ Status final`):
```powershell
# Atualização mensal incremental de uma liga (sem --reset para preservar as demais ligas):
python main.py run-all --league ING --nationality all --refresh

# Coleta limpa do zero (todas as ligas):
python main.py run-all --reset --force
```

### 8. Inicialização da API RESTful e Dashboard Web
Inicia o servidor FastAPI e o Dashboard interativo de scouting:
```powershell
# Iniciar servidor e abrir automaticamente o Dashboard no navegador:
python main.py dashboard

# Ou iniciar apenas o backend da API:
python main.py api --port 8000
```
- **Dashboard Visual**: `http://localhost:8000/dashboard`
- **Documentação Swagger da API**: `http://localhost:8000/docs`

#### Endpoints Disponíveis na API:
- `GET /`: Status da API e total de atletas monitorados.
- `GET /health`: Liveness/readiness (público, sem dados sensíveis) para Docker e load balancers.
- `GET /dashboard`: Interface web completa de scouting esportivo.
- `GET /metadata`: Filtros dinâmicos (temporadas, ligas, clubes, funções táticas e macro-categorias).
- `GET /players`: Listagem paginada com busca por nome, papel tático, liga, clube e faixa de valor de mercado.
- `GET /players/{id}`: Dossiê cadastral detalhado com características qualitativas das 4 fontes.
- `GET /players/{id}/dossier`: Dossiê analítico com as 141 estatísticas, Radar P90 (8 eixos por função, customizáveis) e percentis dentro da posição.
- `GET /players/{id}/similar`: Atletas brasileiros mais similares na mesma função tática com score de proximidade (%).
- `GET /analytics/rankings`: Tabela de líderes por qualquer uma das 141 estatísticas (valor bruto e P90).
- `GET /analytics/compare`: Comparativo analítico lado a lado de múltiplos atletas.
- `GET|POST /explorer/*`: Explorador configurável (`schema`, `players`, `bounds`, `search`, `sheet`, `export`), com faixas mín–máx por estatística em modo total, por 90' ou percentil.

### 9. Testes Automatizados
```powershell
python tests/test_pipeline_foundation.py    # Backups automáticos, padronização de temporadas e ligas
python tests/test_stage2_scrape_options.py    # Parâmetros --league, --nationality, --refresh e parsers
python tests/test_stage3_etl_and_matching.py  # ETL incremental --league, matching multi-nacionalidade e escala 6.500+
python tests/test_explorer_e2e.py        # API e catálogo (141 estatísticas, sem ratings)
python tests/test_security.py            # Autenticação, rate limit, CORS e força bruta
python tests/test_browser_ui.py          # Dashboard completo no Chromium headless (requer playwright)
python tests/test_production_mode.py     # App real em APP_ENV=production, inclusive o dashboard com login
```

---

## 🔐 Segurança e Deploy em Produção

### Variáveis de ambiente de segurança
Todas documentadas em [.env.example](.env.example).

| Variável | Função |
| :--- | :--- |
| `APP_ENV` | `development` (padrão) ou `production`. |
| `API_KEY` | Chave para scripts e integrações: `X-API-Key: <chave>` ou `Authorization: Bearer <chave>`. |
| `BASIC_AUTH_USER` / `BASIC_AUTH_PASSWORD` | Login do dashboard: o navegador pergunta uma vez e reutiliza nas chamadas da página. |
| `ALLOW_PUBLIC` | `true` publica sem login (somente rate limit). Só vale sem credenciais definidas. |
| `ALLOWED_ORIGINS` | Origens do CORS, separadas por vírgula. Desnecessário se o dashboard é servido pela própria API. |
| `RATE_LIMIT_PER_MIN` | Requisições por minuto por IP (padrão 300; `0` desliga). |
| `DOCS_ENABLED` | Reativa `/docs`, `/redoc` e `/openapi.json` em produção. |
| `TRUST_PROXY` | `true` apenas atrás de proxy reverso confiável que sobrescreve `X-Forwarded-For`. |

Comportamento em `APP_ENV=production`:
- **Fail-closed:** a API **não inicia** sem credenciais (ou `ALLOW_PUBLIC=true`) e exige segredos com 16+ caracteres.
- `/docs`, `/redoc` e `/openapi.json` ficam desligados, e o CORS só libera o que estiver em `ALLOWED_ORIGINS`.
- Bloqueio temporário (HTTP 429) após 10 credenciais erradas em 1 minuto por IP. Requisições **sem** credenciais (desafio do navegador) não contam.
- Todas as respostas levam `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy` e `Permissions-Policy`. O HSTS é enviado quando o proxy informa HTTPS.
- Apenas `/health` é público.

Gere segredos fortes com:
```powershell
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

### Docker
A imagem contém só a API e o dashboard (sem Selenium/Playwright). O `scout.db` é montado como volume **somente leitura**, pois o scraping e o ETL rodam fora do contêiner.

```powershell
copy .env.example .env      # defina APP_ENV=production e as credenciais
docker compose up -d --build
docker compose ps           # STATUS deve ficar "healthy"
```

- O dashboard fica em `http://127.0.0.1:8000/dashboard`. A porta é ligada só ao localhost: para expor na internet, use um proxy reverso com HTTPS (Caddy, Nginx) ou um Cloudflare Tunnel, e defina `TRUST_PROXY=true`.
- O contêiner roda como usuário sem privilégios, com sistema de arquivos somente leitura e `cap_drop: ALL`.
- `WEB_CONCURRENCY=1` por padrão. O rate limit é por processo, então mais workers multiplicam o limite efetivo, e cada um carrega o dataset na memória.
- Para atualizar os dados: rode o pipeline (`scrape` ➔ `load` ➔ `match`) no host e reinicie o contêiner (`docker compose restart`).

> [!IMPORTANT]
> Os dados são obtidos por scraping de plataformas que restringem uso comercial e redistribuição em seus termos. Use em **ambiente interno**. Para publicar ao público, avalie dados licenciados ou abertos e faça revisão jurídica.

---

## 🗺️ Roadmap de Desenvolvimento

- [x] **Fase 1: Governança & Git**
  - [x] Hardening do `.gitignore` para proteção contra dumps brutos e SQLite binaries.
  - [x] Organização estrutural e saneamento dos scripts da raiz.
  - [x] Documentação técnica e arquitetural de referência.
  - [x] Commit inicial rastreável do repositório.
- [x] **Fase 2: Orquestrador End-to-End & Resets**
  - [x] CLI centralizada (`main.py`) com comandos de telemetria (`status`), higienização (`reset`), scraping modular, carga ETL e matching.
  - [x] Módulo dedicado de higienização de dados (`core/reset.py`) para recomeço do zero limpo e seguro.
  - [x] Isolamento de subprocessos com benchmarks de duração e tolerância a falhas.
- [x] **Fase 3: Camada de Modelagem Gold & Percentis**
  - [x] Padronização e normalização de funções táticas (`scout_role` e `scout_category` em `core/scouting_roles.py`).
  - [x] Views analíticas Gold (`v_player_gold_analytics` e `v_player_profiles`) unificando as 4 fontes no SQLite.
  - [x] Motor analítico (`analytics_engine.py`) com cálculo de P90, percentis relativos por papel tático e motor de similaridade de atletas.
- [x] **Fase 4: Expansão da API RESTful**
  - [x] API FastAPI 2.0 com endpoints para busca avançada, dossiê completo, radar de percentis e similaridade vetorial.
  - [x] Endpoints para rankings de líderes e comparação lado a lado de atletas.
- [x] **Fase 5: Dashboard de Scouting Interativo**
  - [x] Interface visual moderna (Dark Glassmorphism, paleta HSL curada, tipografia Outfit/Inter).
  - [x] Visualização de Gráfico de Radar tático P90 interativo com percentis relativos via Chart.js.
  - [x] Explorador de atletas com busca reativa debounced e filtros combinados de liga, clube, função e macro-categoria.
  - [x] Dossiê completo integrando características exclusivas (pontos fortes/fracos, estilo coletivo e valuation).
  - [x] Módulo de Atletas Similares com link dinâmico de navegação e score vetorial de proximidade (%).
  - [x] Tabela interativa de líderes e rankings por qualquer métrica de scouting (bruto e P90).
  - [x] Orquestração CLI integrada: `python main.py dashboard` para subida do servidor e abertura automática no navegador.



- [x] **Fase 6: Explorador Configurável & 141 Estatísticas Objetivas**
  - [x] Catálogo único com 141 estatísticas em 12 categorias, sem ratings e sem menção às fontes no frontend.
  - [x] Explorador com faixas mín–máx por estatística (total, por 90' e percentil), perfis prontos e exportação CSV.
  - [x] Raio-X & Radar e Rankings & Líderes cobrindo todas as estatísticas, com eixos de radar customizáveis.
- [x] **Fase 7: Segurança & Containerização**
  - [x] Autenticação (API key / Basic Auth), rate limit, anti-força-bruta, headers de segurança e CORS restrito.
  - [x] Modo `production` fail-closed, `/health` e documentação interativa desligada.
  - [x] Dockerfile enxuto, `docker-compose.yml` e suíte de testes de segurança e de modo produção.
- [ ] **Próximos passos (produção)**
  - [ ] Pipeline agendado de atualização dos dados (o CAPTCHA do Transfermarkt ainda exige operador).
  - [ ] CI (testes a cada push) e lockfile de dependências.
  - [ ] Proxy reverso com HTTPS e backup do `scout.db`.
