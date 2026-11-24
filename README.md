# Case técnico — precatórios: limpeza e reconciliação da base

Repositório do case "engenharia de software júnior" (precatórios). Contém o
**diagnóstico + prevenção + dúvidas** (`RELATORIO.md`), a **rotina de limpeza**
em Python, os **testes** e o **SQL de prevenção**.

> **Nota de integridade:** o enunciado (`case.pdf`) chegou **sem os arquivos de
> dados**. Os arquivos de `dados/brutos/` foram **gerados sinteticamente** por
> `scripts/gerar_dados_sinteticos.py`, reproduzindo o fluxo do enunciado com os
> problemas descritos nele plantados de forma verificável (incluindo os totais
> contaminados do hub). A metodologia de análise é a mesma que seria usada com
> os dados reais. Ver `GUIA_ENTREVISTA.md` (seção "gabarito") para a lista dos
> problemas plantados.

## Estrutura

```
case-precatorios/
├── RELATORIO.md            # entregável 1: diagnóstico, prevenção e dúvidas
├── GUIA_ENTREVISTA.md      # guia de estudo para a entrevista (conceitos, Q&A)
├── README.md               # este arquivo
├── dados/brutos/           # verdade de entrada — SOMENTE LEITURA (nunca editado)
│   ├── pagamentos.json     # eventos diários (22)
│   ├── tribunal.csv        # carteira semanal (Latin-1, ';')
│   ├── hub.csv             # exportação do sistema (UTF-8, ',')
│   ├── DOCUMENTACAO_TRIBUNAL.md  # spec prometida (diverge da realidade)
│   └── schema.sql          # banco atual (sem restrições)
├── src/
│   ├── regras.py           # regras puras: CNJ, prazo, datas, valores, nomes
│   └── limpeza.py          # pipeline ponta a ponta + CLI
├── tests/                  # 91 testes (pytest)
├── sql/migracao_prevencao.sql  # entregável 2 (prevenção no banco)
├── scripts/gerar_dados_sinteticos.py  # regenera dados/brutos
└── saida/                  # saídas da última execução
    ├── base_confiavel.csv      # base confiável (7 processos, status+motivos)
    ├── base_eventos.csv        # rastro evento a evento (22 linhas)
    └── relatorio_limpeza.md    # relatório: corrigidos/descartados/dúvidas
```

## Como rodar

Requisitos: Python 3.10+ (testado em 3.12) e `pytest`.

```bash
# 1) limpeza: lê dados/brutos/ (sem alterar) e gera saida/
python -m src.limpeza

# 2) testes: 91 testes das regras de maior risco + integridade + banco
python -m pytest

# opcional: regenerar os dados sintéticos (apaga e recria dados/brutos)
python scripts/gerar_dados_sinteticos.py
```

Saída esperada da limpeza (bate com o `RELATORIO.md`):

```
Integridade dos originais: OK ✅
Eventos: 22 {'ok': 9, 'corrigido': 5, 'duvida': 4, 'descartado': 4}
Total hub  = 90.900,30
Total base = 108.431,19
Diferença  = -17.530,89
Prazos errados no hub: 2
```

## Garantias

- **Originais intocáveis:** a rotina só abre `dados/brutos/` em leitura de
  bytes e compara SHA-256 antes × depois; qualquer mudança aborta (testado em
  `tests/test_limpeza.py`).
- **Dinheiro em `Decimal`:** nunca `float` — o `4000.2999999999997` do hub não
  se repete na base nova.
- **Nada some em silêncio:** cada evento/processo recebe status
  (`ok`/`corrigido`/`descartado`/`duvida`) **com motivo e linha de origem**.
- **Banco recusa estado inválido:** `sql/migracao_prevencao.sql` tem UNIQUE,
  FOREIGN KEY, CHECK (datas ISO, CNJ 20 dígitos, moeda em centavos) e fila de
  rejeição — todo o cenário é provado por `tests/test_banco.py`.

## Como a IA foi usada e verificada

**Uso:** o enunciado em PDF foi extraído com IA (leitura de página digitalizada);
a geração dos dados sintéticos, do código, dos testes e dos documentos foi
assistida por IA, sempre com revisão e decisões do desenvolvedor.

**Verificação independente (o que a IA não pode "inventar"):**

1. **Algoritmo do DV do CNJ** conferido contra número publicado pelo próprio
   CNJ (`0920372-10.2015.8.12.0001` → resto 1 no módulo 97) e por duas fontes
   independentes — o teste `test_numero_publicado_pelo_cnj_e_valido` repete a prova.
2. **Números do relatório** recalculados com `Decimal` fora da IA e reproduzidos
   pela rotina (`python -m src.limpeza`) — se divergirem, `tests/test_limpeza.py`
   falha (totais, contagens e prazos são asserções fixas).
3. **91 testes automatizados** cobrindo as regras de maior risco; a suíte roda
   em <1s e qualquer regressão fica vermelha.
4. **Comportamento do SQLite** (normalização de datas, `NULL` em `CHECK`)
   medido empiricamente antes de escrever o SQL — o `GLOB` que protege as datas
   existe porque o teste real mostrou que `date('03/04/2026')` devolve `NULL`.
5. **Histórico de commits** granular no Git, com mensagens explicando o porquê
   de cada mudança.

## Como reproduzir o diagnóstico

Cada afirmação do `RELATORIO.md` cita `arquivo:linha` — abra o arquivo em
`dados/brutos/` e confira. Os números da reconciliação aparecem em
`saida/relatorio_limpeza.md` (§6) e são reproduzidos por `python -m src.limpeza`.
