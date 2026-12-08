import hashlib
import os
import urllib.parse
from datetime import datetime
from io import BytesIO
from pathlib import Path
import sqlite3

import streamlit as st

try:
    import psycopg2
    import psycopg2.extras
    HAS_PSYCOPG2 = True
except Exception:
    psycopg2 = None
    HAS_PSYCOPG2 = False

try:
    from caminhos import obter_pasta_fotos
except ImportError:
    def obter_pasta_fotos(loja_id=None):
        base = Path(os.environ.get("REVENDA_FOTOS_DIR", "/tmp/revenda_pro_fotos"))
        pasta = base / (f"loja_{loja_id}" if loja_id is not None else "padrao")
        pasta.mkdir(parents=True, exist_ok=True)
        return str(pasta)

try:
    from gerador_pdf import gerar_contrato_venda
except ImportError:
    def gerar_contrato_venda(dados=None, *args, **kwargs):
        linhas = ["CONTRATO DE COMPRA E VENDA DE VEICULO", "-" * 45]
        if isinstance(dados, dict):
            for k, v in dados.items():
                linhas.append(f"{k}: {v}")
        elif dados is not None:
            linhas.append(str(dados))
        buf = BytesIO()
        buf.write(("\n".join(linhas) + "\n").encode("utf-8", "replace"))
        return buf.getvalue()

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("REVENDA_DATA_DIR", str(BASE_DIR / "data")))
DATA_DIR.mkdir(parents=True, exist_ok=True)
MASTER_DB_PATH = DATA_DIR / "plataforma_master.sqlite"


def hash_senha(senha: str) -> str:
    return hashlib.sha256((senha or "").strip().encode("utf-8")).hexdigest()


def slugify_codigo(texto: str) -> str:
    limpo = "".join(ch.lower() if ch.isalnum() else "_" for ch in (texto or "").strip())
    while "__" in limpo:
        limpo = limpo.replace("__", "_")
    return limpo.strip("_") or "loja"


def is_postgres_url(url: str) -> bool:
    if not url:
        return False
    u = url.strip().lower()
    return u.startswith("postgres://") or u.startswith("postgresql://")


