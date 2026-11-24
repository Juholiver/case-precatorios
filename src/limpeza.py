#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Rotina de limpeza do case — lê os arquivos COMO VIERAM e produz uma base
confiável + relatório do que foi corrigido, descartado ou ficou em dúvida.

GARANTIA CENTRAL (enunciado: "os arquivos originais não podem ser alterados"):
os arquivos de dados/brutos/ só são abertos em modo LEITURA de bytes, e a
rotina ainda calcula o SHA-256 de cada um ANTES e DEPOIS da execução e falha
se qualquer byte tiver mudado (teste em tests/test_limpeza.py repete a prova).

Saídas (em saida/):
  * base_confiavel.csv    — um linha por processo identificado, com status
  * base_eventos.csv      — rastro evento a evento (status, motivo, linha)
  * relatorio_limpeza.md  — o relatório exigido pelo enunciado

Como rodar:
    python -m src.limpeza
    python -m src.limpeza --data-referencia 2026-11-24
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import sys
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

# Import relativo: funciona com `python -m src.limpeza` a partir da raiz.
from .regras import (
    detectar_encoding,
    normalizar_cnj,
    normalizar_nome,
    parse_data,
    parse_valor,
    prazo_constitucional,
    chave_evento,
    sha256_bytes,
)

RAIZ = Path(__file__).resolve().parents[1]
BRUTOS_PADRAO = RAIZ / "dados" / "brutos"
SAIDA_PADRAO = RAIZ / "saida"

# Ordem de gravidade dos status de um registro.
# "descartado" não entra na base; "duvida" entra MARCADA (não some dinheiro
# nem processo da vista, mas também não é tratado como certo).
ORDEM = {"ok": 0, "corrigido": 1, "duvida": 2, "descartado": 3}


def fmt(valor: Decimal | None) -> str:
    """Moeda no padrão pt-BR para os relatórios (1.234,56)."""
    if valor is None:
        return "—"
    texto = f"{valor:,.2f}"
    return texto.replace(",", "X").replace(".", ",").replace("X", ".")


@dataclass
class Processo:
    cnj: str                              # canônico (20 dígitos) = chave
    exibicao: str
    status: str = "ok"
    motivos: list[str] = field(default_factory=list)
    linha_tribunal: int | None = None
    linha_hub: int | None = None
    ente_tribunal: str = ""
    ente_hub: str = ""
    ente_final: str = ""
    data_tribunal: date | None = None
    data_hub: date | None = None
    prazo_legal: date | None = None       # calculado pela REGRA (fonte da verdade)
    prazo_tribunal: date | None = None    # coluna prazo_legal do tribunal.csv
    prazo_hub: date | None = None         # prazo_calculado do hub.csv (D1)
    valor_devido: Decimal | None = None
    total_hub: Decimal | None = None
    total_base: Decimal = Decimal("0")
    qtd_eventos: int = 0

    def marcar(self, status: str, motivo: str) -> None:
        if ORDEM[status] > ORDEM[self.status]:
            self.status = status
        self.motivos.append(motivo)


@dataclass
class Evento:
    linha: int
    bruto: dict[str, Any]
    status: str = "ok"
    motivos: list[str] = field(default_factory=list)
    cnj: str | None = None
    exibicao: str = ""
    data: date | None = None
    valor: Decimal | None = None
    conta: bool = False

    def marcar(self, status: str, motivo: str) -> None:
        if ORDEM[status] > ORDEM[self.status]:
            self.status = status
        self.motivos.append(motivo)


def _ler_texto(caminho: Path) -> tuple[str, str, bytes]:
    """Lê um original em bytes (só leitura), detecta a codificação e devolve texto.

    Também devolve os bytes brutos para o hash de integridade.
    """
    brutos = caminho.read_bytes()                 # nunca abrimos para escrita
    encoding, observacao = detectar_encoding(brutos)
    return brutos.decode(encoding), observacao, brutos


