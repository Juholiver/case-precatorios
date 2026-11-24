# -*- coding: utf-8 -*-
"""
Testes do banco: aplicam o schema ANTIGO (dados/brutos/schema.sql) e a
migração de PREVENÇÃO (sql/migracao_prevencao.sql) numa base temporária e
provam que cada erro do diagnóstico agora é RECUSADO.

É o teste da seção 2.3 do RELATORIO.md — "o banco passa a recusar o estado
inválido". Para cada problema (D2, D3, D4, D6, D8) existe um teste que, sem
a migração, passaria; com a migração, levanta IntegrityError.

Obs.: SQLite desliga foreign keys por sessão; ligamos com PRAGMA (o mesmo
que o importador novo precisa fazer — comentado no topo da migração).
"""

import sqlite3
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
SCHEMA_ANTIGO = RAIZ / "dados" / "brutos" / "schema.sql"
MIGRACAO = RAIZ / "sql" / "migracao_prevencao.sql"

# Processo válido para os testes (DV confere: resto 1 no módulo 97)
CNJ_OK = "00001236220258260053"
EXIB_OK = "0000123-62.2025.8.26.0053"


@pytest.fixture()
def db():
    """Base temporária com o schema antigo + a migração aplicados."""
    con = sqlite3.connect(":memory:")
    con.execute("PRAGMA foreign_keys = ON")
    con.executescript(SCHEMA_ANTIGO.read_text(encoding="utf-8"))
    con.executescript(MIGRACAO.read_text(encoding="utf-8"))
    yield con
    con.close()


def insere_processo(db, cnj=CNJ_OK, exib=EXIB_OK, ente="Prefeitura de São Paulo",
                    data="2025-03-10", prazo="2026-12-31", centavos=15_000_000):
    db.execute(
        """INSERT INTO processo
           (numero_normalizado, numero_exibicao, ente_devedor,
            data_apresentacao, prazo_legal, valor_devido_centavos)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (cnj, exib, ente, data, prazo, centavos),
    )


def insere_evento(db, id_evento="EV-001", cnj=CNJ_OK, processo_id=1,
                  data="2026-11-21", centavos=300_000, linha=4):
    db.execute(
        """INSERT INTO pagamento_evento
           (id_evento, chave_hash, processo_id, data_pagamento, valor_centavos,
            origem_arquivo, origem_linha)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (id_evento, f"hash-{id_evento}", processo_id, data, centavos,
         "pagamentos.json", linha),
    )


# ---------------------------------------------------------------------------
# 0) O estado ANTIGO aceita tudo (por que a migração é necessária)
# ---------------------------------------------------------------------------
class TestSchemaAntigoNaoProtege:
    def test_antigo_aceita_processo_duplicado(self):
        con = sqlite3.connect(":memory:")
        con.executescript(SCHEMA_ANTIGO.read_text(encoding="utf-8"))
        for _ in range(2):     # mesmo número duas vezes: passa batido
            con.execute(
                "INSERT INTO processos (numero_processo) VALUES (?)", (CNJ_OK,))
        assert con.execute("SELECT COUNT(*) FROM processos").fetchone()[0] == 2
        con.close()

    def test_antigo_aceita_data_serial_e_valor_negativo(self):
        """45721 (serial do Excel) e total negativo entravam sem reclamar."""
        con = sqlite3.connect(":memory:")
        con.executescript(SCHEMA_ANTIGO.read_text(encoding="utf-8"))
        con.execute(
            "INSERT INTO processos (numero_processo, data_apresentacao,"
            " total_pago) VALUES (?, ?, ?)", (CNJ_OK, "45721", -5000.0))
        assert con.execute("SELECT COUNT(*) FROM processos").fetchone()[0] == 1
        con.close()


