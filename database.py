import hashlib
import os
import sqlite3
import tempfile
import psycopg2
from psycopg2.extras import RealDictCursor


def _db_url() -> str:
    url = (os.environ.get("DATABASE_URL") or "").strip()
    if not url:
        try:
            import streamlit as st
            url = str(st.secrets.get("DATABASE_URL", "")).strip()
        except Exception:
            url = ""
    return url


def usa_postgres() -> bool:
    url = _db_url()
    return url.startswith("postgres://") or url.startswith("postgresql://")


def _sqlite_path() -> str:
    base = os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()
    pasta = os.path.join(base, "RevendaPro")
    os.makedirs(pasta, exist_ok=True)
    return os.path.join(pasta, "revenda_pro.db")


def _sql(query: str) -> str:
    if usa_postgres():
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
        q = _sql(sql)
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


def conectar():
    if usa_postgres():
        url = _db_url()
        sslmode = "require" if "sslmode=" not in url else None
        raw = psycopg2.connect(url, sslmode=sslmode) if sslmode else psycopg2.connect(url)
        return _ConnWrapper(raw, True)
    raw = sqlite3.connect(_sqlite_path(), check_same_thread=False)
    return _ConnWrapper(raw, False)


def hash_senha(senha: str) -> str:
    return hashlib.sha256(senha.encode("utf-8")).hexdigest()


def criar_tabelas() -> None:
    conn = conectar()
    is_pg = usa_postgres()
    pk_auto = "SERIAL PRIMARY KEY" if is_pg else "INTEGER PRIMARY KEY AUTOINCREMENT"
    real_type = "DOUBLE PRECISION" if is_pg else "REAL"

    conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS usuarios (
            id {pk_auto},
            nome TEXT NOT NULL,
            usuario TEXT NOT NULL UNIQUE,
            senha_hash TEXT NOT NULL,
            perfil TEXT NOT NULL DEFAULT 'vendedor',
            ativo INTEGER NOT NULL DEFAULT 1
        )
        """
    )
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
            status TEXT DEFAULT 'Disponível',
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

    admin_exists = conn.execute("SELECT id FROM usuarios WHERE usuario = ?", ("admin",)).fetchone()
    if not admin_exists:
        conn.execute(
            "INSERT INTO usuarios (nome, usuario, senha_hash, perfil, ativo) VALUES (?, ?, ?, ?, ?)",
            ("Administrador", "admin", hash_senha("admin123"), "admin", 1),
        )
    conn.commit()
    conn.close()


def autenticar_usuario(usuario: str, senha: str):
    conn = conectar()
    cur = conn.cursor()
    cur.execute(
        "SELECT id, nome, usuario, perfil, ativo FROM usuarios WHERE LOWER(usuario) = LOWER(?) AND senha_hash = ?",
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
    }