# Case técnico — precatórios: diagnóstico, prevenção e dúvidas

> **Nota sobre os dados:** o enunciado (`case.pdf`) chegou sem os arquivos de
> dados. Para tornar o case executável, os arquivos de `dados/brutos/` foram
> **gerados sinteticamente** (em `scripts/gerar_dados_sinteticos.py`)
> reproduzindo fielmente o fluxo operacional do enunciado, com os problemas
> descritos no próprio enunciado plantados de forma verificável. A metodologia
> (evidência → impacto → causa/consequência) é a mesma que seria usada com os
> arquivos reais. Detalhes no `README.md`.

> **Como reproduzir as evidências:** os números `arquivo:linha` referem-se aos
> arquivos em `dados/brutos/` (um evento por linha no JSON; cabeçalho conta
> como linha 1 nos CSVs). A conferência de totais é reproduzida por
> `python -m src.limpeza` (gera `saida/`).

---

## 1. Diagnóstico

**Critério de ordenação:** gravidade = dano financeiro/jurídico direto ×
probabilidade de passar despercebido × dificuldade de correção depois.

### Tabela-resumo (do mais grave para o menos grave)

| #   | Problema                                                        | Evidência principal                              | Tipo                  |
| --- | --------------------------------------------------------------- | ------------------------------------------------ | --------------------- |
| D1  | Prazo constitucional calculado errado (soma sempre +2 anos)      | `hub.csv:2,5` vs `tribunal.csv:2,5`              | Causa                 |
| D2  | Importação descarta eventos em silêncio ("ignora e segue")       | `pagamentos.json:6,14-17,21,23` + totais do hub  | Causa                 |
| D3  | Sem idempotência: o mesmo evento soma 2 vezes (ou 7)             | `pagamentos.json:4-5,8-9`                         | Causa (raiz: D8/D7)   |
| D4  | Datas ambíguas (DD/MM × MM/DD) e serial do Excel                 | `tribunal.csv:5` e `2` vs `hub.csv:2,7`          | Causa                 |
| D5  | Reconciliação manual por string exata (sintoma relatado)         | `hub.csv:2,3,5` vs `tribunal.csv:2,3,5`          | Consequência (de D1-D4)|
| D6  | CNJ destruído pelo Excel (notação científica, dígitos perdidos)  | `tribunal.csv:9`                                 | Consequência (processo)|
| D7  | Documentação divergente dos arquivos reais                       | `DOCUMENTACAO_TRIBUNAL.md:16-33` vs arquivos     | Causa-raiz            |
| D8  | `schema.sql` sem restrições (UNIQUE/FK/tipos/auditoria)          | `schema.sql:5,7-10,13-18,20-25`                  | Causa-raiz            |

### Cadeia causal (como os problemas se ligam)

```
D7 documentação errada ──┬─→ D4 formatos mistos de data
                         ├─→ D3 confiança num "id_evento" que não existe
D8 schema frágil ────────┼─→ D3 sem UNIQUE ⇒ duplica
                         └─→ D2 sem tabela de rejeição ⇒ some mudo
D1 regra do prazo errada ──→ fila de priorização errada ⇒ risco constitucional
D2 + D3 + D4 ──────────────→ totais e datas errados
D6 Excel ──────────────────→ identificação do processo perdida
                └─────────────→ D5 "os números não batem" (é o SINTOMA,
                                não a causa — é por isso que ninguém soube
                                dizer onde nem por que)
```

---

### D1 — O sistema soma **2 anos sempre**: prazo constitucional errado (mais grave)

**Evidência.** A regra está documentada corretamente em
`DOCUMENTACAO_TRIBUNAL.md:45-46` e com exemplos em `:52-53`
(`10/03/2025 → 31/12/2026`; `03/04/2026 → 31/12/2028`). O tribunal ainda manda
o `prazo_legal` pronto em `tribunal.csv`. Confrontando com o que o sistema
calculou (`hub.csv`, coluna `prazo_calculado`):

