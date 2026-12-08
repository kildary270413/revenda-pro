import hashlib
import json
import os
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

try:
    import database as db_mod
except Exception:
    db_mod = None


BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("REVENDA_DATA_DIR", str(BASE_DIR / "data")))
DATA_DIR.mkdir(parents=True, exist_ok=True)
MASTER_DB_PATH = DATA_DIR / "revenda_master.sqlite"


def hash_senha(senha: str) -> str:
    return hashlib.sha256(senha.strip().encode("utf-8")).hexdigest()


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
    safe_code = "".join(ch if ch.isalnum() or ch in ("_", "-") else "_" for ch in (codigo or f"loja_{loja_id}"))
    return DATA_DIR / f"loja_{loja_id}_{safe_code}.sqlite"


def get_store_conn(loja: dict):
    db_url = (loja.get("db_url") or "").strip()
    if is_postgres_url(db_url):
        if not HAS_PSYCOPG2:
            raise RuntimeError("psycopg2-binary nao instalado para conectar ao PostgreSQL.")
        return psycopg2.connect(db_url)
    sqlite_path = get_store_db_path(int(loja["id"]), str(loja.get("codigo", "padrao")))
    conn = sqlite3.connect(str(sqlite_path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init_master_db():
    conn = get_master_conn()
    cur = conn.cursor()
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS lojas (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            codigo TEXT UNIQUE NOT NULL,
            nome_sistema TEXT NOT NULL,
            cnpj TEXT DEFAULT '',
            telefone TEXT DEFAULT '',
            cidade TEXT DEFAULT '',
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
            perfil TEXT NOT NULL DEFAULT 'vendedor',
            loja_id INTEGER,
            ativo INTEGER DEFAULT 1
        )
        """
    )

    cur.execute("SELECT COUNT(*) AS total FROM lojas")
    total_lojas = cur.fetchone()["total"]
    if total_lojas == 0:
        secret_url = ""
        try:
            if "DATABASE_URL" in st.secrets:
                secret_url = str(st.secrets["DATABASE_URL"]).strip()
        except Exception:
            secret_url = ""
        cur.execute(
            """
            INSERT INTO lojas (codigo, nome_sistema, cnpj, telefone, cidade, db_url, ativa, criado_em)
            VALUES (?, ?, ?, ?, ?, ?, 1, ?)
            """,
            (
                "matriz",
                "Revenda Pro - Matriz",
                "",
                "",
                "",
                secret_url,
                datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            ),
        )

    cur.execute("SELECT id FROM lojas ORDER BY id ASC LIMIT 1")
    primeira_loja = cur.fetchone()
    primeira_loja_id = int(primeira_loja["id"]) if primeira_loja else 1

    cur.execute("SELECT id FROM usuarios WHERE username = 'admin'")
    if not cur.fetchone():
        cur.execute(
            """
            INSERT INTO usuarios (username, nome_completo, senha_hash, perfil, loja_id, ativo)
            VALUES (?, ?, ?, 'admin', NULL, 1)
            """,
            ("admin", "Administrador Geral", hash_senha("admin123")),
        )

    cur.execute("SELECT id FROM usuarios WHERE username = 'vendedor'")
    if not cur.fetchone():
        cur.execute(
            """
            INSERT INTO usuarios (username, nome_completo, senha_hash, perfil, loja_id, ativo)
            VALUES (?, ?, ?, 'vendedor', ?, 1)
            """,
            ("vendedor", "Vendedor Padrao", hash_senha("123456"), primeira_loja_id),
        )

    conn.commit()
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
        conn.commit()
    finally:
        conn.close()


def listar_lojas(apenas_ativas: bool = True):
    conn = get_master_conn()
    try:
        sql = "SELECT * FROM lojas"
        if apenas_ativas:
            sql += " WHERE ativa = 1"
        sql += " ORDER BY id ASC"
        rows = conn.execute(sql).fetchall()
        return [dict(r) for r in rows]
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


def criar_loja(codigo: str, nome_sistema: str, cnpj: str, telefone: str, cidade: str, db_url: str):
    cod_limpo = "".join(ch if ch.isalnum() or ch in ("_", "-") else "_" for ch in codigo.strip().lower())
    if not cod_limpo:
        raise ValueError("Informe um codigo identificador valido para a loja.")
    if not nome_sistema.strip():
        raise ValueError("Informe o Nome do Sistema da loja.")

    conn = get_master_conn()
    try:
        conn.execute(
            """
            INSERT INTO lojas (codigo, nome_sistema, cnpj, telefone, cidade, db_url, ativa, criado_em)
            VALUES (?, ?, ?, ?, ?, ?, 1, ?)
            """,
            (
                cod_limpo,
                nome_sistema.strip(),
                cnpj.strip(),
                telefone.strip(),
                cidade.strip(),
                db_url.strip(),
                datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            ),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM lojas WHERE codigo = ?", (cod_limpo,)).fetchone()
        loja_dict = dict(row)
    finally:
        conn.close()

    init_store_db(loja_dict)
    obter_pasta_fotos(loja_dict["id"])
    return loja_dict


def atualizar_loja(loja_id: int, nome_sistema: str, cnpj: str, telefone: str, cidade: str, db_url: str, ativa: bool):
    conn = get_master_conn()
    try:
        conn.execute(
            """
            UPDATE lojas
            SET nome_sistema = ?, cnpj = ?, telefone = ?, cidade = ?, db_url = ?, ativa = ?
            WHERE id = ?
            """,
            (
                nome_sistema.strip(),
                cnpj.strip(),
                telefone.strip(),
                cidade.strip(),
                db_url.strip(),
                1 if ativa else 0,
                int(loja_id),
            ),
        )
        conn.commit()
    finally:
        conn.close()
    loja_atualizada = obter_loja_por_id(loja_id)
    if loja_atualizada:
        init_store_db(loja_atualizada)


def listar_usuarios():
    conn = get_master_conn()
    try:
        rows = conn.execute(
            """
            SELECT u.id, u.username, u.nome_completo, u.perfil, u.loja_id, u.ativo,
                   COALESCE(l.nome_sistema, 'Todas as Lojas') AS nome_loja
            FROM usuarios u
            LEFT JOIN lojas l ON u.loja_id = l.id
            ORDER BY u.id ASC
            """
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def criar_usuario(username: str, nome_completo: str, senha: str, perfil: str, loja_id):
    user_clean = username.strip().lower()
    if not user_clean or not senha.strip():
        raise ValueError("Usuario e senha sao obrigatorios.")
    conn = get_master_conn()
    try:
        conn.execute(
            """
            INSERT INTO usuarios (username, nome_completo, senha_hash, perfil, loja_id, ativo)
            VALUES (?, ?, ?, ?, ?, 1)
            """,
            (
                user_clean,
                (nome_completo or user_clean).strip(),
                hash_senha(senha),
                perfil,
                int(loja_id) if loja_id is not None else None,
            ),
        )
        conn.commit()
    finally:
        conn.close()


def autenticar_usuario(username: str, senha: str):
    user_clean = (username or "").strip().lower()
    senha_h = hash_senha(senha or "")
    conn = get_master_conn()
    try:
        row = conn.execute(
            "SELECT * FROM usuarios WHERE username = ? AND ativo = 1",
            (user_clean,),
        ).fetchone()
        if not row:
            return None
        user = dict(row)
        if user["senha_hash"] != senha_h:
            return None
        return user
    finally:
        conn.close()


def carregar_veiculos(loja: dict):
    db_url = (loja.get("db_url") or "").strip()
    if is_postgres_url(db_url):
        if not HAS_PSYCOPG2:
            return []
        conn = get_store_conn(loja)
        try:
            cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
            cur.execute("SELECT * FROM veiculos ORDER BY id DESC")
            return [dict(r) for r in cur.fetchall()]
        finally:
            conn.close()
    conn = get_store_conn(loja)
    try:
        rows = conn.execute("SELECT * FROM veiculos ORDER BY id DESC").fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def inserir_veiculo(loja: dict, marca: str, modelo: str, ano: int, placa: str, cor: str, preco: float, custo_oficina: float):
    agora = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    db_url = (loja.get("db_url") or "").strip()
    if is_postgres_url(db_url):
        conn = get_store_conn(loja)
        try:
            cur = conn.cursor()
            cur.execute(
                """
                INSERT INTO veiculos (marca, modelo, ano, placa, cor, preco, status, custo_oficina, criado_em)
                VALUES (%s, %s, %s, %s, %s, %s, 'Disponivel', %s, %s)
                """,
                (marca.strip(), modelo.strip(), int(ano), placa.strip().upper(), cor.strip(), float(preco), float(custo_oficina), agora),
            )
            conn.commit()
        finally:
            conn.close()
        return
    conn = get_store_conn(loja)
    try:
        conn.execute(
            """
            INSERT INTO veiculos (marca, modelo, ano, placa, cor, preco, status, custo_oficina, criado_em)
            VALUES (?, ?, ?, ?, ?, ?, 'Disponivel', ?, ?)
            """,
            (marca.strip(), modelo.strip(), int(ano), placa.strip().upper(), cor.strip(), float(preco), float(custo_oficina), agora),
        )
        conn.commit()
    finally:
        conn.close()


def carregar_clientes(loja: dict):
    db_url = (loja.get("db_url") or "").strip()
    if is_postgres_url(db_url):
        if not HAS_PSYCOPG2:
            return []
        conn = get_store_conn(loja)
        try:
            cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
            cur.execute("SELECT * FROM clientes ORDER BY id DESC")
            return [dict(r) for r in cur.fetchall()]
        finally:
            conn.close()
    conn = get_store_conn(loja)
    try:
        rows = conn.execute("SELECT * FROM clientes ORDER BY id DESC").fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def inserir_cliente(loja: dict, nome: str, cpf_cnpj: str, telefone: str, cidade: str):
    agora = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    db_url = (loja.get("db_url") or "").strip()
    if is_postgres_url(db_url):
        conn = get_store_conn(loja)
        try:
            cur = conn.cursor()
            cur.execute(
                """
                INSERT INTO clientes (nome, cpf_cnpj, telefone, cidade, criado_em)
                VALUES (%s, %s, %s, %s, %s)
                """,
                (nome.strip(), cpf_cnpj.strip(), telefone.strip(), cidade.strip(), agora),
            )
            conn.commit()
        finally:
            conn.close()
        return
    conn = get_store_conn(loja)
    try:
        conn.execute(
            """
            INSERT INTO clientes (nome, cpf_cnpj, telefone, cidade, criado_em)
            VALUES (?, ?, ?, ?, ?)
            """,
            (nome.strip(), cpf_cnpj.strip(), telefone.strip(), cidade.strip(), agora),
        )
        conn.commit()
    finally:
        conn.close()


def carregar_vendas(loja: dict):
    db_url = (loja.get("db_url") or "").strip()
    if is_postgres_url(db_url):
        if not HAS_PSYCOPG2:
            return []
        conn = get_store_conn(loja)
        try:
            cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
            cur.execute("SELECT * FROM vendas ORDER BY id DESC")
            return [dict(r) for r in cur.fetchall()]
        finally:
            conn.close()
    conn = get_store_conn(loja)
    try:
        rows = conn.execute("SELECT * FROM vendas ORDER BY id DESC").fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def registrar_venda(loja: dict, veiculo_id, veiculo_desc: str, cliente_nome: str, valor_venda: float, pagamento: str):
    data_venda = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    db_url = (loja.get("db_url") or "").strip()
    if is_postgres_url(db_url):
        conn = get_store_conn(loja)
        try:
            cur = conn.cursor()
            cur.execute(
                """
                INSERT INTO vendas (veiculo_id, veiculo_desc, cliente_nome, valor_venda, pagamento, data_venda)
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (veiculo_id, veiculo_desc, cliente_nome, float(valor_venda), pagamento, data_venda),
            )
            if veiculo_id is not None:
                cur.execute("UPDATE veiculos SET status = 'Vendido' WHERE id = %s", (int(veiculo_id),))
            conn.commit()
        finally:
            conn.close()
        return
    conn = get_store_conn(loja)
    try:
        conn.execute(
            """
            INSERT INTO vendas (veiculo_id, veiculo_desc, cliente_nome, valor_venda, pagamento, data_venda)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (veiculo_id, veiculo_desc, cliente_nome, float(valor_venda), pagamento, data_venda),
        )
        if veiculo_id is not None:
            conn.execute("UPDATE veiculos SET status = 'Vendido' WHERE id = ?", (int(veiculo_id),))
        conn.commit()
    finally:
        conn.close()


def render_login(lojas_ativas):
    st.markdown("## Acesso ao Sistema Multi-Loja")
    st.caption("Selecione a loja/unidade e entre com suas credenciais.")

    if not lojas_ativas:
        st.error("Nenhuma loja ativa encontrada no banco mestre.")
        return

    opcoes_lojas = {f"{l['nome_sistema']} ({l['codigo']})": l for l in lojas_ativas}
    rotulo_selecionado = st.selectbox("Loja / Unidade", list(opcoes_lojas.keys()))
    loja_escolhida = opcoes_lojas[rotulo_selecionado]

    with st.form("form_login_multiloja"):
        usuario = st.text_input("Usuario", placeholder="admin")
        senha = st.text_input("Senha", type="password", placeholder="********")
        entrar = st.form_submit_button("Entrar no Sistema", type="primary")

    if entrar:
        user = autenticar_usuario(usuario, senha)
        if not user:
            st.error("Usuario ou senha invalidos.")
            return

        if user["perfil"] != "admin" and user.get("loja_id") is not None:
            if int(user["loja_id"]) != int(loja_escolhida["id"]):
                loja_vinculada = obter_loja_por_id(user["loja_id"])
                nome_vinc = loja_vinculada["nome_sistema"] if loja_vinculada else f"ID {user['loja_id']}"
                st.error(f"Seu usuario pertence a unidade: {nome_vinc}. Selecione ela em Loja / Unidade.")
                return

        st.session_state["usuario_logado"] = user
        st.session_state["loja_ativa_id"] = int(loja_escolhida["id"])
        st.rerun()


def render_lojas_e_bancos(usuario):
    st.subheader("Lojas & Bancos de Dados")
    st.write("Crie novas lojas com nome proprio do sistema e banco isolado (SQLite por loja ou URL PostgreSQL).")

    with st.expander("Cadastrar Nova Loja", expanded=True):
        with st.form("form_nova_loja"):
            col1, col2 = st.columns(2)
            with col1:
                nome_sistema = st.text_input("Nome do Sistema da Loja", placeholder="Ex: Revenda Pro - Zona Sul")
                codigo = st.text_input("Codigo Identificador", placeholder="Ex: zona_sul")
                cidade = st.text_input("Cidade / UF", placeholder="Ex: Natal - RN")
            with col2:
                cnpj = st.text_input("CNPJ", placeholder="00.000.000/0001-00")
                telefone = st.text_input("Telefone / WhatsApp", placeholder="(84) 99999-9999")
                db_url = st.text_input(
                    "URL PostgreSQL (opcional - deixe vazio para SQLite isolado da loja)",
                    placeholder="postgresql://usuario:senha@host:5432/banco",
                )

            salvar_loja = st.form_submit_button("Criar Loja e Inicializar Banco", type="primary")
            if salvar_loja:
                try:
                    nova = criar_loja(codigo, nome_sistema, cnpj, telefone, cidade, db_url)
                    st.success(f"Loja '{nova['nome_sistema']}' criada e banco inicializado com sucesso!")
                    st.rerun()
                except Exception as e:
                    st.error(f"Erro ao criar loja: {e}")

    todas_lojas = listar_lojas(apenas_ativas=False)
    st.markdown("### Lojas Cadastradas")
    for l in todas_lojas:
        tipo_banco = "PostgreSQL" if is_postgres_url(l.get("db_url", "")) else f"SQLite ({get_store_db_path(l['id'], l['codigo']).name})"
        status_txt = "Ativa" if l.get("ativa", 1) else "Inativa"
        with st.container(border=True):
            st.markdown(f"**{l['nome_sistema']}** — Codigo: `{l['codigo']}` | Banco: `{tipo_banco}` | Status: `{status_txt}`")
            with st.form(f"form_edit_loja_{l['id']}"):
                c1, c2, c3 = st.columns(3)
                novo_nome = c1.text_input("Nome do Sistema", value=l["nome_sistema"], key=f"nome_{l['id']}")
                nova_cidade = c2.text_input("Cidade", value=l.get("cidade") or "", key=f"cid_{l['id']}")
                novo_tel = c3.text_input("Telefone", value=l.get("telefone") or "", key=f"tel_{l['id']}")
                novo_cnpj = c1.text_input("CNPJ", value=l.get("cnpj") or "", key=f"cnpj_{l['id']}")
                nova_url = c2.text_input("URL PostgreSQL", value=l.get("db_url") or "", key=f"url_{l['id']}")
                ativa_chk = c3.checkbox("Loja ativa", value=bool(l.get("ativa", 1)), key=f"ativa_{l['id']}")

                b1, b2 = st.columns([1, 2])
                if b1.form_submit_button("Salvar Alteracoes"):
                    atualizar_loja(l["id"], novo_nome, novo_cnpj, novo_tel, nova_cidade, nova_url, ativa_chk)
                    st.success("Loja atualizada!")
                    st.rerun()
                if b2.form_submit_button("Alternar para Esta Loja Agora"):
                    st.session_state["loja_ativa_id"] = int(l["id"])
                    st.rerun()


def render_usuarios_permissoes():
    st.subheader("Usuarios & Permissoes")
    lojas = listar_lojas(apenas_ativas=False)
    mapa_lojas = {f"{l['nome_sistema']} ({l['codigo']})": l["id"] for l in lojas}

    with st.form("form_novo_usuario"):
        c1, c2, c3 = st.columns(3)
        username = c1.text_input("Login / Usuario")
        nome_completo = c2.text_input("Nome Completo")
        senha = c3.text_input("Senha Inicial", type="password")

        c4, c5 = st.columns(2)
        perfil = c4.selectbox("Perfil", ["vendedor", "admin"])
        opcoes_vinculo = ["Todas as Lojas (Admin)"] + list(mapa_lojas.keys())
        vinculo_sel = c5.selectbox("Vincular a Loja", opcoes_vinculo)

        if st.form_submit_button("Cadastrar Usuario", type="primary"):
            try:
                loja_id_vinc = None if vinculo_sel == "Todas as Lojas (Admin)" else mapa_lojas[vinculo_sel]
                criar_usuario(username, nome_completo, senha, perfil, loja_id_vinc)
                st.success("Usuario cadastrado com sucesso!")
                st.rerun()
            except Exception as e:
                st.error(f"Erro ao cadastrar usuario: {e}")

    st.markdown("### Usuarios Cadastrados")
    usuarios = listar_usuarios()
    if usuarios:
        st.dataframe(
            [
                {
                    "ID": u["id"],
                    "Usuario": u["username"],
                    "Nome": u["nome_completo"],
                    "Perfil": u["perfil"],
                    "Loja Vinculada": u["nome_loja"],
                    "Ativo": "Sim" if u["ativo"] else "Nao",
                }
                for u in usuarios
            ],
            use_container_width=True,
        )


def render_dashboard(loja: dict):
    st.subheader("Painel da Loja")
    veiculos = carregar_veiculos(loja)
    clientes = carregar_clientes(loja)
    vendas = carregar_vendas(loja)

    disponiveis = sum(1 for v in veiculos if v.get("status") != "Vendido")
    faturamento = sum(float(v.get("valor_venda") or 0) for v in vendas)

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Veiculos no Estoque", len(veiculos))
    m2.metric("Disponiveis", disponiveis)
    m3.metric("Clientes", len(clientes))
    m4.metric("Faturamento (Vendas)", f"R$ {faturamento:,.2f}")


def render_estoque(loja: dict):
    st.subheader("Estoque de Veiculos")
    with st.form("form_add_veiculo"):
        c1, c2, c3, c4 = st.columns(4)
        marca = c1.text_input("Marca", placeholder="Toyota")
        modelo = c2.text_input("Modelo", placeholder="Corolla XEi")
        ano = c3.number_input("Ano", min_value=1950, max_value=2030, value=2022)
        placa = c4.text_input("Placa", placeholder="ABC1D23")

        c5, c6, c7 = st.columns(3)
        cor = c5.text_input("Cor", placeholder="Prata")
        preco = c6.number_input("Preco de Venda (R$)", min_value=0.0, step=500.0)
        custo = c7.number_input("Custo Oficina / Preparacao (R$)", min_value=0.0, step=100.0)

        if st.form_submit_button("Salvar Veiculo", type="primary"):
            if not marca.strip() or not modelo.strip() or not placa.strip():
                st.error("Preencha Marca, Modelo e Placa.")
            else:
                inserir_veiculo(loja, marca, modelo, int(ano), placa, cor, float(preco), float(custo))
                st.success("Veiculo adicionado ao estoque da loja!")
                st.rerun()

    veiculos = carregar_veiculos(loja)
    if veiculos:
        st.dataframe(veiculos, use_container_width=True)
    else:
        st.info("Nenhum veiculo cadastrado nesta loja ainda.")


def render_clientes(loja: dict):
    st.subheader("Clientes")
    with st.form("form_add_cliente"):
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
        st.info("Nenhum cliente cadastrado nesta loja ainda.")


def render_vendas_e_contrato(loja: dict):
    st.subheader("Vendas & Contrato")
    veiculos = carregar_veiculos(loja)
    clientes = carregar_clientes(loja)
    disponiveis = [v for v in veiculos if v.get("status") != "Vendido"]

    if not disponiveis:
        st.info("Nenhum veiculo disponivel em estoque para registrar nova venda.")
    else:
        op_veic = {f"#{v['id']} - {v['marca']} {v['modelo']} ({v['ano']}) - Placa {v['placa']}": v for v in disponiveis}
        op_cli = {f"{c['nome']} ({c.get('cpf_cnpj') or 'sem doc'})": c for c in clientes} if clientes else {"Cliente Avulso": {"nome": "Cliente Avulso"}}

        with st.form("form_venda"):
            v_key = st.selectbox("Veiculo", list(op_veic.keys()))
            c_key = st.selectbox("Cliente", list(op_cli.keys()))
            veic_obj = op_veic[v_key]
            cli_obj = op_cli[c_key]
            valor = st.number_input("Valor da Venda (R$)", min_value=0.0, value=float(veic_obj.get("preco") or 0.0), step=500.0)
            pagamento = st.selectbox("Forma de Pagamento", ["A vista", "Financiamento", "Parcelado", "Troca + Volta"])

            if st.form_submit_button("Registrar Venda", type="primary"):
                registrar_venda(loja, veic_obj["id"], v_key, cli_obj["nome"], float(valor), pagamento)
                st.success("Venda registrada e veiculo marcado como Vendido!")
                st.rerun()

    vendas = carregar_vendas(loja)
    if vendas:
        st.markdown("### Historico de Vendas")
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
        pdf_bytes = gerar_contrato_venda(dados_contrato)
        st.download_button(
            label="Baixar Contrato da Ultima Venda",
            data=pdf_bytes,
            file_name=f"contrato_venda_{ultima.get('id', 'novo')}.pdf",
            mime="application/pdf",
        )


def main():
    init_master_db()
    lojas_ativas = listar_lojas(apenas_ativas=True)

    loja_sessao = obter_loja_por_id(st.session_state.get("loja_ativa_id"))
    if not loja_sessao and lojas_ativas:
        loja_sessao = lojas_ativas[0]
        st.session_state["loja_ativa_id"] = int(loja_sessao["id"])

    titulo_janela = loja_sessao["nome_sistema"] if loja_sessao else "Revenda Pro Multi-Loja"
    st.set_page_config(page_title=titulo_janela, layout="wide")

    if "usuario_logado" not in st.session_state or not st.session_state["usuario_logado"]:
        render_login(lojas_ativas)
        return

    usuario = st.session_state["usuario_logado"]
    init_store_db(loja_sessao)

    st.title(loja_sessao["nome_sistema"])
    st.caption(f"Unidade ativa: {loja_sessao['nome_sistema']} ({loja_sessao['codigo']}) | Usuario: {usuario['username']} ({usuario['perfil']})")

    with st.sidebar:
        st.markdown(f"### {loja_sessao['nome_sistema']}")
        if usuario["perfil"] == "admin" and lojas_ativas:
            rotulos = [f"{l['nome_sistema']} ({l['codigo']})" for l in lojas_ativas]
            idx_atual = 0
            for idx, l in enumerate(lojas_ativas):
                if int(l["id"]) == int(loja_sessao["id"]):
                    idx_atual = idx
                    break
            escolha_sidebar = st.selectbox("Trocar Loja Ativa", rotulos, index=idx_atual)
            loja_escolhida_sb = lojas_ativas[rotulos.index(escolha_sidebar)]
            if int(loja_escolhida_sb["id"]) != int(loja_sessao["id"]):
                st.session_state["loja_ativa_id"] = int(loja_escolhida_sb["id"])
                st.rerun()

        opcoes_menu = ["Painel", "Estoque", "Clientes", "Vendas & Contrato"]
        if usuario["perfil"] == "admin":
            opcoes_menu.extend(["Lojas & Bancos", "Usuarios & Permissoes"])

        pagina = st.radio("Navegacao", opcoes_menu)

        st.divider()
        if st.button("Sair do Sistema"):
            st.session_state.clear()
            st.rerun()

    if pagina == "Painel":
        render_dashboard(loja_sessao)
    elif pagina == "Estoque":
        render_estoque(loja_sessao)
    elif pagina == "Clientes":
        render_clientes(loja_sessao)
    elif pagina == "Vendas & Contrato":
        render_vendas_e_contrato(loja_sessao)
    elif pagina == "Lojas & Bancos" and usuario["perfil"] == "admin":
        render_lojas_e_bancos(usuario)
    elif pagina == "Usuarios & Permissoes" and usuario["perfil"] == "admin":
        render_usuarios_permissoes()


if __name__ == "__main__":
    main()