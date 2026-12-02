"""Servicio OOP para normalización y emparejamiento inteligente de nombres."""

from difflib import SequenceMatcher
from typing import Optional

import pandas as pd

from agenda_service import clean_text
from config_service import DEFAULT_CUSTOM_ALIASES


class NameMatcherService:
    """Empareja nombres escritos manualmente o extraídos por OCR contra una lista oficial."""

    def __init__(
        self,
        aliases: Optional[dict[str, str]] = None,
        threshold: float = 0.65,
    ):
        base = dict(DEFAULT_CUSTOM_ALIASES)
        if aliases:
            base.update({str(k).lower().strip(): str(v).strip() for k, v in aliases.items()})
        self.aliases = base
        self.threshold = threshold

    def find_best_match(
        self,
        query: str,
        official_list: list[str],
        threshold: Optional[float] = None,
    ) -> tuple[str, float, str]:
        """Encuentra el nombre oficial más cercano para un nombre dado."""
        lim = self.threshold if threshold is None else threshold
        if not query or pd.isna(query):
            return query, 1.0, 'vacio'
        q_str = str(query).strip()
        if not q_str:
            return q_str, 1.0, 'vacio'
        if q_str in official_list:
            return q_str, 1.0, 'exacto'

        cleaned_q = clean_text(q_str)
        if cleaned_q in self.aliases:
            return self.aliases[cleaned_q], 1.0, 'alias'

        q_tokens = cleaned_q.split()
        best_candidate = None
        best_score = 0.0

        for official in official_list:
            cleaned_off = clean_text(official)
            off_tokens = cleaned_off.split()

            token_match_scores = []
            for qt in q_tokens:
                best_token_score = 0.0
                for ot in off_tokens:
                    if ot == qt or (len(qt) >= 3 and ot.startswith(qt)):
                        score = 1.0
                    else:
                        sim = SequenceMatcher(None, qt, ot).ratio()
                        score = sim if sim >= 0.8 else 0.0
                    if score > best_token_score:
                        best_token_score = score
                token_match_scores.append(best_token_score)

            token_score = sum(token_match_scores) / len(token_match_scores) if token_match_scores else 0.0
            overall_sim = SequenceMatcher(None, cleaned_q, cleaned_off).ratio()
            contain_score = 1.0 if cleaned_q in cleaned_off else 0.0

            total_score = (token_score * 0.6) + (overall_sim * 0.25) + (contain_score * 0.15)
            if token_score >= 0.95:
                total_score += 0.15

            if total_score > best_score:
                best_score = total_score
                best_candidate = official

        if best_score >= lim and best_candidate:
            return best_candidate, round(best_score, 2), 'fuzzy'
        return q_str, round(best_score, 2), 'no_encontrado'

    def match_with_log(
        self,
        name: str,
        official_names: list[str],
        context: str,
        logs: list[dict],
    ) -> str:
        """Empareja un nombre y registra en logs si requirió ajuste o generó alerta."""
        if not name or not str(name).strip():
            return ''
        matched, score, match_type = self.find_best_match(name, official_names)
        if matched != name:
            logs.append({
                'context': context,
                'original': name,
                'matched': matched,
                'score': score,
                'type': match_type,
            })
        elif name not in official_names:
            logs.append({
                'context': context,
                'original': name,
                'matched': name,
                'score': score,
                'type': 'alerta',
            })
        return matched