| Processo | Apresentado (tribunal)  | Data gravada no hub | Prazo legal (`tribunal.csv`) | Prazo no hub (`hub.csv`)  | Veredicto                |
| -------- | ----------------------- | ------------------- | ---------------------------- | ------------------------- | ------------------------ |
| P1       | `10/03/2025` (linha 2)  | `2025-10-03` (L2)   | **31/12/2026** (L2)          | `2027-12-31` (L2)         | ERRADO — +1 ano          |
| P2       | `2024-06-15` (L3)       | `2024-06-15` (L3)   | 31/12/2026 (L3)              | `2026-12-31` (L3)         | ok                       |
| P3       | `05/05/2026` (L4)       | `2026-05-05` (L4)   | 31/12/2028 (L4)              | `2028-12-31` (L4)         | ok                       |
| P4       | `45721` = 05/03/2025 (L5)| `2025-03-05` (L5)  | **31/12/2026** (L5)          | `2027-12-31` (L5)         | ERRADO — +1 ano          |
| P5       | `15/09/2026` (L6)       | `2026-09-15` (L6)   | 31/12/2028 (L6)              | `2028-12-31` (L6)         | ok                       |
| P6       | `03/04/2026` (L7)       | `2026-03-04` (L7)   | 31/12/2028 (L7)              | `2028-12-31` (L7)         | "acerta" por anulação (ver D4) |

**Como isolei a causa** (dedução, não achismo): a linha **P4 tem a data
correta** (`2025-03-05`) e mesmo assim o prazo saiu `2027-12-31` — logo o erro
está na **regra**, não na data. E a hipótese de "comparação invertida do dia
2 de abril" (antes→+2, depois→+1) é **eliminada** porque P1, que o sistema
acha estar em outubro (após 2 abr), mostraria `2026-12-31`; o hub mostra
`2027-12-31`. A única regra que explica as 6 linhas é: **prazo = 31/12 de
(ano da data + 2), incondicionalmente**.

**Impacto no negócio.** P1 (R$ 150.000,00) e P4 (R$ 320.000,00) vencem em
**31/12/2026 — a 37 dias de hoje (24/11/2026)** e o sistema diz que vencem em
2027. A equipe prioriza a carteira pelo prazo (enunciado, passo 4): enquanto
resolve as "falsas urgências", os dois processos que realmente vencem saem do
radar → **pagamento em atraso = descumprimento do art. 100 da CF** (juros,
multa, desgaste com a Justiça). É o único problema do case com janela
contaminada — por isso é o mais grave.

**Causa ou consequência.** **Causa** de parte da divergência de priorização;
consequência de uma implementação incompleta da regra (provável leitura apenas
da primeira frase do art. 100 § 2º). Não é consequência de nenhum outro item
deste relatório.

---

### D2 — A importação descarta eventos em silêncio (passo 5: "ignora e segue")

**Evidência.** Em `pagamentos.json`, eventos que o script legado não consegue
importar — e que **ninguém vê**:

| Linha | Defeito                              | Evento                                                    |
| ----- | ------------------------------------ | --------------------------------------------------------- |
| 6     | sem campo `valor`                    | P1, 2026-11-22                                            |
| 14    | data fora do ISO (`21/11/2026`)      | P4, R$ 450,00                                             |
| 15    | sem `numero_processo`                | R$ 1.500,00                                               |
| 16    | CNJ com DV inválido (`-99.`)         | P4, R$ 2.222,22                                           |
| 17    | espaço sobrando no fim do CNJ        | P4, R$ 333,33                                             |
| 21    | data inexistente (`2026-11-31`)      | P5, R$ 999,99                                             |
| 7, 12 | valor em texto (`"R$ 1.234,56"`, `"12,5"`) | P2 e P3                                            |
| 23    | processo órfão (não existe em nada)  | R$ 1.200,00                                               |

Resultado materializado na exportação: `hub.csv:5` mostra `total_pago=80000.0`
para P4, mas a soma legítima é **R$ 80.783,33** (−783,33 perdidos); `hub.csv:2`
mostra **`0.00`** para P1 — o hub acha que R$ 15.500,50 de pagamentos nunca
aconteceram. `DOCUMENTACAO_TRIBUNAL.md:39` promete "`total_pago` já considera
**todos** os eventos" — a promessa é violada sem nenhum aviso. A
`schema.sql:20-25` tem uma tabela `importacoes` que nem registra quantos
eventos foram lidos, inseridos ou rejeitados.

