# -*- coding: utf-8 -*-
"""
Testes das REGRAS DE MAIOR RISCO (o que o enunciado pede: "testes para as
regras de maior risco"). São as regras puras de src/regras.py — sem E/S:

1. Prazo constitucional (D1 do diagnóstico): a regra do 2 de abril que o
   sistema do case erra. Casos-limite são o coração do teste.
2. CNJ: dígito verificador (módulo 97), recuperação de zeros cortados e
   recusa de número destruído pelo Excel (D6).
3. Parsing de datas (D4): ISO, DD/MM e serial do Excel.
4. Parsing de valores (D2/D8): texto brasileiro e ambiguidade.
5. Normalização de nomes (D5): acento/caixa/espaço casam, dado não muda.
"""

from datetime import date
from decimal import Decimal

from src.regras import (
    chave_evento,
    detectar_encoding,
    normalizar_cnj,
    normalizar_nome,
    parse_data,
    parse_valor,
    prazo_constitucional,
)

# Número publicado pelo próprio CNJ — âncora de verdade do algoritmo do DV.
CNJ_PUBLICADO_PELO_CNJ = "0920372-10.2015.8.12.0001"


# ---------------------------------------------------------------------------
# 1) Prazo constitucional — CF/88 art. 100 §2º (problema D1 do case)
# ---------------------------------------------------------------------------
class TestPrazoConstitucional:
    def test_2_de_abril_conta_como_ate_2_de_abril(self):
        """CASO-LIMITE: 02/04 é 'até 2 de abril' (inclusive) => +1 ano."""
        assert prazo_constitucional(date(2025, 4, 2)) == date(2026, 12, 31)

    def test_3_de_abril_ja_nao_conta(self):
        """CASO-LIMITE: 03/04 é 'depois de 2 de abril' => +2 anos."""
        assert prazo_constitucional(date(2025, 4, 3)) == date(2027, 12, 31)

    def test_um_dia_antes_do_limite(self):
        assert prazo_constitucional(date(2025, 4, 1)) == date(2026, 12, 31)

    def test_janeiro(self):
        assert prazo_constitucional(date(2026, 1, 1)) == date(2027, 12, 31)

    def test_dezembro(self):
        assert prazo_constitucional(date(2026, 12, 31)) == date(2028, 12, 31)

    def test_ano_bissexto_29_de_fevereiro(self):
        """29/02/2024 (bissexto) é antes de 2 abr => +1 ano."""
        assert prazo_constitucional(date(2024, 2, 29)) == date(2025, 12, 31)

    # --- casos concretos do case (tribunal.csv) --------------------------
    def test_caso_p1_tribunal(self):
        # tribunal.csv:2 => 10/03/2025, prazo legal 31/12/2026
        # (o hub disse 2027-12-31 — era o bug D1)
        assert prazo_constitucional(date(2025, 3, 10)) == date(2026, 12, 31)

    def test_caso_p6_tribunal(self):
        # tribunal.csv:7 => 03/04/2026 (depois de 2 abr), legal 31/12/2028
        assert prazo_constitucional(date(2026, 4, 3)) == date(2028, 12, 31)


# ---------------------------------------------------------------------------
# 2) CNJ — dígito verificador, recuperação e recusa (problemas D5/D6)
# ---------------------------------------------------------------------------
class TestCnj:
    def test_numero_publicado_pelo_cnj_e_valido(self):
        """Referência externa: número do próprio CNJ passa na nossa regra."""
        info = normalizar_cnj(CNJ_PUBLICADO_PELO_CNJ)
        assert info.canonical == "09203721020158120001"
        assert info.dv_ok is True
        assert info.recuperado is False
        assert info.exibicao == CNJ_PUBLICADO_PELO_CNJ

    def test_recupera_zeros_cortados_do_hub(self):
        """hub.csv:2 tem '123-62...' — zeros restaurados SÓ porque o DV confirma."""
        info = normalizar_cnj("123-62.2025.8.26.0053")
        assert info.canonical == "00001236220258260053"
        assert info.recuperado is True
        assert info.dv_ok is True

    def test_dv_invalido_e_recusado_no_modo_estrito(self):
        """P5 plantado: DV '90' não confere => número não entra na base."""
        info = normalizar_cnj("1234567-90.2026.8.19.0077")
        assert info.canonical is None
        assert "dígito verificador" in info.erro

    def test_dv_invalido_modo_casamento_ainda_identifica(self):
        """Modo casamento: o número casa nos 3 arquivos (o processo é real),
        mas dv_ok=False faz a limpeza marcá-lo como DÚVIDA, não como ok."""
        info = normalizar_cnj("1234567-90.2026.8.19.0077", exigir_dv=False)
        assert info.canonical == "12345679020268190077"
        assert info.dv_ok is False
        assert info.erro is not None

    def test_zeros_nao_fabricam_numero_valido_por_acaso(self):
        """Os 17 dígitos do CNJ destruído pelo Excel, completados com zeros
        à esquerda, NÃO passam no DV (resto != 1) — não há 'chute' possível."""
        info = normalizar_cnj("12345620258130216")
        assert info.canonical is None
        assert info.dv_ok is False

    def test_notacao_cientifica_do_excel_e_recusada(self):
        """tribunal.csv:9: Excel virou o CNJ em notação científica => recusa
        honesta (dígitos perdidos) em vez de inventar número."""
        info = normalizar_cnj("1,23456202581302E+16")
        assert info.canonical is None
        assert "notação científica" in info.erro

    def test_vazio(self):
        assert normalizar_cnj("").erro == "vazio"
        assert normalizar_cnj(None).erro == "vazio"

    def test_sem_digitos(self):
        assert normalizar_cnj("abc").canonical is None
        assert normalizar_cnj("abc").erro == "sem dígitos"

    def test_ano_implausivel(self):
        info = normalizar_cnj("1234567-90.9999.8.19.0077")
        assert info.canonical is None
        assert "ano" in info.erro

    def test_chave_evento_e_deterministica(self):
        """Idempotência por hash: mesmo evento => mesma chave (D3)."""
        d, v = date(2026, 11, 21), Decimal("3000.00")
        k1 = chave_evento("00001236220258260053", d, v)
        k2 = chave_evento("00001236220258260053", d, v)
        k3 = chave_evento("00001236220258260053", d, Decimal("3000.01"))
        assert k1 == k2
        assert k1 != k3
        assert len(k1) == 64  # sha256 em hex


