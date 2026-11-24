#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Gera os arquivos de dados SINTÉTICOS do case (não há dados reais do tribunal).

O enunciado (case.pdf) veio sem os arquivos de dados, então este script cria
uma base com os problemas descritos no fluxo operacional do enunciado.
Cada arquivo gerado contém "problemas plantados" de propósito — a lista de
problemas plantados está documentada em GUIA_ENTREVISTA.md (seção "gabarito").

REGRA DE OURO DO CASE: os arquivos em dados/brutos/ são a "verdade de entrada".
Depois de gerados, NADA pode alterá-los — a rotina de limpeza apenas os lê
(o teste tests/test_limpeza.py verifica isso por hash SHA-256).

Como rodar:
    python scripts/gerar_dados_sinteticos.py
"""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import date
from pathlib import Path

# Raiz do repositório (este arquivo está em <raiz>/scripts/)
RAIZ = Path(__file__).resolve().parents[1]
BRUTOS = RAIZ / "dados" / "brutos"

# ---------------------------------------------------------------------------
# 1) Dígito verificador do CNJ (Resolução CNJ nº 65/2008 / ISO 7064 Mod 97-10)
# ---------------------------------------------------------------------------
# O número completo tem 20 dígitos: NNNNNNN-DD.AAAA.J.TR.OOOO
# A regra oficial: se você REMOVE os dígitos verificadores (DD) do meio e os
# coloca NO FINAL, o número inteiro dividido por 97 deve dar resto = 1.
#   (N * 100 + DD) % 97 == 1     onde N = número sem o DD
# Fórmula inversa usada aqui para CALCULAR o DD:
#   DD = (1 - (N * 100 % 97)) % 97
# Validamos a implementação contra um número publicado pelo próprio CNJ:
#   0920372-10.2015.8.12.0001 -> (N*100 + 10) % 97 == 1  (confere)
def digito_verificador(seq: str, ano: str, j: str, tr: str, oooo: str) -> str:
    """Calcula os 2 dígitos verificadores de um número CNJ."""
    n = int(seq + ano + j + tr + oooo)  # Python int tem precisão arbitrária
    return f"{((1 - (n * 100) % 97) % 97):02d}"


def monta_cnj(seq: str, ano: str, j: str, tr: str, oooo: str) -> str:
    """Monta a string CNJ no padrão NNNNNNN-DD.AAAA.J.TR.OOOO."""
    dv = digito_verificador(seq, ano, j, tr, oooo)
    return f"{seq}-{dv}.{ano}.{j}.{tr}.{oooo}"


# ---------------------------------------------------------------------------
# 2) Processos da carteira (aparecem em tribunal.csv e/ou hub.csv)
# ---------------------------------------------------------------------------
# Cada linha traz as ANOTAÇÕES do que está plantado naquele processo.
PROCESSOS = [
    {
        # P1 — plantado:
        #   * tribunal traz "10/03/2025" (10 de março => ATÉ 2 abr => prazo 31/12/2026)
        #   * hub guarda "2025-10-03" (3 de outubro) => data corrompida por parsing DD/MM x MM/DD
        #   * hub guarda o CNJ SEM os zeros à esquerda => casamento exato falha
        #   * hub calcula prazo 2027-12-31 (soma 2 anos incondicionalmente) => errado
        "id": "P1",
        "seq": "0000123", "ano": "2025", "j": "8", "tr": "26", "oooo": "0053",
        "cnj_completo": None,          # montado no runtime
        "cnj_hub": None,               # hub perde zeros à esquerda (ver main)
        "ente_tribunal": "Prefeitura de São Paulo",
        "ente_hub": "Prefeitura de Sao Paulo",        # sem acento => string exata falha
        "apres_tribunal": "10/03/2025",               # DD/MM/AAAA (brasileiro)
        "apres_hub": "2025-10-03",                    # interpretado como MM/DD pelo script antigo
        "valor_devido": "150.000,00",                 # vírgula decimal (tribunal.csv)
        "prazo_legal": "31/12/2026",                  # até 2 abr/2025 => 31/12 do ano seguinte
        "prazo_hub": "2027-12-31",                    # ERRO: sistema soma sempre +2 anos
    },
    {
        # P2 — plantado:
        #   * data ISO na linha 1 e data DD/MM na linha duplicada (formatação mista)
        #   * linha DUPLICADA com valor diferente => dúvida (qual valor é o certo?)
        #   * hub: nome em CAIXA ALTA com espaço no final
        #   * eventos pagos duplicados em pagamentos.json (sem idempotência)
        "id": "P2",
        "seq": "0100542", "ano": "2024", "j": "5", "tr": "02", "oooo": "0044",
        "cnj_completo": None,
        "cnj_hub": None,               # igual ao completo (só P1 perde zeros)
        "ente_tribunal": "Estado de Minas Gerais",
        "ente_hub": "ESTADO DE MINAS GERAIS ",       # caixa alta + espaço final
        "apres_tribunal": "2024-06-15",              # ISO (formato misto dentro do mesmo arquivo)
        "apres_hub": "2024-06-15",
        "valor_devido": "89.500,00",
        "prazo_legal": "31/12/2026",                  # depois de 2 abr/2024 => +2 anos
        "prazo_hub": "2026-12-31",                    # acerta por coincidência (regra errada + data pós-2-abr)
    },
    {
        # P3 — plantado:
        #   * evento de pagamento NEGATIVO (-5000) sem regra de estorno => total vira negativo
        "id": "P3",
        "seq": "3456789", "ano": "2026", "j": "8", "tr": "01", "oooo": "9999",
        "cnj_completo": None,
        "cnj_hub": None,
        "ente_tribunal": "Município de Campinas",
        "ente_hub": "Município de Campinas",
        "apres_tribunal": "05/05/2026",
        "apres_hub": "2026-05-05",
        "valor_devido": "45.000,00",
        "prazo_legal": "31/12/2028",
        "prazo_hub": "2028-12-31",                    # correto (depois de 2 abr)
    },
    {
        # P4 — ISOLA o bug do prazo:
        #   * hub tem a data CERTA (2025-03-05, serial do Excel 45721 convertido)
        #   * mas o prazo calculado é 2027-12-31 => prova que o erro é a regra (+2 anos),
        #     e não a data (correto seria 31/12/2026, pois 5/mar está até 2 abr)
        #   * hub tem espaços antes do nome do ente
        "id": "P4",
        "seq": "0000567", "ano": "2025", "j": "8", "tr": "13", "oooo": "0100",
        "cnj_completo": None,
        "cnj_hub": None,
        "ente_tribunal": "Município de Rio Claro",
        "ente_hub": "  Município de Rio Claro",       # 2 espaços à esquerda
        "apres_tribunal": "45721",                    # SERIAL do Excel para 05/03/2025
        "apres_hub": "2025-03-05",
        "valor_devido": "320.000,00",
        "prazo_legal": "31/12/2026",
        "prazo_hub": "2027-12-31",                    # ERRO (mesmo com data correta)
    },
    {
        # P5 — plantado:
        #   * CNJ com dígito verificador INVÁLIDO (90 em vez do DV real)
        #   * ente_devedor VAZIO no tribunal.csv => comparação por nome falha
        #   * eventos 0.10 + 0.20 expõem o erro de ponto flutuante do REAL do banco
        "id": "P5",
        "seq": "1234567", "ano": "2026", "j": "8", "tr": "19", "oooo": "0077",
        "cnj_completo": "1234567-90.2026.8.19.0077",  # DV propositalmente errado (90)
        "cnj_hub": "1234567-90.2026.8.19.0077",
        "ente_tribunal": "",                          # VAZIO (linhas curtas do tribunal)
        "ente_hub": "Estado do Rio de Janeiro",
        "apres_tribunal": "15/09/2026",
        "apres_hub": "2026-09-15",
        "valor_devido": "12.345,67",
        "prazo_legal": "31/12/2028",
        "prazo_hub": "2028-12-31",
    },
    {
        # P6 — ISOLA o bug da data:
        #   * tribunal traz "03/04/2026" = 3 de abril (DEPOIS de 2 abr => 31/12/2028)
        #   * hub interpretou como 4 de março (ANTES de 2 abr => 31/12/2027)
        #   * como o sistema soma +2 anos SEMPRE, ele chega em 2028 mesmo assim:
        #     DOIS ERROS SE ANULAM no prazo — mas a data armazenada continua errada
        #     (prova de que comparar só o número final não basta)
        "id": "P6",
        "seq": "0000891", "ano": "2026", "j": "8", "tr": "26", "oooo": "0200",
        "cnj_completo": None,
        "cnj_hub": None,
        "ente_tribunal": "Prefeitura de Salvador",
        "ente_hub": "Prefeitura de Salvador",
        "apres_tribunal": "03/04/2026",
        "apres_hub": "2026-03-04",                    # data invertida
        "valor_devido": "77.000,00",
        "prazo_legal": "31/12/2028",
        "prazo_hub": "2028-12-31",                    # "acerta" por anulação de erros
    },
]


def montar_cnjs() -> None:
    """Preenche os CNJs calculando os DVs (exceto os propositalmente errados)."""
    for p in PROCESSOS:
        if p["cnj_completo"] is None:
            p["cnj_completo"] = monta_cnj(p["seq"], p["ano"], p["j"], p["tr"], p["oooo"])
        if p["cnj_hub"] is None:
            p["cnj_hub"] = p["cnj_completo"]

    # P1: o hub perdeu os zeros à esquerda (erro clássico de planilha/CSV em texto)
    p1 = PROCESSOS[0]
    p1["cnj_hub"] = f"{int(p1['seq'])}-{p1['cnj_completo'].split('-')[1]}"  # "123-62.2025..."

    # P5: confirma que o DV "90" é realmente inválido (senão o teste de limpeza não prova nada)
    dv_real_p5 = digito_verificador("1234567", "2026", "8", "19", "0077")
    assert dv_real_p5 != "90", "o DV plantado em P5 deveria ser inválido"


# ---------------------------------------------------------------------------
# 3) pagamentos.json — eventos diários do tribunal (janela de 7 dias)
# ---------------------------------------------------------------------------
# MODELO DA IMPORTAÇÃO ANTIGA (usado só para justificar os totais do hub.csv):
#   * procura o processo por COMPARAÇÃO EXATA de string (sem trim, sem DV);
#   * float(valor) dentro de try/except => texto não numérico é IGNORADO;
#   * date.fromisoformat(data) dentro de try/except => formato diferente é IGNORADO;
#   * soma direto no total => evento duplicado conta DUAS vezes (sem idempotência);
#   * ninguém é avisado de nada (passo 5 do enunciado: "ignora e segue").
def importacao_antiga(eventos: list[dict], cnjs_no_hub: set[str]) -> dict[str, float]:
    """Reproduz o comportamento do script legado para gerar os totais do hub.csv."""
    totais: dict[str, float] = defaultdict(float)
    for ev in eventos:
        proc = ev.get("numero_processo")
        if proc is None or proc not in cnjs_no_hub:
            continue  # casamento exato falhou (zeros cortados, espaço, DV errado, órfão)
        try:
            valor = float(ev["valor"])          # "R$ 1.234,56" e "12,5" explodem aqui
        except (KeyError, TypeError, ValueError):
            continue                            # "ignora e segue" — passo 5
        try:
            date.fromisoformat(ev["data_pagamento"])  # "21/11/2026" e "2026-11-31" explodem
        except (KeyError, TypeError, ValueError):
            continue
        totais[proc] += valor                   # sem chave única => duplicata soma 2x
    return dict(totais)


def eventos_de_pagamento(cnjs: dict[str, str]) -> list[dict]:
    """Monta a lista de eventos com TODOS os problemas plantados."""
    return [
        # --- P1: válidos, mas todos serão PERDIDOS pelo hub (CNJ sem zeros no cadastro) ---
        {"numero_processo": cnjs["P1"], "data_pagamento": "2026-11-18", "valor": 10000.00, "ente_devedor": "Prefeitura de São Paulo"},
        {"numero_processo": cnjs["P1"], "data_pagamento": "2026-11-20", "valor": 2500.50, "ente_devedor": "Prefeitura de São Paulo"},
        {"numero_processo": cnjs["P1"], "data_pagamento": "2026-11-21", "valor": 3000.00, "ente_devedor": "Prefeitura de São Paulo"},
        # [PLANTADO] duplicata EXATA do dia anterior: o arquivo diário cobre 7 dias,
        # então o mesmo evento reappece entre arquivos => sem chave única, soma 2x
        {"numero_processo": cnjs["P1"], "data_pagamento": "2026-11-21", "valor": 3000.00, "ente_devedor": "Prefeitura de São Paulo"},
        # [PLANTADO] evento SEM valor => script ignora e ninguém é avisado
        {"numero_processo": cnjs["P1"], "data_pagamento": "2026-11-22", "ente_devedor": "Prefeitura de São Paulo"},

        # --- P2 ---
        # [PLANTADO] valor como texto no padrão brasileiro ("R$ 1.234,56") => float() falha
        {"numero_processo": cnjs["P2"], "data_pagamento": "2026-11-19", "valor": "R$ 1.234,56", "ente_devedor": "Estado de Minas Gerais"},
        {"numero_processo": cnjs["P2"], "data_pagamento": "2026-11-23", "valor": 5000.00, "ente_devedor": "Estado de Minas Gerais"},
        # [PLANTADO] duplicata exata do mesmo evento
        {"numero_processo": cnjs["P2"], "data_pagamento": "2026-11-23", "valor": 5000.00, "ente_devedor": "Estado de Minas Gerais"},
        # [PLANTADO] FORA da janela de 7 dias (o doc diz "últimos 7 dias"; hoje = 24/11/2026)
        {"numero_processo": cnjs["P2"], "data_pagamento": "2026-11-10", "valor": 700.00, "ente_devedor": "Estado de Minas Gerais"},

        # --- P3 ---
        # [PLANTADO] valor NEGATIVO (estorno?) sem regra definida => entra direto na soma
        {"numero_processo": cnjs["P3"], "data_pagamento": "2026-11-17", "valor": -5000.00, "ente_devedor": "Município de Campinas"},
        # [PLANTADO] decimal com vírgula em texto => float() falha => ignorado
        {"numero_processo": cnjs["P3"], "data_pagamento": "2026-11-24", "valor": "12,5", "ente_devedor": "Município de Campinas"},

        # --- P4 ---
        {"numero_processo": cnjs["P4"], "data_pagamento": "2026-11-21", "valor": 80000.00, "ente_devedor": "Município de Rio Claro"},
        # [PLANTADO] data em DD/MM/AAAA (doc promete ISO) => fromisoformat falha
        {"numero_processo": cnjs["P4"], "data_pagamento": "21/11/2026", "valor": 450.00, "ente_devedor": "Município de Rio Claro"},
        # [PLANTADO] evento SEM numero_processo => impossível vincular
        {"data_pagamento": "2026-11-18", "valor": 1500.00, "ente_devedor": "Município de Rio Claro"},
        # [PLANTADO] CNJ com DV errado (99) => não casa com nenhum processo
        {"numero_processo": "0000567-99.2025.8.13.0100", "data_pagamento": "2026-11-20", "valor": 2222.22, "ente_devedor": "Município de Rio Claro"},
        # [PLANTADO] espaço sobrando no fim => comparação exata falha
        {"numero_processo": cnjs["P4"] + " ", "data_pagamento": "2026-11-22", "valor": 333.33, "ente_devedor": "Município de Rio Claro"},

        # --- P5 ---
        {"numero_processo": cnjs["P5"], "data_pagamento": "2026-11-19", "valor": 4000.00, "ente_devedor": "Estado do Rio de Janeiro"},
        # [PLANTADO] frações que expõem erro de ponto flutuante quando somadas em REAL
        {"numero_processo": cnjs["P5"], "data_pagamento": "2026-11-20", "valor": 0.10, "ente_devedor": "Estado do Rio de Janeiro"},
        {"numero_processo": cnjs["P5"], "data_pagamento": "2026-11-21", "valor": 0.20, "ente_devedor": "Estado do Rio de Janeiro"},
        # [PLANTADO] data inexistente (31 de novembro) => calendário inválido
        {"numero_processo": cnjs["P5"], "data_pagamento": "2026-11-31", "valor": 999.99, "ente_devedor": "Estado do Rio de Janeiro"},

        # --- P6 ---
        {"numero_processo": cnjs["P6"], "data_pagamento": "2026-11-20", "valor": 1200.00, "ente_devedor": "Prefeitura de Salvador"},

        # --- ÓRFÃO: processo que NÃO existe nem no tribunal.csv nem no hub.csv ---
        {"numero_processo": monta_cnj("9999999", "2026", "8", "26", "9999"), "data_pagamento": "2026-11-20", "valor": 1200.00, "ente_devedor": "Prefeitura de Salvador"},
    ]


# ---------------------------------------------------------------------------
# 4) Escrita dos três arquivos de dados
# ---------------------------------------------------------------------------
def escrever_pagamentos(eventos: list[dict]) -> None:
    """pagamentos.json em UTF-8, um evento por linha (para citar linha na evidência)."""
    corpo = ",\n".join("  " + json.dumps(ev, ensure_ascii=False) for ev in eventos)
    (BRUTOS / "pagamentos.json").write_text(f"[\n{corpo}\n]\n", encoding="utf-8")


def escrever_tribunal(processos: list[dict]) -> None:
    """tribunal.csv — como o tribunal manda: Latin-1, ';' e decimal com vírgula.

    Motivo realista: o próprio tribunal exporta em "CSV (separado por ponto e
    vírgula) / ANSI" do Excel no Windows pt-BR. A documentação (que está ERRADA)
    diz que é UTF-8 com vírgula — essa divergência é um dos problemas do case.
    """
    linhas = ["numero_processo;ente_devedor;data_apresentacao;valor_devido;prazo_legal"]
    for p in processos:
        linhas.append(
            ";".join([p["cnj_completo"], p["ente_tribunal"], p["apres_tribunal"],
                      p["valor_devido"], p["prazo_legal"]])
        )

    # [PLANTADO] linha DUPLICADA de P2 com outro formato de data e OUTRO valor
    p2 = processos[1]
    linhas.append(";".join([p2["cnj_completo"], p2["ente_tribunal"], "15/06/2024",
                            "99.999,00", "31/12/2026"]))

    # [PLANTADO] número destruído pelo Excel: o CNJ sem pontuação virou número puro,
    # o Excel converteu para notação científica com 15 dígitos significativos e
    # PERDEU os últimos dígitos (irrecuperável => "dúvida", reaver com o tribunal).
    linhas.append(";".join(["1,23456202581302E+16",
                            "Universidade Federal de Minas Gerais",
                            "12/01/2025", "98.765,43", "31/12/2026"]))

    # [PLANTADO] linha CURTA: falta a última coluna (prazo_legal) => parsing desloca campos
    linhas.append(";".join([monta_cnj("0000456", "2026", "4", "01", "0055"),
                            "Prefeitura de Curitiba", "20/04/2026", "60.000,00"]))

    # newline="" evita o \r extra do Windows; latin-1 é a codificação "ANSI" do Excel pt-BR
    (BRUTOS / "tribunal.csv").write_text("\n".join(linhas) + "\n", encoding="latin-1", newline="")


def escrever_hub(processos: list[dict], totais: dict[str, float]) -> None:
    """hub.csv — exportação do sistema, em UTF-8, vírgula e datas ISO.

    Os totais vêm de `importacao_antiga`, ou seja, são o resultado HONESTO do
    script legado — contendo os erros que o diagnóstico vai apontar (perdidos,
    duplicados, negativos e artefato de ponto flutuante).
    """
    linhas = ["numero_processo,ente_devedor,data_apresentacao,total_pago,prazo_calculado"]
    for p in processos:
        total = totais.get(p["cnj_hub"], 0.0)   # repr() preserva o artefato de float
        linhas.append(",".join([
            p["cnj_hub"], p["ente_hub"], p["apres_hub"], repr(total), p["prazo_hub"],
        ]))
    (BRUTOS / "hub.csv").write_text("\n".join(linhas) + "\n", encoding="utf-8", newline="")


# ---------------------------------------------------------------------------
# 5) Main
# ---------------------------------------------------------------------------
def main() -> None:
    BRUTOS.mkdir(parents=True, exist_ok=True)
    montar_cnjs()

    cnjs = {p["id"]: p["cnj_completo"] for p in PROCESSOS}
    eventos = eventos_de_pagamento(cnjs)

    # Seta que o "script antigo" enxerga: só os CNJs como estão CADASTRADOS no hub
    cnjs_no_hub = {p["cnj_hub"] for p in PROCESSOS}
    totais_antigos = importacao_antiga(eventos, cnjs_no_hub)

    escrever_pagamentos(eventos)
    escrever_tribunal(PROCESSOS)
    escrever_hub(PROCESSOS, totais_antigos)

    # Respostas para conferência (usadas no RELATORIO.md e no GUIA_ENTREVISTA.md)
    print("=== Totais segundo a importação antiga (viram hub.csv) ===")
    for p in PROCESSOS:
        print(f"  {p['id']:>2} {p['cnj_hub']:<32} total={totais_antigos.get(p['cnj_hub'], 0.0)!r}")
    print("\nArquivos gravados em:", BRUTOS)
    for arq in sorted(BRUTOS.iterdir()):
        print("  -", arq.name, f"({arq.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