def _ler_csv_hub(caminho: Path, processos: dict[str, Processo]) -> str:
    """Carrega hub.csv (UTF-8, vírgula) para dentro de `processos`."""
    texto, _, _ = _ler_texto(caminho)
    leitor = csv.DictReader(io.StringIO(texto))
    for i, linha in enumerate(leitor, start=2):
        info = normalizar_cnj(linha.get("numero_processo"), exigir_dv=False)
        if info.canonical is None:
            # Sem identificação não há o que comparar — fica no relatório.
            continue
        proc = processos.setdefault(info.canonical, Processo(
            cnj=info.canonical, exibicao=info.exibicao))
        proc.linha_hub = i
        proc.ente_hub = (linha.get("ente_devedor") or "").strip("\n")
        proc.data_hub = parse_data(linha.get("data_apresentacao"))
        proc.prazo_hub = parse_data(linha.get("prazo_calculado"))

        bruto_total = (linha.get("total_pago") or "").strip()
        try:
            proc.total_hub = Decimal(bruto_total)   # texto -> Decimal (nunca float)
        except Exception:
            proc.total_hub = None

        # Zeros cortados no hub: a recuperação só vale com DV confirmando.
        if info.recuperado and info.dv_ok:
            proc.marcar("corrigido",
                        f"hub:{i} número sem zeros à esquerda "
                        f"({linha.get('numero_processo')}) — restaurado e DV confirmado")
        if not info.dv_ok:
            proc.marcar("duvida", f"hub:{i} {info.erro}")
    return "hub.csv lido"


def _ler_csv_tribunal(caminho: Path, processos: dict[str, Processo],
                      nao_identificados: list[dict]) -> str:
    """Carrega tribunal.csv (Latin-1, ponto-e-vírgula)."""
    texto, _, _ = _ler_texto(caminho)
    leitor = csv.DictReader(io.StringIO(texto), delimiter=";")
    for i, linha in enumerate(leitor, start=2):
        bruto_proc = (linha.get("numero_processo") or "").strip()
        info = normalizar_cnj(bruto_proc, exigir_dv=False)

        # Caso irrecuperável (ex.: virou notação científica no Excel):
        # não entra na base — entra no relatório de dúvidas, com a linha crua.
        if info.canonical is None:
            nao_identificados.append({
                "linha": i,
                "bruto": bruto_proc,
                "motivo": info.erro or "não normalizável",
                "ente": linha.get("ente_devedor") or "",
                "data": linha.get("data_apresentacao") or "",
                "valor": linha.get("valor_devido") or "",
            })
            continue

        # Linha repetida? O tribunal mandou P2 duas vezes com valores diferentes.
        if info.canonical in processos and processos[info.canonical].linha_tribunal:
            dono = processos[info.canonical]
            dono.marcar("duvida",
                        f"tribunal:{i} repete o processo com outro valor_devido "
                        f"({linha.get('valor_devido')}) — qual está correto?")
            continue

        proc = processos.setdefault(info.canonical, Processo(
            cnj=info.canonical, exibicao=info.exibicao))
        proc.linha_tribunal = i
        proc.ente_tribunal = (linha.get("ente_devedor") or "").strip()
        proc.data_tribunal = parse_data(linha.get("data_apresentacao"))
        proc.valor_devido = parse_valor(linha.get("valor_devido"))
        proc.prazo_tribunal = parse_data(linha.get("prazo_legal"))

        if not info.dv_ok:
            proc.marcar("duvida", f"tribunal:{i} {info.erro}")
        if proc.data_tribunal is None:
            proc.marcar("duvida",
                        f"tribunal:{i} data_apresentacao ilegível "
                        f"({linha.get('data_apresentacao')})")
        if linha.get("prazo_legal") is None:
            # Linha curta: falta a última coluna (o CSV chegou incompleto).
            proc.marcar("corrigido",
                        f"tribunal:{i} linha incompleta (sem prazo_legal) — "
                        f"prazo recalculado pela regra")
    return "tribunal.csv lido"