# ---------------------------------------------------------------------------
# 1) Processo: CNJ canônico, ente, datas e dinheiro (D4, D6, D8)
# ---------------------------------------------------------------------------
class TestTabelaProcesso:
    def test_caminho_feliz(self, db):
        insere_processo(db)
        assert db.execute("SELECT COUNT(*) FROM processo").fetchone()[0] == 1

    def test_cnj_duplicado_e_bloqueado(self, db):
        """hub.csv:2 virava linha nova se viesse de novo => UNIQUE (D3)."""
        insere_processo(db)
        with pytest.raises(sqlite3.IntegrityError):
            insere_processo(db, exib="OUTRA MASCARA")

    def test_cnj_sem_20_digitos_e_bloqueado(self, db):
        """'123-62...' sem zeros jamais entra canônico (D5/D6)."""
        with pytest.raises(sqlite3.IntegrityError):
            insere_processo(db, cnj="1236220258260053")

    def test_cnj_com_letra_e_bloqueado(self, db):
        with pytest.raises(sqlite3.IntegrityError):
            insere_processo(db, cnj="0000123622025826005A")

    def test_ente_vazio_e_bloqueado(self, db):
        """tribunal.csv:6 tem ente vazio => CHECK de preenchimento."""
        with pytest.raises(sqlite3.IntegrityError):
            insere_processo(db, ente="   ")

    def test_data_serial_do_excel_e_bloqueada(self, db):
        """tribunal.csv:5 = '45721' => GLOB do ISO falha (D4)."""
        with pytest.raises(sqlite3.IntegrityError):
            insere_processo(db, data="45721")

    def test_data_brasileira_e_bloqueada(self, db):
        """'03/04/2026' => date() devolve NULL, mas o GLOB pega (D4)."""
        with pytest.raises(sqlite3.IntegrityError):
            insere_processo(db, data="03/04/2026")

    def test_data_inexistente_e_bloqueada(self, db):
        """'2026-11-31': SQLite normaliza p/ '2026-12-01' != original (D4)."""
        with pytest.raises(sqlite3.IntegrityError):
            insere_processo(db, data="2026-11-31")

    def test_prazo_invalido_e_bloqueado(self, db):
        with pytest.raises(sqlite3.IntegrityError):
            insere_processo(db, prazo="31/12/2026")

    def test_valor_zerado_e_bloqueado(self, db):
        """Dinheiro em centavos INTEGER > 0 — nunca REAL, nunca 0 (D8)."""
        with pytest.raises(sqlite3.IntegrityError):
            insere_processo(db, centavos=0)


# ---------------------------------------------------------------------------
# 2) Eventos: idempotência, FK, valor e data (D2, D3, D8)
# ---------------------------------------------------------------------------
class TestTabelaPagamentoEvento:
    def test_caminho_feliz(self, db):
        insere_processo(db)
        insere_evento(db)
        assert db.execute("SELECT COUNT(*) FROM pagamento_evento").fetchone()[0] == 1

    def test_mesmo_evento_reimportado_e_bloqueado(self, db):
        """O coração do D3: reimportar a janela de 7 dias não soma 2x."""
        insere_processo(db)
        insere_evento(db)
        with pytest.raises(sqlite3.IntegrityError):
            insere_evento(db)               # mesmo id_evento => UNIQUE

    def test_chave_hash_de_reserva_tambem_unica(self, db):
        """Sem id_evento, o hash determinístico segura a deduplicação."""
        insere_processo(db)
        insere_evento(db)                      # EV-001 com chave hash-EV-001
        with pytest.raises(sqlite3.IntegrityError):
            # id_evento novo, mas o MESMO conteúdo => mesma chave_hash
            db.execute(
                """INSERT INTO pagamento_evento
                   (id_evento, chave_hash, processo_id, data_pagamento,
                    valor_centavos, origem_arquivo, origem_linha)
                   VALUES ('EV-002', 'hash-EV-001', 1, '2026-11-21', 300000,
                           'pagamentos.json', 9)""")

    def test_evento_orfao_e_bloqueado_pela_fk(self, db):
        """pagamentos sem processo (D2) => FOREIGN KEY com PRAGMA ON."""
        with pytest.raises(sqlite3.IntegrityError):
            insere_evento(db, processo_id=999)

    def test_valor_negativo_e_bloqueado(self, db):
        """hub.csv:4 tinha -5000.0 somado => agora só passa pela tabela estorno."""
        insere_processo(db)
        with pytest.raises(sqlite3.IntegrityError):
            insere_evento(db, centavos=-500_000)

    def test_data_brasileira_no_evento_e_bloqueada(self, db):
        """pagamentos.json:14 tem '21/11/2026' => o banco recusa (D4)."""
        insere_processo(db)
        with pytest.raises(sqlite3.IntegrityError):
            insere_evento(db, data="21/11/2026")

    def test_origem_obrigatoria_para_auditoria(self, db):
        """Sem arquivo+linha não há como apontar de onde veio o centavo (D2)."""
        insere_processo(db)
        with pytest.raises(sqlite3.IntegrityError):
            db.execute(
                """INSERT INTO pagamento_evento
                   (id_evento, chave_hash, processo_id, data_pagamento,
                    valor_centavos, origem_arquivo, origem_linha)
                   VALUES ('EV-X', 'h', 1, '2026-11-21', 100, '', 0)""")


