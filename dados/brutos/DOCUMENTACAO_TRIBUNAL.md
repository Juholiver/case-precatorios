# Documentação dos arquivos — troca com o hub

Fonte: equipe de sistemas do tribunal
Última atualização: 02/11/2026
Contato: sistemas@tribunal.example

---

## 1. `pagamentos.json` — diário, às 06h00

- Codificação: **UTF-8** (sem BOM).
- Estrutura: array JSON. Cada elemento contém:

| campo         | tipo   | descrição                                                                                                     |
| ------------- | ------ | ------------------------------------------------------------------------------------------------------------- |
| `id_evento`   | string | chave **única** do evento no tribunal. O hub usa essa chave para não importar o mesmo evento duas vezes.       |
| `numero_processo` | string | número no padrão CNJ `NNNNNNN-DD.AAAA.J.TR.OOOO`, com zeros à esquerda preservados.                          |
| `data_pagamento`  | string | data no formato **ISO `AAAA-MM-DD`**.                                                                       |
| `valor`       | number | valor em reais, **numérico**, ponto decimal (ex.: `1234.56`).                                                 |
| `ente_devedor`| string | nome do ente devedor.                                                                                         |

- O arquivo contém **somente os eventos dos últimos 7 dias**.
- Como a janela é de 7 dias, o mesmo evento pode aparecer em arquivos de dias
  consecutivos — mas sempre com o **mesmo `id_evento`**, que é a chave de idempotência.

## 2. `tribunal.csv` — semanal, às segundas-feiras

- Codificação: **UTF-8**.
- Separador: **vírgula** (`,`).
- Colunas: `numero_processo`, `ente_devedor`, `data_apresentacao`, `valor_devido`, `prazo_legal`.
- Datas no formato **ISO `AAAA-MM-DD`**.
- Valores numéricos com **ponto decimal** (ex.: `150000.00`).
- Uma linha por processo; nenhum campo repetido entre linhas.

## 3. `hub.csv` — exportação diária do sistema

- Codificação UTF-8, separador vírgula.
- Colunas: `numero_processo`, `ente_devedor`, `data_apresentacao`, `total_pago`, `prazo_calculado`.
- `total_pago` já considera **todos** os eventos de pagamento importados daquele processo.
- `prazo_calculado` é apurado pelo sistema conforme a regra do item 4 abaixo.
- Os números de processo vêm **exatamente como cadastrados** no hub.

## 4. Regra de prazo de pagamento (CF/88, art. 100, § 2º, com a EC 124/2022)

- Precação apresentado **até 2 de abril** de um ano → pagar até **31 de dezembro do ano seguinte**.
- Precação apresentado **depois de 2 de abril** → prazo passa para **31 de dezembro do ano subsequente ao seguinte**.

Exemplos:

| apresentado em | prazo       |
| -------------- | ----------- |
| 10/03/2025     | 31/12/2026  |
| 03/04/2026     | 31/12/2028  |

## 5. Convenções

- Números de processo **sempre com os 7 primeiros dígitos** (nunca cortar zeros à esquerda).
- Todos os arquivos em UTF-8, sem BOM.
- Nomes de entes devem ser mantidos como constam neste cadastro.
