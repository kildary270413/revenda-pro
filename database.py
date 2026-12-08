import hashlib
import os
import re
import sqlite3
import tempfile
import psycopg2
from psycopg2.extras import RealDictCursor


def _master_db_url() -> str:
    url = (os.environ.get("DATABASE_URL") or "").strip()
    if not url:
        try:
            import streamlit as st
            url = str(st.secrets.get("DATABASE_URL", "")).strip()
        except Exception:
            url = ""
    return url


def _is_pg_url(url: str) -> bool:
    u = (url or "").strip()
    return u.startswith("postgres://") or u.startswith("postgresql://")


def _base_data_dir() -> str:
    local_app = os.environ.get("LOCALAPPDATA")
    base = os.path.join(local_app, "RevendaPro") if local_app else os.path.join(tempfile.gettempdir(), "RevendaPro")
    os.makedirs(base, exist_ok=True)
    return base


def sanitizar_codigo_loja(texto: str) -> str:
    limpo = re.sub(r"[^a-z0-9_]+", "_", (texto or "").strip().lower()).strip("_")
    return limpo or "loja_principal"


def _sqlite_path_para_codigo(codigo_loja: str) -> str:
    cod = sanitizar_codigo_loja(codigo_loja)
    if cod == "loja_principal":
        return os.path.join(_base_data_dir(), "revenda_pro.db")
    pasta_lojas = os.path.join(_base_data_dir(), "lojas_db")
    os.makedirs(pasta_lojas, exist_ok=True)
    return os.path.join(pasta_lojas, f"revenda_{cod}.db")


def _sql(query: str, is_pg: bool) -> str:
    if is_pg:
        return query.replace("?", "%s")
    return query


class _CursorWrapper:
    def __init__(self, cur, is_pg: bool):
        self._cur = cur
        self._is_pg = is_pg
        self._last_id = None

    @property
    def description(self):
        return self._cur.description

    @property
    def lastrowid(self):
        if self._is_pg:
            return self._last_id
        return getattr(self._cur, "lastrowid", None)

    def execute(self, sql: str, params=()):
        q = _sql(sql, self._is_pg)
        if self._is_pg and q.lstrip().upper().startswith("INSERT INTO") and "RETURNING" not in q.upper():
            q = q.rstrip().rstrip(";") + " RETURNING id"
            self._cur.execute(q, params)
            res = self._cur.fetchone()
            if isinstance(res, dict) and "id" in res:
                self._last_id = res["id"]
            elif res:
                self._last_id = res[0]
            return self
        self._cur.execute(q, params)
        return self

    def fetchone(self):
        row = self._cur.fetchone()
        if row is None:
            return None
        if self._is_pg and isinstance(row, dict):
            return tuple(row.values())
        return row

    def fetchall(self):
        rows = self._cur.fetchall()
        if not rows:
            return []
        if self._is_pg and isinstance(rows[0], dict):
            return [tuple(r.values()) for r in rows]
        return rows


class _ConnWrapper:
    def __init__(self, raw_conn, is_pg: bool):
        self._conn = raw_conn
        self._is_pg = is_pg

    def execute(self, sql: str, params=()):
        cur = self.cursor()
        return cur.execute(sql, params)

    def cursor(self):
        if self._is_pg:
            return _CursorWrapper(self._conn.cursor(cursor_factory=RealDictCursor), True)
        return _CursorWrapper(self._conn.cursor(), False)

    def commit(self):
        self._conn.commit()

    def close(self):
        self._conn.close()


def _abrir_conexao_por_url_ou_sqlite(db_url: str, codigo_loja: str = "loja_principal") -> _ConnWrapper:
    url = (db_url or "").strip()
    if _is_pg_url(url):
        sslmode = "require" if "sslmode=" not in url else None
        raw = psycopg2.connect(url, sslmode=sslmode) if sslmode else psycopg2.connect(url)
        return _ConnWrapper(raw, True)
    raw = sqlite3.connect(_sqlite_path_para_codigo(codigo_loja), check_same_thread=False)
    return _ConnWrapper(raw, False)


def usa_postgres(db_url: str | None = None) -> bool:
    alvo = _master_db_url() if db_url is None else (db_url or "").strip()
    return _is_pg_url(alvo)