**Impacto no negócio.** Totais **subestimados sem sinal**: precatório que já
foi pago consta como devendo → o operador corrige "por cima", paga de novo ou
atrasa a quitação de outro processo. Hoje a diferença total entre a soma
correta (R$ 108.431,19) e o hub (R$ 90.900,30) é de **R$ 17.530,89** — e nada
avisa que ela existe. Pior que o valor é a **cegueira**: sem rejeição
auditável, é impossível dizer *onde* nem *por quê* (é exatamente a queixa da
operação).

**Causa ou consequência.** **Causa** direta da divergência hub × soma real.
É consequência de **D8** (sem tabela de rejeição/erros no banco) e de **D7**
(o script foi escrito conforme a documentação, que promete campos/formatos que
não existem).

---

### D3 — Sem idempotência: o mesmo evento soma duas (ou sete) vezes

**Evidência.** Eventos **exatos** repetidos no próprio arquivo:
`pagamentos.json:4` e `:5` (P1, 2026-11-21, R$ 3.000,00) e `:8` e `:9`
(P2, 2026-11-23, R$ 5.000,00). O mecanismo estrutural está no enunciado: o
arquivo diário cobre **os últimos 7 dias** (`DOCUMENTACAO_TRIBUNAL.md:22-24`),
ou seja, todo evento viaja **7 vezes** antes de sumir; e, quando a importação
falha no meio, "o operador roda o script de novo com o mesmo arquivo" — que
repete tudo de novo. A documentação (`:16`) garante que existe `id_evento`
único para evitar isso: **o campo não existe em nenhum dos 22 eventos do
arquivo**. O banco também não protege: `schema.sql:13-18` (`pagamentos`) não
tem UNIQUE em nada, nem coluna de chave do evento.

Resultado materializado: `hub.csv:3` → P2 com `total_pago=10700.0` enquanto a
soma correta é **R$ 6.934,56** — +R$ 5.000,00 de duplicata e −R$ 1.234,56
perdidos em D2, mascarando-se num "só está meio errado".

**Impacto no negócio.** Super-registro de pagamentos → sistema aprova
**segundo pagamento** sobre o mesmo evento (dinheiro saindo duas vezes; se
recuperar é judicialização) e a conta oficial com o tribunal não fecha. Com a
janela de 7 dias, o risco não é +1 evento: é **multiplicador até ×7**, piorado
a cada reexecução manual.

**Causa ou consequência.** **Causa** da divergência (lado de cima). Consequência
de **D8** (sem UNIQUE/chave de evento) e de **D7** (segurança falsa: todos
confiavam num `id_evento` inexistente). É também consequência do **processo**
do passo 2 (reexecutar às cegas sem deduplicação).

---

### D4 — Datas ambíguas (DD/MM × MM/DD) e serial do Excel

**Evidência.**

1. `tribunal.csv:2` traz `10/03/2025` (10 de **março**, padrão brasileiro);
   `hub.csv:2` gravou `2025-10-03` (3 de **outubro**) — o mesmo campo, dois
   significados diferentes.
2. `tribunal.csv:7` traz `03/04/2026` (3 de **abril**, depois de 2 abr);
   `hub.csv:7` gravou `2026-03-04` (4 de **março**, antes de 2 abr) — trocou
   até o ramo da regra do prazo. Os erros **se anularam no resultado**
   (`2028-12-31` = legal), mas a data gravada continua errada — prova de que
   conferir só o número final não acha o problema.
3. `tribunal.csv:5` traz `45721` — um **serial do Excel** (dias desde
   30/12/1899 = 05/03/2025), não uma data.
4. `tribunal.csv:3` usa ISO (`2024-06-15`) enquanto as demais linhas usam
   DD/MM/AAAA — **formatos mistos dentro do mesmo arquivo**, tudo contra o
   que `DOCUMENTACAO_TRIBUNAL.md:31` promete (`datas no formato ISO`).

**Impacto no negócio.** O prazo (D1) é **calculado a partir da data de
apresentação**: uma data trocada de mês muda o ramo da regra constitucional.
Além disso, quebra a auditoria: ninguém consegue provar qual data é a oficial
sem voltar ao tribunal, e o P6 mostra que até a conferência humana passaria
(erro mascarado).

