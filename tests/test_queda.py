"""Estratégia "queda": short SIMULADO só no caderno (a Alpaca não deixa short em cripto)."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import execucao
import relatorio
import risco
import sinais
from risco import Conta, Ordem
from tests.test_execucao import FakeAlpaca, velas

PLANO = [100.0] * 300
QUEBROU_HOJE = PLANO + [80.0]           # último dia completo quebrou o fundo, abaixo da média
QUEBROU_ANTES = PLANO + [80.0, 79.0]    # quebrou ontem (sinal antigo)
SUBINDO = [100 + i for i in range(300)]
SO_QUEDA = {"queda": {"BTC-USD": ("quebra_fundo", {"n": 20, "m": 10, "f": 200, "k": 2.0}),
                      "ETH-USD": ("quebra_fundo", {"n": 20, "m": 10, "f": 200, "k": 2.0})}}


class TestQuebraFundo(unittest.TestCase):
    def test_quebrou_hoje_pode_vender(self):
        s = sinais.quebra_fundo(velas(QUEBROU_HOJE), 80.0)
        self.assertEqual(s.quer, "vendido")
        self.assertTrue(s.pode_comprar)
        self.assertGreater(s.stop, 80.0)  # stop do short fica ACIMA

    def test_sinal_antigo_nao_entra_atrasado(self):
        s = sinais.quebra_fundo(velas(QUEBROU_ANTES), 79.0)
        self.assertEqual(s.quer, "vendido")
        self.assertFalse(s.pode_comprar)

    def test_subindo_fica_em_caixa(self):
        self.assertEqual(sinais.quebra_fundo(velas(SUBINDO), 400.0).quer, "caixa")

    def test_recompra_quando_sobe_acima_da_maxima(self):
        s = sinais.quebra_fundo(velas(QUEBROU_HOJE + [79, 78, 110]), 110.0)
        self.assertEqual(s.quer, "caixa")

    def test_poucos_dados(self):
        self.assertEqual(sinais.quebra_fundo(velas(PLANO[:100]), 100.0).quer, "caixa")

    def test_registrada_como_short_simulado(self):
        self.assertIn("queda", sinais.ESTRATEGIAS)
        self.assertIn("queda", sinais.SHORT_SIMULADO)

    def test_bate_com_o_backtest(self):
        try:
            import backtest_queda as b
        except ImportError:
            self.skipTest("pandas não instalado")
        for ativo, (_, p) in sinais.ESTRATEGIAS["queda"].items():
            df = b.load(ativo)
            _, _, pos, _ = b.simulate(df, "SR", {**p, "trail": 1})
            dias = [{"t": str(i.date()), "o": r.Open, "h": r.High, "l": r.Low, "c": r.Close}
                    for i, r in df.iterrows()]
            for j in range(250, len(dias), 20):
                s = sinais.quebra_fundo(dias[:j + 1], dias[j]["c"], **p)
                self.assertEqual(s.quer == "vendido", pos.iloc[j] == 1, f"{ativo} dia {j}")


class TestRiscoShort(unittest.TestCase):
    conta = Conta(patrimonio=10_000, patrimonio_inicio_dia=10_000, caixa=10_000)

    def checar(self, ordem, conta=None):
        with mock.patch("risco.parar_ligado", return_value=False):
            return risco.checar_short_simulado(ordem, conta or self.conta)

    def test_aprova_dentro_de_1_porcento(self):
        self.assertTrue(self.checar(Ordem("BTC-USD", "short", 0.02, 90_000, stop=94_500)).aprovada)

    def test_veta_risco_alto(self):
        self.assertFalse(self.checar(Ordem("BTC-USD", "short", 0.1, 90_000, stop=94_500)).aprovada)

    def test_veta_sem_stop_ou_stop_abaixo(self):
        self.assertFalse(self.checar(Ordem("BTC-USD", "short", 0.01, 90_000)).aprovada)
        self.assertFalse(self.checar(Ordem("BTC-USD", "short", 0.01, 90_000, stop=85_000)).aprovada)

    def test_veta_alavancagem(self):
        conta = Conta(patrimonio=10_000, patrimonio_inicio_dia=10_000, caixa=500)
        self.assertFalse(self.checar(Ordem("BTC-USD", "short", 0.02, 90_000, stop=94_500), conta).aprovada)

    def test_veta_limite_diario(self):
        conta = Conta(patrimonio=9_600, patrimonio_inicio_dia=10_000, caixa=9_600)
        self.assertFalse(self.checar(Ordem("BTC-USD", "short", 0.001, 90_000, stop=94_500), conta).aprovada)

    def test_botao_de_parar(self):
        with mock.patch("risco.parar_ligado", return_value=True):
            d = risco.checar_short_simulado(Ordem("BTC-USD", "short", 0.001, 90_000, stop=94_500), self.conta)
        self.assertFalse(d.aprovada)

    def test_ordem_real_continua_sem_short(self):
        d = risco.checar_ordem(Ordem("ETH-USD", "sell", 1.0, 3_000), self.conta)
        self.assertFalse(d.aprovada)


class TestExecucaoShort(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.p = [mock.patch.object(execucao, "LOGS", self.tmp / "logs"),
                  mock.patch.object(execucao, "ESTADO", self.tmp / "estado.json"),
                  mock.patch.object(sinais, "ESTRATEGIAS", SO_QUEDA),
                  mock.patch("risco.parar_ligado", return_value=False)]
        for x in self.p: x.start()

    def tearDown(self):
        for x in self.p: x.stop()

    def estado(self):
        return json.loads((self.tmp / "estado.json").read_text())

    def eventos(self):
        f = next((self.tmp / "logs").glob("*.jsonl"))
        return [json.loads(l) for l in f.read_text().splitlines()]

    def rodar(self, fake, **kw):
        with mock.patch.object(execucao, "alpaca", fake):
            execucao.rodar(**kw)

    def test_abre_short_so_no_caderno(self):
        fake = FakeAlpaca({"BTC/USD": QUEBROU_HOJE, "ETH/USD": SUBINDO})
        self.rodar(fake)
        self.assertEqual(fake.enviadas, [])  # NADA vai para a corretora
        info = self.estado()["queda"]["BTC-USD"]
        self.assertGreater(info["qtd_virtual"], 0)
        self.assertGreater(info["stop"], 80.0)
        risco_trade = info["qtd_virtual"] * (info["stop"] - 80.0)
        self.assertLessEqual(risco_trade, 1_000)  # 1% de $100 mil
        self.assertTrue(any(e["tipo"] == "short_simulado" for e in self.eventos()))

    def test_nao_vende_o_mesmo_sinal_de_novo(self):
        fake = FakeAlpaca({"BTC/USD": QUEBROU_HOJE, "ETH/USD": SUBINDO})
        self.rodar(fake)
        q = self.estado()["queda"]["BTC-USD"]["qtd_virtual"]
        self.rodar(fake)
        self.assertEqual(self.estado()["queda"]["BTC-USD"]["qtd_virtual"], q)

    def test_recompra_no_stop_e_anota_perda(self):
        fake = FakeAlpaca({"BTC/USD": QUEBROU_HOJE, "ETH/USD": SUBINDO})
        self.rodar(fake)
        stop = self.estado()["queda"]["BTC-USD"]["stop"]
        fake.precos["BTC/USD"] = QUEBROU_HOJE + [stop * 1.01]
        self.rodar(fake)
        est = self.estado()
        self.assertEqual(est["queda"]["BTC-USD"].get("qtd_virtual", 0), 0)
        self.assertLess(est["placar"]["queda"]["resultado_usd"], 0)
        self.assertEqual(fake.enviadas, [])

    def test_lucra_quando_cai_e_sai(self):
        fake = FakeAlpaca({"BTC/USD": QUEBROU_HOJE, "ETH/USD": SUBINDO})
        self.rodar(fake)
        fake.precos["BTC/USD"] = QUEBROU_HOJE + [70, 65, 60]  # continuou caindo: stop desce
        self.rodar(fake)
        stop = self.estado()["queda"]["BTC-USD"]["stop"]
        self.assertLess(stop, 80.0)
        fake.precos["BTC/USD"] = QUEBROU_HOJE + [70, 65, 60, stop * 1.001]  # voltou até o stop
        self.rodar(fake)
        self.assertEqual(self.estado()["queda"]["BTC-USD"].get("qtd_virtual", 0), 0)
        self.assertGreater(self.estado()["placar"]["queda"]["resultado_usd"], 0)

    def test_simular_nao_anota_posicao(self):
        fake = FakeAlpaca({"BTC/USD": QUEBROU_HOJE, "ETH/USD": SUBINDO})
        self.rodar(fake, simular=True)
        arq = self.tmp / "estado.json"
        est = json.loads(arq.read_text()) if arq.exists() else {}
        self.assertNotIn("qtd_virtual", est.get("queda", {}).get("BTC-USD", {}))
        self.assertTrue(any(e["tipo"] == "simulada" for e in self.eventos()))

    def test_relatorio_mostra_short(self):
        fake = FakeAlpaca({"BTC/USD": QUEBROU_HOJE, "ETH/USD": SUBINDO})
        self.rodar(fake)
        dia = next((self.tmp / "logs").glob("*.jsonl")).stem
        with mock.patch.object(relatorio, "PASTA", self.tmp):
            txt = relatorio.gerar(dia)
        self.assertIn("Short SIMULADO", txt)
        self.assertIn("vendido (simulado)", txt)


if __name__ == "__main__":
    unittest.main()