# ---------------------------------------------------------------------------
# 3) Importação auditável + fila de rejeição (D2, D8)
# ---------------------------------------------------------------------------
class TestAuditoria:
    def test_caminho_feliz(self, db):
        db.execute(
            """INSERT INTO importacao (arquivo, hash_arquivo, status)
               VALUES ('pagamentos.json', 'sha-1', 'ok')""")
        assert db.execute("SELECT COUNT(*) FROM importacao").fetchone()[0] == 1

    def test_status_invalido_e_bloqueado(self, db):
        """Sem 'silencioso': status é ok/falhou/pendente (D2)."""
        with pytest.raises(sqlite3.IntegrityError):
            db.execute(
                """INSERT INTO importacao (arquivo, hash_arquivo, status)
                   VALUES ('x.json', 'sha-2', 'ignorado')""")

    def test_reprocessar_o_mesmo_arquivo_e_bloqueado(self, db):
        """Passo 2 do fluxo (reexecutar com o mesmo arquivo) vira no-op."""
        db.execute(
            """INSERT INTO importacao (arquivo, hash_arquivo, status)
               VALUES ('pagamentos.json', 'sha-3', 'ok')""")
        with pytest.raises(sqlite3.IntegrityError):
            db.execute(
                """INSERT INTO importacao (arquivo, hash_arquivo, status)
                   VALUES ('pagamentos.json', 'sha-3', 'ok')""")

    def test_rejeicao_sem_motivo_e_bloqueada(self, db):
        """A 'fila do ignorado': todo descarte tem motivo, linha e payload."""
        db.execute(
            """INSERT INTO importacao (arquivo, hash_arquivo, status)
               VALUES ('pagamentos.json', 'sha-4', 'ok')""")
        with pytest.raises(sqlite3.IntegrityError):
            db.execute(
                """INSERT INTO rejeicao (importacao_id, linha, motivo,
                                        payload_original)
                   VALUES (1, 6, '', '{"valor": null}')""")
        # com motivo, passa:
        db.execute(
            """INSERT INTO rejeicao (importacao_id, linha, motivo,
                                    payload_original)
               VALUES (1, 6, 'sem campo valor', '{}')""")
        assert db.execute("SELECT COUNT(*) FROM rejeicao").fetchone()[0] == 1


# ---------------------------------------------------------------------------
# 4) Estorno: negativo só com motivo e vínculo (D2)
# ---------------------------------------------------------------------------
class TestEstorno:
    def test_estorno_negativo_com_motivo_passa(self, db):
        insere_processo(db)
        insere_evento(db)
        db.execute(
            """INSERT INTO estorno (pagamento_evento_id, data_estorno,
                                   valor_centavos, motivo)
               VALUES (1, '2026-11-24', -300000, 'pagamento duplicado')""")
        assert db.execute("SELECT COUNT(*) FROM estorno").fetchone()[0] == 1

    def test_estorno_positivo_e_bloqueado(self, db):
        """Estorno é SEMPRE negativo — positivo seria pagamento novo."""
        insere_processo(db)
        insere_evento(db)
        with pytest.raises(sqlite3.IntegrityError):
            db.execute(
                """INSERT INTO estorno (pagamento_evento_id, data_estorno,
                                       valor_centavos, motivo)
                   VALUES (1, '2026-11-24', 300000, 'qualquer coisa')""")

    def test_estorno_sem_motivo_e_bloqueado(self, db):
        insere_processo(db)
        insere_evento(db)
        with pytest.raises(sqlite3.IntegrityError):
            db.execute(
                """INSERT INTO estorno (pagamento_evento_id, data_estorno,
                                       valor_centavos, motivo)
                   VALUES (1, '2026-11-24', -300000, '  ')""")


# ---------------------------------------------------------------------------
# 5) Higiene final da migração
# ---------------------------------------------------------------------------
class TestMigracao:
    def test_foreign_key_check_limpo(self, db):
        """Após inserts válidos, não há órfãos escondidos."""
        insere_processo(db)
        insere_evento(db)
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []

    def test_indices_existem(self, db):
        """Índices de busca e de caça-duplicatas (conferência humana)."""
        nomes = {r[0] for r in db.execute(
            "SELECT name FROM sqlite_master WHERE type='index'")}
        assert {"ix_pagamento_evento_processo",
                "ix_pagamento_evento_data",
                "ix_pagamento_evento_suspeita"} <= nomes