**Causa ou consequência.** **Causa** do prazo errado do P1 (composto com D1)
e de gravações incorretas. Consequência de **D7** (documentação manda ISO, mas
ninguém valida na entrada) e do **processo** (serial surgiu de salvar/abrir no
Excel — mesmo caminho do D6).

---

### D5 — Reconciliação manual por string exata (é o sintoma relatado, não a causa)

**Evidência.** O operador compara `tribunal.csv` × `hub.csv` olhando **nome do
ente e número do processo exatamente como estão escritos** (enunciado, passo 3).
Com os dados atuais, essa comparação "acusa divergência" em quase toda linha —
**falsos positivos**:

| Linha     | `tribunal.csv`                        | `hub.csv`                             | Divergência de fachada    |
| --------- | ------------------------------------- | ------------------------------------- | -------------------------- |
| P1 (L2/L2)| `0000123-62.2025.8.26.0053` / `Prefeitura de São Paulo` | `123-62.2025.8.26.0053` / `Prefeitura de Sao Paulo` | zeros cortados + acento |
| P2 (L3/L3)| `Estado de Minas Gerais`             | `ESTADO DE MINAS GERAIS `             | caixa alta + espaço final  |
| P4 (L5/L5)| `Município de Rio Claro`             | `  Município de Rio Claro`            | 2 espaços à esquerda       |
| P5 (L6/L6)| ente **vazio** (`tribunal.csv:6`)     | `Estado do Rio de Janeiro`            | nome faltando              |

Enquanto isso, a comparação **nunca olha datas, valores e prazos** — então as
divergências **reais** (D1, D2, D3, D4) passam batidas. E há casos que
nenhuma comparação de string resolve: `tribunal.csv:8` repete P2 com **outro
valor** (`99.999,00` vs `89.500,00` na linha 3) — qual está certo?; e
`tribunal.csv:10` traz um processo (P8) que **não existe no hub** (o hub só tem
6 linhas), invisível para a conferência.

**Impacto no negócio.** O relatório "os números não batem" vira uma briga
sobre acento e espaço, gera retrabalho de digitação — e continua **sem**
detectar que P1 está com total zero e P4 com prazo errado. Custo de tempo +
falsa sensação de conferência feita.

**Causa ou consequência.** **Consequência** de D1-D4 (quem compara não tem
ferramenta para ver a divergência certa) e do processo manual (passo 3). É
também **causa** do retrabalho operacional.

---

### D6 — CNJ destruído pelo Excel (notação científica, 15 dígitos)

**Evidência.** `tribunal.csv:9` não tem número de processo: tem
`1,23456202581302E+16`. O CNJ (20 dígitos, tratado como número) perdeu os
zeros à esquerda, virou ponto flutuante e o Excel exibiu **15 dígitos
significativos** — os demais foram arredondados. Completar com zeros à
esquerda (a "regra" de `DOCUMENTACAO_TRIBUNAL.md:57`) não resolve: os dígitos
perdidos estão no **meio/fim** da chave. Ressuscitar às cegas pode produzir um
CNJ matematicamente válido que aponte para **outro processo real**.

**Impacto no negócio.** Processo de R$ 98.765,43 sem identificação confiável:
ou fica divergente para sempre, ou — pior — é remanejado para o processo errado
e o dinheiro abate dívida de terceiro. Só o tribunal pode reaver o original.

**Causa ou consequência.** **Consequência** do processo (passo 3: abrir e
salvar no Excel); **causa** de divergência permanente na comparação (D5) e de
um evento que a importação não enxerga (D2).

---

### D7 — A documentação não descreve os arquivos (causa-raiz)

**Evidência.** `DOCUMENTACAO_TRIBUNAL.md` × realidade:

| Documentação diz                                     | Linha | Realidade nos arquivos                                             |
| ---------------------------------------------------- | ----- | ------------------------------------------------------------------ |
| evento tem `id_evento` único, base da idempotência   | `:16,:23-24` | **não existe** em nenhum evento (`pagamentos.json`)           |
| `valor` é `number` com ponto                         | `:19` | texto `"R$ 1.234,56"` e `"12,5"` (`pagamentos.json:7,12`)          |
| datas ISO                                            | `:18,:31` | DD/MM/AAAA, serial `45721`, uma linha ISO só (`tribunal.csv`)      |
| `tribunal.csv` é UTF-8 com **vírgula**               | `:28-29` | Latin-1 com **ponto-e-vírgula** (lê-Lo como UTF-8 dá erro/mojibake)|
| `total_pago` considera todos os eventos              | `:39` | perde e duplica (D2/D3)                                            |
| números vêm **exatamente** como cadastrados          | `:41` | hub tem zeros cortados (`hub.csv:2`)                               |

