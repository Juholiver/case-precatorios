-- =====================================================================
-- PREVENÇÃO — migração proposta para o banco do hub
-- Dialeto: SQLite (o mesmo do schema.sql original); comentários marcam
--          o que muda em PostgreSQL/MySQL.
-- Como validar: python -m pytest tests/test_banco.py
--               (aplica schema.sql + este arquivo numa base temporária
--                e prova que os erros do diagnóstico agora são bloqueados)
--
-- Princípio: o banco passa a RECUSAR o estado inválido. Hoje qualquer
-- coisa entra (texto onde deveria ter data, processo duplicado, evento
-- repetido...); a confiança dependia da boa vontade do script.
-- =====================================================================

-- ---------------------------------------------------------------------
-- PARTE 0 — Auditoria ANTES de migrar (rodar e registrar o resultado)
-- ---------------------------------------------------------------------
-- Se estes SELECTs devolverem linhas, a migração precisa de decisão
-- humana antes de criar as restrições UNIQUE (a constraint falharia):

-- Processos duplicados (hoje é possível: não existe UNIQUE):
SELECT numero_processo, COUNT(*) AS qtd
FROM processos
GROUP BY numero_processo
HAVING COUNT(*) > 1;

-- Pagamentos órfãos (sem processo correspondente — hoje não há FOREIGN KEY):
SELECT p.numero_processo, COUNT(*) AS qtd
FROM pagamentos p
LEFT JOIN processos s ON s.numero_processo = p.numero_processo
WHERE s.id IS NULL
GROUP BY p.numero_processo;

-- ---------------------------------------------------------------------
-- PARTE 1 — Novas tabelas com restrições
-- (Nomes no singular para conviver com as antigas durante a transição;
--  as antigas viram `processos_backup` / `pagamentos_backup` na Parte 3.)
-- ---------------------------------------------------------------------

-- SQLite: FKs são DESLIGADAS por sessão por padrão (PRAGMA foreign_keys).
-- Em MySQL/Postgres elas são sempre on. Rodar com FK ON no importador!
PRAGMA foreign_keys = ON;