def _fusionar_e_validar(processos: dict[str, Processo]) -> None:
    """Cruzamento tribunal × hub × regra: decide status final de cada processo."""
    for proc in processos.values():
        # --- ente devedor ---------------------------------------------------
        if not proc.ente_tribunal and proc.ente_hub:
            proc.marcar("corrigido",
                        "ente ausente no tribunal — preenchido com o cadastro do hub")
        elif proc.ente_tribunal and not proc.ente_hub:
            proc.marcar("corrigido", "processo só existe no tribunal (sem linha no hub)")
        elif normalizar_nome(proc.ente_tribunal) != normalizar_nome(proc.ente_hub):
            proc.marcar("duvida",
                        f"ente diverge mesmo normalizado: "
                        f"tribunal={proc.ente_tribunal!r} hub={proc.ente_hub!r}")
        elif proc.ente_tribunal != proc.ente_hub:
            # Divergência só de forma (acento/caixa/espaço) — casa após normalizar.
            proc.marcar("corrigido",
                        f"ente difere apenas em acentuação/caixa/espaço "
                        f"(tribunal={proc.ente_tribunal!r} hub={proc.ente_hub!r}) — "
                        f"casado por normalização")
        proc.ente_final = proc.ente_tribunal or proc.ente_hub

        # --- data de apresentação -----------------------------------------
        if proc.data_tribunal and proc.data_hub and proc.data_tribunal != proc.data_hub:
            proc.marcar("corrigido",
                        f"data de apresentação divergente: hub gravou "
                        f"{proc.data_hub.isoformat()}, tribunal tem "
                        f"{proc.data_tribunal.isoformat()} — mantida a do tribunal "
                        f"(fonte do dado original)")

        # --- prazo: calculado pela REGRA, conferido contra as duas fontes ----
        if proc.data_tribunal:
            proc.prazo_legal = prazo_constitucional(proc.data_tribunal)
            if proc.prazo_tribunal and proc.prazo_tribunal != proc.prazo_legal:
                proc.marcar("duvida",
                            f"prazo do tribunal ({proc.prazo_tribunal}) difere do "
                            f"cálculo pela regra ({proc.prazo_legal})")
            if proc.prazo_hub and proc.prazo_hub != proc.prazo_legal:
                # É o achado D1: o banco não muda de status por isso (nosso
                # valor está certo), mas FICA ESCRITO no motivo/reconciliação.
                proc.marcar("corrigido",
                            f"hub calculou prazo {proc.prazo_hub.isoformat()} ≠ "
                            f"legal {proc.prazo_legal.isoformat()} (regra do "
                            f"2 de abril — RELATORIO, D1)")

        # --- existência cruzada --------------------------------------------
        if proc.linha_tribunal is None:
            proc.marcar("duvida", "existe no hub mas não veio no tribunal.csv")
        if proc.linha_hub is None:
            proc.marcar("duvida", "veio no tribunal.csv mas não está cadastrado no hub")