**Impacto no negócio.** Toda a automação foi escrita **confiando na spec**
(exigir `id_evento`, `fromisoformat`, `float(valor)`): quem programa, quem
opera e quem audita seguem uma descrição que não é a realidade. É a semente de
D2, D3 e D4.

**Causa ou consequência.** **Causa-raiz** de D3 (confiança no `id_evento`),
D4 (formatos mistos passam porque a doc diz que é tudo ISO e nada valida) e de
parte de D2. Não é consequência de mais nada — é falha de dono do contrato de
dados.

---

### D8 — `schema.sql` não impõe nenhuma restrição (causa-raiz)

**Evidência.** `dados/brutos/schema.sql`:

- `:5` — `numero_processo TEXT` **sem UNIQUE** → processo duplicado entra
  (base do D3);
- `:7` — `data_apresentacao TEXT` → aceita `45721` e `03/04/2026` (D4);
- `:8` — `valor_devido TEXT` → dinheiro como texto (`150.000,00`);
- `:10` — `total_pago REAL` → ponto flutuante em dinheiro: `hub.csv:6` exibe
  `4000.2999999999997`;
- `:13-18` — `pagamentos` sem `FOREIGN KEY`, sem chave do evento, `valor REAL`
  → aceita evento órfão (D2), negativo sem regra (D2) e repetição (D3);
- `:20-25` — `importacoes` sem contadores (`lidos/inseridos/rejeitados`) nem
  payload: **não há como reconstruir o que aconteceu numa importação**.

**Impacto no negócio.** O banco aceita **qualquer estado inválido**: a
confiança dependia 100% do script e da disciplina manual. Cada problema de
dinheiro acima só persistiu porque a última linha de defesa (o banco) também
não defendia.

**Causa ou consequência.** **Causa-raiz** estrutural de D2 e D3 (e coadjuvante
de D4). É consequência de uma evolução sem governança do schema — mas no
diagnóstico ela entra como origem, não como sintoma.

---

## 2. Prevenção

> O SQL completo está em [`sql/migracao_prevencao.sql`](sql/migracao_prevencao.sql)
> e é **testado** por `tests/test_banco.py` (aplica o schema antigo + a
> migração numa base temporária e prova que cada erro do diagnóstico agora
> vira `ConstraintError`/`ForeignKeyError`).

### 2.1 No processo (quem faz o quê)

1. **Matou o Excel no caminho crítico.** `tribunal.csv` passa a ser conferido
   em visualizador de texto/planilha que **não regrava** o arquivo. Se o Excel
   for inevitável: importar via *Dados → De texto/CSV* com as colunas de
   processo **tipadas como texto**, nunca "abrir e salvar".
2. **Validador de recebimento antes de conferir.** Ao chegar, o arquivo passa
   por um checador automático (encoding, separador, colunas, formatos, CNJ
   mod 97, datas) contra `DOCUMENTACAO_TRIBUNAL.md` — o arquivo **não entra no
   fluxo** se divergir da spec; a divergência vira alerta para o dono do
   contrato (resolve o silêncio de D7).
3. **Reconciliação automática semanal** em vez de olho nu: relatório
   tribunal × hub × pagamentos **por CNJ canônico**, comparando também
   **datas, prazos e valores** (hoje só compara-se nome e número — passo 3).
   Com fechamento assinado ("divergências aceitas: X, motivo: Y").
4. **Fila de exceções com SLA.** Todo evento/processo rejeitado gera alerta
   (e-mail, o mesmo canal do fluxo atual) e item na fila de tratamento; nada
   de "ignora e segue". Rejeição sem tratamento no prazo escala para a
   liderança.
5. **Reimportação é operação controlada.** Reprocessar arquivo exige
   registro de quem/porquê — e só é seguro porque ficou idempotente (2.2).

### 2.2 No script de importação