def get_master_conn():
    conn = sqlite3.connect(str(MASTER_DB_PATH), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def get_store_db_path(loja_id: int, codigo: str) -> Path:
    return DATA_DIR / f"db_loja_{int(loja_id)}_{slugify_codigo(codigo)}.sqlite"


def get_store_conn(loja: dict):
    db_url = (loja.get("db_url") or "").strip()
    if is_postgres_url(db_url):
        if not HAS_PSYCOPG2:
            raise RuntimeError("psycopg2-binary nao instalado para conectar ao PostgreSQL.")
        return psycopg2.connect(db_url)
    sqlite_path = get_store_db_path(int(loja["id"]), str(loja.get("codigo", "loja")))
    conn = sqlite3.connect(str(sqlite_path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init_master_db():
    conn = get_master_conn()
    try:
        cur = conn.cursor()
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS lojas (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                codigo TEXT UNIQUE NOT NULL,
                nome_sistema TEXT NOT NULL,
                parceiro_nome TEXT DEFAULT '',
                telefone TEXT DEFAULT '',
                cidade TEXT DEFAULT '',
                plano TEXT DEFAULT 'Pro',
                db_url TEXT DEFAULT '',
                ativa INTEGER DEFAULT 1,
                criado_em TEXT NOT NULL
            )
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS usuarios (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                nome_completo TEXT NOT NULL,
                senha_hash TEXT NOT NULL,
                perfil TEXT NOT NULL DEFAULT 'parceiro',
                loja_id INTEGER,
                ativo INTEGER DEFAULT 1
            )
            """
        )

        # Garante compatibilidade caso tabela antiga exista
        cols_lojas = [r["name"] for r in cur.execute("PRAGMA table_info(lojas)").fetchall()]
        if "parceiro_nome" not in cols_lojas:
            cur.execute("ALTER TABLE lojas ADD COLUMN parceiro_nome TEXT DEFAULT ''")
        if "plano" not in cols_lojas:
            cur.execute("ALTER TABLE lojas ADD COLUMN plano TEXT DEFAULT 'Pro'")

        cur.execute("SELECT COUNT(*) AS total FROM lojas")
        if cur.fetchone()["total"] == 0:
            secret_url = ""
            try:
                if "DATABASE_URL" in st.secrets:
                    secret_url = str(st.secrets["DATABASE_URL"]).strip()
            except Exception:
                secret_url = ""
            cur.execute(
                """
                INSERT INTO lojas (codigo, nome_sistema, parceiro_nome, telefone, cidade, plano, db_url, ativa, criado_em)
                VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?)
                """,
                ("matriz", "Revenda Pro - Matriz", "Dono da Plataforma", "", "", "Master", secret_url, datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
            )

        cur.execute("SELECT id FROM lojas ORDER BY id ASC LIMIT 1")
        row_loja = cur.fetchone()
        primeira_loja_id = int(row_loja["id"]) if row_loja else 1

        cur.execute("SELECT id FROM usuarios WHERE username = 'admin'")
        if not cur.fetchone():
            cur.execute(
                """
                INSERT INTO usuarios (username, nome_completo, senha_hash, perfil, loja_id, ativo)
                VALUES (?, ?, ?, 'dono', NULL, 1)
                """,
                ("admin", "Administrador da Plataforma", hash_senha("admin123")),
            )

        cur.execute("SELECT id FROM usuarios WHERE username = 'parceiro'")
        if not cur.fetchone():
            cur.execute(
                """
                INSERT INTO usuarios (username, nome_completo, senha_hash, perfil, loja_id, ativo)
                VALUES (?, ?, ?, 'parceiro', ?, 1)
                """,
                ("parceiro", "Parceiro Exemplo", hash_senha("123456"), primeira_loja_id),
            )

        conn.commit()
    finally:
        conn.close()


def init_store_db(loja: dict):
    db_url = (loja.get("db_url") or "").strip()
    if is_postgres_url(db_url):
        if not HAS_PSYCOPG2:
            return
        conn = get_store_conn(loja)
        try:
            cur = conn.cursor()
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS veiculos (
                    id SERIAL PRIMARY KEY,
                    marca TEXT NOT NULL,
                    modelo TEXT NOT NULL,
                    ano INTEGER NOT NULL,
                    placa TEXT NOT NULL,
                    cor TEXT DEFAULT '',
                    preco REAL NOT NULL DEFAULT 0,
                    status TEXT NOT NULL DEFAULT 'Disponivel',
                    custo_oficina REAL NOT NULL DEFAULT 0,
                    criado_em TEXT NOT NULL
                )
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS clientes (
                    id SERIAL PRIMARY KEY,
                    nome TEXT NOT NULL,
                    cpf_cnpj TEXT DEFAULT '',
                    telefone TEXT DEFAULT '',
                    cidade TEXT DEFAULT '',
                    criado_em TEXT NOT NULL
                )
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS vendas (
                    id SERIAL PRIMARY KEY,
                    veiculo_id INTEGER,
                    veiculo_desc TEXT NOT NULL,
                    cliente_nome TEXT NOT NULL,
                    valor_venda REAL NOT NULL DEFAULT 0,
                    pagamento TEXT DEFAULT 'A vista',
                    data_venda TEXT NOT NULL
                )
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS notas_fiscais (
                    id SERIAL PRIMARY KEY,
                    numero_nfe TEXT NOT NULL,
                    serie TEXT DEFAULT '1',
                    tipo_operacao TEXT DEFAULT 'Venda de Veiculo',
                    destinatario TEXT NOT NULL,
                    cpf_cnpj TEXT DEFAULT '',
                    veiculo_placa TEXT DEFAULT '',
                    valor_total REAL NOT NULL DEFAULT 0,
                    chave_acesso TEXT DEFAULT '',
                    status TEXT DEFAULT 'Emitida',
                    data_emissao TEXT NOT NULL
                )
                """
            )
            conn.commit()
        finally:
            conn.close()
        return

    conn = get_store_conn(loja)
    try:
        cur = conn.cursor()
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS veiculos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                marca TEXT NOT NULL,
                modelo TEXT NOT NULL,
                ano INTEGER NOT NULL,
                placa TEXT NOT NULL,
                cor TEXT DEFAULT '',
                preco REAL NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'Disponivel',
                custo_oficina REAL NOT NULL DEFAULT 0,
                criado_em TEXT NOT NULL
            )
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS clientes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                nome TEXT NOT NULL,
                cpf_cnpj TEXT DEFAULT '',
                telefone TEXT DEFAULT '',
                cidade TEXT DEFAULT '',
                criado_em TEXT NOT NULL
            )
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS vendas (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                veiculo_id INTEGER,
                veiculo_desc TEXT NOT NULL,
                cliente_nome TEXT NOT NULL,
                valor_venda REAL NOT NULL DEFAULT 0,
                pagamento TEXT DEFAULT 'A vista',
                data_venda TEXT NOT NULL
            )
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS notas_fiscais (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                numero_nfe TEXT NOT NULL,
                serie TEXT DEFAULT '1',
                tipo_operacao TEXT DEFAULT 'Venda de Veiculo',
                destinatario TEXT NOT NULL,
                cpf_cnpj TEXT DEFAULT '',
                veiculo_placa TEXT DEFAULT '',
                valor_total REAL NOT NULL DEFAULT 0,
                chave_acesso TEXT DEFAULT '',
                status TEXT DEFAULT 'Emitida',
                data_emissao TEXT NOT NULL
            )
            """
        )
        conn.commit()
    finally:
        conn.close()


def listar_lojas(apenas_ativas: bool = False):
    conn = get_master_conn()
    try:
        sql = "SELECT * FROM lojas"
        if apenas_ativas:
            sql += " WHERE ativa = 1"
        sql += " ORDER BY id ASC"
        return [dict(r) for r in conn.execute(sql).fetchall()]
    finally:
        conn.close()


def obter_loja_por_id(loja_id):
    if loja_id is None:
        return None
    conn = get_master_conn()
    try:
        row = conn.execute("SELECT * FROM lojas WHERE id = ?", (int(loja_id),)).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def obter_loja_por_codigo(codigo: str):
    if not codigo:
        return None
    conn = get_master_conn()
    try:
        row = conn.execute("SELECT * FROM lojas WHERE LOWER(codigo) = ?", (codigo.strip().lower(),)).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def criar_loja_com_parceiro(
    nome_sistema: str,
    codigo: str,
    parceiro_nome: str,
    telefone: str,
    cidade: str,
    plano: str,
    db_url: str,
    parceiro_user: str = "",
    parceiro_senha: str = "",
):
    nome_limpo = (nome_sistema or "").strip() or f"Loja {datetime.now().strftime('%H%M%S')}"
    cod_base = slugify_codigo(codigo or nome_limpo)

    conn = get_master_conn()
    try:
        cod_final = cod_base
        idx = 2
        while conn.execute("SELECT id FROM lojas WHERE codigo = ?", (cod_final,)).fetchone():
            cod_final = f"{cod_base}_{idx}"
            idx += 1

        agora = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        conn.execute(
            """
            INSERT INTO lojas (codigo, nome_sistema, parceiro_nome, telefone, cidade, plano, db_url, ativa, criado_em)
            VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?)
            """,
            (
                cod_final,
                nome_limpo,
                (parceiro_nome or "").strip(),
                (telefone or "").strip(),
                (cidade or "").strip(),
                (plano or "Pro").strip(),
                (db_url or "").strip(),
                agora,
            ),
        )
        conn.commit()
        loja_dict = dict(conn.execute("SELECT * FROM lojas WHERE codigo = ?", (cod_final,)).fetchone())

        usuario_criado = None
        if (parceiro_user or "").strip() and (parceiro_senha or "").strip():
            u_base = slugify_codigo(parceiro_user)
            u_final = u_base
            u_idx = 2
            while conn.execute("SELECT id FROM usuarios WHERE username = ?", (u_final,)).fetchone():
                u_final = f"{u_base}_{u_idx}"
                u_idx += 1
            conn.execute(
                """
                INSERT INTO usuarios (username, nome_completo, senha_hash, perfil, loja_id, ativo)
                VALUES (?, ?, ?, 'parceiro', ?, 1)
                """,
                (
                    u_final,
                    (parceiro_nome or nome_limpo).strip(),
                    hash_senha(parceiro_senha),
                    int(loja_dict["id"]),
                ),
            )
            conn.commit()
            usuario_criado = u_final
    finally:
        conn.close()

    init_store_db(loja_dict)
    obter_pasta_fotos(loja_dict["id"])
    return loja_dict, usuario_criado


def atualizar_loja_status(loja_id: int, nome_sistema: str, parceiro_nome: str, telefone: str, cidade: str, plano: str, db_url: str, ativa: bool):
    conn = get_master_conn()
    try:
        conn.execute(
            """
            UPDATE lojas
            SET nome_sistema = ?, parceiro_nome = ?, telefone = ?, cidade = ?, plano = ?, db_url = ?, ativa = ?
            WHERE id = ?
            """,
            (
                nome_sistema.strip(),
                parceiro_nome.strip(),
                telefone.strip(),
                cidade.strip(),
                plano.strip(),
                db_url.strip(),
                1 if ativa else 0,
                int(loja_id),
            ),
        )
        conn.commit()
    finally:
        conn.close()
    loja = obter_loja_por_id(loja_id)
    if loja:
        init_store_db(loja)


def listar_usuarios():
    conn = get_master_conn()
    try:
        rows = conn.execute(
            """
            SELECT u.id, u.username, u.nome_completo, u.perfil, u.loja_id, u.ativo,
                   COALESCE(l.nome_sistema, 'Plataforma Geral') AS nome_loja,
                   COALESCE(l.codigo, '-') AS codigo_loja
            FROM usuarios u
            LEFT JOIN lojas l ON u.loja_id = l.id
            ORDER BY u.id ASC
            """
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def criar_usuario_parceiro(username: str, nome_completo: str, senha: str, perfil: str, loja_id):
    u_clean = slugify_codigo(username)
    if not u_clean or not (senha or "").strip():
        raise ValueError("Informe usuario e senha.")
    conn = get_master_conn()
    try:
        conn.execute(
            """
            INSERT INTO usuarios (username, nome_completo, senha_hash, perfil, loja_id, ativo)
            VALUES (?, ?, ?, ?, ?, 1)
            """,
            (
                u_clean,
                (nome_completo or u_clean).strip(),
                hash_senha(senha),
                perfil,
                int(loja_id) if loja_id is not None else None,
            ),
        )
        conn.commit()
    finally:
        conn.close()
    return u_clean


def resetar_senha_usuario(user_id: int, nova_senha: str):
    if not (nova_senha or "").strip():
        raise ValueError("Informe a nova senha.")
    conn = get_master_conn()
    try:
        conn.execute("UPDATE usuarios SET senha_hash = ? WHERE id = ?", (hash_senha(nova_senha), int(user_id)))
        conn.commit()
    finally:
        conn.close()


def autenticar_usuario(username: str, senha: str):
    u_clean = (username or "").strip().lower()
    s_hash = hash_senha(senha or "")
    conn = get_master_conn()
    try:
        row = conn.execute("SELECT * FROM usuarios WHERE LOWER(username) = ? AND ativo = 1", (u_clean,)).fetchone()
        if not row:
            return None
        user = dict(row)
        return user if user["senha_hash"] == s_hash else None
    finally:
        conn.close()


def _query_store(loja: dict, sql_sqlite: str, params_sqlite: tuple, sql_pg: str, params_pg: tuple, fetch: bool = True):
    db_url = (loja.get("db_url") or "").strip()
    if is_postgres_url(db_url):
        if not HAS_PSYCOPG2:
            return [] if fetch else None
        conn = get_store_conn(loja)
        try:
            cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) if fetch else conn.cursor()
            cur.execute(sql_pg, params_pg)
            res = [dict(r) for r in cur.fetchall()] if fetch else None
            conn.commit()
            return res
        finally:
            conn.close()

    conn = get_store_conn(loja)
    try:
        cur = conn.cursor()
        cur.execute(sql_sqlite, params_sqlite)
        res = [dict(r) for r in cur.fetchall()] if fetch else None
        conn.commit()
        return res
    finally:
        conn.close()


def carregar_veiculos(loja: dict):
    return _query_store(loja, "SELECT * FROM veiculos ORDER BY id DESC", (), "SELECT * FROM veiculos ORDER BY id DESC", (), True)


def inserir_veiculo(loja: dict, marca: str, modelo: str, ano: int, placa: str, cor: str, preco: float, custo_oficina: float):
    agora = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    vals = (marca.strip(), modelo.strip(), int(ano), placa.strip().upper(), cor.strip(), float(preco), float(custo_oficina), agora)
    _query_store(
        loja,
        "INSERT INTO veiculos (marca, modelo, ano, placa, cor, preco, status, custo_oficina, criado_em) VALUES (?, ?, ?, ?, ?, ?, 'Disponivel', ?, ?)",
        vals,
        "INSERT INTO veiculos (marca, modelo, ano, placa, cor, preco, status, custo_oficina, criado_em) VALUES (%s, %s, %s, %s, %s, %s, 'Disponivel', %s, %s)",
        vals,
        False,
    )


def carregar_clientes(loja: dict):
    return _query_store(loja, "SELECT * FROM clientes ORDER BY id DESC", (), "SELECT * FROM clientes ORDER BY id DESC", (), True)


def inserir_cliente(loja: dict, nome: str, cpf_cnpj: str, telefone: str, cidade: str):
    agora = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    vals = (nome.strip(), cpf_cnpj.strip(), telefone.strip(), cidade.strip(), agora)
    _query_store(
        loja,
        "INSERT INTO clientes (nome, cpf_cnpj, telefone, cidade, criado_em) VALUES (?, ?, ?, ?, ?)",
        vals,
        "INSERT INTO clientes (nome, cpf_cnpj, telefone, cidade, criado_em) VALUES (%s, %s, %s, %s, %s)",
        vals,
        False,
    )


def carregar_vendas(loja: dict):
    return _query_store(loja, "SELECT * FROM vendas ORDER BY id DESC", (), "SELECT * FROM vendas ORDER BY id DESC", (), True)


def registrar_venda(loja: dict, veiculo_id, veiculo_desc: str, cliente_nome: str, valor_venda: float, pagamento: str):
    data_venda = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    vals = (veiculo_id, veiculo_desc, cliente_nome, float(valor_venda), pagamento, data_venda)
    _query_store(
        loja,
        "INSERT INTO vendas (veiculo_id, veiculo_desc, cliente_nome, valor_venda, pagamento, data_venda) VALUES (?, ?, ?, ?, ?, ?)",
        vals,
        "INSERT INTO vendas (veiculo_id, veiculo_desc, cliente_nome, valor_venda, pagamento, data_venda) VALUES (%s, %s, %s, %s, %s, %s)",
        vals,
        False,
    )
    if veiculo_id is not None:
        _query_store(loja, "UPDATE veiculos SET status = 'Vendido' WHERE id = ?", (int(veiculo_id),), "UPDATE veiculos SET status = 'Vendido' WHERE id = %s", (int(veiculo_id),), False)


def carregar_notas_fiscais(loja: dict):
    return _query_store(loja, "SELECT * FROM notas_fiscais ORDER BY id DESC", (), "SELECT * FROM notas_fiscais ORDER BY id DESC", (), True)


def registrar_nota_fiscal(loja: dict, numero_nfe: str, serie: str, tipo_operacao: str, destinatario: str, cpf_cnpj: str, veiculo_placa: str, valor_total: float, chave_acesso: str, status: str):
    agora = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    vals = (numero_nfe.strip(), serie.strip() or "1", tipo_operacao.strip(), destinatario.strip(), cpf_cnpj.strip(), veiculo_placa.strip().upper(), float(valor_total), chave_acesso.strip(), status.strip(), agora)
    _query_store(
        loja,
        "INSERT INTO notas_fiscais (numero_nfe, serie, tipo_operacao, destinatario, cpf_cnpj, veiculo_placa, valor_total, chave_acesso, status, data_emissao) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        vals,
        "INSERT INTO notas_fiscais (numero_nfe, serie, tipo_operacao, destinatario, cpf_cnpj, veiculo_placa, valor_total, chave_acesso, status, data_emissao) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
        vals,
        False,
    )


def construir_link_loja(codigo_loja: str) -> str:
    query = urllib.parse.urlencode({"loja": codigo_loja})
    return f"?{query}"


def render_login(loja_url_param: str):
    loja_filtrada = obter_loja_por_codigo(loja_url_param) if loja_url_param else None

    st.markdown("## Plataforma de Lojas — Revenda Pro")
    if loja_filtrada:
        st.info(f"Acesso direcionado para a loja: **{loja_filtrada['nome_sistema']}** (`{loja_filtrada['codigo']}`)")
    else:
        st.caption("Entre com seu usuario de parceiro (para gerenciar sua loja) ou usuario master (para criar e gerenciar lojas de parceiros).")

    with st.form("form_login_plataforma"):
        usuario = st.text_input("Usuario", placeholder="Digite seu usuario")
        senha = st.text_input("Senha", type="password", placeholder="Digite sua senha")
        entrar = st.form_submit_button("Entrar na Plataforma", type="primary")

    if entrar:
        user = autenticar_usuario(usuario, senha)
        if not user:
            st.error("Usuario ou senha invalidos ou inativos.")
            return

        if user["perfil"] == "dono":
            loja_inicial = loja_filtrada or (listar_lojas(apenas_ativas=True)[0] if listar_lojas(apenas_ativas=True) else None)
            st.session_state["usuario_logado"] = user
            st.session_state["loja_ativa_id"] = int(loja_inicial["id"]) if loja_inicial else None
            st.session_state["modo_master"] = True
            st.rerun()

        # Usuario parceiro: vai direto para a loja vinculada a ele
        if user.get("loja_id") is None:
            st.error("Este usuario parceiro ainda nao esta vinculado a nenhuma loja.")
            return

        loja_parceiro = obter_loja_por_id(user["loja_id"])
        if not loja_parceiro or not loja_parceiro.get("ativa", 1):
            st.error("A loja vinculada ao seu usuario esta suspensa ou inativa. Fale com o administrador.")
            return

        if loja_filtrada and int(loja_filtrada["id"]) != int(loja_parceiro["id"]):
            st.error(f"Este link pertence a outra loja. Seu acesso e da loja: {loja_parceiro['nome_sistema']}.")
            return

        st.session_state["usuario_logado"] = user
        st.session_state["loja_ativa_id"] = int(loja_parceiro["id"])
        st.session_state["modo_master"] = False
        st.rerun()


def render_painel_parceiros_e_lojas():
    st.subheader("Gestao de Lojas & Parceiros (Dono da Plataforma)")
    st.write("Crie novas lojas para parceiros, gere o acesso de cada parceiro e compartilhe o link da loja.")

    with st.expander("Criar Nova Loja + Acesso do Parceiro", expanded=True):
        with st.form("form_criar_loja_parceiro", clear_on_submit=True):
            st.markdown("**1. Dados da Loja do Parceiro**")
            c1, c2, c3 = st.columns(3)
            nome_sistema = c1.text_input("Nome da Loja / Revenda", placeholder="Ex: Auto Sul Veiculos")
            codigo = c2.text_input("Codigo da Loja (slug)", placeholder="Ex: auto_sul")
            plano = c3.selectbox("Plano", ["Basico", "Pro", "Master"])

            c4, c5, c6 = st.columns(3)
            parceiro_nome = c4.text_input("Nome do Parceiro Responsavel", placeholder="Ex: Carlos Eduardo")
            telefone = c5.text_input("WhatsApp do Parceiro", placeholder="(84) 99999-9999")
            cidade = c6.text_input("Cidade / UF", placeholder="Ex: Natal - RN")

            db_url = st.text_input(
                "URL PostgreSQL exclusiva da loja (opcional - vazio usa banco SQLite isolado da loja)",
                placeholder="postgresql://usuario:senha@host:5432/banco_loja",
            )

            st.markdown("**2. Credenciais de Acesso do Parceiro (opcional agora, pode criar depois)**")
            u1, u2 = st.columns(2)
            parceiro_user = u1.text_input("Usuario de Login do Parceiro", placeholder="Ex: parceiro_autosul")
            parceiro_senha = u2.text_input("Senha do Parceiro", type="password", placeholder="Defina uma senha inicial")

            if st.form_submit_button("Criar Loja e Gerar Acesso", type="primary"):
                try:
                    loja_criada, u_criado = criar_loja_com_parceiro(
                        nome_sistema=nome_sistema,
                        codigo=codigo,
                        parceiro_nome=parceiro_nome,
                        telefone=telefone,
                        cidade=cidade,
                        plano=plano,
                        db_url=db_url,
                        parceiro_user=parceiro_user,
                        parceiro_senha=parceiro_senha,
                    )
                    msg = f"Loja '{loja_criada['nome_sistema']}' criada (codigo: `{loja_criada['codigo']}`)! Parametro de link: `{construir_link_loja(loja_criada['codigo'])}`"
                    if u_criado:
                        msg += f" | Login do parceiro: `{u_criado}`"
                    st.success(msg)
                    st.rerun()
                except Exception as e:
                    st.error(f"Erro ao criar loja: {e}")

    lojas = listar_lojas(apenas_ativas=False)
    st.markdown("### Lojas Cadastradas na Plataforma")
    for l in lojas:
        init_store_db(l)
        qtd_veic = len(carregar_veiculos(l))
        qtd_vendas = len(carregar_vendas(l))
        tipo_banco = "PostgreSQL" if is_postgres_url(l.get("db_url", "")) else f"SQLite ({get_store_db_path(l['id'], l['codigo']).name})"
        status_txt = "Ativa" if l.get("ativa", 1) else "Suspensa"

        with st.container(border=True):
            st.markdown(
                f"**{l['nome_sistema']}** (`{l['codigo']}`) — Parceiro: **{l.get('parceiro_nome') or 'Nao informado'}** | "
                f"Plano: `{l.get('plano') or 'Pro'}` | Status: `{status_txt}` | Banco: `{tipo_banco}`"
            )
            st.caption(f"Estoque: {qtd_veic} veiculos | Vendas: {qtd_vendas} | Parametro de link direto: `?loja={l['codigo']}`")

            with st.form(f"form_loja_{l['id']}"):
                c1, c2, c3 = st.columns(3)
                n_nome = c1.text_input("Nome da Loja", value=l["nome_sistema"], key=f"ln_{l['id']}")
                n_parc = c2.text_input("Parceiro", value=l.get("parceiro_nome") or "", key=f"lp_{l['id']}")
                n_plano = c3.text_input("Plano", value=l.get("plano") or "Pro", key=f"lpl_{l['id']}")

                c4, c5, c6 = st.columns(3)
                n_tel = c4.text_input("Telefone", value=l.get("telefone") or "", key=f"lt_{l['id']}")
                n_cid = c5.text_input("Cidade", value=l.get("cidade") or "", key=f"lc_{l['id']}")
                n_ativa = c6.checkbox("Loja ativa (parceiro pode acessar)", value=bool(l.get("ativa", 1)), key=f"la_{l['id']}")

                n_url = st.text_input("URL PostgreSQL", value=l.get("db_url") or "", key=f"lu_{l['id']}")

                b1, b2 = st.columns(2)
                if b1.form_submit_button("Salvar Loja"):
                    atualizar_loja_status(l["id"], n_nome, n_parc, n_tel, n_cid, n_plano, n_url, n_ativa)
                    st.success("Loja atualizada!")
                    st.rerun()
                if b2.form_submit_button("Abrir Painel Desta Loja (Suporte)"):
                    st.session_state["loja_ativa_id"] = int(l["id"])
                    st.session_state["modo_master"] = False
                    st.rerun()


def render_usuarios_parceiros():
    st.subheader("Usuarios & Senhas dos Parceiros")
    lojas = listar_lojas(apenas_ativas=False)
    mapa_lojas = {f"{l['nome_sistema']} ({l['codigo']})": l["id"] for l in lojas}

    with st.form("form_add_parceiro_user", clear_on_submit=True):
        c1, c2, c3 = st.columns(3)
        username = c1.text_input("Usuario de Login")
        nome_completo = c2.text_input("Nome do Parceiro")
        senha = c3.text_input("Senha", type="password")

        c4, c5 = st.columns(2)
        perfil = c4.selectbox("Tipo de Acesso", ["parceiro", "dono"])
        opcoes_loja = list(mapa_lojas.keys()) + ["Sem vinculo (Apenas Dono)"]
        loja_sel = c5.selectbox("Loja do Parceiro", opcoes_loja)

        if st.form_submit_button("Criar Acesso", type="primary"):
            try:
                l_id = None if loja_sel == "Sem vinculo (Apenas Dono)" else mapa_lojas[loja_sel]
                u_criado = criar_usuario_parceiro(username, nome_completo, senha, perfil, l_id)
                st.success(f"Acesso criado para o usuario `{u_criado}`!")
                st.rerun()
            except Exception as e:
                st.error(f"Erro ao criar usuario: {e}")

    usuarios = listar_usuarios()
    if usuarios:
        st.markdown("### Contas Cadastradas")
        st.dataframe(
            [
                {
                    "ID": u["id"],
                    "Usuario": u["username"],
                    "Nome": u["nome_completo"],
                    "Perfil": u["perfil"],
                    "Loja": f"{u['nome_loja']} ({u['codigo_loja']})",
                    "Ativo": "Sim" if u["ativo"] else "Nao",
                }
                for u in usuarios
            ],
            use_container_width=True,
        )

        st.markdown("### Resetar Senha de Usuario")
        mapa_users = {f"{u['username']} - {u['nome_completo']} ({u['nome_loja']})": u["id"] for u in usuarios}
        with st.form("form_reset_senha", clear_on_submit=True):
            r1, r2 = st.columns(2)
            u_escolhido = r1.selectbox("Escolha o Usuario", list(mapa_users.keys()))
            nova_s = r2.text_input("Nova Senha", type="password")
            if st.form_submit_button("Atualizar Senha"):
                try:
                    resetar_senha_usuario(mapa_users[u_escolhido], nova_s)
                    st.success("Senha atualizada com sucesso!")
                except Exception as e:
                    st.error(f"Erro: {e}")


def render_dashboard_loja(loja: dict):
    st.subheader(f"Painel — {loja['nome_sistema']}")
    veiculos = carregar_veiculos(loja)
    clientes = carregar_clientes(loja)
    vendas = carregar_vendas(loja)
    notas = carregar_notas_fiscais(loja)

    disponiveis = sum(1 for v in veiculos if v.get("status") != "Vendido")
    faturamento = sum(float(v.get("valor_venda") or 0) for v in vendas)

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Veiculos no Estoque", len(veiculos))
    m2.metric("Disponiveis", disponiveis)
    m3.metric("Faturamento", f"R$ {faturamento:,.2f}")
    m4.metric("Notas Fiscais", len(notas))


def render_estoque_loja(loja: dict):
    st.subheader("Estoque de Veiculos")
    with st.form("form_veic_loja", clear_on_submit=True):
        c1, c2, c3, c4 = st.columns(4)
        marca = c1.text_input("Marca", placeholder="Toyota")
        modelo = c2.text_input("Modelo", placeholder="Corolla")
        ano = c3.number_input("Ano", min_value=1950, max_value=2030, value=2022)
        placa = c4.text_input("Placa", placeholder="ABC1D23")

        c5, c6, c7 = st.columns(3)
        cor = c5.text_input("Cor", placeholder="Prata")
        preco = c6.number_input("Preco (R$)", min_value=0.0, step=500.0)
        custo = c7.number_input("Custo Oficina (R$)", min_value=0.0, step=100.0)

        if st.form_submit_button("Salvar Veiculo", type="primary"):
            if not marca.strip() or not modelo.strip() or not placa.strip():
                st.error("Preencha Marca, Modelo e Placa.")
            else:
                inserir_veiculo(loja, marca, modelo, int(ano), placa, cor, float(preco), float(custo))
                st.success("Veiculo salvo no estoque da loja!")
                st.rerun()

    veiculos = carregar_veiculos(loja)
    if veiculos:
        st.dataframe(veiculos, use_container_width=True)
    else:
        st.info("Nenhum veiculo cadastrado nesta loja.")


def render_clientes_loja(loja: dict):
    st.subheader("Clientes")
    with st.form("form_cli_loja", clear_on_submit=True):
        c1, c2, c3, c4 = st.columns(4)
        nome = c1.text_input("Nome Completo")
        cpf_cnpj = c2.text_input("CPF / CNPJ")
        telefone = c3.text_input("Telefone")
        cidade = c4.text_input("Cidade")

        if st.form_submit_button("Salvar Cliente", type="primary"):
            if not nome.strip():
                st.error("Informe o nome do cliente.")
            else:
                inserir_cliente(loja, nome, cpf_cnpj, telefone, cidade)
                st.success("Cliente salvo!")
                st.rerun()

    clientes = carregar_clientes(loja)
    if clientes:
        st.dataframe(clientes, use_container_width=True)
    else:
        st.info("Nenhum cliente cadastrado nesta loja.")


def render_vendas_loja(loja: dict):
    st.subheader("Vendas & Contrato")
    veiculos = carregar_veiculos(loja)
    clientes = carregar_clientes(loja)
    disponiveis = [v for v in veiculos if v.get("status") != "Vendido"]

    if not disponiveis:
        st.info("Nenhum veiculo disponivel para venda nesta loja.")
    else:
        op_veic = {f"#{v['id']} - {v['marca']} {v['modelo']} ({v['ano']}) - Placa {v['placa']}": v for v in disponiveis}
        op_cli = {f"{c['nome']} ({c.get('cpf_cnpj') or 'sem doc'})": c for c in clientes} if clientes else {"Cliente Avulso": {"nome": "Cliente Avulso"}}

        with st.form("form_venda_loja"):
            v_key = st.selectbox("Veiculo", list(op_veic.keys()))
            c_key = st.selectbox("Cliente", list(op_cli.keys()))
            veic_obj = op_veic[v_key]
            cli_obj = op_cli[c_key]
            valor = st.number_input("Valor da Venda (R$)", min_value=0.0, value=float(veic_obj.get("preco") or 0.0), step=500.0)
            pagamento = st.selectbox("Forma de Pagamento", ["A vista", "Financiamento", "Parcelado", "Troca + Volta"])

            if st.form_submit_button("Registrar Venda", type="primary"):
                registrar_venda(loja, veic_obj["id"], v_key, cli_obj["nome"], float(valor), pagamento)
                st.success("Venda registrada!")
                st.rerun()

    vendas = carregar_vendas(loja)
    if vendas:
        st.markdown("### Vendas Realizadas")
        st.dataframe(vendas, use_container_width=True)
        ultima = vendas[0]
        dados_contrato = {
            "Loja": loja["nome_sistema"],
            "Data": ultima.get("data_venda", ""),
            "Comprador": ultima.get("cliente_nome", ""),
            "Veiculo": ultima.get("veiculo_desc", ""),
            "Valor": f"R$ {float(ultima.get('valor_venda') or 0):,.2f}",
            "Pagamento": ultima.get("pagamento", ""),
        }
        st.download_button(
            label="Baixar Contrato da Ultima Venda (PDF)",
            data=gerar_contrato_venda(dados_contrato),
            file_name=f"contrato_{loja['codigo']}_{ultima.get('id', 'venda')}.pdf",
            mime="application/pdf",
        )


def render_nfe_loja(loja: dict):
    st.subheader("Notas Fiscais / NF-e")
    with st.form("form_nfe_loja", clear_on_submit=True):
        c1, c2, c3, c4 = st.columns(4)
        numero_nfe = c1.text_input("Numero da NF-e", placeholder="000001")
        serie = c2.text_input("Serie", value="1")
        tipo_op = c3.selectbox("Operacao", ["Venda de Veiculo", "Entrada / Compra", "Servico / Oficina", "Devolucao"])
        status_nfe = c4.selectbox("Status", ["Emitida", "Autorizada", "Pendente", "Cancelada"])

        c5, c6, c7, c8 = st.columns(4)
        destinatario = c5.text_input("Destinatario / Fornecedor")
        cpf_cnpj = c6.text_input("CPF / CNPJ")
        placa = c7.text_input("Placa", placeholder="ABC1D23")
        valor_total = c8.number_input("Valor Total (R$)", min_value=0.0, step=500.0)

        chave_acesso = st.text_input("Chave de Acesso / Observacao")

        if st.form_submit_button("Registrar Nota Fiscal", type="primary"):
            if not numero_nfe.strip() or not destinatario.strip():
                st.error("Informe o Numero da NF-e e o Destinatario.")
            else:
                registrar_nota_fiscal(loja, numero_nfe, serie, tipo_op, destinatario, cpf_cnpj, placa, float(valor_total), chave_acesso, status_nfe)
                st.success("Nota fiscal registrada!")
                st.rerun()

    notas = carregar_notas_fiscais(loja)
    if notas:
        st.dataframe(notas, use_container_width=True)
    else:
        st.info("Nenhuma nota fiscal registrada nesta loja.")


def main():
    init_master_db()
    params = st.query_params
    loja_param = str(params.get("loja", "") or "").strip()

    loja_url_obj = obter_loja_por_codigo(loja_param) if loja_param else None
    titulo_aba = loja_url_obj["nome_sistema"] if loja_url_obj else "Plataforma Revenda Pro"
    st.set_page_config(page_title=titulo_aba, layout="wide")

    if "usuario_logado" not in st.session_state or not st.session_state["usuario_logado"]:
        render_login(loja_param)
        return

    usuario = st.session_state["usuario_logado"]
    eh_dono = usuario.get("perfil") == "dono"
    modo_master = bool(st.session_state.get("modo_master", eh_dono))

    loja_ativa = obter_loja_por_id(st.session_state.get("loja_ativa_id"))
    if not loja_ativa:
        lojas_disp = listar_lojas(apenas_ativas=True)
        if lojas_disp:
            loja_ativa = lojas_disp[0]
            st.session_state["loja_ativa_id"] = int(loja_ativa["id"])

    if loja_ativa:
        init_store_db(loja_ativa)

    if eh_dono and modo_master:
        st.title("Plataforma Multi-Loja — Controle Geral")
        st.caption(f"Dono da Plataforma: {usuario['username']} | Gerencie lojas, parceiros e acessos")
    elif loja_ativa:
        st.title(loja_ativa["nome_sistema"])
        st.caption(f"Unidade: {loja_ativa['nome_sistema']} (`{loja_ativa['codigo']}`) | Usuario: {usuario['username']}")

    with st.sidebar:
        if eh_dono:
            st.markdown("### Controle da Plataforma")
            modo_master = st.toggle("Modo Dono (Lojas & Parceiros)", value=modo_master)
            st.session_state["modo_master"] = modo_master

            if modo_master:
                menu_master = st.radio("Menu Master", ["Lojas & Parceiros", "Usuarios & Senhas"])
            else:
                lojas_all = listar_lojas(apenas_ativas=False)
                if lojas_all and loja_ativa:
                    rotulos = [f"{l['nome_sistema']} ({l['codigo']})" for l in lojas_all]
                    idx_atual = next((i for i, l in enumerate(lojas_all) if int(l["id"]) == int(loja_ativa["id"])), 0)
                    sel = st.selectbox("Loja em Suporte", rotulos, index=idx_atual)
                    escolhida = lojas_all[rotulos.index(sel)]
                    if int(escolhida["id"]) != int(loja_ativa["id"]):
                        st.session_state["loja_ativa_id"] = int(escolhida["id"])
                        st.rerun()
                menu_loja = st.radio("Menu da Loja", ["Painel", "Estoque", "Clientes", "Vendas & Contrato", "Notas Fiscais / NF-e"])
        else:
            st.markdown(f"### {loja_ativa['nome_sistema'] if loja_ativa else 'Minha Loja'}")
            menu_loja = st.radio("Menu da Loja", ["Painel", "Estoque", "Clientes", "Vendas & Contrato", "Notas Fiscais / NF-e"])

        st.divider()
        if st.button("Sair do Sistema"):
            st.session_state.clear()
            st.rerun()

    if eh_dono and modo_master:
        if menu_master == "Lojas & Parceiros":
            render_painel_parceiros_e_lojas()
        elif menu_master == "Usuarios & Senhas":
            render_usuarios_parceiros()
    else:
        if not loja_ativa:
            st.warning("Nenhuma loja ativa selecionada.")
            return
        if menu_loja == "Painel":
            render_dashboard_loja(loja_ativa)
        elif menu_loja == "Estoque":
            render_estoque_loja(loja_ativa)
        elif menu_loja == "Clientes":
            render_clientes_loja(loja_ativa)
        elif menu_loja == "Vendas & Contrato":
            render_vendas_loja(loja_ativa)
        elif menu_loja == "Notas Fiscais / NF-e":
            render_nfe_loja(loja_ativa)


if __name__ == "__main__":
    main()