def _processar_eventos(caminho: Path, processos: dict[str, Processo],
                       eventos: list[Evento], data_ref: date) -> None:
    """Classifica cada evento: importar, corrigir, dúvida ou descartar."""
    texto, _, _ = _ler_texto(caminho)
    bruto = json.loads(texto)

    janela_inicio = data_ref - timedelta(days=6)   # 7 dias inclusive (ref - 6)
    vistas: dict[str, int] = {}                    # chave de idempotência -> linha

    for num, ev in enumerate(bruto, start=2):
        e = Evento(linha=num, bruto=ev)

        # --- processo ------------------------------------------------------
        bruto_proc = ev.get("numero_processo")
        proc: Processo | None = None
        if bruto_proc in (None, ""):
            e.marcar("descartado", "sem numero_processo: impossível vincular")
        else:
            if str(bruto_proc) != str(bruto_proc).strip():
                # Espaço invisível derrubava o casamento exato do script legado.
                e.marcar("corrigido", "espaços sobrando no número removidos (trim)")
            info = normalizar_cnj(str(bruto_proc), exigir_dv=False)
            if info.canonical is None:
                e.marcar("descartado", f"processo ilegível ({info.erro})")
            else:
                e.cnj, e.exibicao = info.canonical, info.exibicao
                proc = processos.get(info.canonical)
                if proc is None:
                    e.marcar("duvida",
                             f"processo {info.exibicao} não existe no hub nem no "
                             f"tribunal.csv (órfão) — confirmar origem")
                # DV do processo pendente NÃO tira o evento do total: o número
                # casa nos 3 arquivos (tribunal/hub/eventos), então o dinheiro é
                # visível — mas fica a nota para o dono corrigir o cadastro.
                if not info.dv_ok and info.erro:
                    e.motivos.append(f"nota: {info.erro}")
                if info.recuperado and info.dv_ok:
                    e.marcar("corrigido", "número com zeros cortados restaurado (DV ok)")

        # --- data ----------------------------------------------------------
        bruta_data = ev.get("data_pagamento")
        e.data = parse_data(bruta_data)
        if e.data is None:
            e.marcar("duvida", f"data ilegível/inexistente ({bruta_data!r})")
        else:
            if isinstance(bruta_data, str) and not bruta_data.startswith(
                    f"{e.data.year:04d}-"):
                # Formato diferente do ISO prometido (ex.: "21/11/2026").
                e.marcar("corrigido",
                         f"data {bruta_data!r} fora do ISO prometido — "
                         f"normalizada para {e.data.isoformat()}")
            if e.data < janela_inicio:
                # A doc promete só os últimos 7 dias. Pagamento real não some
                # por chegar atrasado: importamos e AVISAMOS (dúvida 15 do
                # RELATORIO). Se o evento já estava em dúvida, o status fica.
                e.motivos.append(
                    f"fora da janela documentada ({e.data.isoformat()} < "
                    f"{janela_inicio.isoformat()}) — aceito com aviso")
                if e.status == "ok":
                    e.status = "corrigido"

        # --- valor ---------------------------------------------------------
        if "valor" not in ev:
            e.marcar("descartado", "sem campo valor: não dá para inventar o número")
        else:
            bruto_valor = ev.get("valor")
            e.valor = parse_valor(bruto_valor)
            if e.valor is None:
                e.marcar("duvida",
                         f"valor ilegível/ambíguo ({bruto_valor!r})")
            else:
                if isinstance(bruto_valor, str):
                    # Texto no padrão brasileiro ("R$ 1.234,56", "12,5").
                    e.marcar("corrigido",
                             f"valor em texto {bruto_valor!r} convertido "
                             f"para {fmt(e.valor)}")
                if e.valor < 0:
                    # Sem regra de estorno no fluxo: não somamos — fica em dúvida.
                    e.marcar("duvida",
                             f"valor negativo ({fmt(e.valor)}) sem regra definida "
                             f"(estorno?) — fora do total")

        # --- idempotência: deduplicação por chave determinística ------------
        if e.cnj and e.data and e.valor is not None:
            chave = chave_evento(e.cnj, e.data, e.valor)
            if chave in vistas:
                e.marcar("descartado",
                         f"repetição exata do evento da linha {vistas[chave]} "
                         f"(janela de 7 dias/reprocesso) — não somado")
            else:
                vistas[chave] = e.linha

        # --- entra no total? ------------------------------------------------
        e.conta = (e.status in ("ok", "corrigido") and proc is not None
                   and e.valor is not None and e.valor > 0 and e.data is not None)
        if e.conta and proc is not None:
            proc.total_base += e.valor
            proc.qtd_eventos += 1
        eventos.append(e)


