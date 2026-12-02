"""
Normalização de nacionalidades entre as 4 fontes.

Cada fonte grafa o país de um jeito:
- SofaScore   : nome em inglês + `alpha2`   ('Brazil', 'BR')
- FBref       : nome em inglês no perfil + código FIFA na tabela do elenco ('Brazil', 'BRA')
- Transfermarkt / WhoScored : nome em português ('Brasil')

`normalize_nationality()` converte qualquer variação conhecida para o nome canônico em inglês.
Rótulos desconhecidos são devolvidos sem alteração (nunca se perde informação).
"""
from __future__ import annotations

import unicodedata
from typing import Any, Dict, List, Optional, Tuple

# (nome canônico EN, alpha2, código FIFA/FBref, nome PT, aliases extras)
_COUNTRIES = [
    ("Brazil", "BR", "BRA", "Brasil", ()),
    ("Argentina", "AR", "ARG", "Argentina", ()),
    ("Uruguay", "UY", "URU", "Uruguai", ()),
    ("Paraguay", "PY", "PAR", "Paraguai", ()),
    ("Chile", "CL", "CHI", "Chile", ()),
    ("Colombia", "CO", "COL", "Colômbia", ()),
    ("Peru", "PE", "PER", "Peru", ()),
    ("Ecuador", "EC", "ECU", "Equador", ()),
    ("Venezuela", "VE", "VEN", "Venezuela", ()),
    ("Bolivia", "BO", "BOL", "Bolívia", ()),
    ("Mexico", "MX", "MEX", "México", ()),
    ("United States", "US", "USA", "Estados Unidos", ("USA", "EUA", "United States of America")),
    ("Canada", "CA", "CAN", "Canadá", ()),
    ("Costa Rica", "CR", "CRC", "Costa Rica", ()),
    ("Panama", "PA", "PAN", "Panamá", ()),
    ("Honduras", "HN", "HON", "Honduras", ()),
    ("Jamaica", "JM", "JAM", "Jamaica", ()),
    ("Haiti", "HT", "HAI", "Haiti", ()),
    ("England", "EN", "ENG", "Inglaterra", ("GB-ENG",)),
    ("Scotland", "SC", "SCO", "Escócia", ("GB-SCT",)),
    ("Wales", "WA", "WAL", "País de Gales", ("Gales", "GB-WLS")),
    ("Northern Ireland", "XI", "NIR", "Irlanda do Norte", ("GB-NIR",)),
    ("Republic of Ireland", "IE", "IRL", "Irlanda", ("Ireland",)),
    ("Spain", "ES", "ESP", "Espanha", ()),
    ("Portugal", "PT", "POR", "Portugal", ()),
    ("France", "FR", "FRA", "França", ()),
    ("Germany", "DE", "GER", "Alemanha", ()),
    ("Italy", "IT", "ITA", "Itália", ()),
    ("Netherlands", "NL", "NED", "Países Baixos", ("Holland", "Holanda")),
    ("Belgium", "BE", "BEL", "Bélgica", ()),
    ("Switzerland", "CH", "SUI", "Suíça", ()),
    ("Austria", "AT", "AUT", "Áustria", ()),
    ("Denmark", "DK", "DEN", "Dinamarca", ()),
    ("Sweden", "SE", "SWE", "Suécia", ()),
    ("Norway", "NO", "NOR", "Noruega", ()),
    ("Finland", "FI", "FIN", "Finlândia", ()),
    ("Iceland", "IS", "ISL", "Islândia", ()),
    ("Poland", "PL", "POL", "Polônia", ()),
    ("Czech Republic", "CZ", "CZE", "República Tcheca", ("Czechia", "Chéquia", "Tchequia", "República Checa")),
    ("Slovakia", "SK", "SVK", "Eslováquia", ()),
    ("Hungary", "HU", "HUN", "Hungria", ()),
    ("Romania", "RO", "ROU", "Romênia", ("ROM",)),
    ("Bulgaria", "BG", "BUL", "Bulgária", ()),
    ("Serbia", "RS", "SRB", "Sérvia", ()),
    ("Croatia", "HR", "CRO", "Croácia", ()),
    ("Slovenia", "SI", "SVN", "Eslovênia", ()),
    ("Bosnia and Herzegovina", "BA", "BIH", "Bósnia e Herzegovina", ("Bosnia-Herzegovina", "Bósnia-Herzegovina")),
    ("North Macedonia", "MK", "MKD", "Macedônia do Norte", ("Macedonia",)),
    ("Albania", "AL", "ALB", "Albânia", ()),
    ("Kosovo", "XK", "KVX", "Kosovo", ()),
    ("Montenegro", "ME", "MNE", "Montenegro", ()),
    ("Greece", "GR", "GRE", "Grécia", ()),
    ("Turkey", "TR", "TUR", "Turquia", ("Türkiye", "Turkiye")),
    ("Ukraine", "UA", "UKR", "Ucrânia", ()),
    ("Russia", "RU", "RUS", "Rússia", ()),
    ("Georgia", "GE", "GEO", "Geórgia", ()),
    ("Israel", "IL", "ISR", "Israel", ()),
    ("Morocco", "MA", "MAR", "Marrocos", ()),
    ("Algeria", "DZ", "ALG", "Argélia", ()),
    ("Tunisia", "TN", "TUN", "Tunísia", ()),
    ("Egypt", "EG", "EGY", "Egito", ()),
    ("Senegal", "SN", "SEN", "Senegal", ()),
    ("Nigeria", "NG", "NGA", "Nigéria", ()),
    ("Ghana", "GH", "GHA", "Gana", ()),
    ("Ivory Coast", "CI", "CIV", "Costa do Marfim", ("Côte d'Ivoire", "Cote d'Ivoire")),
    ("Cameroon", "CM", "CMR", "Camarões", ()),
    ("Mali", "ML", "MLI", "Mali", ()),
    ("Guinea", "GN", "GUI", "Guiné", ()),
    ("Gabon", "GA", "GAB", "Gabão", ()),
    ("DR Congo", "CD", "COD", "RD Congo", ("Congo DR", "DR Congo", "Democratic Republic of the Congo")),
    ("South Africa", "ZA", "RSA", "África do Sul", ()),
    ("Angola", "AO", "ANG", "Angola", ()),
    ("Cape Verde", "CV", "CPV", "Cabo Verde", ("Cabo Verde",)),
    ("Guinea-Bissau", "GW", "GNB", "Guiné-Bissau", ()),
    ("Mozambique", "MZ", "MOZ", "Moçambique", ()),
    ("Japan", "JP", "JPN", "Japão", ()),
    ("South Korea", "KR", "KOR", "Coreia do Sul", ("Korea Republic", "Korea, South")),
    ("China", "CN", "CHN", "China", ("China PR",)),
    ("Australia", "AU", "AUS", "Austrália", ()),
    ("New Zealand", "NZ", "NZL", "Nova Zelândia", ()),
    ("Saudi Arabia", "SA", "KSA", "Arábia Saudita", ()),
    ("Iran", "IR", "IRN", "Irã", ()),
    ("Iraq", "IQ", "IRQ", "Iraque", ()),
    ("Qatar", "QA", "QAT", "Catar", ()),
    ("United Arab Emirates", "AE", "UAE", "Emirados Árabes Unidos", ("UAE",)),
    ("Uzbekistan", "UZ", "UZB", "Uzbequistão", ()),
    # Leste Europeu, Cáucaso e Bálticos
    ("Lithuania", "LT", "LTU", "Lituânia", ("Lituania", "Polônia/Lituânia")),
    ("Latvia", "LV", "LVA", "Letônia", ("Letonia",)),
    ("Estonia", "EE", "EST", "Estônia", ("Estonia",)),
    ("Armenia", "AM", "ARM", "Armênia", ()),
    ("Azerbaijan", "AZ", "AZE", "Azerbaijão", ()),
    ("Belarus", "BY", "BLR", "Bielorrússia", ()),
    ("Moldova", "MD", "MDA", "Moldávia", ()),
    ("Cyprus", "CY", "CYP", "Chipre", ()),
    ("Luxembourg", "LU", "LUX", "Luxemburgo", ()),
    ("Kazakhstan", "KZ", "KAZ", "Cazaquistão", ()),
    ("Malta", "MT", "MLT", "Malta", ()),
    # África adicional
    ("Burkina Faso", "BF", "BFA", "Burkina Faso", ("Burquina Faso",)),
    ("Congo", "CG", "CGO", "Congo", ("Republic of the Congo", "Congo-Brazzaville")),
    ("Equatorial Guinea", "GQ", "EQG", "Guiné Equatorial", ()),
    ("Gambia", "GM", "GAM", "Gâmbia", ("The Gambia",)),
    ("Togo", "TG", "TOG", "Togo", ()),
    ("Benin", "BJ", "BEN", "Benim", ("Benin",)),
    ("Zambia", "ZM", "ZAM", "Zâmbia", ()),
    ("Zimbabwe", "ZW", "ZIM", "Zimbábue", ()),
    ("Comoros", "KM", "COM", "Comores", ()),
    ("Sierra Leone", "SL", "SLE", "Serra Leoa", ()),
    ("Liberia", "LR", "LBR", "Libéria", ()),
    ("Central African Republic", "CF", "CTA", "República Centro-Africana", ()),
    ("Mauritania", "MR", "MTN", "Mauritânia", ()),
    ("Madagascar", "MG", "MAD", "Madagascar", ("Madagáscar",)),
    ("Burundi", "BI", "BDI", "Burundi", ()),
    ("Kenya", "KE", "KEN", "Quênia", ("Quénia",)),
    ("Tanzania", "TZ", "TAN", "Tanzânia", ()),
    ("Uganda", "UG", "UGA", "Uganda", ()),
    ("Libya", "LY", "LBY", "Líbia", ()),
    # CONCACAF, Caribe e América do Sul adicional
    ("Trinidad and Tobago", "TT", "TRI", "Trinidad e Tobago", ("Trinidad & Tobago",)),
    ("Curacao", "CW", "CUW", "Curaçao", ("Curaçao",)),
    ("Suriname", "SR", "SUR", "Suriname", ()),
    ("El Salvador", "SV", "SLV", "El Salvador", ()),
    ("Guatemala", "GT", "GUA", "Guatemala", ()),
    ("Dominican Republic", "DO", "DOM", "República Dominicana", ()),
    ("Cuba", "CU", "CUB", "Cuba", ()),
    ("Martinique", "MQ", "MTQ", "Martinica", ()),
    ("Guadeloupe", "GP", "GLP", "Guadalupe", ()),
    ("French Guiana", "GF", "GUF", "Guiana Francesa", ()),
    # Ásia e Oriente Médio adicional
    ("Jordan", "JO", "JOR", "Jordânia", ()),
    ("Syria", "SY", "SYR", "Síria", ()),
    ("Lebanon", "LB", "LBN", "Líbano", ()),
    ("Palestine", "PS", "PLE", "Palestina", ()),
    ("Bahrain", "BH", "BHR", "Bahrein", ("Barém",)),
    ("Oman", "OM", "OMA", "Omã", ()),
    ("Kuwait", "KW", "KUW", "Kuwait", ()),
    ("Indonesia", "ID", "IDN", "Indonésia", ()),
    ("Thailand", "TH", "THA", "Tailândia", ()),
    ("North Korea", "KP", "PRK", "Coreia do Norte", ("Korea DPR",)),
]