def conectar_mestre() -> _ConnWrapper:
    return _abrir_conexao_por_url_ou_sqlite(_master_db_url(), "loja_principal")


def conectar_loja(loja: dict | None = None) -> _ConnWrapper:
    if not loja:
        return conectar_mestre()
    db_url = str(loja.get("db_url") or "").strip()
    codigo = sanitizar_codigo_loja(str(loja.get("codigo_loja") or f"loja_{loja.get('id', '1')}"))
    return _abrir_conexao_por_url_ou_sqlite(db_url, codigo)


def conectar(loja: dict | None = None) -> _ConnWrapper:
    return conectar_loja(loja)


def hash_senha(senha: str) -> str:
    return hashlib.sha256(senha.encode("utf-8")).hexdigest()


def _garantir_coluna_usuarios_loja(conn: _ConnWrapper, is_pg: bool) -> None:
    try:
        if is_pg:
            conn.execute("ALTER TABLE usuarios ADD COLUMN IF NOT EXISTS loja_id INTEGER")
        else:
            cols = [r[1] for r in conn.execute("PRAGMA table_info(usuarios)").fetchall()]
            if "loja_id" not in cols:
                conn.execute("ALTER TABLE usuarios ADD COLUMN loja_id INTEGER")
        conn.commit()
    except Exception:
        pass


def criar_tabelas_mestre() -> dict:
    conn = conectar_mestre()
    is_pg = usa_postgres(_master_db_url())
    pk_auto = "SERIAL PRIMARY KEY" if is_pg else "INTEGER PRIMARY KEY AUTOINCREMENT"

    conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS lojas (
            id {pk_auto},
            codigo_loja TEXT NOT NULL UNIQUE,
            nome_sistema TEXT NOT NULL,
            subtitulo TEXT DEFAULT '',
            whatsapp_contato TEXT DEFAULT '',
            db_url TEXT DEFAULT '',
            ativa INTEGER NOT NULL DEFAULT 1
        )
        """
    )

    conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS usuarios (
            id {pk_auto},
            nome TEXT NOT NULL,
            usuario TEXT NOT NULL UNIQUE,
            senha_hash TEXT NOT NULL,
            perfil TEXT NOT NULL DEFAULT 'vendedor',
            ativo INTEGER NOT NULL DEFAULT 1,
            loja_id INTEGER
        )
        """
    )
    _garantir_coluna_usuarios_loja(conn, is_pg)

    loja_row = conn.execute("SELECT id, codigo_loja, nome_sistema, subtitulo, whatsapp_contato, db_url, ativa FROM lojas ORDER BY id ASC LIMIT 1").fetchone()
    if not loja_row:
        conn.execute(
            """
            INSERT INTO lojas (codigo_loja, nome_sistema, subtitulo, whatsapp_contato, db_url, ativa)
            VALUES (?, ?, ?, ?, ?, 1)
            """,
            (
                "loja_principal",
                "Revenda Pro - GestÃ£o de Usados",
                "Sistema Multi-Loja de Compra, Estoque, Vendas e NF-e",
                "(84) 98803-3455",
                _master_db_url(),
            ),
        )
        conn.commit()
        loja_row = conn.execute("SELECT id, codigo_loja, nome_sistema, subtitulo, whatsapp_contato, db_url, ativa FROM lojas ORDER BY id ASC LIMIT 1").fetchone()

    loja_padrao = {
        "id": loja_row[0],
        "codigo_loja": loja_row[1],
        "nome_sistema": loja_row[2],
        "subtitulo": loja_row[3] or "",
        "whatsapp_contato": loja_row[4] or "",
        "db_url": loja_row[5] or "",
        "ativa": int(loja_row[6] or 0) == 1,
    }

    admin_exists = conn.execute("SELECT id, loja_id FROM usuarios WHERE usuario = ?", ("admin",)).fetchone()
    if not admin_exists:
        conn.execute(
            "INSERT INTO usuarios (nome, usuario, senha_hash, perfil, ativo, loja_id) VALUES (?, ?, ?, ?, 1, ?)",
            ("Administrador Geral", "admin", hash_senha("admin123"), "admin", loja_padrao["id"]),
        )
    elif admin_exists[1] is None:
        conn.execute("UPDATE usuarios SET loja_id = ? WHERE id = ?", (loja_padrao["id"], admin_exists[0]))

    conn.commit()
    conn.close()
    return loja_padrao