def executar_limpeza(brutos: Path = BRUTOS_PADRAO, saida: Path = SAIDA_PADRAO,
                     data_referencia: date | None = None) -> dict[str, Any]:
    """Executa a limpeza inteira. Retorna um dicionário com os resultados
    (usado pelos testes e pelo CLI) e grava as saídas em `saida/`."""
    brutos = Path(brutos)
    saida = Path(saida)

    # ---- 1) Integridade dos originais (antes) -----------------------------
    originais = sorted(p for p in brutos.iterdir() if p.is_file())
    hashes_antes = {p.name: sha256_bytes(p.read_bytes()) for p in originais}

    # ---- 2) Leituras (somente leitura) ------------------------------------
    processos: dict[str, Processo] = {}
    nao_identificados: list[dict] = []
    encoding_info: dict[str, str] = {}

    for nome in ("hub.csv", "tribunal.csv", "pagamentos.json"):
        texto, obs, _ = _ler_texto(brutos / nome)
        encoding_info[nome] = obs

    _ler_csv_hub(brutos / "hub.csv", processos)
    _ler_csv_tribunal(brutos / "tribunal.csv", processos, nao_identificados)

    # Data de referência da janela de 7 dias: por padrão, a MAIS NOVA data de
    # pagamento do arquivo (assim o resultado é determinístico e não depende
    # do relógio da máquina — o case assume "hoje" = 24/11/2026).
    eventos: list[Evento] = []
    texto_json, _, _ = _ler_texto(brutos / "pagamentos.json")
    bruto_eventos = json.loads(texto_json)
    if data_referencia is None:
        datas = [d for d in (parse_data(ev.get("data_pagamento"))
                             for ev in bruto_eventos) if d]
        data_referencia = max(datas) if datas else date.today()

    _processar_eventos(brutos / "pagamentos.json", processos, eventos, data_referencia)
    _fusionar_e_validar(processos)

    # ---- 3) Integridade dos originais (depois) ----------------------------
    hashes_depois = {p.name: sha256_bytes(p.read_bytes()) for p in originais}
    integro = hashes_antes == hashes_depois
    if not integro:                       # barra inegociável do enunciado
        raise RuntimeError("UM ORIGINAL FOI ALTERADO — abortando")

    # ---- 4) Agregados ------------------------------------------------------
    contagem = {"ok": 0, "corrigido": 0, "duvida": 0, "descartado": 0}
    for ev in eventos:
        contagem[ev.status] += 1

    total_base = sum((p.total_base for p in processos.values()), Decimal("0"))
    total_hub = sum((p.total_hub or Decimal("0") for p in processos.values()),
                    Decimal("0"))

    divergencias = [
        p for p in processos.values()
        if p.total_hub is not None and p.total_hub != p.total_base
    ]
    prazos_errados = [
        p for p in processos.values()
        if p.prazo_hub and p.prazo_legal and p.prazo_hub != p.prazo_legal
    ]

    # ---- 5) Saídas ---------------------------------------------------------
    saida.mkdir(parents=True, exist_ok=True)
    _escrever_base(saida, processos, eventos)
    _escrever_relatorio(saida, processos, eventos, nao_identificados, {
        "encoding": encoding_info,
        "hashes_antes": hashes_antes,
        "hashes_depois": hashes_depois,
        "integro": integro,
        "contagem": contagem,
        "total_base": total_base,
        "total_hub": total_hub,
        "data_referencia": data_referencia,
        "janela": (data_referencia - timedelta(days=6), data_referencia),
        "divergencias": divergencias,
        "prazos_errados": prazos_errados,
        "n_processos": len([p for p in processos.values() if p.linha_tribunal]),
        "n_nao_identificados": len(nao_identificados),
    })

    return {
        "integro": integro,
        "hashes_antes": hashes_antes,
        "hashes_depois": hashes_depois,
        "contagem_eventos": contagem,
        "n_eventos": len(eventos),
        "totais_base": {p.exibicao: p.total_base for p in processos.values()},
        "totais_hub": {p.exibicao: p.total_hub for p in processos.values()},
        "status_processos": {p.exibicao: p.status for p in processos.values()},
        "total_base": total_base,
        "total_hub": total_hub,
        "prazos_errados": [(p.exibicao, p.prazo_hub, p.prazo_legal)
                           for p in prazos_errados],
        "n_nao_identificados": len(nao_identificados),
        "n_eventos_contados": sum(1 for e in eventos if e.conta),
        "saidas": [str(saida / "base_confiavel.csv"),
                   str(saida / "base_eventos.csv"),
                   str(saida / "relatorio_limpeza.md")],
    }