def _fold(value: Any) -> str:
    text = unicodedata.normalize("NFKD", str(value or "").strip())
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return " ".join(text.casefold().replace("-", " ").split())


_LOOKUP: Dict[str, str] = {}
_PT_NAMES: Dict[str, str] = {}
_ALPHA2: Dict[str, str] = {}
_VARIANTS: Dict[str, Tuple[str, ...]] = {}
for _en, _a2, _fifa, _pt, _extra in _COUNTRIES:
    _seen_var: List[str] = []
    for _key in (_en, _pt, _a2, _fifa, *_extra):
        _LOOKUP.setdefault(_fold(_key), _en)
        if _key and _key not in _seen_var:
            _seen_var.append(_key)
    _PT_NAMES[_en] = _pt
    _ALPHA2[_en] = _a2
    _VARIANTS[_en] = tuple(_seen_var)


def normalize_nationality(value: Any) -> Optional[str]:
    """Nome canônico em inglês para nome/código conhecido; devolve o texto original se desconhecido."""
    raw = str(value or "").strip()
    if not raw or raw.lower() in ("none", "nan", "null"):
        return None
    return _LOOKUP.get(_fold(raw), raw)


def nationality_alpha2(value: Any) -> Optional[str]:
    canonical = normalize_nationality(value)
    return _ALPHA2.get(canonical) if canonical else None


def nationality_pt(value: Any) -> Optional[str]:
    canonical = normalize_nationality(value)
    if not canonical:
        return None
    return _PT_NAMES.get(canonical, canonical)


def nationality_variants(value: Any) -> List[str]:
    """Todas as grafias conhecidas (EN, PT, alpha2, FIFA, aliases) da nacionalidade informada."""
    canonical = normalize_nationality(value)
    if not canonical:
        return []
    variants = list(_VARIANTS.get(canonical, (canonical,)))
    raw = str(value).strip()
    if raw and raw not in variants:
        variants.append(raw)
    return variants


def is_brazil(value: Any) -> bool:
    """True para 'Brazil', 'Brasil', 'BR', 'BRA' (qualquer grafia conhecida)."""
    return normalize_nationality(value) == "Brazil"
