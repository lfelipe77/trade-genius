"""Sinais (lógicas de compra e venda) do Robô de Execução.

Cada lógica é uma função que recebe os dias COMPLETOS (velas diárias, a mais
velha primeiro, cada uma {"o","h","l","c"}) e o preço de agora, e devolve um
Sinal. O Robô de Risco continua tendo a palavra final em toda ordem.

Para ADICIONAR uma lógica nova:
  1. escreva uma função  minha_logica(dias, preco, **params) -> Sinal
  2. registre em LOGICAS = {"nome": minha_logica}
  3. escolha qual ativo usa qual lógica em ESTRATEGIAS (várias rodam em paralelo)

Sinal:
  quer   "comprado" ou "caixa" (o que a lógica quer ter agora)
  pode_comprar  True se é um bom momento para ENTRAR agora
  stop   preço de saída se der errado (para uma compra nova)
  id_sinal  identifica o sinal de entrada (para não comprar 2x o mesmo sinal)
  motivo  explicação curta, em português (vai para o relatório)
"""

from dataclasses import dataclass


@dataclass
class Sinal:
    quer: str
    pode_comprar: bool
    stop: float | None
    id_sinal: str | None
    motivo: str
    stop_movel: float | None = None  # stop que SOBE com o preço (para quem já está comprado)


# ------------------------------------------------------------ ajudantes
def media(xs):
    return sum(xs) / len(xs)


def atr(dias, n=14):
    """Média do 'tamanho real' das últimas n velas (mede a agitação do preço)."""
    trs = []
    for i in range(len(dias) - n, len(dias)):
        d, ant = dias[i], dias[i - 1]["c"]
        trs.append(max(d["h"] - d["l"], abs(d["h"] - ant), abs(d["l"] - ant)))
    return media(trs)


# ------------------------------------------------------------ lógica 1
def medias(dias, preco, rapida=50, lenta=200, stop_pct=0.05):
    """Médias 50/200 (PERDEU para comprar e segurar no backtest)."""
    if len(dias) < lenta:
        return Sinal("caixa", False, None, None, "poucos dados")
    fech = [d["c"] for d in dias]
    if media(fech[-rapida:]) > media(fech[-lenta:]):
        return Sinal("comprado", True, round(preco * (1 - stop_pct), 2), None,
                     f"média {rapida} acima da {lenta}")
    return Sinal("caixa", False, None, None, f"média {rapida} abaixo da {lenta}")


# ------------------------------------------------------------ lógica 2
def rompimento(dias, preco, n=20, m=10, k=2.0):
    """Rompimento (backtest_seletivo.py, estratégia B).

    ENTRA quando o dia fecha acima da máxima dos n dias anteriores E acima
    da média de 200 dias. SAI quando um dia fecha abaixo da mínima dos m dias
    anteriores, ou no stop (entrada - k x ATR de 14 dias).

    Para saber se a lógica "estaria comprada" hoje, ela repassa o histórico
    inteiro dia a dia (igual ao backtest), sem olhar o futuro.
    """
    inicio = max(200, n, m, 15)
    if len(dias) <= inicio:
        return Sinal("caixa", False, None, None, "poucos dados")
    dentro, stop, entrada_i = False, 0.0, None
    for i in range(inicio, len(dias)):
        d = dias[i]
        if dentro:
            if d["l"] <= stop:
                dentro = False
                continue  # não recompra no mesmo dia do stop
            if d["c"] < min(x["l"] for x in dias[i - m:i]):
                dentro = False
            continue
        maxima = max(x["h"] for x in dias[i - n:i])
        sma200 = media([x["c"] for x in dias[i - 199:i + 1]])
        if d["c"] > maxima and d["c"] > sma200:
            dentro, entrada_i = True, i
            stop = d["c"] - k * atr(dias[:i + 1])
    ultimo = len(dias) - 1
    if not dentro:
        return Sinal("caixa", False, None, None,
                     f"sem rompimento (precisa fechar acima da máxima de {n} dias e da média de 200)")
    fresco = entrada_i == ultimo  # rompeu no último dia completo
    novo_stop = round(preco - k * atr(dias), 2)
    return Sinal("comprado", fresco, novo_stop, dias[entrada_i].get("t", str(entrada_i)),
                 f"rompeu a máxima de {n} dias" + ("" if fresco else " (sinal antigo, não entra atrasado)"))