1. **Idempotência por chave dupla** (resolve D3):
   - primária: `id_evento` — exigir no contrato com o tribunal (a doc já
     promete; agora passa a ser validado na entrada);
   - reserva: `sha256(numero_processo_normalizado | data | valor | tipo)` —
     se o tribunal não mandar `id_evento`, o MESMO evento sempre gera a MESMA
     chave;
   - gravação com `INSERT ... ON CONFLICT(id_evento) DO NOTHING` — repetição
     vira contagem de `duplicados`, não soma.
   - mais o hash do **arquivo** (`importacao.hash_arquivo`): reprocessar o
     mesmo arquivo do passo 2 do fluxo vira *no-op* auditável.
2. **Transação total + falha ruidosa.** Importa tudo ou nada; qualquer
   exceção ⇒ `ROLLBACK` + `status='falhou'` + alerta. Nunca mais efeito
   parcial silencioso (D2).
3. **Validação estrita antes de gravar** (cada falha ⇒ `rejeicao` com motivo,
   linha e payload original, para corrigir e reprocessar sem pedir o arquivo
   de novo):
   - CNJ normalizado (20 dígitos) **e** DV conferido por módulo 97;
   - `trim()` no número e `casefold()`+remoção de acento no nome **apenas
     para casar** (o dado gravado continua fiel);
   - data ISO estrita + dentro da janela de 7 dias (fora ⇒ aviso, não some);
   - valor em `decimal.Decimal`, `> 0`; negativo ⇒ tabela de **estornos** com
     motivo (nunca somado no total);
   - processo deve existir ou ir para exceção (sem total órfão).
4. **Relatório obrigatório de importação:** arquivo, hash, lidos, inseridos,
   duplicados, rejeitados (com motivos), total por processo — e **exit code
   ≠ 0** se rejeitados > tolerância, para o orquestrador alertar.
5. **Decimal em todo cálculo de dinheiro** (nunca `float`/`REAL`) — já
   eliminaria `4000.2999999999997`.

### 2.3 No banco (SQL)

Princípio: **o banco recusa o estado inválido** — a confiança deixa de depender
do script. Resumo da migração (arquivo completo em `sql/migracao_prevencao.sql`):

```sql
CREATE TABLE processo (
    id INTEGER PRIMARY KEY,
    numero_normalizado TEXT NOT NULL UNIQUE        -- 20 dígitos; acaba com
        CHECK (length(numero_normalizado) = 20     -- zeros cortados (hub L2)
              AND numero_normalizado NOT GLOB '*[^0-9]*'),
    ente_devedor TEXT NOT NULL CHECK (trim(ente_devedor) <> ''),
    data_apresentacao DATE NOT NULL
        CHECK (data_apresentacao GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'
               AND date(data_apresentacao) = data_apresentacao),  -- não entra serial
    prazo_legal DATE NOT NULL,
    valor_devido_centavos INTEGER NOT NULL CHECK (valor_devido_centavos > 0)
);

CREATE TABLE pagamento_evento (
    id INTEGER PRIMARY KEY,
    id_evento TEXT NOT NULL UNIQUE,                -- idempotência (D3)
    chave_hash TEXT NOT NULL UNIQUE,               -- reserva sem id_evento
    processo_id INTEGER NOT NULL REFERENCES processo(id),
    data_pagamento DATE NOT NULL CHECK (date(data_pagamento) = data_pagamento),
    valor_centavos INTEGER NOT NULL CHECK (valor_centavos > 0), -- não REAL (D8)
    origem_arquivo TEXT NOT NULL, origem_linha INTEGER NOT NULL -- rastro (D2)
);

CREATE TABLE importacao (
    id INTEGER PRIMARY KEY,
    hash_arquivo TEXT NOT NULL UNIQUE,             -- reprocesso = no-op (D3)
    status TEXT NOT NULL CHECK (status IN ('ok','falhou','pendente')),
    total_eventos INTEGER NOT NULL DEFAULT 0,      -- auditoria (D8)
    inseridos  INTEGER NOT NULL DEFAULT 0,
    duplicados INTEGER NOT NULL DEFAULT 0,
    rejeitados INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE rejeicao (                            -- a "fila do ignorado" (D2)
    id INTEGER PRIMARY KEY,
    importacao_id INTEGER NOT NULL REFERENCES importacao(id),
    linha INTEGER NOT NULL, motivo TEXT NOT NULL,
    payload_original TEXT NOT NULL                 -- dá pra corrigir e reprocessar
);
-- + estornos (valores negativos com motivo), índices de busca e de
--   caça-duplicatas (processo, data, valor) para conferência humana.
```