# ---------------------------------------------------------------------------
# Escrita das saídas
# ---------------------------------------------------------------------------
def _escrever_base(saida: Path, processos: dict[str, Processo],
                   eventos: list[Evento]) -> None:
    # Base de processos: só os IDENTIFICADOS (o não identificável fica só no
    # relatório, porque não tem como apontar qual precatório é).
    with open(saida / "base_confiavel.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["cnj_exibicao", "cnj_normalizado", "ente_devedor",
                    "data_apresentacao", "prazo_legal", "valor_devido",
                    "total_pago_conferido", "eventos", "status", "motivos"])
        for p in sorted((p for p in processos.values() if p.linha_tribunal
                         or p.linha_hub),
                        key=lambda p: p.exibicao):
            w.writerow([
                p.exibicao, p.cnj, p.ente_final,
                p.data_tribunal.isoformat() if p.data_tribunal else "",
                p.prazo_legal.isoformat() if p.prazo_legal else "",
                f"{p.valor_devido:.2f}" if p.valor_devido is not None else "",
                f"{p.total_base:.2f}", p.qtd_eventos, p.status,
                " | ".join(p.motivos),
            ])

    # Rastro de eventos: cada linha do JSON original com o veredito.
    with open(saida / "base_eventos.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["linha_json", "numero_original", "numero_normalizado",
                    "data_pagamento", "valor_original", "valor_normalizado",
                    "status", "conta_no_total", "motivos"])
        for e in eventos:
            w.writerow([
                e.linha, e.bruto.get("numero_processo", ""), e.cnj or "",
                e.data.isoformat() if e.data else "",
                repr(e.bruto.get("valor", "")),
                f"{e.valor:.2f}" if e.valor is not None else "",
                e.status, "sim" if e.conta else "nao", " | ".join(e.motivos),
            ])


