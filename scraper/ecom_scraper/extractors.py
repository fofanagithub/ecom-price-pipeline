"""Extraction résiliente : sélecteurs avec fallback + parsing des prix.

L'idée clé pour survivre aux changements de structure HTML :
  1. on essaie une liste ordonnée de sélecteurs CSS/XPath ;
  2. on enregistre lequel a fonctionné (index 0 = nominal) ;
  3. si on passe sur un fallback, ou si rien ne matche, on incrémente
     un compteur dans les stats Scrapy -> le monitoring déclenche une alerte.
"""
from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

SELECTORS_FILE = Path(__file__).with_name("selectors.yaml")

CURRENCY_SYMBOLS = {
    "£": "GBP",
    "$": "USD",
    "€": "EUR",
    "MAD": "MAD",
    "DH": "MAD",
    "DHS": "MAD",
}


@lru_cache(maxsize=1)
def load_site_configs(path: str | None = None) -> dict[str, dict[str, Any]]:
    with open(path or SELECTORS_FILE, encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def site_config(site: str) -> dict[str, Any]:
    configs = load_site_configs()
    if site not in configs:
        raise KeyError(f"Site '{site}' absent de selectors.yaml ({list(configs)})")
    return configs[site]


@dataclass
class ExtractionResult:
    data: dict[str, Any] = field(default_factory=dict)
    fallbacks: list[str] = field(default_factory=list)  # champs extraits via un fallback
    missing: list[str] = field(default_factory=list)  # champs introuvables


def _clean(value: str | None) -> str | None:
    if value is None:
        return None
    value = " ".join(value.split())
    return value or None


def extract_first(selector, candidates: Iterable[str]) -> tuple[str | None, int | None]:
    """Retourne (valeur, index du sélecteur utilisé) ou (None, None)."""
    for idx, css in enumerate(candidates):
        if css.startswith("count:"):
            # Nombre de nœuds (ex. icônes étoiles) ; 0 = introuvable, pour que l'absence reste détectée.
            count = len(selector.css(css[len("count:"):]))
            if count:
                return str(count), idx
            continue
        if css.startswith("xpath:"):
            values = selector.xpath(css[len("xpath:"):]).getall()
        else:
            values = selector.css(css).getall()
        for raw in values:
            cleaned = _clean(raw)
            if cleaned:
                return cleaned, idx
    return None, None


def extract_fields(selector, fields_cfg: dict[str, list[str]]) -> ExtractionResult:
    result = ExtractionResult()
    for name, candidates in fields_cfg.items():
        value, idx = extract_first(selector, candidates)
        result.data[name] = value
        if value is None:
            result.missing.append(name)
        elif idx and idx > 0:
            result.fallbacks.append(name)
    return result


def select_items(response, candidates: Iterable[str]):
    """Renvoie (liste de nœuds produit, index du sélecteur utilisé)."""
    for idx, css in enumerate(candidates):
        nodes = response.css(css)
        if nodes:
            return nodes, idx
    return [], None


_NUM_RE = re.compile(r"[-+]?\d[\d\s.,  ]*")


def parse_price(raw: str | None, default_currency: str | None = None) -> tuple[Decimal | None, str | None]:
    """Parse '£51.77', '1 299,00 €', '$1,099.99', '249 DH' -> (Decimal, devise ISO)."""
    if not raw:
        return None, default_currency
    text = raw.strip()

    currency = default_currency
    upper = text.upper()
    for symbol, iso in CURRENCY_SYMBOLS.items():
        if symbol in upper:
            currency = iso
            break

    match = _NUM_RE.search(text)
    if not match:
        return None, currency
    number = re.sub(r"[\s  ]", "", match.group(0))

    # Détection du séparateur décimal : le dernier de '.' ou ',' suivi de 1-2 chiffres.
    if "," in number and "." in number:
        if number.rfind(",") > number.rfind("."):
            number = number.replace(".", "").replace(",", ".")
        else:
            number = number.replace(",", "")
    elif "," in number:
        head, _, tail = number.rpartition(",")
        number = f"{head.replace(',', '')}.{tail}" if len(tail) in (1, 2) else number.replace(",", "")
    elif number.count(".") > 1:
        head, _, tail = number.rpartition(".")
        number = f"{head.replace('.', '')}.{tail}"

    try:
        return Decimal(number), currency
    except InvalidOperation:
        return None, currency


_RATING_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5}


def parse_rating(raw: str | None) -> int | None:
    """Gère 'star-rating Three' (books) et '4' (webscraper)."""
    if not raw:
        return None
    for token in raw.lower().split():
        if token in _RATING_WORDS:
            return _RATING_WORDS[token]
        if token.isdigit():
            return int(token)
    return None
