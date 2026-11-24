-- Esquema atual do banco do hub (como está em produção)

CREATE TABLE processos (
    id INTEGER PRIMARY KEY,
    numero_processo TEXT,
    ente_devedor TEXT,
    data_apresentacao TEXT,
    valor_devido TEXT,
    prazo_pagamento TEXT,
    total_pago REAL DEFAULT 0
);

CREATE TABLE pagamentos (
    id INTEGER PRIMARY KEY,
    numero_processo TEXT,
    data_pagamento TEXT,
    valor REAL
);

CREATE TABLE importacoes (
    id INTEGER PRIMARY KEY,
    arquivo TEXT,
    data_importacao TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    status TEXT
);
