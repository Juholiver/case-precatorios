# -*- coding: utf-8 -*-
"""
Regras de negócio puras do case — sem E/S, fáceis de testar.

Contém tudo que é "regra" (e não "fluxo"):
  * CNJ: normalização, máscara e dígito verificador (módulo 97);
  * regra constitucional do prazo (2 de abril);
  * parsing defensivo de datas (ISO, DD/MM/AAAA e serial do Excel);
  * parsing de valores monetários no padrão brasileiro;
  * normalização de nomes de entes para CASAR (nunca para sobrescrever dado).
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

# ---------------------------------------------------------------------------
# CNJ — NNNNNNN-DD.AAAA.J.TR.OOOO (Resolução CNJ nº 65/2008)
# ---------------------------------------------------------------------------
# Dígito verificador: ISO 7064 Mod 97-10. Se você move o DD para o FINAL do
# número, o inteiro resultante deve dar resto 1 na divisão por 97:
#       (N * 100 + DD) % 97 == 1
# Para GERAR o DV, invertemos: DD = (1 - (N * 100 % 97)) % 97.
# (Validado contra o número publicado pelo CNJ: 0920372-10.2015.8.12.0001.)
_RE_CNJ_MASCARA = re.compile(
    r"^\s*(\d{1,7})-(\d{2})\.(\d{4})\.(\d)\.(\d{2})\.(\d{4})\s*$"
)
_RE_NOTACAO_CIENTIFICA = re.compile(r"\d+[.,]\d+[Ee][+-]?\d+")


@dataclass
class Cnj:
    """Resultado da tentativa de normalizar um número de processo."""

    canonical: str | None = None     # 20 dígitos sem pontuação (ou None)
    exibicao: str = ""               # máscara NNNNNNN-DD.AAAA.J.TR.OOOO
    recuperado: bool = False         # teve zeros à esquerda restaurados?
    dv_ok: bool = True               # dígito verificador confere?
    erro: str | None = None          # por que não deu para normalizar


def _dv_ok(cnj20: str) -> bool:
    """Confere o dígito verificador pelo módulo 97 (sem depender de biblioteca)."""
    n = int(cnj20[:7] + cnj20[9:])          # remove o DD do meio
    return (n * 100 + int(cnj20[7:9])) % 97 == 1


def normalizar_cnj(bruto: str | None, *, exigir_dv: bool = True) -> Cnj:
    """Traz qualquer variante de número CNJ para o formato canônico.

    Regras, na ordem:
      1. notação científica (`1,2345E+16`) => RECUSAR: dígitos foram perdidos
         pelo Excel e completar com zeros fabricaria um número fictício;
      2. extrair só os dígitos (máscara é opcional);
      3. completar com zeros à esquerda até 20 dígitos (ex.: hub tem
         "123-62..." porque alguém cortou os zeros — recuperação SE o DV
         confirmar, senão é número errado);
      4. validar estrutura (ano plausível, segmento ≠ 0) e DV (módulo 97).

    `exigir_dv=False` devolve mesmo assim o canonical, com `dv_ok=False` e a
    mensagem de erro — é o modo CASAMENTO, usado pela limpeza para ainda
    conseguir ligar hub × tribunal × eventos quando o DV está errado (aí o
    número é marcado como DÚVIDA, não confiável, em vez de sumir da base).
    """
    if not bruto:
        return Cnj(dv_ok=False, erro="vazio")

    texto = str(bruto)
    if _RE_NOTACAO_CIENTIFICA.search(texto):
        return Cnj(dv_ok=False, erro="notação científica: dígitos perdidos na conversão (Excel)")

    digitos = re.sub(r"\D", "", texto)
    if not digitos:
        return Cnj(dv_ok=False, erro="sem dígitos")
    if len(digitos) > 20:
        return Cnj(dv_ok=False, erro=f"{len(digitos)} dígitos (CNJ tem no máximo 20)")

    recuperado = len(digitos) < 20
    canonico = digitos.zfill(20)

    ano = int(canonico[9:13])
    if not (1900 <= ano <= 2100):
        return Cnj(dv_ok=False, erro=f"ano {ano} fora do intervalo 1900-2100")
    if canonico[13] == "0":
        return Cnj(dv_ok=False, erro="segmento do Judiciário inválido (J=0)")

    dv_bate = _dv_ok(canonico)
    exibicao = f"{canonico[:7]}-{canonico[7:9]}.{canonico[9:13]}." \
               f"{canonico[13]}.{canonico[14:16]}.{canonico[16:20]}"
    erro_dv = None
    if not dv_bate:
        erro_dv = ("dígito verificador não confere (módulo 97): número"
                   " provavelmente digitado/trocado errado")
        if exigir_dv:
            return Cnj(dv_ok=False, exibicao=exibicao, erro=erro_dv)

    return Cnj(
        canonical=canonico,
        exibicao=exibicao,
        recuperado=recuperado,
        dv_ok=dv_bate,
        erro=erro_dv,
    )


def chave_evento(cnj: str | None, data: date | None, valor: Decimal | None) -> str:
    """Chave de idempotência de RESERVA (quando o tribunal não manda id_evento).

    Hash determinístico dos campos que identificam um pagamento. O MESMO
    evento sempre gera a MESMA chave — aí o banco (UNIQUE) transforma
    reimportação em no-op em vez de soma em duplica.
    """
    base = f"{cnj or '?'}|{data.isoformat() if data else '?'}|{valor if valor is not None else '?'}"
    return hashlib.sha256(base.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# Regra constitucional do prazo (CF/88 art. 100, § 2º, EC 124/2022)
# ---------------------------------------------------------------------------
def prazo_constitucional(data_apresentacao: date) -> date:
    """Prazo de pagamento a partir da data de apresentação.

      * apresentado ATÉ 2 de abril do ano Y  -> 31/12 de (Y + 1)
      * apresentado DEPOIS de 2 de abril de Y -> 31/12 de (Y + 2)

    Cuidado clássico aqui: comparar (mes, dia) lexicograficamente —
    02/04 está "até 2 de abril" (inclusive) e 03/04 já não está.
    Foi exatamente o tipo de regra que o sistema do case erra (RELATORIO, D1).
    """
    ate_dois_de_abril = (data_apresentacao.month, data_apresentacao.day) <= (4, 2)
    anos_a_adicionar = 1 if ate_dois_de_abril else 2
    return date(data_apresentacao.year + anos_a_adicionar, 12, 31)


# ---------------------------------------------------------------------------
# Parsing defensivo de datas
# ---------------------------------------------------------------------------
_SERIAL_EXCEL_EPOCA = date(1899, 12, 30)  # "data zero" do Excel (com o bug de 1900)


def parse_data(bruto: object) -> date | None:
    """Aceita os formatos que aparecem no mundo real e devolve `date` ou None.

    Formatos tratados (nessa ordem):
      * ISO `AAAA-MM-DD`           (o que a documentação PROMETE);
      * `DD/MM/AAAA`               (o que o tribunal MANDA);
      * serial do Excel puro       (ex.: 45721 = 05/03/2025);
      * falhou tudo                => None (quem chama decide: dúvida/erro).

    NUNCA adivinha ordem de mês/dia além do padrão brasileiro: se vier
    `13/05/2026` (impossível como MM/DD), só DD/MM salva — caso contrário a
    data fica em dúvida em vez de ser inventada.
    """
    if bruto is None:
        return None
    if isinstance(bruto, date):
        return bruto
    texto = str(bruto).strip()

    # 1) ISO estrita: date.fromisoformat rejeita 2026-11-31 sozinho.
    try:
        return date.fromisoformat(texto)
    except ValueError:
        pass

    # 2) Brasileiro DD/MM/AAAA (com validação de calendário real)
    m = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})", texto)
    if m:
        d, mes, aaaa = (int(x) for x in m.groups())
        try:
            return date(aaaa, mes, d)          # 31/11 estoura aqui
        except ValueError:
            return None

    # 3) Serial do Excel (1..60000 cobre 1900-2064; fora disso é lixo)
    if texto.isdigit():
        n = int(texto)
        if 1 <= n <= 60000:
            return _SERIAL_EXCEL_EPOCA + timedelta(days=n)
        return None

    return None


# ---------------------------------------------------------------------------
# Parsing de valores monetários
# ---------------------------------------------------------------------------
_RE_MILHARES_PONTOS = re.compile(r"^-?\d{1,3}(\.\d{3})+$")


def parse_valor(bruto: object) -> Decimal | None:
    """Converte o que o tribunal manda em `Decimal` (nunca float — D8 do case).

    Aceita: 1234.56 (número), "1234.56", "R$ 1.234,56", "12,5", "5000".
    Devolve None quando NÃO dá para saber o valor com segurança — por
    exemplo "1.234" é R$ 1.234,00 ou 1,234? Aí é dúvida, não chute.
    """
    if bruto is None:
        return None
    if isinstance(bruto, bool):                 # bool é subclasse de int em Python
        return None
    if isinstance(bruto, (int, float, Decimal)):
        try:
            return Decimal(str(bruto))
        except InvalidOperation:
            return None

    texto = str(bruto).strip().replace("R$", "").replace("\xa0", " ").strip()
    if not texto:
        return None

    tem_ponto, tem_virgula = "." in texto, "," in texto

    if tem_ponto and tem_virgula:
        # Padrão pt-BR "1.234,56": o ÚLTIMO separador é o decimal.
        if texto.rfind(",") > texto.rfind("."):
            texto = texto.replace(".", "").replace(",", ".")
        else:
            texto = texto.replace(",", "")
    elif tem_virgula:
        # Só vírgula => decimal brasileiro ("12,5" -> 12.5)
        texto = texto.replace(",", ".")
    elif _RE_MILHARES_PONTOS.fullmatch(texto):
        # Só pontos no padrão 1.234(.567)* => AMBÍGUO: melhor não arriscar.
        return None

    if not re.fullmatch(r"-?\d+(\.\d+)?", texto):
        return None
    try:
        valor = Decimal(texto)
    except InvalidOperation:
        return None
    return valor


# ---------------------------------------------------------------------------
# Normalização de nomes de entes — só para CASAR (comparar), nunca para gravar
# ---------------------------------------------------------------------------
def normalizar_nome(bruto: str | None) -> str:
    """Chave de comparação tolerante: caixa, acento, espaço e NFKC.

    Ex.: "ESTADO DE MINAS GERAIS ", "  Município " e "Estado de Minas Gerais"
    casam. O dado GRAVADO continua sendo o original — esta chave serve
    apenas para o match (D5 do diagnóstico: a comparação por string exata
    acusava divergência em linha que, na prática, é a mesma).
    """
    texto = unicodedata.normalize("NFKC", str(bruto or ""))
    texto = "".join(
        c for c in unicodedata.normalize("NFD", texto)
        if unicodedata.category(c) != "Mn"          # remove acentos
    )
    return " ".join(texto.split()).casefold().strip()


# ---------------------------------------------------------------------------
# Detecção de codificação
# ---------------------------------------------------------------------------
def detectar_encoding(brutos: bytes) -> tuple[str, str]:
    """Descobre a codificação de um arquivo (UTF-8 com fallback Latin-1).

    Retorna (encoding, observacao). A documentação do case diz que TODOS os
    arquivos são UTF-8 — o tribunal.csv, na verdade, vem em Latin-1 (padrão
    "ANSI" do Excel pt-BR) e falharia com UnicodeDecodeError se você
    acreditasse cegamente na doc (D7 do diagnóstico).
    """
    try:
        brutos.decode("utf-8-sig")                 # -sig engole BOM, se houver
        return "utf-8", "UTF-8 conforme documentado"
    except UnicodeDecodeError:
        pass
    try:
        brutos.decode("utf-8")
        return "utf-8", "UTF-8"
    except UnicodeDecodeError:
        # Latin-1 nunca falha ao decodificar (mapeia byte -> codepoint 1:1),
        # por isso é o fallback clássico de Excel antigo.
        return "latin-1", "Latin-1 (documentação diz UTF-8 — divergência D7)"


def sha256_bytes(brutos: bytes) -> str:
    """Assinatura do arquivo original — usada para PROVAR que não alteramos nada."""
    return hashlib.sha256(brutos).hexdigest()