# ------------------------------------------------------------ lógica 4
def acima_media(dias, preco, n=50, k=2.0):
    """Acima da média (backtest_momento.py, estratégia M), com stop móvel.

    COMPRADO enquanto o dia fecha acima da média de n dias. SAI quando fecha
    abaixo da média, ou no stop. O stop começa em entrada - k x ATR(14) e
    SOBE junto com o maior fechamento desde a entrada (nunca desce).
    No teste fora da amostra (2024-01 a 2026-11, custo 0,15%/lado) operou
    bem mais vezes que o rompimento (~45-55 operações) e TODAS as combinações
    de parâmetros lucraram. Ainda assim: um só ciclo de cripto, sem promessa.

    Repassa o histórico dia a dia (igual ao backtest), sem olhar o futuro.
    """
    inicio = max(n, 15)
    if len(dias) <= inicio:
        return Sinal("caixa", False, None, None, "poucos dados")
    fech = [d["c"] for d in dias]
    dentro, stop, topo, entrada_i = False, 0.0, 0.0, None
    for i in range(inicio, len(dias)):
        d = dias[i]
        acima = d["c"] > media(fech[i - n + 1:i + 1])
        if dentro:
            if d["l"] <= stop:
                dentro = False
                continue  # não recompra no mesmo dia do stop
            if not acima:
                dentro = False
                continue
            topo = max(topo, d["c"])
            stop = max(stop, topo - k * atr(dias[:i + 1]))
        elif acima:
            dentro, entrada_i, topo = True, i, d["c"]
            stop = d["c"] - k * atr(dias[:i + 1])
    mm = f"{media(fech[-n:]):,.0f}".replace(",", ".")
    if not dentro:
        return Sinal("caixa", False, None, None,
                     f"abaixo da média de {n} dias (${mm}): tendência de baixa, fica em caixa")
    return Sinal("comprado", True, round(preco - k * atr(dias), 2), dias[entrada_i].get("t", str(entrada_i)),
                 f"acima da média de {n} dias (${mm})", stop_movel=round(stop, 2))


# ------------------------------------------------------------ lógica 3 (DESLIGADA)
def rsi3_serie(fech, alfa=1 / 3):
    """RSI de 3 dias (0 a 100). Abaixo de 20 = caiu forte e rápido."""
    out, up, dn = [None], None, None
    for a, b in zip(fech, fech[1:]):
        d = b - a
        u, w = max(d, 0.0), max(-d, 0.0)
        up = u if up is None else up + alfa * (u - up)
        dn = w if dn is None else dn + alfa * (w - dn)
        out.append(100.0 if dn == 0 else 100 - 100 / (1 + up / dn))
    return out


def recuo(dias, preco, t=100, x=20, k=2.0, saida=65, max_dias=15):
    """Comprar a queda (backtest_seletivo.py, estratégia A). DESLIGADA.

    ENTRA quando o preço está acima da média de t dias (tendência de alta) e
    o RSI(3) cai abaixo de x (queda forte). SAI quando o RSI(3) passa de
    'saida', depois de max_dias, ou no stop (entrada - k x ATR).
    No backtest ela PERDEU dinheiro sem filtro extra. Só ligar se um novo
    teste (com custos) passar E o Felipe aprovar.
    """
    inicio = max(t, 15)
    if len(dias) <= inicio:
        return Sinal("caixa", False, None, None, "poucos dados")
    fech = [d["c"] for d in dias]
    rsi = rsi3_serie(fech)
    dentro, stop, entrada_i, segurou = False, 0.0, None, 0
    for i in range(inicio, len(dias)):
        d = dias[i]
        if dentro:
            segurou += 1
            if d["l"] <= stop:
                dentro = False
                continue
            if rsi[i] > saida or segurou >= max_dias:
                dentro = False
            continue
        if d["c"] > media(fech[i - t + 1:i + 1]) and rsi[i] < x:
            dentro, entrada_i, segurou = True, i, 0
            stop = d["c"] - k * atr(dias[:i + 1])
    if not dentro:
        return Sinal("caixa", False, None, None, f"sem queda forte em tendência de alta (RSI3 {rsi[-1]:.0f})")
    fresco = entrada_i == len(dias) - 1
    return Sinal("comprado", fresco, round(preco - k * atr(dias), 2), dias[entrada_i].get("t", str(entrada_i)),
                 f"queda forte (RSI3 abaixo de {x}) em tendência de alta"
                 + ("" if fresco else " (sinal antigo, não entra atrasado)"))


