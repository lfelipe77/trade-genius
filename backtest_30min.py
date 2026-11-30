"""Backtest de estratégias RÁPIDAS (velas de 30 minutos), com taxas.

Pedido do Felipe (2026-11-30): entrar e sair em ~30 minutos. Antes de ligar
qualquer coisa no robô paper, testamos 3 candidatas no passado:

  A) tendencia30: média exponencial rápida cruza acima da lenta = compra;
     cruza abaixo = vende.
  B) reversao30:  RSI de 2 velas muito baixo (queda forte e rápida) = compra;
     vende quando o RSI volta a subir ou depois de poucas velas.
  C) rompimento30: fecha acima da máxima das últimas N velas = compra;
     fecha abaixo da mínima das últimas M velas = vende.

Todas só compram (sem venda a descoberto, regra do Robô de Risco), com stop
de k x ATR e com os "robôs auxiliares" como filtro opcional:
  - tendência: só compra se o preço estiver acima da média de 200 velas (~4 dias)

Regras do teste (iguais para todas, sem olhar o futuro):
  - sinal no fechamento da vela, ordem no ABERTURA da próxima vela
  - stop atingido dentro da vela = sai no stop (ou na abertura, se abriu abaixo)
  - taxa por lado: 0,25% (taxa da Alpaca em cripto) e, para comparar, 0,10%
  - walk-forward: escolhe os parâmetros nos primeiros 2/3 dos dias (treino) e
    mede só no último 1/3 (teste), que a estratégia nunca viu.

Dados: data/meia_hora/{BTC-USD,ETH-USD}_30m.csv (Yahoo, ~60 dias, 30 min).
Uso:  python backtest_30min.py
"""

from itertools import product
from pathlib import Path

import numpy as np
import pandas as pd

PASTA = Path(__file__).parent / "data" / "meia_hora"
ATIVOS = ["BTC-USD", "ETH-USD"]
TAXAS = [0.0025, 0.0010]
TREINO = 2 / 3


def carregar(ativo: str) -> pd.DataFrame:
    df = pd.read_csv(PASTA / f"{ativo}_30m.csv", parse_dates=["timestamp_utc"], index_col="timestamp_utc")
    return df[["open", "high", "low", "close"]].astype(float)


# ------------------------------------------------------------ indicadores
def ema(s, n):
    return s.ewm(span=n, adjust=False).mean()


def rsi(s, n=2):
    d = s.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    return 100 - 100 / (1 + up / dn.replace(0, np.nan))


def atr(df, n=14):
    ant = df["close"].shift()
    tr = pd.concat([df["high"] - df["low"], (df["high"] - ant).abs(), (df["low"] - ant).abs()], axis=1).max(axis=1)
    return tr.rolling(n).mean()


# ------------------------------------------------------------ sinais (entrada, saída) por vela
def sinais_tendencia(df, rapida, lenta):
    r, l = ema(df["close"], rapida), ema(df["close"], lenta)
    entra = (r > l) & (r.shift() <= l.shift())
    sai = r < l
    return entra, sai, None


def sinais_reversao(df, x, saida, max_velas):
    v = rsi(df["close"], 2)
    return v < x, v > saida, max_velas


def sinais_rompimento(df, n, m):
    entra = df["close"] > df["high"].rolling(n).max().shift()
    sai = df["close"] < df["low"].rolling(m).min().shift()
    return entra, sai, None


ESTRATEGIAS = {
    "tendencia30": (sinais_tendencia, {"rapida": [6, 12], "lenta": [24, 48, 96]}),
    "reversao30": (sinais_reversao, {"x": [5, 10, 20], "saida": [50, 70], "max_velas": [2, 6]}),
    "rompimento30": (sinais_rompimento, {"n": [24, 48, 96], "m": [6, 12, 24]}),
}


