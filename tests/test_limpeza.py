# -*- coding: utf-8 -*-
"""
Testes da rotina de limpeza ponta a ponta (src/limpeza.py).

Cobrem as garantias do enunciado:
  * os arquivos originais NÃO podem ser alterados (hash SHA-256 antes × depois);
  * a base gerada é confiável: totais corrigidos (Decimal) e reconciliação
    hub × base batem com os números citados no RELATORIO.md;
  * cada evento recebe UM status com motivo (ok/corrigido/descartado/dúvida);
  * prazos errados do hub (D1) são detectados;
  * a execução é determinística (rodar de novo gera a mesma saída).
"""

from decimal import Decimal
from pathlib import Path

import pytest

from src.limpeza import executar_limpeza
from src.regras import sha256_bytes

RAIZ = Path(__file__).resolve().parents[1]
BRUTOS = RAIZ / "dados" / "brutos"

# Números "âncora" do RELATORIO.md — se a limpeza mudar, estes testes gritam.
TOTAL_BASE_ESPERADO = Decimal("108431.19")
TOTAL_HUB_ESPERADO = Decimal("90900.2999999999997")  # inclui o artefato de float (D8)
CONTAGEM_ESPERADA = {"ok": 9, "corrigido": 5, "duvida": 4, "descartado": 4}


@pytest.fixture(scope="module")
def brutos_antes() -> dict[str, bytes]:
    """Bytes dos originais capturados ANTES de qualquer execução da rotina."""
    return {p.name: p.read_bytes() for p in sorted(BRUTOS.iterdir()) if p.is_file()}


@pytest.fixture(scope="module")
def resultado(tmp_path_factory) -> dict:
    """Executa a limpeza UMA vez e compartilha o resultado com os testes."""
    saida = tmp_path_factory.mktemp("saida")
    return executar_limpeza(BRUTOS, saida)


# ---------------------------------------------------------------------------
# Garantia central: os originais são intocáveis
# ---------------------------------------------------------------------------
class TestIntegridade:
    def test_hash_antes_igual_depois(self, resultado):
        """A rotina calcula SHA-256 antes e depois e aborta se algo mudar."""
        assert resultado["integro"] is True
        assert resultado["hashes_antes"] == resultado["hashes_depois"]

    def test_nenhum_byte_dos_brutos_mudou(self, brutos_antes, tmp_path):
        """Prova independente: bytes no disco hoje == bytes antes da execução."""
        executar_limpeza(BRUTOS, tmp_path / "outra_saida")
        agora = {p.name: p.read_bytes() for p in sorted(BRUTOS.iterdir()) if p.is_file()}
        assert agora == brutos_antes

    def test_hash_do_relatorio_confere_com_o_arquivo(self, resultado):
        """O hash reportado bate com o arquivo que está no disco agora."""
        for nome, hash_reportado in resultado["hashes_antes"].items():
            assert sha256_bytes((BRUTOS / nome).read_bytes()) == hash_reportado


# ---------------------------------------------------------------------------
# Classificação dos eventos (o relatório exigido pelo enunciado)
# ---------------------------------------------------------------------------
class TestEventos:
    def test_total_e_contagem(self, resultado):
        assert resultado["n_eventos"] == 22
        assert resultado["contagem_eventos"] == CONTAGEM_ESPERADA

    def test_soma_de_status_igual_total(self, resultado):
        assert sum(resultado["contagem_eventos"].values()) == resultado["n_eventos"]

    def test_eventos_que_contam_no_total(self, resultado):
        """Só entram no total: status ok/corrigido + processo conhecido +
        valor > 0 + data válida (dúvidas e descartados ficam de fora)."""
        # 9 ok + 5 corrigidos = 14 esperados
        assert resultado["n_eventos_contados"] == 14