# ------------------------------------------------------------ lógica 5 (velas de 30 min)
def ema_serie(xs, n):
    a, out, e = 2 / (n + 1), [], None
    for x in xs:
        e = x if e is None else e + a * (x - e)
        out.append(e)
    return out


def rompimento30(velas, preco, n=96, m=12, k=2.0, tendencia=200):
    """Rompimento RÁPIDO em velas de 30 min (backtest_30min.py, "rompimento30 +tendência").

    ENTRA quando a vela de 30 min fecha acima da máxima das n velas anteriores
    (96 velas = 48 horas) E o robô de tendência deixa (preço acima da média
    exponencial de 200 velas, ~4 dias). SAI quando fecha abaixo da mínima das
    m velas anteriores, ou no stop (entrada - k x ATR de 14 velas).

    AVISO HONESTO: no backtest (60 dias, mercado caindo ~30%) TODAS as
    estratégias de 30 min PERDERAM dinheiro depois das taxas; esta foi a que
    perdeu MENOS (BTC -3,7%, ETH -1,6% no teste, contra -20% de comprar e
    segurar). Roda só no PAPER, como experimento, com metade do risco.

    Repassa as velas uma a uma (igual ao backtest), sem olhar o futuro.
    """
    inicio = max(n, m, tendencia, 15)
    if len(velas) <= inicio:
        return Sinal("caixa", False, None, None, "poucos dados (velas de 30 min)")
    fech = [v["c"] for v in velas]
    tend = ema_serie(fech, tendencia)
    dentro, stop, entrada_i = False, 0.0, None
    for i in range(inicio, len(velas)):
        v = velas[i]
        if dentro:
            if v["l"] <= stop:
                dentro = False
                continue
            if v["c"] < min(x["l"] for x in velas[i - m:i]):
                dentro = False
            continue
        if v["c"] > max(x["h"] for x in velas[i - n:i]) and v["c"] > tend[i]:
            dentro, entrada_i = True, i
            stop = v["c"] - k * atr(velas[:i + 1])
    horas = n // 2
    if not dentro:
        lado = "acima" if fech[-1] > tend[-1] else "abaixo"
        return Sinal("caixa", False, None, None,
                     f"sem rompimento de {horas}h (preço {lado} da tendência de ~4 dias)")
    fresco = entrada_i == len(velas) - 1
    return Sinal("comprado", fresco, round(preco - k * atr(velas), 2), velas[entrada_i].get("t", str(entrada_i)),
                 f"rompeu a máxima de {horas}h em alta" + ("" if fresco else " (sinal antigo, não entra atrasado)"))