CREATE TABLE processo (
    id INTEGER PRIMARY KEY,
    -- CNJ canônico: 20 dígitos sem pontuação, com zeros à esquerda.
    -- UNIQUE impede o erro do hub.csv (linha 2: "123-62..." sem zeros),
    -- que fez o importador não achar o processo e engolir 5 eventos.
    numero_normalizado TEXT NOT NULL UNIQUE
        CHECK (length(numero_normalizado) = 20
               AND numero_normalizado NOT GLOB '*[^0-9]*'),
    -- Máscara de exibição (NNNNNNN-DD.AAAA.J.TR.OOOO) fica só para humano.
    numero_exibicao TEXT NOT NULL,
    ente_devedor TEXT NOT NULL CHECK (trim(ente_devedor) <> ''),
    -- Datas como tipo DATA + checagem de formato: hoje vêm TEXT e chegam
    -- "45721" (serial do Excel) ou "03/04/2026" sem ninguém reclamar.
    -- A guarda é DUPLA (testada em tests/test_banco.py):
    --   * GLOB exige o formato ISO AAAA-MM-DD (sem ele, date('03/04/2026')
    --     devolve NULL e o CHECK passaria em silêncio);
    --   * date(x) = x valida o calendário (SQLite normaliza '2026-11-31'
    --     para '2026-12-01', que != original => rejeita).
    -- (Em SQLite: assim; em Postgres/MySQL o tipo DATE já rejeita o resto.)
    data_apresentacao DATE NOT NULL
        CHECK (data_apresentacao GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'
               AND date(data_apresentacao) = data_apresentacao),
    prazo_legal DATE NOT NULL
        CHECK (prazo_legal GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'
               AND date(prazo_legal) = prazo_legal),
    valor_devido_centavos INTEGER NOT NULL CHECK (valor_devido_centavos > 0),
    criado_em TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE pagamento_evento (
    id INTEGER PRIMARY KEY,
    -- CHAVE DE IDEMPOTÊNCIA: o tribunal passa a enviar id_evento.
    -- Reimportar o mesmo arquivo (ou a janela de 7 dias que se repete)
    -- vira no-op: UNIQUE transforma "soma de novo" em "ignora repetido".
    id_evento TEXT NOT NULL UNIQUE,
    -- Plano B quando o tribunal não mandar id_evento: hash determinístico
    -- dos campos do evento. Mesmo evento, mesmo hash, nunca duplica.
    chave_hash TEXT NOT NULL UNIQUE,
    processo_id INTEGER NOT NULL
        REFERENCES processo(id) ON DELETE RESTRICT,  -- nunca apagar processo com pagamento
    data_pagamento DATE NOT NULL
        CHECK (data_pagamento GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'
               AND date(data_pagamento) = data_pagamento),
    -- MOEDA EM CENTAVOS (INTEGER): nunca REAL. O hub.csv mostrou
    -- 4000.2999999999997 — artefato de ponto flutuante em dinheiro.
    -- (Em Postgres/MySQL o equivalente é NUMERIC/DECIMAL(18,2).)
    valor_centavos INTEGER NOT NULL CHECK (valor_centavos > 0),
    -- Rastro de auditoria: de onde veio cada centavo (evidência/linha).
    origem_arquivo TEXT NOT NULL,
    origem_linha INTEGER NOT NULL CHECK (origem_linha > 0),
    criado_em TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- Valores negativos NÃO somem no total: são estorno, com motivo e vínculo.
-- Resolve o hub.csv linha 4 (total_pago = -5000.0).
CREATE TABLE estorno (
    id INTEGER PRIMARY KEY,
    pagamento_evento_id INTEGER NOT NULL
        REFERENCES pagamento_evento(id) ON DELETE RESTRICT,
    data_estorno DATE NOT NULL
        CHECK (data_estorno GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'
               AND date(data_estorno) = data_estorno),
    valor_centavos INTEGER NOT NULL CHECK (valor_centavos < 0),
    motivo TEXT NOT NULL CHECK (trim(motivo) <> ''),
    criado_em TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE importacao (
    id INTEGER PRIMARY KEY,
    arquivo TEXT NOT NULL,
    -- Hash do ARQUIVO: reprocessar o mesmo arquivo = registro já existe.
    -- (Passo 2 do fluxo: "o operador roda o script de novo com o mesmo
    --  arquivo" — agora isso é inofensivo e auditável.)
    hash_arquivo TEXT NOT NULL UNIQUE,
    data_importacao TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    -- 'falhou' obriga a transação a reverter TUDO (ver Parte 2): nunca
    -- mais efeito parcial silencioso.
    status TEXT NOT NULL CHECK (status IN ('ok', 'falhou', 'pendente')),
    total_eventos INTEGER NOT NULL DEFAULT 0 CHECK (total_eventos >= 0),
    inseridos INTEGER NOT NULL DEFAULT 0,
    duplicados INTEGER NOT NULL DEFAULT 0,
    rejeitados INTEGER NOT NULL DEFAULT 0,
    mensagem_erro TEXT
);

-- Fila de rejeição (a "fila dos que o script antigo ignorava e seguia").
-- Sem esta tabela, um evento inválido simplesmente não existia para ninguém.
CREATE TABLE rejeicao (
    id INTEGER PRIMARY KEY,
    importacao_id INTEGER NOT NULL REFERENCES importacao(id) ON DELETE CASCADE,
    linha INTEGER NOT NULL CHECK (linha > 0),
    motivo TEXT NOT NULL CHECK (trim(motivo) <> ''),
    -- Payload original preservado: permite corrigir e reprocessar DEPOIS,
    -- sem pedir o arquivo ao tribunal de novo.
    payload_original TEXT NOT NULL,
    tratado_em TIMESTAMP,
    tratado_por TEXT
);

CREATE INDEX ix_pagamento_evento_processo ON pagamento_evento(processo_id);
CREATE INDEX ix_pagamento_evento_data ON pagamento_evento(data_pagamento);
-- Caça-duplicatas legítimos: mesmo processo, dia e valor repetidos
-- (o importador NÃO bloqueia — dois pagamentos iguais no mesmo dia podem
--  ser reais — apenas sinaliza para conferência).
CREATE INDEX ix_pagamento_evento_suspeita
    ON pagamento_evento(processo_id, data_pagamento, valor_centavos);
CREATE INDEX ix_rejeicao_pendente ON rejeicao(tratado_em);

-- ---------------------------------------------------------------------
-- PARTE 2 — O que o IMPORTADOR novo deve fazer (pseudocódigo SQL)
-- ---------------------------------------------------------------------
-- BEGIN;
--   INSERT INTO importacao (arquivo, hash_arquivo, status, total_eventos)
--   VALUES (?, ?, 'pendente', ?);
--   -- reimportar mesmo arquivo? UNIQUE(hash_arquivo) => no-op, sair aqui.
--   INSERT INTO pagamento_evento (...) VALUES (...)   -- UNIQUE(id_evento)
--       ON CONFLICT(id_evento) DO NOTHING;           -- duplicata => contada
--   -- evento inválido? INSERT INTO rejeicao (...) + contagem de rejeitados
--   UPDATE importacao SET status='ok', inseridos=?, duplicados=?, rejeitados=?
--   WHERE id = last_insert_rowid();
--   -- se rejeitados > tolerância => status='falhou'
-- COMMIT;   -- falhou => ROLLBACK total + alerta (nunca meio-efeito mudo)
--
-- Observações:
--   * ON CONFLICT DO NOTHING é o coração da idempotência em SQLite;
--     em MySQL: INSERT IGNORE / ON DUPLICATE KEY UPDATE; em Postgres:
--     ON CONFLICT (id_evento) DO NOTHING.
--   * Antes do INSERT: validar CNJ (mod 97), data válida/janela de 7 dias,
--     valor em Decimal. Quem falhar vai para `rejeicao` com motivo — nunca
--     some em try/except silencioso.

-- ---------------------------------------------------------------------
-- PARTE 3 — Migração dos dados existentes (resumo executável)
-- ---------------------------------------------------------------------
-- 1) Backup do estado antigo (mantém tudo para auditoria):
--    ALTER TABLE processos RENAME TO processos_backup;
--    ALTER TABLE pagamentos RENAME TO pagamentos_backup;
--    ALTER TABLE importacoes RENAME TO importacoes_backup;
-- 2) Copiar para as tabelas novas APLICANDO AS REGRAS DA LIMPEZA
--    (normalizar CNJ, datas ISO, centavos) — feito por src/limpeza.py,
--    que também emite o relatório do que foi corrigido/descartado/dúvida.
-- 3) Popular `importacao` com um registro único "migração histórica"
--    (os eventos antigos não têm id_evento: usar chave_hash derivada e
--     registrar em mensagem_erro que a origem é legada).
-- 4) Validar:
PRAGMA foreign_key_check;   -- deve voltar vazio

-- Em produção, após tudo:
--   PRAGMA foreign_keys = ON;   (na conexão do importador!)