Detalhes que o `README.md` e o código comentam: em **SQLite** as foreign keys
nasçem desligadas (`PRAGMA foreign_keys = ON` na conexão do importador);
moeda em **centavos** (ou `DECIMAL(18,2)` em MySQL/Postgres); e o DV do CNJ
não é checável em SQL puro — é validado na aplicação **e** por teste.

---

## 3. Dúvidas antes de pôr a limpeza em produção

**Para o tribunal (contrato de dados):**

1. O `id_evento` existe de fato no seu sistema? Por que não veio no arquivo?
   É **estável** entre reenvios da mesma janela de 7 dias? (É a chave da
   idempotência — sem ela, a deduplicação fica por hash heurístico.)
2. A janela de 7 dias **repete eventos entre dias**? O tribunal **remove**
   eventos depois de enviados (estorno, correção)? Se sim, como o hub fica
   sabendo — existe evento de cancelamento?
3. Quem é o **dono da verdade** do total pago: o hub ou o tribunal? Qual dos
   dois bate no fechamento oficial?
4. `pagamentos.json` tem valores negativos esperados? Se sim, qual regra —
   estorno no mesmo processo, com motivo? (Hoje `pagamentos.json:11` somou
   −5.000 direto no total.)
5. Evento com processo inexistente no hub (`pagamentos.json:23`) é esperado
   (processo novo ainda não cadastrado)? Qual o SLA de cadastro?
6. Conseguem reenviar `tribunal.csv` **em UTF-8, sem passar pelo Excel**, com
   a coluna de processo tipada como texto? Precisamos recuperar
   `tribunal.csv:9` (número virou `1,23456202581302E+16`).
7. `tribunal.csv:8` repete o P2 com valor diferente (`89.500,00` ×
   `99.999,00`) — qual é o correto? Pode haver duplicata de processo no seu
   arquivo?
8. Confirmar a regra do prazo: apresentado **em** 2 de abril conta como "até
   2 de abril"? E a data de apresentação é o **protocolo** ou a decisão? Em
   ano bissexto muda alguma coisa? (Queremos testar a regra de D1 com casos-limite.)
9. `tribunal.csv:10` (P8) não está no hub — é processo novo? Existe mais
   algum arquivo/ponte para os processos que o hub ainda não cadastrou?

**Para a operação:**

10. Hoje, quando a comparação semanal diverge, **quem decide** e o que acontece
    com o processo até a decisão? Precisamos desse fluxo para o relatório
    automático não virar só mais uma lista ignorada.
11. Existe processo de **mesmo nome de ente** (homônimos, UF diferente)? Podemos
    usar o CNJ canônico como única chave de comparação, ou o nome do ente
    continua sendo critério (com normalização de acento/caixa/espaço)?
12. Quem recebe o alerta de importação falha, em qual canal, e qual o SLA de
    tratamento? (Hoje ninguém é avisado — passo 5.)
13. Reprocessar arquivo: quem **aprova**, e precisamos manter quantos dias o
    payload original para auditoria/GRPD?
14. Qual a **tolerância aceitável** de divergência na reconciliação semanal
    (valor absoluto, percentual, ou zero)?

**Sobre a limpeza proposta:**

15. Evento **fora da janela de 7 dias** (`pagamentos.json:10`): a base
    correta deve **aceitar com aviso** (é dinheiro real, chegou atrasado) ou
    **devolver ao tribunal**? (Nossa proposta: aceitar + reportar — mas é
    decisão da operação.)
16. Data inválida (`2026-11-31`) e evento sem valor (`pagamentos.json:6`):
    descartar ou reter em "dívida de informação" até o tribunal reenviar?
    (Nossa proposta: reter em dúvida, fora do total, com prazo de resolução.)
17. CNJ com DV inválido (`pagamentos.json:16`): quem aciona para correção —
    hub ou tribunal — e o pagamento fica retido até lá?
