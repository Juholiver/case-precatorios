# Relatório de limpeza da base

Gerado por `python -m src.limpeza`. Arquivos lidos **somente** de
`dados/brutos/` (nenhum original alterado — prova na seção 2).

* Data de referência da janela: **2026-11-24** (janela de 7 dias: 2026-11-18 a 2026-11-24)
* Processos identificados: **7** | não identificados: **1** | eventos: **22**

## 1. Resumo dos eventos (`pagamentos.json`)

| status     | qtd | significado |
| ---------- | --- | ----------- |
| importado (ok) | 9 | entrou no total sem correção |
| corrigido  | 5 | entrou DEPOIS de uma correção (ver §3) |
| dúvida     | 4 | fora do total, aguardando decisão/tribunal (ver §5) |
| descartado | 4 | não recuperável nesta rodada (ver §4) |

## 2. Integridade dos originais (SHA-256 antes × depois)

| arquivo | antes = depois | SHA-256 (12 primeiros) |
| ------- | -------------- | ---------------------- |
| `DOCUMENTACAO_TRIBUNAL.md` | ✅ idêntico | `f9978f28ea9e…` |
| `hub.csv` | ✅ idêntico | `d8847a90a8b9…` |
| `pagamentos.json` | ✅ idêntico | `59cf7aeb9ffb…` |
| `schema.sql` | ✅ idêntico | `16d830c34cad…` |
| `tribunal.csv` | ✅ idêntico | `8621d7c6ff4c…` |

> Conclusão: **nenhum arquivo original foi modificado** (a rotina só
> leitura bytes; qualquer mudança aborta a execução).

## 3. O que foi CORRIGIDO (e por quê)

* **0000123-62.2025.8.26.0053** (tribunal:2 / hub:2):
    * hub:2 número sem zeros à esquerda (123-62.2025.8.26.0053) — restaurado e DV confirmado
    * ente difere apenas em acentuação/caixa/espaço (tribunal='Prefeitura de São Paulo' hub='Prefeitura de Sao Paulo') — casado por normalização
    * data de apresentação divergente: hub gravou 2025-10-03, tribunal tem 2025-03-10 — mantida a do tribunal (fonte do dado original)
    * hub calculou prazo 2027-12-31 ≠ legal 2026-12-31 (regra do 2 de abril — RELATORIO, D1)
* **0000567-14.2025.8.13.0100** (tribunal:5 / hub:5):
    * ente difere apenas em acentuação/caixa/espaço (tribunal='Município de Rio Claro' hub='  Município de Rio Claro') — casado por normalização
    * hub calculou prazo 2027-12-31 ≠ legal 2026-12-31 (regra do 2 de abril — RELATORIO, D1)
* **0000891-95.2026.8.26.0200** (tribunal:7 / hub:7):
    * data de apresentação divergente: hub gravou 2026-03-04, tribunal tem 2026-04-03 — mantida a do tribunal (fonte do dado original)

**Eventos corrigidos:**
* `pagamentos.json:7` → 0100542-72.2024.5.02.0044, data=2026-11-19, valor=1.234,56 — valor em texto 'R$ 1.234,56' convertido para 1.234,56
* `pagamentos.json:10` → 0100542-72.2024.5.02.0044, data=2026-11-10, valor=700,00 — fora da janela documentada (2026-11-10 < 2026-11-18) — aceito com aviso
* `pagamentos.json:12` → 3456789-64.2026.8.01.9999, data=2026-11-24, valor=12,50 — valor em texto '12,5' convertido para 12,50
* `pagamentos.json:14` → 0000567-14.2025.8.13.0100, data=2026-11-21, valor=450,00 — data '21/11/2026' fora do ISO prometido — normalizada para 2026-11-21
* `pagamentos.json:17` → 0000567-14.2025.8.13.0100, data=2026-11-22, valor=333,33 — espaços sobrando no número removidos (trim)

## 4. O que foi DESCARTADO (e por quê)

* `pagamentos.json:5` — repetição exata do evento da linha 4 (janela de 7 dias/reprocesso) — não somado (registro original: `{"numero_processo": "0000123-62.2025.8.26.0053", "data_pagamento": "2026-11-21", "valor": 3000.0, "ente_devedor": "Prefeitura de São Paulo"}`)
* `pagamentos.json:6` — sem campo valor: não dá para inventar o número (registro original: `{"numero_processo": "0000123-62.2025.8.26.0053", "data_pagamento": "2026-11-22", "ente_devedor": "Prefeitura de São Paulo"}`)
* `pagamentos.json:9` — repetição exata do evento da linha 8 (janela de 7 dias/reprocesso) — não somado (registro original: `{"numero_processo": "0100542-72.2024.5.02.0044", "data_pagamento": "2026-11-23", "valor": 5000.0, "ente_devedor": "Estado de Minas Gerais"}`)
* `pagamentos.json:15` — sem numero_processo: impossível vincular (registro original: `{"data_pagamento": "2026-11-18", "valor": 1500.0, "ente_devedor": "Município de Rio Claro"}`)

