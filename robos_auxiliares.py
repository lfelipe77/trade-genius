"""Robôs auxiliares (simples, grátis, sem IA). Eles só AJUDAM a decidir uma
compra; quem tem a palavra final continua sendo o Robô de Risco (risco.py).

  1. Tendência: está dentro de sinais.rompimento30 (só compra se o preço
     estiver acima da média de ~4 dias). No backtest, esse filtro cortou
     muitas operações ruins.
  2. Sentimento: índice "Medo e Ganância" do mercado cripto (alternative.me,
     grátis, sem chave). Em GANÂNCIA EXTREMA (> 80) bloqueia compras novas da
     estratégia rápida (é quando o mercado costuma estar esticado). Se o site
     não responder, não bloqueia nada (fica neutro).
  3. Tamanho (dimensionamento): quanto do máximo permitido pelo Risco (1% da
     conta) cada estratégia usa. A rápida usa METADE, porque perdeu no backtest.

Notícias pagas/IA ficam para depois: as fontes grátis de notícia exigem
cadastro/chave, e nada indica que melhorem o resultado em 30 minutos.
"""

import json
import urllib.request

URL_MEDO_GANANCIA = "https://api.alternative.me/fng/?limit=1"
GANANCIA_EXTREMA = 80

# fração do tamanho máximo do Robô de Risco que cada estratégia usa
FRACAO_TAMANHO = {"rapida30": 0.5}
# estratégias que passam pelo filtro de sentimento antes de comprar
USAM_SENTIMENTO = {"rapida30"}

_cache: dict = {}


def medo_ganancia() -> int | None:
    """Índice de 0 (medo extremo) a 100 (ganância extrema). None se falhar."""
    if "fng" not in _cache:
        try:
            req = urllib.request.Request(URL_MEDO_GANANCIA, headers={"User-Agent": "trade-genius"})
            with urllib.request.urlopen(req, timeout=10) as r:
                _cache["fng"] = int(json.loads(r.read().decode())["data"][0]["value"])
        except Exception:  # site fora do ar = neutro
            _cache["fng"] = None
    return _cache["fng"]


def sentimento_deixa_comprar(estrategia: str) -> tuple[bool, str]:
    if estrategia not in USAM_SENTIMENTO:
        return True, ""
    v = medo_ganancia()
    if v is None:
        return True, "sentimento indisponível (neutro)"
    if v > GANANCIA_EXTREMA:
        return False, f"sentimento: ganância extrema ({v}/100), compra bloqueada"
    return True, f"sentimento {v}/100"


def fracao_tamanho(estrategia: str) -> float:
    return FRACAO_TAMANHO.get(estrategia, 1.0)
