"""Backtest de estratégias que LUCRAM NA QUEDA (venda a descoberto / short).

Pedido do Felipe (2026-11-30): mercado caindo forte (BTC ~$59,5k, ETH ~$1,66k,
os dois bem abaixo da média de 50 dias). Ideia: uma estratégia que ganha
quando BTC/ETH caem, em vez de só ficar parada em caixa.

AVISO: a Alpaca NÃO deixa vender cripto a descoberto (cripto não tem margem
lá). Então no paper o short é SIMULADO só no caderno (estado.json), sem ordem
na corretora. Ver execucao.py / risco.checar_short_simulado.

Ideias testadas (todas com stop ACIMA da entrada, exigência do Robô de Risco):
  SM  Abaixo da média: vendido enquanto fecha abaixo da média de N dias
      (N=20/50/100). Sai quando fecha acima da média, ou no stop.
      Filtro opcional: só vende se também está abaixo da média de 200 (f=200).
  SR  Quebra de fundo: fecha abaixo da mínima dos N dias anteriores (N=10/20),
      sai quando fecha acima da máxima dos M dias anteriores (M=5/10).
      Filtro de tendência opcional (abaixo da média de F dias, F=0/50/200).
  ST  Momento negativo: retorno dos últimos L dias < 0 (L=10/20/30/60).
  CX  Ficar em caixa / stablecoin: 0% (é o que as outras estratégias fazem
      hoje na queda). Referência para comparar.

Stop: entrada + k x ATR(14), k=2/3. Opcional: stop móvel que DESCE junto com
o menor fechamento desde a entrada (nunca sobe).

Teste honesto (igual ao backtest_momento.py):
  - custo 0,15% por lado em toda entrada e saída;
  - custo de ALUGUEL do short: 0,02% por dia (~7%/ano). Na vida real, vender
    a descoberto custa juros/funding. Aqui é um chute conservador;
  - walk-forward: parâmetros escolhidos só com dados ANTERIORES a cada janela
    de 6 meses (2024-01 até 2026-11), depois roda a janela sem ver o futuro;
  - robustez: % das combinações de parâmetros que lucraram no teste;
  - "sem os 2 melhores": tirando as 2 melhores operações;
  - "na conta": tamanho limitado pela regra de 1% de risco por operação;
  - "só na queda": resultado só nos dias em que o preço estava abaixo da
    média de 50 dias (o cenário de hoje).

Cuidado: 2022-2026 é basicamente UM ciclo de cripto. Passado não garante futuro.
Short tem risco extra: o preço pode subir muito rápido (perda sem teto, se o
stop "pular" num salto de preço).

Uso: python backtest_queda.py
"""

from itertools import product

import numpy as np
import pandas as pd

from backtest_momento import (COST, OOS_START, RISK, TICKERS, WINDOWS, load, max_dd, pct, sma,
                              walk_forward)

ALUGUEL = 0.0002  # custo diário de manter o short (juros/funding), chute conservador


# ---------------------------------------------------------------- regras
def rules(df: pd.DataFrame, kind: str, p: dict):
    """Devolve (entrada no short, saída do short), no fechamento do dia."""
    c = df.Close
    filt = (c < sma(c, p["f"])) if p.get("f") else pd.Series(True, df.index)
    if kind == "SM":
        below = c < sma(c, p["n"])
        entry, exit_ = below & filt, ~below
    elif kind == "SR":
        entry = (c < df.Low.rolling(p["n"]).min().shift(1)) & filt
        exit_ = c > df.High.rolling(p["m"]).max().shift(1)
    elif kind == "ST":
        down = c.pct_change(p["l"]) < 0
        entry, exit_ = down & filt, ~down
    else:
        raise ValueError(kind)
    return entry.fillna(False).values, exit_.fillna(False).values


def simulate(df: pd.DataFrame, kind: str, p: dict):
    """Um ativo, VENDIDO. Devolve (ret 100% vendido, ret na conta c/ 1%, posição, trades).

    Retorno diário do short = -(variação do preço) - aluguel.
    """
    entry, exit_ = rules(df, kind, p)
    o, h, c, atr = (df[k].values for k in ("Open", "High", "Close", "atr"))
    n = len(df)
    ret, w, pos = np.zeros(n), np.zeros(n), np.zeros(n)
    trades = []
    inside, ep, stop, low, edate, wt, dias = False, 0.0, 0.0, 0.0, None, 0.0, 0
    for i in range(1, n):
        if inside:
            dias += 1
            if h[i] >= stop:  # preço subiu até o stop: recompra (pior entre abertura e stop)
                px = max(o[i], stop)
                ret[i] = -(px / c[i - 1] - 1) - COST - ALUGUEL
                w[i] = wt
                trades.append((edate, df.index[i], 1 - px / ep - 2 * COST - ALUGUEL * dias, wt))
                inside = False
                continue  # não volta a vender no mesmo dia
            ret[i] = -(c[i] / c[i - 1] - 1) - ALUGUEL
            w[i] = wt
            if exit_[i]:
                ret[i] -= COST
                trades.append((edate, df.index[i], 1 - c[i] / ep - 2 * COST - ALUGUEL * dias, wt))
                inside = False
            elif p.get("trail"):
                low = min(low, c[i])
                stop = min(stop, low + p["k"] * atr[i])
        elif entry[i] and not np.isnan(atr[i]):
            inside, ep, low, edate, dias = True, c[i], c[i], df.index[i], 0
            stop = c[i] + p["k"] * atr[i]
            dist = (stop - c[i]) / c[i] + 2 * COST
            wt = min(1.0, RISK / dist)
            ret[i] = -COST
            w[i] = wt
        pos[i] = 1.0 if inside else 0.0
    r = pd.Series(ret, df.index)
    return r, r * pd.Series(w, df.index), pd.Series(pos, df.index), trades