# ---------------------------------------------------------------------------
# Totais confiáveis (Decimal) — a prova material da reconciliação
# ---------------------------------------------------------------------------
class TestTotais:
    def test_total_base(self, resultado):
        assert resultado["total_base"] == TOTAL_BASE_ESPERADO

    def test_total_hub_carrega_artefato_de_float(self, resultado):
        """O hub.csv tem 4000.2999999999997 (REAL no banco) — prova do D8.
        Nossa base usa Decimal: 4000.30 exato."""
        assert resultado["total_hub"] == TOTAL_HUB_ESPERADO

    def test_diferença_arredondada_bate_com_o_relatorio(self, resultado):
        dif = resultado["total_hub"] - resultado["total_base"]
        assert dif.quantize(Decimal("0.01")) == Decimal("-17530.89")

    @pytest.mark.parametrize("cnj,esperado", [
        ("0000123-62.2025.8.26.0053", "15500.50"),   # hub disse 0.00 (D2+D3)
        ("0100542-72.2024.5.02.0044", "6934.56"),     # hub disse 10700.0 (dup)
        ("3456789-64.2026.8.01.9999", "12.50"),       # hub disse -5000.0
        ("0000567-14.2025.8.13.0100", "80783.33"),    # hub disse 80000.0 (D2)
        ("1234567-90.2026.8.19.0077", "4000.30"),     # DV errado mas dinheiro real
        ("0000891-95.2026.8.26.0200", "1200.00"),     # único que batia
    ])
    def test_total_por_processo(self, resultado, cnj, esperado):
        assert resultado["totais_base"][cnj] == Decimal(esperado)


# ---------------------------------------------------------------------------
# Prazos constitucionais (D1) — o hub soma +2 anos sempre
# ---------------------------------------------------------------------------
class TestPrazos:
    def test_dois_prazos_errados_no_hub(self, resultado):
        assert len(resultado["prazos_errados"]) == 2

    def test_quais_processos_estao_errados(self, resultado):
        errados = {cnj for cnj, _, _ in resultado["prazos_errados"]}
        assert errados == {"0000123-62.2025.8.26.0053",   # hub 2027 × legal 2026
                           "0000567-14.2025.8.13.0100"}

    def test_prazo_legal_recalculado_pela_regra(self, resultado):
        for cnj, hub, legal in resultado["prazos_errados"]:
            assert hub.year == legal.year + 1     # sempre +1 ano a mais
            assert legal.month == 12 and legal.day == 31


# ---------------------------------------------------------------------------
# Saídas em disco (a base confiável e o rastro evento a evento)
# ---------------------------------------------------------------------------
class TestSaidas:
    def test_base_tem_7_processos_identificados(self, resultado):
        """6 processos do hub + 1 só no tribunal (P8); a linha em notação
        científica fica FORA da base (é dúvida, não dá para apontar qual é)."""
        caminho = Path(resultado["saidas"][0])
        linhas = caminho.read_text(encoding="utf-8").strip().splitlines()
        assert len(linhas) == 1 + 7

    def test_rastro_tem_todos_os_eventos(self, resultado):
        caminho = Path(resultado["saidas"][1])
        linhas = caminho.read_text(encoding="utf-8").strip().splitlines()
        assert len(linhas) == 1 + 22          # cabeçalho + 22 eventos

    def test_nao_identificados(self, resultado):
        """tribunal.csv:9 (notação científica) é o único irrecuperável."""
        assert resultado["n_nao_identificados"] == 1

    def test_relatorio_gerado_e_completo(self, resultado):
        texto = Path(resultado["saidas"][2]).read_text(encoding="utf-8")
        for secao in ("## 1. Resumo dos eventos",
                      "## 2. Integridade dos originais",
                      "## 3. O que foi CORRIGIDO",
                      "## 4. O que foi DESCARTADO",
                      "## 5. O que ficou em DÚVIDA",
                      "## 6. Reconciliação",
                      "## 7. Prazos",
                      "## 8. Codificação"):
            assert secao in texto

    def test_execucao_e_deterministica(self, resultado, tmp_path):
        """Rodar de novo gera o MESMO relatório (sem dependência de relógio)."""
        novo = executar_limpeza(BRUTOS, tmp_path / "de_novo")
        original = Path(resultado["saidas"][2]).read_bytes()
        de_novo = Path(novo["saidas"][2]).read_bytes()
        assert original == de_novo