## 5. O que ficou em DÚVIDA (não entrou no total / na base)

**Processos não identificáveis:**
* `tribunal.csv:9` — `1,23456202581302E+16`: notação científica: dígitos perdidos na conversão (Excel). Registro: ente='Universidade Federal de Minas Gerais', data=12/01/2025, valor=98.765,43. **Precisa reaver com o tribunal** (não recuperável localmente).

**Processos marcados como dúvida:**
* **0100542-72.2024.5.02.0044** — tribunal:8 repete o processo com outro valor_devido (99.999,00) — qual está correto?; ente difere apenas em acentuação/caixa/espaço (tribunal='Estado de Minas Gerais' hub='ESTADO DE MINAS GERAIS ') — casado por normalização
* **1234567-90.2026.8.19.0077** — hub:6 dígito verificador não confere (módulo 97): número provavelmente digitado/trocado errado; tribunal:6 dígito verificador não confere (módulo 97): número provavelmente digitado/trocado errado; ente ausente no tribunal — preenchido com o cadastro do hub
* **0000456-03.2026.4.01.0055** — tribunal:10 linha incompleta (sem prazo_legal) — prazo recalculado pela regra; processo só existe no tribunal (sem linha no hub); veio no tribunal.csv mas não está cadastrado no hub

**Eventos em dúvida:**
* `pagamentos.json:11` — fora da janela documentada (2026-11-17 < 2026-11-18) — aceito com aviso; valor negativo (-5.000,00) sem regra definida (estorno?) — fora do total
* `pagamentos.json:16` — processo 0000567-99.2025.8.13.0100 não existe no hub nem no tribunal.csv (órfão) — confirmar origem; nota: dígito verificador não confere (módulo 97): número provavelmente digitado/trocado errado
* `pagamentos.json:21` — nota: dígito verificador não confere (módulo 97): número provavelmente digitado/trocado errado; data ilegível/inexistente ('2026-11-31')
* `pagamentos.json:23` — processo 9999999-10.2026.8.26.9999 não existe no hub nem no tribunal.csv (órfão) — confirmar origem

## 6. Reconciliação: hub × base confiável

| processo | total no hub | total conferido | diferença (hub − base) |
| -------- | ------------ | --------------- | ---------------------- |
| 0000123-62.2025.8.26.0053 | 0,00 | 15.500,50 | -15.500,50 ⚠️ |
| 0000567-14.2025.8.13.0100 | 80.000,00 | 80.783,33 | -783,33 ⚠️ |
| 0000891-95.2026.8.26.0200 | 1.200,00 | 1.200,00 | 0,00 |
| 0100542-72.2024.5.02.0044 | 10.700,00 | 6.934,56 | 3.765,44 ⚠️ |
| 1234567-90.2026.8.19.0077 | 4.000,30 | 4.000,30 | ≈ 0,00 (artefato de float — D8) |
| 3456789-64.2026.8.01.9999 | -5.000,00 | 12,50 | -5.012,50 ⚠️ |
| **TOTAL** | **90.900,30** | **108.431,19** | **-17.530,89** |

As causas de cada diferença estão no `RELATORIO.md` (D2 = eventos
perdidos; D3 = duplicados) e, linha a linha, no `base_eventos.csv`.

## 7. Prazos: regra constitucional × sistema

| processo | data (tribunal) | prazo pela regra | prazo no hub | status |
| -------- | --------------- | ---------------- | ------------ | ------ |
| 0000123-62.2025.8.26.0053 | 2025-03-10 | 2026-12-31 | 2027-12-31 | ❌ ERRADO |
| 0000456-03.2026.4.01.0055 | 2026-04-20 | 2028-12-31 | — | ✅ |
| 0000567-14.2025.8.13.0100 | 2025-03-05 | 2026-12-31 | 2027-12-31 | ❌ ERRADO |
| 0000891-95.2026.8.26.0200 | 2026-04-03 | 2028-12-31 | 2028-12-31 | ✅ |
| 0100542-72.2024.5.02.0044 | 2024-06-15 | 2026-12-31 | 2026-12-31 | ✅ |
| 1234567-90.2026.8.19.0077 | 2026-09-15 | 2028-12-31 | 2028-12-31 | ✅ |
| 3456789-64.2026.8.01.9999 | 2026-05-05 | 2028-12-31 | 2028-12-31 | ✅ |

Os ❌ são o problema **D1** do diagnóstico (sistema soma +2 anos sempre).

## 8. Codificação × documentação

| arquivo | encontrado | `DOCUMENTACAO_TRIBUNAL.md` diz |
| ------- | ---------- | ------------------------------ |
| `hub.csv` | UTF-8 conforme documentado | UTF-8 |
| `tribunal.csv` | Latin-1 (documentação diz UTF-8 — divergência D7) | UTF-8 |
| `pagamentos.json` | UTF-8 conforme documentado | UTF-8 |

O fallback Latin-1 do `tribunal.csv` é automático (D7 da documentação).