def grid(kind: str):
    ks, trails = [2, 3], [0, 1]
    if kind == "SM":
        for n, f, k, t in product([20, 50, 100], [0, 200], ks, trails):
            yield {"n": n, "f": f, "k": k, "trail": t}
    elif kind == "SR":
        for n, m, f, k, t in product([10, 20], [5, 10], [0, 50, 200], ks, trails):
            if m < n:
                yield {"n": n, "m": m, "f": f, "k": k, "trail": t}
    elif kind == "ST":
        for l, f, k, t in product([10, 20, 30, 60], [0, 200], ks, trails):
            yield {"l": l, "f": f, "k": k, "trail": t}


NAMES = {"SM": "SM Abaixo da média", "SR": "SR Quebra de fundo", "ST": "ST Momento negativo"}


def robustness(sims: list):
    outs = np.array([(1 + r.loc[OOS_START:]).prod() - 1 for r, _, _, _ in sims])
    return float((outs > 0).mean()), float(np.median(outs))


def so_na_queda(df: pd.DataFrame, retw: pd.Series) -> float:
    """Resultado na conta só nos dias em que o preço (de ontem) estava abaixo da média de 50."""
    abaixo = (df.Close < sma(df.Close, 50)).shift(1).reindex(retw.index).fillna(False).astype(bool)
    return float((1 + retw[abaixo]).prod() - 1)


def run_all():
    dfs = {t: load(t) for t in TICKERS}
    res = {}
    for t in TICKERS:
        for kind in NAMES:
            params = list(grid(kind))
            sims = [simulate(dfs[t], kind, p) for p in params]
            r = walk_forward(sims, params)
            r["rob"], r["med"] = robustness(sims)
            r["queda"] = so_na_queda(dfs[t], r["retw"])
            res[(t, kind)] = r
    return dfs, res


def preco_no_teste(df: pd.DataFrame):
    c = df.Close.loc[OOS_START:]
    return c.iloc[-1] / c.iloc[0] - 1


def main() -> None:
    dfs, res = run_all()
    print("SHORT (lucra na queda): walk-forward, custo 0,15%/lado + aluguel 0,02%/dia,")
    print(f"teste fora da amostra {OOS_START[:7]} a {dfs['BTC-USD'].index[-1]:%Y-%m}\n")
    cab = (f"  {'Estratégia':22}{'Oper':>6}{'Acert':>7}{'Ret':>9}{'Queda':>9}{'Sem 2+':>10}"
           f"{'Tempo':>8}{'Jan+':>7}{'Robust':>9}{'NaConta':>9}{'SóQueda':>9}")
    for t in TICKERS:
        print(f"== {t} ==  (preço no período de teste: {pct(preco_no_teste(dfs[t]))})")
        print(cab)
        for kind, nome in NAMES.items():
            r = res[(t, kind)]
            print(f"  {nome:22}{r['trades']:>6}{r['wins']:>7}{pct(r['ret']):>9}{pct(r['dd']):>9}"
                  f"{pct(r['sem2']):>10}{r['time_in'] * 100:>7.0f}%{r['pos_windows']:>5}/{len(WINDOWS)}"
                  f"{r['rob'] * 100:>8.0f}%{pct(r['conta']):>9}{pct(r['queda']):>9}")
        print(f"  {'CX Ficar em caixa':22}{0:>6}{'':>7}{pct(0):>9}{pct(0):>9}\n")
    print("Colunas: Ret = 100% vendido; Queda = pior queda da curva; Sem 2+ = tirando as 2")
    print("melhores operações; Jan+ = janelas de 6 meses no lucro; Robust = % de combinações que")
    print("lucraram no teste; NaConta = efeito na conta com 1% de risco por operação;")
    print("SóQueda = NaConta só nos dias abaixo da média de 50 (mercado como hoje).\n")
    for key, r in res.items():
        print(f"{key}: " + "; ".join(f"{s[:7]} {p}" for s, p, _ in r["chosen"]))
    print("\nAtenção: um só ciclo de cripto, que no geral SUBIU. Passado não garante futuro.")


if __name__ == "__main__":
    main()