def _escrever_relatorio(saida: Path, processos: dict[str, Processo],
                        eventos: list[Evento], nao_identificados: list[dict],
                        dados: dict[str, Any]) -> None:
    L: list[str] = []
    add = L.append
    janela_i, janela_f = dados["janela"]

    add("# Relatório de limpeza da base")
    add("")
    add("Gerado por `python -m src.limpeza`. Arquivos lidos **somente** de")
    add("`dados/brutos/` (nenhum original alterado — prova na seção 2).")
    add("")
    add(f"* Data de referência da janela: **{dados['data_referencia'].isoformat()}** "
        f"(janela de 7 dias: {janela_i.isoformat()} a {janela_f.isoformat()})")
    add(f"* Processos identificados: **{dados['n_processos']}** | "
        f"não identificados: **{dados['n_nao_identificados']}** | "
        f"eventos: **{dados['contagem']['ok'] + dados['contagem']['corrigido'] + dados['contagem']['duvida'] + dados['contagem']['descartado']}**")
    add("")

    # 1. Resumo dos eventos
    add("## 1. Resumo dos eventos (`pagamentos.json`)")
    add("")
    add("| status     | qtd | significado |")
    add("| ---------- | --- | ----------- |")
    c = dados["contagem"]
    add(f"| importado (ok) | {c['ok']} | entrou no total sem correção |")
    add(f"| corrigido  | {c['corrigido']} | entrou DEPOIS de uma correção (ver §3) |")
    add(f"| dúvida     | {c['duvida']} | fora do total, aguardando decisão/tribunal (ver §5) |")
    add(f"| descartado | {c['descartado']} | não recuperável nesta rodada (ver §4) |")
    add("")

    # 2. Integridade
    add("## 2. Integridade dos originais (SHA-256 antes × depois)")
    add("")
    add("| arquivo | antes = depois | SHA-256 (12 primeiros) |")
    add("| ------- | -------------- | ---------------------- |")
    for nome in dados["hashes_antes"]:
        igual = dados["hashes_antes"][nome] == dados["hashes_depois"][nome]
        add(f"| `{nome}` | {'✅ idêntico' if igual else '❌ ALTERADO'} | "
            f"`{dados['hashes_antes'][nome][:12]}…` |")
    add("")
    add("> Conclusão: **nenhum arquivo original foi modificado** (a rotina só")
    add("> leitura bytes; qualquer mudança aborta a execução).")
    add("")

    # 3. Correções
    add("## 3. O que foi CORRIGIDO (e por quê)")
    add("")
    for p in sorted(processos.values(), key=lambda p: p.exibicao):
        if p.status not in ("ok", "corrigido") or not p.motivos:
            continue
        add(f"* **{p.exibicao}** (tribunal:{p.linha_tribunal} / hub:{p.linha_hub}):")
        for m in p.motivos:
            add(f"    * {m}")
    corrigidos_ev = [e for e in eventos if e.status == "corrigido"]
    if corrigidos_ev:
        add("")
        add("**Eventos corrigidos:**")
        for e in corrigidos_ev:
            add(f"* `pagamentos.json:{e.linha}` → {e.exibicao or '—'}, "
                f"data={e.data.isoformat() if e.data else '—'}, "
                f"valor={fmt(e.valor)} — {'; '.join(e.motivos)}")
    add("")

    # 4. Descartados
    add("## 4. O que foi DESCARTADO (e por quê)")
    add("")
    desc = [e for e in eventos if e.status == "descartado"]
    if desc:
        for e in desc:
            add(f"* `pagamentos.json:{e.linha}` — {'; '.join(e.motivos)} "
                f"(registro original: `{json.dumps(e.bruto, ensure_ascii=False)}`)")
    else:
        add("* nenhum")
    add("")

    # 5. Dúvidas
    add("## 5. O que ficou em DÚVIDA (não entrou no total / na base)")
    add("")
    if nao_identificados:
        add("**Processos não identificáveis:**")
        for n in nao_identificados:
            add(f"* `tribunal.csv:{n['linha']}` — `{n['bruto']}`: {n['motivo']}. "
                f"Registro: ente={n['ente']!r}, data={n['data']}, valor={n['valor']}. "
                f"**Precisa reaver com o tribunal** (não recuperável localmente).")
        add("")
    duvidas_p = [p for p in processos.values() if p.status == "duvida"]
    if duvidas_p:
        add("**Processos marcados como dúvida:**")
        for p in duvidas_p:
            add(f"* **{p.exibicao}** — {'; '.join(p.motivos)}")
        add("")
    duvidas_e = [e for e in eventos if e.status == "duvida"]
    if duvidas_e:
        add("**Eventos em dúvida:**")
        for e in duvidas_e:
            add(f"* `pagamentos.json:{e.linha}` — {'; '.join(e.motivos)}")
    add("")

    # 6. Reconciliação
    add("## 6. Reconciliação: hub × base confiável")
    add("")
    add("| processo | total no hub | total conferido | diferença (hub − base) |")
    add("| -------- | ------------ | --------------- | ---------------------- |")
    for p in sorted(processos.values(), key=lambda p: p.exibicao):
        if p.total_hub is None:
            continue
        dif = p.total_hub - p.total_base
        if dif == 0:
            celula = fmt(dif)
        elif dif.copy_abs() < Decimal("0.005"):
            # Diferença real mas inferior a 1 centavo: é o artefato de ponto
            # flutuante do hub.csv (4000.2999999999997) — prova do D8.
            celula = "≈ 0,00 (artefato de float — D8)"
        else:
            celula = f"{fmt(dif)} ⚠️"
        add(f"| {p.exibicao} | {fmt(p.total_hub)} | {fmt(p.total_base)} | "
            f"{celula} |")
    add(f"| **TOTAL** | **{fmt(dados['total_hub'])}** | "
        f"**{fmt(dados['total_base'])}** | "
        f"**{fmt(dados['total_hub'] - dados['total_base'])}** |")
    add("")
    add("As causas de cada diferença estão no `RELATORIO.md` (D2 = eventos")
    add("perdidos; D3 = duplicados) e, linha a linha, no `base_eventos.csv`.")
    add("")

    # 7. Prazos
    add("## 7. Prazos: regra constitucional × sistema")
    add("")
    add("| processo | data (tribunal) | prazo pela regra | prazo no hub | status |")
    add("| -------- | --------------- | ---------------- | ------------ | ------ |")
    for p in sorted(processos.values(), key=lambda p: p.exibicao):
        if not p.prazo_legal:
            continue
        hub = p.prazo_hub.isoformat() if p.prazo_hub else "—"
        ok = "✅" if p.prazo_hub in (None, p.prazo_legal) else "❌ ERRADO"
        add(f"| {p.exibicao} | {p.data_tribunal.isoformat() if p.data_tribunal else '—'} | "
            f"{p.prazo_legal.isoformat()} | {hub} | {ok} |")
    add("")
    add("Os ❌ são o problema **D1** do diagnóstico (sistema soma +2 anos sempre).")
    add("")

    # 8. Codificações
    add("## 8. Codificação × documentação")
    add("")
    add("| arquivo | encontrado | `DOCUMENTACAO_TRIBUNAL.md` diz |")
    add("| ------- | ---------- | ------------------------------ |")
    add(f"| `hub.csv` | {dados['encoding']['hub.csv']} | UTF-8 |")
    add(f"| `tribunal.csv` | {dados['encoding']['tribunal.csv']} | UTF-8 |")
    add(f"| `pagamentos.json` | {dados['encoding']['pagamentos.json']} | UTF-8 |")
    add("")
    add("O fallback Latin-1 do `tribunal.csv` é automático (D7 da documentação).")

    (saida / "relatorio_limpeza.md").write_text("\n".join(L) + "\n",
                                                 encoding="utf-8")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def main(argv: list[str] | None = None) -> int:
    # Console Windows (cp1252) não imprime emoji/acentos → força UTF-8 na saída
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass

    parser = argparse.ArgumentParser(description="Limpeza da base de precatórios")
    parser.add_argument("--brutos", type=Path, default=BRUTOS_PADRAO)
    parser.add_argument("--saida", type=Path, default=SAIDA_PADRAO)
    parser.add_argument("--data-referencia", type=str, default=None,
                        help="AAAA-MM-DD (padrão: a maior data do arquivo)")
    args = parser.parse_args(argv)

    ref = date.fromisoformat(args.data_referencia) if args.data_referencia else None
    res = executar_limpeza(args.brutos, args.saida, ref)

    print("Integridade dos originais:", "OK ✅" if res["integro"] else "FALHOU ❌")
    print("Eventos:", res["n_eventos"], res["contagem_eventos"])
    print(f"Total hub  = {fmt(res['total_hub'])}")
    print(f"Total base = {fmt(res['total_base'])}")
    print(f"Diferença  = {fmt(res['total_hub'] - res['total_base'])}")
    print("Prazos errados no hub:", len(res["prazos_errados"]))
    for exib, hub, legal in res["prazos_errados"]:
        print(f"  - {exib}: hub {hub} × legal {legal}")
    print("Saídas em:", *res["saidas"], sep="\n  ")
    return 0


if __name__ == "__main__":
    sys.exit(main())