# ---------------------------------------------------------------------------
# 3) Datas — ISO, brasileira e serial do Excel (problema D4)
# ---------------------------------------------------------------------------
class TestData:
    def test_iso_valida(self):
        assert parse_data("2026-11-24") == date(2026, 11, 24)

    def test_iso_invalida_do_calendario(self):
        """2026-11-31 não existe: SQLite normaliza, Python rejeita => None."""
        assert parse_data("2026-11-31") is None

    def test_brasileira_dd_mm_aaaa(self):
        assert parse_data("10/03/2025") == date(2025, 3, 10)

    def test_brasileira_impossivel_como_mm_dd(self):
        """13/05 só pode ser 13 de maio (não há mês 13) => DD/MM confirmado."""
        assert parse_data("13/05/2026") == date(2026, 5, 13)

    def test_serial_do_excel(self):
        """45721 (tribunal.csv:5) = 05/03/2025 — época do Excel 30/12/1899."""
        assert parse_data("45721") == date(2025, 3, 5)

    def test_serial_fora_de_faixa_e_rejeitado(self):
        """999999 não é data plausível do Excel => não inventa."""
        assert parse_data("999999") is None

    def test_lixo(self):
        assert parse_data("amanhã") is None
        assert parse_data("") is None
        assert parse_data(None) is None

    def test_ano_bissexto_real(self):
        assert parse_data("2024-02-29") == date(2024, 2, 29)
        assert parse_data("2026-02-29") is None  # 2026 não é bissexto


# ---------------------------------------------------------------------------
# 4) Valores — texto brasileiro × número (problemas D2 e D8)
# ---------------------------------------------------------------------------
class TestValor:
    def test_float_vira_decimal_sem_lixo(self):
        """Nunca usar float no total: Decimal(str(x)) preserve os centavos."""
        assert parse_valor(1234.56) == Decimal("1234.56")

    def test_texto_brasileiro_como_moeda(self):
        """pagamentos.json:7 => 'R$ 1.234,56' (o float() do legado falhava)."""
        assert parse_valor("R$ 1.234,56") == Decimal("1234.56")

    def test_virgula_decimal_solta(self):
        """pagamentos.json:12 => '12,5'."""
        assert parse_valor("12,5") == Decimal("12.5")

    def test_inteiro_simples(self):
        assert parse_valor("5000") == Decimal("5000")
        assert parse_valor(5000) == Decimal("5000")

    def test_ponto_solo_e_ambiguo_e_rejeitado(self):
        """'1.234' pode ser R$ 1.234,00 ou 1,234 => dúvida, não chute."""
        assert parse_valor("1.234") is None

    def test_negativo_e_convertido_mas_nao_somado(self):
        """A conversão devolve o negativo; quem chama decide (fica em dúvida)."""
        assert parse_valor("-5000") == Decimal("-5000.00")

    def test_informacao_insuficiente(self):
        assert parse_valor(None) is None
        assert parse_valor("") is None
        assert parse_valor("abc") is None
        assert parse_valor(True) is None  # bool não é número de dinheiro


# ---------------------------------------------------------------------------
# 5) Nomes de entes — casar sem apagar acento do dado original (D5)
# ---------------------------------------------------------------------------
class TestNome:
    def test_acento_caixa_e_espaco_casam(self):
        """Trio do case: hub tem caixa alta com espaço; tribunal tem acento."""
        assert normalizar_nome("ESTADO DE MINAS GERAIS ") == \
               normalizar_nome("Estado de Minas Gerais")

    def test_espacos_nas_pontas(self):
        assert normalizar_nome("  Município de Rio Claro") == \
               normalizar_nome("Município de Rio Claro")

    def test_sem_acento_casa_com_acentado(self):
        assert normalizar_nome("Prefeitura de Sao Paulo") == \
               normalizar_nome("Prefeitura de São Paulo")

    def test_nomes_diferentes_nao_casam(self):
        assert normalizar_nome("Prefeitura de Salvador") != \
               normalizar_nome("Prefeitura de São Paulo")

    def test_vazio_nao_erro(self):
        assert normalizar_nome(None) == ""
        assert normalizar_nome("") == ""


# ---------------------------------------------------------------------------
# 6) Codificação — o tribunal.csv é Latin-1, a doc diz UTF-8 (D7)
# ---------------------------------------------------------------------------
class TestEncoding:
    def test_utf8_e_detectado(self):
        encoding, _ = detectar_encoding("Prefeitura de São Paulo".encode("utf-8"))
        assert encoding == "utf-8"

    def test_latin1_do_excel_e_detectado(self):
        """'ã' em Latin-1 = 0xE3, que quebra o UTF-8 => fallback latin-1."""
        encoding, obs = detectar_encoding("Prefeitura de S\xe3o Paulo".encode("latin-1"))
        assert encoding == "latin-1"
        assert "documentação" in obs  # avisa a divergência da doc