def listar_lojas(apenas_ativas: bool = False) -> list[dict]:
    conn = conectar_mestre()
    sql = "SELECT id, codigo_loja, nome_sistema, subtitulo, whatsapp_contato, db_url, ativa FROM lojas"
    if apenas_ativas:
        sql += " WHERE ativa = 1"
    sql += " ORDER BY id ASC"
    rows = conn.execute(sql).fetchall()
    conn.close()
    return [
        {
            "id": r[0],
            "codigo_loja": r[1],
            "nome_sistema": r[2],
            "subtitulo": r[3] or "",
            "whatsapp_contato": r[4] or "",
            "db_url": r[5] or "",
            "ativa": int(r[6] or 0) == 1,
        }
        for r in rows
    ]


def obter_loja_por_id(loja_id: int | None) -> dict | None:
    if loja_id is None:
        return None
    conn = conectar_mestre()
    r = conn.execute(
        "SELECT id, codigo_loja, nome_sistema, subtitulo, whatsapp_contato, db_url, ativa FROM lojas WHERE id = ?",
        (int(loja_id),),
    ).fetchone()
    conn.close()
    if not r:
        return None
    return {
        "id": r[0],
        "codigo_loja": r[1],
        "nome_sistema": r[2],
        "subtitulo": r[3] or "",
        "whatsapp_contato": r[4] or "",
        "db_url": r[5] or "",
        "ativa": int(r[6] or 0) == 1,
    }


def criar_tabelas_loja(loja: dict) -> None:
    conn = conectar_loja(loja)
    is_pg = usa_postgres(loja.get("db_url"))
    pk_auto = "SERIAL PRIMARY KEY" if is_pg else "INTEGER PRIMARY KEY AUTOINCREMENT"
    real_type = "DOUBLE PRECISION" if is_pg else "REAL"

    conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS veiculos (
            id {pk_auto},
            origem TEXT,
            marca TEXT,
            modelo TEXT,
            ano_fab_mod TEXT,
            placa TEXT UNIQUE,
            renavam TEXT,
            chassi TEXT,
            cor TEXT,
            km INTEGER DEFAULT 0,
            valor_compra {real_type} DEFAULT 0,
            valor_venda {real_type} DEFAULT 0,
            observacoes_avaria TEXT,
            status TEXT DEFAULT 'DisponÃ­vel',
            foto_path TEXT
        )
        """
    )
    conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS despesas_veiculo (
            id {pk_auto},
            veiculo_id INTEGER NOT NULL,
            descricao TEXT NOT NULL,
            valor {real_type} NOT NULL DEFAULT 0,
            data_gasto TEXT NOT NULL
        )
        """
    )
    conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS clientes (
            id {pk_auto},
            nome TEXT NOT NULL,
            cpf_cnpj TEXT,
            telefone TEXT,
            endereco TEXT,
            perfil_busca TEXT
        )
        """
    )
    conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS vendas (
            id {pk_auto},
            veiculo_vendido_id INTEGER NOT NULL,
            cliente_id INTEGER NOT NULL,
            vendedor_usuario TEXT,
            data_venda TEXT NOT NULL,
            valor_venda_final {real_type} NOT NULL DEFAULT 0,
            forma_pagamento TEXT,
            veiculo_troca_placa TEXT,
            valor_abatido_troca {real_type} DEFAULT 0,
            lucro_liquido {real_type} DEFAULT 0
        )
        """
    )
    conn.commit()
    conn.close()


def criar_tabelas() -> None:
    loja_padrao = criar_tabelas_mestre()
    criar_tabelas_loja(loja_padrao)


def autenticar_usuario(usuario: str, senha: str):
    conn = conectar_mestre()
    cur = conn.cursor()
    cur.execute(
        "SELECT id, nome, usuario, perfil, ativo, loja_id FROM usuarios WHERE LOWER(usuario) = LOWER(?) AND senha_hash = ?",
        (usuario.strip(), hash_senha(senha)),
    )
    row = cur.fetchone()
    conn.close()
    if not row:
        return None
    return {
        "id": row[0],
        "nome": row[1],
        "usuario": row[2],
        "perfil": row[3],
        "bloqueado": int(row[4] or 0) == 0,
        "loja_id": row[5],
    }