# ------------------------------------------------------------ lógica 6 (SHORT SIMULADO)
def quebra_fundo(dias, preco, n=20, m=10, f=200, k=2.0):
    """Quebra de fundo, VENDIDO (lucra na queda). backtest_queda.py, estratégia SR.

    ENTRA vendido quando o dia fecha abaixo da mínima dos n dias anteriores E
    abaixo da média de f dias (tendência de baixa). SAI (recompra) quando um dia
    fecha acima da máxima dos m dias anteriores, ou no stop. O stop fica ACIMA:
    entrada + k x ATR(14), e DESCE junto com o menor fechamento (nunca sobe).

    A Alpaca NÃO deixa vender cripto a descoberto: este short é SIMULADO só
    no caderno (estado.json). Nenhuma ordem vai para a corretora.
    Backtest (2024-01 a 2026-11, custo 0,15%/lado + aluguel 0,02%/dia, 1% de
    risco): BTC +2,6% e ETH +6,9% na conta, mas tirando as 2 melhores
    operações ficou NEGATIVO nos dois. Um só ciclo. Sem promessa de lucro.

    Repassa o histórico dia a dia (igual ao backtest), sem olhar o futuro.
    quer = "vendido" ou "caixa"; stop_movel = stop atual (que só desce).
    """
    inicio = max(f, n, m, 15)
    if len(dias) <= inicio:
        return Sinal("caixa", False, None, None, "poucos dados")
    fech = [d["c"] for d in dias]
    dentro, stop, fundo, entrada_i = False, 0.0, 0.0, None
    for i in range(inicio, len(dias)):
        d = dias[i]
        if dentro:
            if d["h"] >= stop:
                dentro = False
                continue  # não volta a vender no mesmo dia do stop
            if d["c"] > max(x["h"] for x in dias[i - m:i]):
                dentro = False
                continue
            fundo = min(fundo, d["c"])
            stop = min(stop, fundo + k * atr(dias[:i + 1]))
            continue
        tendencia = d["c"] < media(fech[i - f + 1:i + 1]) if f else True
        if d["c"] < min(x["l"] for x in dias[i - n:i]) and tendencia:
            dentro, entrada_i, fundo = True, i, d["c"]
            stop = d["c"] + k * atr(dias[:i + 1])
    if not dentro:
        return Sinal("caixa", False, None, None,
                     f"sem quebra de fundo (precisa fechar abaixo da mínima de {n} dias"
                     + (f" e da média de {f})" if f else ")"))
    fresco = entrada_i == len(dias) - 1
    return Sinal("vendido", fresco, round(preco + k * atr(dias), 2), dias[entrada_i].get("t", str(entrada_i)),
                 f"quebrou a mínima de {n} dias em tendência de baixa"
                 + ("" if fresco else " (sinal antigo, não entra atrasado)"),
                 stop_movel=round(stop, 2))


# ------------------------------------------------------------ escolha
LOGICAS = {"medias": medias, "rompimento": rompimento, "recuo": recuo, "acima_media": acima_media,
           "rompimento30": rompimento30, "quebra_fundo": quebra_fundo}

# ESTRATÉGIAS que rodam EM PARALELO na mesma conta paper. Cada uma tem a sua
# "carteira" (estado.json guarda quanto cada uma comprou), para comparar.
# Cada compra de cada uma passa sozinha pelo Robô de Risco (1% da conta).
# Parâmetros escolhidos nos backtests walk-forward:
#   rompimento: backtest_seletivo.py   media: backtest_momento.py
# "recuo" existe mas está DESLIGADA: só ligar com backtest aprovado e OK do Felipe.
ESTRATEGIAS = {
    "rompimento": {
        "BTC-USD": ("rompimento", {"n": 20, "m": 10, "k": 2.0}),
        "ETH-USD": ("rompimento", {"n": 40, "m": 20, "k": 2.0}),
    },
    "media": {
        "BTC-USD": ("acima_media", {"n": 50, "k": 2.0}),
        "ETH-USD": ("acima_media", {"n": 50, "k": 2.0}),
    },
    # rápida: velas de 30 min. PERDEU menos que as outras rápidas, mas PERDEU
    # no backtest (backtest_30min.py). Experimento no paper, metade do risco.
    "rapida30": {
        "BTC-USD": ("rompimento30", {"n": 96, "m": 12, "k": 2.0}),
        "ETH-USD": ("rompimento30", {"n": 96, "m": 6, "k": 2.0}),
    },
    # queda: VENDIDO (short) quando quebra o fundo em tendência de baixa.
    # SIMULADO só no caderno: a Alpaca não deixa short em cripto (backtest_queda.py).
    "queda": {
        "BTC-USD": ("quebra_fundo", {"n": 20, "m": 10, "f": 200, "k": 2.0}),
        "ETH-USD": ("quebra_fundo", {"n": 10, "m": 5, "f": 50, "k": 2.0}),
    },
}
# Estratégias VENDIDAS (short) simuladas só no caderno, sem ordem na Alpaca.
SHORT_SIMULADO = {"queda"}
# Estratégias que usam velas menores que 1 dia (o resto usa velas diárias).
VELAS = {"rapida30": "30Min"}
USAR = ESTRATEGIAS["rompimento"]  # compatibilidade com código antigo


def avaliar(ativo, dias, preco, estrategia="rompimento"):
    nome, params = ESTRATEGIAS[estrategia][ativo]
    return nome, LOGICAS[nome](dias, preco, **params)
