import unittest
from unittest import mock

import robos_auxiliares
import sinais


def velas(precos):
    out, ant = [], precos[0]
    for i, c in enumerate(precos):
        out.append({"t": f"v{i}", "o": ant, "h": c * 1.002, "l": c * 0.998, "c": c})
        ant = c
    return out


SUBINDO = [100 + i * 0.05 for i in range(300)]


class TestRompimento30(unittest.TestCase):
    def test_rompeu_agora_em_alta_compra(self):
        p = SUBINDO + [SUBINDO[-1] * 1.02]
        s = sinais.rompimento30(velas(p), p[-1])
        self.assertEqual(s.quer, "comprado")
        self.assertTrue(s.pode_comprar)
        self.assertLess(s.stop, p[-1])

    def test_caindo_fica_em_caixa(self):
        p = [400 - i for i in range(300)]
        s = sinais.rompimento30(velas(p), p[-1])
        self.assertEqual(s.quer, "caixa")

    def test_poucos_dados(self):
        self.assertEqual(sinais.rompimento30(velas(SUBINDO[:50]), 100).quer, "caixa")

    def test_registrada_com_velas_de_30min(self):
        self.assertIn("rapida30", sinais.ESTRATEGIAS)
        self.assertEqual(sinais.VELAS["rapida30"], "30Min")


class TestAuxiliares(unittest.TestCase):
    def setUp(self):
        robos_auxiliares._cache.clear()

    def test_ganancia_extrema_bloqueia(self):
        with mock.patch.object(robos_auxiliares, "medo_ganancia", return_value=90):
            ok, _ = robos_auxiliares.sentimento_deixa_comprar("rapida30")
        self.assertFalse(ok)

    def test_site_fora_fica_neutro(self):
        with mock.patch.object(robos_auxiliares, "medo_ganancia", return_value=None):
            ok, _ = robos_auxiliares.sentimento_deixa_comprar("rapida30")
        self.assertTrue(ok)

    def test_outras_estrategias_nao_usam_sentimento(self):
        with mock.patch.object(robos_auxiliares, "medo_ganancia", return_value=99):
            self.assertTrue(robos_auxiliares.sentimento_deixa_comprar("media")[0])

    def test_rapida_usa_metade_do_tamanho(self):
        self.assertEqual(robos_auxiliares.fracao_tamanho("rapida30"), 0.5)
        self.assertEqual(robos_auxiliares.fracao_tamanho("media"), 1.0)