# ------------------------------------------------------------ simulador
def simular(df, entra, sai, max_velas, taxa, k=2.0, filtro_tendencia=False):
    """Devolve (retorno total, nº de operações, acertos). Tudo-ou-nada no ativo."""
    o, h, l, c = (df[x].to_numpy() for x in ("open", "high", "low", "close"))
    a = atr(df).to_numpy()
    tend = (df["close"] > ema(df["close"], 200)).to_numpy()
    entra, sai = entra.fillna(False).to_numpy(), sai.fillna(False).to_numpy()
    capital, dentro, preco_in, stop, velas = 1.0, False, 0.0, 0.0, 0
    ops = acertos = 0
    for i in range(1, len(df)):
        if dentro:
            velas += 1
            saida = None
            if l[i] <= stop:
                saida = min(o[i], stop)
            elif sai[i - 1] or (max_velas and velas >= max_velas):
                saida = o[i]
            if saida is not None:
                r = (saida * (1 - taxa)) / (preco_in * (1 + taxa))
                capital *= r
                ops += 1
                acertos += r > 1
                dentro = False
                continue
        if not dentro and entra[i - 1] and not np.isnan(a[i - 1]) and (not filtro_tendencia or tend[i - 1]):
            dentro, preco_in, velas = True, o[i], 0
            stop = o[i] - k * a[i - 1]
    if dentro:  # fecha no fim para medir
        r = (c[-1] * (1 - taxa)) / (preco_in * (1 + taxa))
        capital *= r
        ops += 1
        acertos += r > 1
    return capital - 1, ops, acertos


def grade(params):
    chaves = list(params)
    for vals in product(*(params[k] for k in chaves)):
        yield dict(zip(chaves, vals))


def avaliar(df, nome, p, taxa, filtro):
    fn, _ = ESTRATEGIAS[nome]
    entra, sai, mx = fn(df, **p)
    return simular(df, entra, sai, mx, taxa, filtro_tendencia=filtro)


def main():
    linhas = []
    for ativo in ATIVOS:
        df = carregar(ativo)
        corte = df.index[int(len(df) * TREINO)]
        treino, teste = df[df.index < corte], df[df.index >= corte]
        bh = teste["close"].iloc[-1] / teste["open"].iloc[0] - 1
        print(f"\n=== {ativo}: treino {treino.index[0]:%d/%m} a {treino.index[-1]:%d/%m}, "
              f"teste {teste.index[0]:%d/%m} a {teste.index[-1]:%d/%m}  "
              f"(comprar e segurar no teste: {bh:+.1%})")
        for taxa in TAXAS:
            for nome, (_, params) in ESTRATEGIAS.items():
                for filtro in (False, True):
                    res = []
                    for p in grade(params):
                        r, n, _ = avaliar(treino, nome, p, taxa, filtro)
                        res.append((r, n, p))
                    lucrou = sum(r > 0 for r, _, _ in res)
                    r_tr, n_tr, melhor = max(res, key=lambda x: x[0])
                    r_te, n_te, ac = avaliar(teste, nome, melhor, taxa, filtro)
                    nome_f = nome + (" +tendência" if filtro else "")
                    print(f"  taxa {taxa:.2%}  {nome_f:26s} treino {r_tr:+6.1%} ({n_tr:3d} op, "
                          f"{lucrou}/{len(res)} lucraram) | TESTE {r_te:+6.1%} ({n_te:3d} op, "
                          f"{ac} acertos)  {melhor}")
                    linhas.append({"ativo": ativo, "taxa": taxa, "estrategia": nome_f,
                                   "treino": round(r_tr, 4), "combos_lucraram": f"{lucrou}/{len(res)}",
                                   "teste": round(r_te, 4), "ops_teste": n_te, "acertos_teste": ac,
                                   "comprar_segurar_teste": round(bh, 4), "params": str(melhor)})
    out = Path(__file__).parent / "resultados_30min.csv"
    pd.DataFrame(linhas).to_csv(out, index=False)
    print(f"\nTabela salva em {out.name}. Caixa (não operar) = 0,0%.")


if __name__ == "__main__":
    main()
