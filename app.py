import hashlib
import os
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from datetime import date, datetime
import pandas as pd
import requests
import streamlit as st
from fpdf import FPDF

_BASE_DIR = (
    os.path.dirname(os.path.abspath(__file__))
    if not getattr(sys, "frozen", False)
    else os.path.dirname(sys.executable)
)
_MEIPASS_DIR = getattr(sys, "_MEIPASS", _BASE_DIR)

for _p in (_BASE_DIR, _MEIPASS_DIR):
    if _p and _p not in sys.path:
        sys.path.insert(0, _p)

try:
    from caminhos import obter_pasta_fotos
except ImportError:
    from pathlib import Path as _Path
    import os as _os
    def obter_pasta_fotos(loja_id=None):
        base = _Path(_os.environ.get("REVENDA_FOTOS_DIR", "/tmp/revenda_pro_fotos"))
        pasta = base / (f"loja_{loja_id}" if loja_id is not None else "padrao")
        pasta.mkdir(parents=True, exist_ok=True)
        return str(pasta)
from database import (
    autenticar_usuario,
    conectar_loja,
    conectar_mestre,
    criar_tabelas,
    criar_tabelas_loja,
    hash_senha,
    listar_lojas,
    obter_loja_por_id,
    sanitizar_codigo_loja,
)
from gerador_pdf import gerar_contrato_venda

st.set_page_config(page_title="Revenda Pro - Multi-Loja", page_icon="ðŸš˜", layout="wide")

st.markdown(
    """
<style>
    [data-testid="stSidebar"] {
        background-color: #F8FAFC;
        border-right: 1px solid #E2E8F0;
    }

    [data-testid="stSidebar"] [data-testid="stRadio"] > div[role="radiogroup"] {
        gap: 7px;
    }

    [data-testid="stSidebar"] [data-testid="stRadio"] label {
        background-color: #FFFFFF;
        border: 1px solid #E2E8F0;
        border-radius: 10px;
        padding: 10px 14px;
        margin: 0;
        font-weight: 500;
        color: #1E293B;
        transition: all 0.18s ease-in-out;
        cursor: pointer;
    }

    [data-testid="stSidebar"] [data-testid="stRadio"] label:hover {
        background-color: #EFF6FF;
        border-color: #93C5FD;
        transform: translateX(2px);
    }

    [data-testid="stSidebar"] [data-testid="stRadio"] label:has(input:checked) {
        background-color: #1D4ED8;
        border-color: #1D4ED8;
        color: #FFFFFF;
        font-weight: 600;
        box-shadow: 0 3px 8px rgba(29, 78, 216, 0.22);
    }

    [data-testid="stSidebar"] .stButton > button {
        border-radius: 10px;
        font-weight: 600;
        padding: 9px 14px;
        border: 1px solid #CBD5E1;
        background-color: #FFFFFF;
        color: #0F172A;
        transition: all 0.18s ease-in-out;
    }

    [data-testid="stSidebar"] .stButton > button:hover {
        background-color: #FEF2F2;
        border-color: #FCA5A5;
        color: #B91C1C;
    }
</style>
""",
    unsafe_allow_html=True,
)

CODIGOS_UF = {
    "AC": "12", "AL": "27", "AP": "16", "AM": "13", "BA": "29", "CE": "23",
    "DF": "53", "ES": "32", "GO": "52", "MA": "21", "MT": "51", "MS": "50",
    "MG": "31", "PA": "15", "PB": "25", "PR": "41", "PE": "26", "PI": "22",
    "RJ": "33", "RN": "24", "RS": "43", "RO": "11", "RR": "14", "SC": "42",
    "SP": "35", "SE": "28", "TO": "17",
}

URLS_NFE_AUTORIZACAO = {
    ("RN", "Homologacao"): "https://nfe-homologacao.svrs.rs.gov.br/ws/NfeAutorizacao/NFeAutorizacao4.asmx",
    ("RN", "Producao"): "https://nfe.svrs.rs.gov.br/ws/NfeAutorizacao/NFeAutorizacao4.asmx",
    ("SP", "Homologacao"): "https://homologacao.nfe.fazenda.sp.gov.br/ws/nfeautorizacao4.asmx",
    ("SP", "Producao"): "https://nfe.fazenda.sp.gov.br/ws/nfeautorizacao4.asmx",
}


def _cfg_valor(chave: str) -> str:
    val = (os.environ.get(chave) or "").strip()
    if not val:
        try:
            val = str(st.secrets.get(chave, "")).strip()
        except Exception:
            val = ""
    return val


def foto_exibivel(foto_path: str | None) -> bool:
    p = str(foto_path or "").strip()
    if not p:
        return False
    if p.startswith("http://") or p.startswith("https://"):
        return True
    return os.path.exists(p)


def salvar_foto_veiculo(arquivo_upload, placa: str, pasta_fotos: str, codigo_loja: str = "loja_principal") -> tuple[str, str]:
    conteudo = bytes(arquivo_upload.getbuffer())
    nome_limpo = "".join(ch if ch.isalnum() or ch in ("-", "_", ".") else "_" for ch in (arquivo_upload.name or "foto.jpg"))
    placa_limpa = apenas_digitos(placa) or "VEICULO"
    cod_loja = sanitizar_codigo_loja(codigo_loja)

    cloud_name = _cfg_valor("CLOUDINARY_CLOUD_NAME")
    api_key = _cfg_valor("CLOUDINARY_API_KEY")
    api_secret = _cfg_valor("CLOUDINARY_API_SECRET")

    if cloud_name and api_key and api_secret:
        try:
            timestamp = str(int(time.time()))
            folder = f"revenda_pro/{cod_loja}/veiculos"
            public_id = f"{placa_limpa}_{timestamp}"
            assinatura_base = f"folder={folder}&public_id={public_id}&timestamp={timestamp}{api_secret}"
            signature = hashlib.sha1(assinatura_base.encode("utf-8")).hexdigest()

            url_upload = f"https://api.cloudinary.com/v1_1/{cloud_name}/image/upload"
            resp = requests.post(
                url_upload,
                data={
                    "api_key": api_key,
                    "timestamp": timestamp,
                    "signature": signature,
                    "folder": folder,
                    "public_id": public_id,
                },
                files={"file": (nome_limpo, conteudo)},
                timeout=25,
            )
            if resp.status_code in (200, 201):
                dados = resp.json()
                url_segura = dados.get("secure_url") or dados.get("url")
                if url_segura:
                    return str(url_segura), "nuvem"
        except Exception:
            pass

    caminho_local = os.path.join(pasta_fotos, f"{cod_loja}_{placa_limpa}_{nome_limpo}")
    with open(caminho_local, "wb") as f:
        f.write(conteudo)
    return caminho_local, "local"


def ler_df(sql: str, conn) -> pd.DataFrame:
    raw = getattr(conn, "_conn", conn)
    return pd.read_sql_query(sql, raw)


def apenas_digitos(texto: str) -> str:
    return "".join(ch for ch in str(texto or "") if ch.isdigit())


def formatar_brl(valor) -> str:
    try:
        num = float(valor or 0.0)
    except (TypeError, ValueError):
        num = 0.0
    return f"R$ {num:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def obter_pasta_base_gravavel(codigo_loja: str = "loja_principal") -> str:
    local_app = os.environ.get("LOCALAPPDATA")
    base = os.path.join(local_app, "RevendaPro") if local_app else os.path.join(tempfile.gettempdir(), "RevendaPro")
    cod = sanitizar_codigo_loja(codigo_loja)
    pasta = base if cod == "loja_principal" else os.path.join(base, "lojas_arquivos", cod)
    os.makedirs(pasta, exist_ok=True)
    return pasta


def obter_pasta_fotos_segura(codigo_loja: str = "loja_principal") -> str:
    cod = sanitizar_codigo_loja(codigo_loja)
    if cod == "loja_principal":
        try:
            p = obter_pasta_fotos()
            os.makedirs(p, exist_ok=True)
            return p
        except Exception:
            pass
    p = os.path.join(obter_pasta_base_gravavel(cod), "fotos")
    os.makedirs(p, exist_ok=True)
    return p


def obter_pasta_notas(codigo_loja: str = "loja_principal") -> str:
    pasta = os.path.join(obter_pasta_base_gravavel(codigo_loja), "notas_fiscais")
    os.makedirs(pasta, exist_ok=True)
    return pasta


def inicializar_tabelas_fiscais(conn, loja: dict) -> None:
    is_pg = getattr(conn, "_is_pg", False)
    pk_auto = "SERIAL PRIMARY KEY" if is_pg else "INTEGER PRIMARY KEY AUTOINCREMENT"
    real_type = "DOUBLE PRECISION" if is_pg else "REAL"

    conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS config_fiscal (
            id INTEGER PRIMARY KEY,
            razao_social TEXT DEFAULT '',
            nome_fantasia TEXT DEFAULT '',
            cnpj TEXT DEFAULT '',
            ie TEXT DEFAULT '',
            uf TEXT DEFAULT 'RN',
            codigo_mun TEXT DEFAULT '2408102',
            municipio TEXT DEFAULT 'Natal',
            endereco TEXT DEFAULT '',
            regime_tributario TEXT DEFAULT 'Simples Nacional',
            cfop_padrao TEXT DEFAULT '5102',
            ncm_padrao TEXT DEFAULT '87032310',
            csosn_cst TEXT DEFAULT '102',
            serie_nfe INTEGER DEFAULT 1,
            proximo_numero INTEGER DEFAULT 1,
            ambiente TEXT DEFAULT 'Homologacao',
            certificado_pfx_path TEXT DEFAULT '',
            certificado_senha TEXT DEFAULT '',
            url_sefaz_custom TEXT DEFAULT ''
        )
        """
    )

    existe_cfg = conn.execute("SELECT id FROM config_fiscal WHERE id = 1").fetchone()
    if not existe_cfg:
        nome_loja = str(loja.get("nome_sistema") or "Revenda Pro").strip()
        conn.execute(
            """
            INSERT INTO config_fiscal (id, razao_social, nome_fantasia, uf, codigo_mun, municipio)
            VALUES (1, ?, ?, 'RN', '2408102', 'Natal')
            """,
            (nome_loja, nome_loja),
        )

    conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS notas_fiscais (
            id {pk_auto},
            venda_id INTEGER,
            veiculo_id INTEGER,
            cliente_id INTEGER,
            numero_nfe INTEGER NOT NULL,
            serie INTEGER NOT NULL,
            ambiente TEXT NOT NULL,
            cfop TEXT NOT NULL,
            ncm TEXT NOT NULL,
            csosn_cst TEXT NOT NULL,
            valor_total {real_type} NOT NULL,
            chave_acesso TEXT NOT NULL,
            protocolo TEXT NOT NULL,
            status TEXT NOT NULL,
            data_emissao TEXT NOT NULL,
            xml_path TEXT NOT NULL,
            pdf_path TEXT NOT NULL,
            observacoes TEXT DEFAULT ''
        )
        """
    )
    conn.commit()


def buscar_config_fiscal(conn) -> dict:
    cur = conn.execute("SELECT * FROM config_fiscal WHERE id = 1")
    row = cur.fetchone()
    if not row or not cur.description:
        return {}
    colunas = [desc[0] for desc in cur.description]
    return {colunas[i]: row[i] for i in range(len(colunas))}


def inspecionar_certificado_pfx(pfx_path: str, senha: str) -> tuple[bool, str]:
    caminho = (pfx_path or "").strip()
    if not caminho:
        return False, "Informe o caminho do arquivo .pfx."
    if not os.path.exists(caminho):
        return False, "Arquivo .pfx nÃ£o encontrado no caminho informado."
    try:
        from cryptography.hazmat.primitives.serialization.pkcs12 import load_key_and_certificates
        with open(caminho, "rb") as f:
            pfx_bytes = f.read()
        senha_bytes = senha.encode("utf-8") if senha else None
        chave_priv, cert, _ = load_key_and_certificates(pfx_bytes, senha_bytes)
        if chave_priv is None or cert is None:
            return False, "Certificado .pfx invÃ¡lido ou sem chave privada."
        subject_cn = cert.subject.rfc4514_string()
        validade = cert.not_valid_after_utc.strftime("%d/%m/%Y") if hasattr(cert, "not_valid_after_utc") else str(cert.not_valid_after)
        return True, f"VÃ¡lido atÃ© {validade} | Titular: {subject_cn}"
    except ImportError:
        return False, "Biblioteca 'cryptography' nÃ£o instalada no Python."
    except Exception as exc:
        return False, f"Falha ao abrir certificado .pfx: {exc}"


def gerar_chave_acesso_nfe(uf_cod: str, aamm: str, cnpj: str, mod: str, serie: int, numero: int) -> str:
    cnpj_limpo = apenas_digitos(cnpj).zfill(14)[:14]
    serie_str = str(int(serie)).zfill(3)[:3]
    num_str = str(int(numero)).zfill(9)[:9]
    tp_emis = "1"
    cod_num = f"{int(numero) * 7919 % 100000000:08d}"
    base_43 = f"{uf_cod[:2]}{aamm[:4]}{cnpj_limpo}{mod[:2]}{serie_str}{num_str}{tp_emis}{cod_num}"
    pesos = [2, 3, 4, 5, 6, 7, 8, 9]
    soma = 0
    idx_peso = 0
    for dig in reversed(base_43):
        soma += int(dig) * pesos[idx_peso % len(pesos)]
        idx_peso += 1
    resto = soma % 11
    dv = "0" if resto in (0, 1) else str(11 - resto)
    return base_43 + dv


def assinar_xml_com_pfx(xml_string: str, pfx_path: str, senha: str) -> tuple[str, bool, str]:
    caminho = (pfx_path or "").strip()
    if not caminho or not os.path.exists(caminho):
        return xml_string, False, "Certificado A1 nÃ£o informado."
    try:
        from cryptography.hazmat.primitives.serialization.pkcs12 import load_key_and_certificates
        from lxml import etree
        from signxml import XMLSigner

        with open(caminho, "rb") as f:
            pfx_bytes = f.read()
        senha_bytes = senha.encode("utf-8") if senha else None
        chave_priv, cert, cadeia = load_key_and_certificates(pfx_bytes, senha_bytes)
        if chave_priv is None or cert is None:
            return xml_string, False, "Certificado sem chave privada."

        parser = etree.XMLParser(remove_blank_text=True)
        root = etree.fromstring(xml_string.encode("utf-8"), parser=parser)
        inf_nfe = root.find(".//{http://www.portalfiscal.inf.br/nfe}infNFe")
        ref_uri = f"#{inf_nfe.get('Id')}" if inf_nfe is not None and inf_nfe.get("Id") else None

        certs_lista = [cert] + (list(cadeia) if cadeia else [])
        assinado = XMLSigner().sign(
            root,
            key=chave_priv,
            cert=certs_lista,
            reference_uri=ref_uri,
        )
        xml_assinado = etree.tostring(assinado, encoding="unicode", xml_declaration=True)
        return xml_assinado, True, "XML assinado digitalmente com certificado A1."
    except ImportError:
        return xml_string, False, "Instale 'lxml' e 'signxml' para assinatura XMLDSig nativa."
    except Exception as exc:
        return xml_string, False, f"Aviso na assinatura XML: {exc}"


def transmitir_sefaz_nfe(cfg: dict, xml_conteudo: str) -> tuple[bool, str, str]:
    uf = (cfg.get("uf") or "RN").upper().strip()
    amb = cfg.get("ambiente") or "Homologacao"
    url_custom = (cfg.get("url_sefaz_custom") or "").strip()
    url = url_custom or URLS_NFE_AUTORIZACAO.get((uf, amb))
    if not url:
        return False, "SEM-URL", f"URL SEFAZ nÃ£o cadastrada para UF {uf} em {amb}."

    c_uf = CODIGOS_UF.get(uf, "24")
    id_lote = datetime.now().strftime("%Y%m%d%H%M%S")

    xml_sem_decl = xml_conteudo
    if xml_sem_decl.lstrip().startswith("<?xml"):
        partes = xml_sem_decl.split("?>", 1)
        if len(partes) == 2:
            xml_sem_decl = partes[1].strip()

    nfe_elem = xml_sem_decl
    if "<NFe" in xml_sem_decl and "</NFe>" in xml_sem_decl:
        ini = xml_sem_decl.find("<NFe")
        fim = xml_sem_decl.find("</NFe>") + len("</NFe>")
        nfe_elem = xml_sem_decl[ini:fim]

    dados_msg = (
        f'<enviNFe xmlns="http://www.portalfiscal.inf.br/nfe" versao="4.00">'
        f"<idLote>{id_lote}</idLote>"
        f"<indSinc>1</indSinc>"
        f"{nfe_elem}"
        f"</enviNFe>"
    )

    envelope_soap = f"""<?xml version="1.0" encoding="utf-8"?>
<soap12:Envelope xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
                 xmlns:xsd="http://www.w3.org/2001/XMLSchema"
                 xmlns:soap12="http://www.w3.org/2003/05/soap-envelope">
  <soap12:Header>
    <nfeCabecMsg xmlns="http://www.portalfiscal.inf.br/nfe/wsdl/NFeAutorizacao4">
      <cUF>{c_uf}</cUF>
      <versaoDados>4.00</versaoDados>
    </nfeCabecMsg>
  </soap12:Header>
  <soap12:Body>
    <nfeDadosMsg xmlns="http://www.portalfiscal.inf.br/nfe/wsdl/NFeAutorizacao4">
      {dados_msg}
    </nfeDadosMsg>
  </soap12:Body>
</soap12:Envelope>"""

    headers = {
        "Content-Type": 'application/soap+xml; charset=utf-8; action="http://www.portalfiscal.inf.br/nfe/wsdl/NFeAutorizacao4/nfeAutorizacaoLote"',
    }

    try:
        resp = requests.post(url, data=envelope_soap.encode("utf-8"), headers=headers, timeout=20)
        texto_resp = resp.text or ""
        try:
            root_r = ET.fromstring(texto_resp)
            c_stat = ""
            x_motivo = ""
            n_prot = ""
            for elem in root_r.iter():
                tag_local = elem.tag.split("}")[-1]
                if tag_local == "cStat" and elem.text:
                    c_stat = elem.text.strip()
                elif tag_local == "xMotivo" and elem.text:
                    x_motivo = elem.text.strip()
                elif tag_local == "nProt" and elem.text:
                    n_prot = elem.text.strip()
            if c_stat:
                autorizada = c_stat in ("100", "150")
                prot_final = n_prot or f"SEFAZ-{c_stat}-{id_lote[-6:]}"
                return autorizada, prot_final, f"SEFAZ cStat {c_stat}: {x_motivo}"
        except Exception:
            pass
        return False, f"HTTP-{resp.status_code}", f"Resposta SEFAZ (HTTP {resp.status_code}): {texto_resp[:240]}"
    except Exception as exc:
        return False, f"OFFLINE-{id_lote[-6:]}", f"Sem transmissÃ£o SEFAZ ({exc})"


def gerar_xml_nfe(cfg: dict, venda_info: dict, chave: str, protocolo: str, numero: int, serie: int, codigo_loja: str) -> str:
    pasta_notas = obter_pasta_notas(codigo_loja)
    nome_arq = f"NFe_{serie:03d}_{numero:09d}_{chave}.xml"
    caminho_xml = os.path.join(pasta_notas, nome_arq)

    uf = (cfg.get("uf") or "RN").upper().strip()
    c_uf = CODIGOS_UF.get(uf, "24")
    c_mun = apenas_digitos(cfg.get("codigo_mun")) or "2408102"

    nfe_proc = ET.Element("nfeProc", versao="4.00", xmlns="http://www.portalfiscal.inf.br/nfe")
    nfe = ET.SubElement(nfe_proc, "NFe")
    inf_nfe = ET.SubElement(nfe, "infNFe", Id=f"NFe{chave}", versao="4.00")

    ide = ET.SubElement(inf_nfe, "ide")
    ET.SubElement(ide, "cUF").text = c_uf
    ET.SubElement(ide, "natOp").text = "VENDA DE VEICULO USADO"
    ET.SubElement(ide, "mod").text = "55"
    ET.SubElement(ide, "serie").text = str(serie)
    ET.SubElement(ide, "nNF").text = str(numero)
    ET.SubElement(ide, "dhEmi").text = datetime.now().strftime("%Y-%m-%dT%H:%M:%S-03:00")
    ET.SubElement(ide, "tpNF").text = "1"
    ET.SubElement(ide, "idDest").text = "1"
    ET.SubElement(ide, "cMunFG").text = c_mun
    ET.SubElement(ide, "tpImp").text = "1"
    ET.SubElement(ide, "tpEmis").text = "1"
    ET.SubElement(ide, "cDV").text = chave[-1]
    ET.SubElement(ide, "tpAmb").text = "2" if cfg.get("ambiente") == "Homologacao" else "1"
    ET.SubElement(ide, "finNFe").text = "1"
    ET.SubElement(ide, "indFinal").text = "1"
    ET.SubElement(ide, "indPres").text = "1"
    ET.SubElement(ide, "procEmi").text = "0"
    ET.SubElement(ide, "verProc").text = "RevendaPro-2.0"

    emit = ET.SubElement(inf_nfe, "emit")
    ET.SubElement(emit, "CNPJ").text = apenas_digitos(cfg.get("cnpj")).zfill(14)[:14]
    ET.SubElement(emit, "xNome").text = str(cfg.get("razao_social") or "Revenda Pro").strip()
    ET.SubElement(emit, "xFant").text = str(cfg.get("nome_fantasia") or "Revenda Pro").strip()
    ET.SubElement(emit, "IE").text = apenas_digitos(cfg.get("ie")) or "ISENTO"
    ender_emit = ET.SubElement(emit, "enderEmit")
    ET.SubElement(ender_emit, "xLgr").text = str(cfg.get("endereco") or "Endereco nao informado").strip()
    ET.SubElement(ender_emit, "cMun").text = c_mun
    ET.SubElement(ender_emit, "xMun").text = str(cfg.get("municipio") or "Natal").strip()
    ET.SubElement(ender_emit, "UF").text = uf
    ET.SubElement(emit, "CRT").text = "1" if cfg.get("regime_tributario") == "Simples Nacional" else "3"

    dest = ET.SubElement(inf_nfe, "dest")
    doc_cli = apenas_digitos(venda_info.get("cliente_cpf"))
    if len(doc_cli) == 14:
        ET.SubElement(dest, "CNPJ").text = doc_cli
    else:
        ET.SubElement(dest, "CPF").text = doc_cli.zfill(11)[:11]
    ET.SubElement(dest, "xNome").text = str(venda_info.get("cliente_nome") or "").strip()
    ET.SubElement(dest, "indIEDest").text = "9"

    det = ET.SubElement(inf_nfe, "det", nItem="1")
    prod = ET.SubElement(det, "prod")
    ET.SubElement(prod, "cProd").text = str(venda_info.get("placa") or "VEICULO").strip()
    ET.SubElement(prod, "cEAN").text = "SEM GTIN"
    ET.SubElement(prod, "xProd").text = (
        f"{venda_info.get('marca', '')} {venda_info.get('modelo', '')} "
        f"Ano {venda_info.get('ano', '')} Cor {venda_info.get('cor', '')} "
        f"Placa {venda_info.get('placa', '')} Chassi {venda_info.get('chassi', '')} "
        f"RENAVAM {venda_info.get('renavam', '')}"
    ).strip()
    ET.SubElement(prod, "NCM").text = apenas_digitos(cfg.get("ncm_padrao")) or "87032310"
    ET.SubElement(prod, "CFOP").text = apenas_digitos(cfg.get("cfop_padrao")) or "5102"
    ET.SubElement(prod, "uCom").text = "UN"
    ET.SubElement(prod, "qCom").text = "1.0000"
    valor_f = float(venda_info.get("valor_final") or 0.0)
    ET.SubElement(prod, "vUnCom").text = f"{valor_f:.2f}"
    ET.SubElement(prod, "vProd").text = f"{valor_f:.2f}"
    ET.SubElement(prod, "cEANTrib").text = "SEM GTIN"
    ET.SubElement(prod, "uTrib").text = "UN"
    ET.SubElement(prod, "qTrib").text = "1.0000"
    ET.SubElement(prod, "vUnTrib").text = f"{valor_f:.2f}"
    ET.SubElement(prod, "indTot").text = "1"

    imposto = ET.SubElement(det, "imposto")
    icms = ET.SubElement(imposto, "ICMS")
    if cfg.get("regime_tributario") == "Simples Nacional":
        icms_item = ET.SubElement(icms, "ICMSSN102")
        ET.SubElement(icms_item, "orig").text = "0"
        ET.SubElement(icms_item, "CSOSN").text = apenas_digitos(cfg.get("csosn_cst")) or "102"
    else:
        icms_item = ET.SubElement(icms, "ICMS00")
        ET.SubElement(icms_item, "orig").text = "0"
        ET.SubElement(icms_item, "CST").text = apenas_digitos(cfg.get("csosn_cst")) or "00"
        ET.SubElement(icms_item, "modBC").text = "3"
        ET.SubElement(icms_item, "vBC").text = f"{valor_f:.2f}"
        ET.SubElement(icms_item, "pICMS").text = "0.00"
        ET.SubElement(icms_item, "vICMS").text = "0.00"

    total = ET.SubElement(inf_nfe, "total")
    icms_tot = ET.SubElement(total, "ICMSTot")
    ET.SubElement(icms_tot, "vBC").text = "0.00"
    ET.SubElement(icms_tot, "vICMS").text = "0.00"
    ET.SubElement(icms_tot, "vICMSDeson").text = "0.00"
    ET.SubElement(icms_tot, "vFCP").text = "0.00"
    ET.SubElement(icms_tot, "vBCST").text = "0.00"
    ET.SubElement(icms_tot, "vST").text = "0.00"
    ET.SubElement(icms_tot, "vFCPST").text = "0.00"
    ET.SubElement(icms_tot, "vFCPSTRet").text = "0.00"
    ET.SubElement(icms_tot, "vProd").text = f"{valor_f:.2f}"
    ET.SubElement(icms_tot, "vFrete").text = "0.00"
    ET.SubElement(icms_tot, "vSeg").text = "0.00"
    ET.SubElement(icms_tot, "vDesc").text = "0.00"
    ET.SubElement(icms_tot, "vII").text = "0.00"
    ET.SubElement(icms_tot, "vIPI").text = "0.00"
    ET.SubElement(icms_tot, "vIPIDevol").text = "0.00"
    ET.SubElement(icms_tot, "vPIS").text = "0.00"
    ET.SubElement(icms_tot, "vCOFINS").text = "0.00"
    ET.SubElement(icms_tot, "vOutro").text = "0.00"
    ET.SubElement(icms_tot, "vNF").text = f"{valor_f:.2f}"

    inf_adic = ET.SubElement(inf_nfe, "infAdic")
    ET.SubElement(inf_adic, "infCpl").text = (
        f"Forma de pagamento: {venda_info.get('forma_pgto', '')}. "
        f"KM: {venda_info.get('km', 0)}."
    ).strip()

    prot = ET.SubElement(nfe_proc, "protNFe", versao="4.00")
    inf_prot = ET.SubElement(prot, "infProt")
    ET.SubElement(inf_prot, "tpAmb").text = "2" if cfg.get("ambiente") == "Homologacao" else "1"
    ET.SubElement(inf_prot, "chNFe").text = chave
    ET.SubElement(inf_prot, "nProt").text = protocolo
    ET.SubElement(inf_prot, "xMotivo").text = "Documento fiscal processado pelo sistema Revenda Pro"

    xml_bruto = ET.tostring(nfe_proc, encoding="unicode", xml_declaration=True)
    xml_final, _, _ = assinar_xml_com_pfx(
        xml_bruto,
        cfg.get("certificado_pfx_path") or "",
        cfg.get("certificado_senha") or "",
    )

    with open(caminho_xml, "w", encoding="utf-8") as f:
        f.write(xml_final)
    return caminho_xml


def limpar_latin1(texto: str) -> str:
    return str(texto or "").encode("latin-1", errors="replace").decode("latin-1")


def gerar_danfe_pdf(cfg: dict, venda_info: dict, chave: str, protocolo: str, numero: int, serie: int, status_nfe: str, codigo_loja: str) -> str:
    pasta_notas = obter_pasta_notas(codigo_loja)
    nome_pdf = f"DANFE_NFe_{serie:03d}_{numero:09d}.pdf"
    caminho_pdf = os.path.join(pasta_notas, nome_pdf)

    pdf = FPDF()
    pdf.add_page()
    pdf.set_auto_page_break(auto=True, margin=15)

    pdf.set_font("Helvetica", "B", 14)
    pdf.cell(0, 8, limpar_latin1(f"DOCUMENTO AUXILIAR DE NOTA FISCAL ELETRONICA (NF-e #{numero:09d} - Serie {serie:03d})"), ln=True)

    pdf.set_font("Helvetica", "", 10)
    pdf.cell(0, 6, limpar_latin1(f"Ambiente: {cfg.get('ambiente', 'Homologacao')} | Status: {status_nfe} | Data: {date.today().strftime('%d/%m/%Y')}"), ln=True)
    pdf.cell(0, 6, limpar_latin1(f"Chave de Acesso: {chave}"), ln=True)
    pdf.cell(0, 6, limpar_latin1(f"Protocolo / Registro: {protocolo}"), ln=True)
    pdf.ln(4)

    pdf.set_font("Helvetica", "B", 11)
    pdf.cell(0, 7, limpar_latin1("EMITENTE"), ln=True)
    pdf.set_font("Helvetica", "", 10)
    pdf.multi_cell(
        0,
        5.5,
        limpar_latin1(
            f"Razao Social: {cfg.get('razao_social', '')} | Fantasia: {cfg.get('nome_fantasia', '')}\n"
            f"CNPJ: {cfg.get('cnpj', '')} | IE: {cfg.get('ie', '')} | Regime: {cfg.get('regime_tributario', '')}\n"
            f"Endereco: {cfg.get('endereco', '')} - {cfg.get('municipio', '')}/{cfg.get('uf', '')}"
        ),
    )
    pdf.ln(3)

    pdf.set_font("Helvetica", "B", 11)
    pdf.cell(0, 7, limpar_latin1("DESTINATARIO / COMPRADOR"), ln=True)
    pdf.set_font("Helvetica", "", 10)
    pdf.multi_cell(
        0,
        5.5,
        limpar_latin1(
            f"Nome: {venda_info.get('cliente_nome', '')} | CPF/CNPJ: {venda_info.get('cliente_cpf', '')}\n"
            f"Telefone: {venda_info.get('cliente_tel', '')} | Endereco: {venda_info.get('cliente_endereco', '')}"
        ),
    )
    pdf.ln(3)

    pdf.set_font("Helvetica", "B", 11)
    pdf.cell(0, 7, limpar_latin1("DADOS DO VEICULO E TRIBUTACAO"), ln=True)
    pdf.set_font("Helvetica", "", 10)
    pdf.multi_cell(
        0,
        5.5,
        limpar_latin1(
            f"Veiculo: {venda_info.get('marca', '')} {venda_info.get('modelo', '')} ({venda_info.get('ano', '')}) | Cor: {venda_info.get('cor', '')}\n"
            f"Placa: {venda_info.get('placa', '')} | Chassi: {venda_info.get('chassi', '')} | RENAVAM: {venda_info.get('renavam', '')} | KM: {venda_info.get('km', 0)}\n"
            f"NCM: {cfg.get('ncm_padrao', '87032310')} | CFOP: {cfg.get('cfop_padrao', '5102')} | CST/CSOSN: {cfg.get('csosn_cst', '102')}\n"
            f"Forma de Pagamento: {venda_info.get('forma_pgto', '')} | Valor da Nota: {formatar_brl(venda_info.get('valor_final', 0.0))}"
        ),
    )

    pdf.output(caminho_pdf)
    return caminho_pdf


def emitir_nota_para_venda(conn, cfg: dict, venda_info: dict, venda_id: int | None, codigo_loja: str) -> tuple[str, str, str, str, str]:
    serie = int(cfg.get("serie_nfe") or 1)
    numero = int(cfg.get("proximo_numero") or 1)
    uf = (cfg.get("uf") or "RN").upper().strip()
    uf_cod = CODIGOS_UF.get(uf, "24")
    aamm = datetime.now().strftime("%y%m")
    chave = gerar_chave_acesso_nfe(uf_cod, aamm, cfg.get("cnpj") or "", "55", serie, numero)

    pasta_notas = obter_pasta_notas(codigo_loja)
    nome_arq = f"NFe_{serie:03d}_{numero:09d}_{chave}.xml"
    xml_path = os.path.join(pasta_notas, nome_arq)

    xml_gerado = gerar_xml_nfe(cfg, venda_info, chave, "PENDENTE", numero, serie, codigo_loja)
    with open(xml_gerado, "r", encoding="utf-8") as f_xml_in:
        xml_texto = f_xml_in.read()

    xml_assinado, assinado_ok, msg_assinatura = assinar_xml_com_pfx(
        xml_texto,
        cfg.get("certificado_pfx_path") or "",
        cfg.get("certificado_senha") or "",
    )

    autorizada, protocolo, msg_sefaz = transmitir_sefaz_nfe(cfg, xml_assinado)

    xml_final = xml_assinado.replace("<nProt>PENDENTE</nProt>", f"<nProt>{protocolo}</nProt>")
    with open(xml_path, "w", encoding="utf-8") as f_xml_out:
        f_xml_out.write(xml_final)

    if autorizada:
        status_nfe = f"Autorizada SEFAZ ({cfg.get('ambiente', 'Homologacao')})"
    elif assinado_ok:
        status_nfe = f"Assinada / {msg_sefaz[:65]}"
    else:
        status_nfe = f"XML + DANFE Gerados ({cfg.get('ambiente', 'Homologacao')})"

    pdf_path = gerar_danfe_pdf(cfg, venda_info, chave, protocolo, numero, serie, status_nfe, codigo_loja)
    resumo_retorno = f"{msg_assinatura} | {msg_sefaz}"

    conn.execute(
        """
        INSERT INTO notas_fiscais (
            venda_id, veiculo_id, cliente_id, numero_nfe, serie, ambiente,
            cfop, ncm, csosn_cst, valor_total, chave_acesso, protocolo,
            status, data_emissao, xml_path, pdf_path, observacoes
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            venda_id,
            venda_info.get("veiculo_id"),
            venda_info.get("cliente_id"),
            numero,
            serie,
            cfg.get("ambiente") or "Homologacao",
            cfg.get("cfop_padrao") or "5102",
            cfg.get("ncm_padrao") or "87032310",
            cfg.get("csosn_cst") or "102",
            float(venda_info.get("valor_final") or 0.0),
            chave,
            protocolo,
            status_nfe,
            str(date.today()),
            xml_path,
            pdf_path,
            resumo_retorno,
        ),
    )
    conn.execute(
        "UPDATE config_fiscal SET proximo_numero = ? WHERE id = 1",
        (numero + 1,),
    )
    conn.commit()
    return chave, protocolo, xml_path, pdf_path, resumo_retorno


def montar_anuncio_whatsapp(veiculo, loja: dict | None = None) -> str:
    marca = veiculo.get("marca", "")
    modelo = veiculo.get("modelo", "")
    ano = veiculo.get("ano", veiculo.get("ano_fab_mod", ""))
    cor = veiculo.get("cor", "") or "A consultar"
    km = veiculo.get("km", 0)
    preco = float(veiculo.get("preco_loja", veiculo.get("valor_venda", 0.0)))
    obs = (veiculo.get("observacoes_avaria", "") or "").strip()
    foto = str(veiculo.get("foto_path") or "").strip()

    nome_loja = (loja or {}).get("nome_sistema") or "Nossa Loja"
    whats_loja = (loja or {}).get("whatsapp_contato") or "(84) 98803-3455"

    km_formatado = f"{int(km):,}".replace(",", ".") if pd.notna(km) else "0"
    preco_formatado = formatar_brl(preco)

    linhas = [
        f"ðŸš˜ *{marca} {modelo}* ({ano}) â€” *{nome_loja}*",
        "",
        f"ðŸ’° *Valor:* {preco_formatado}",
        f"ðŸŽ¨ *Cor:* {cor}",
        f"ðŸ›£ï¸ *KM:* {km_formatado} km",
    ]

    if obs:
        linhas.append(f"ðŸ“‹ *Destaques / ObservaÃ§Ãµes:* {obs}")

    if foto.startswith("http://") or foto.startswith("https://"):
        linhas.append(f"ðŸ“¸ *Foto:* {foto}")

    linhas.extend(
        [
            "",
            "âœ… DocumentaÃ§Ã£o em dia e procedÃªncia verificada!",
            "ðŸ”„ Aceitamos troca e facilitamos a negociaÃ§Ã£o.",
            "",
            f"ðŸ“² Fale com *{nome_loja}* pelo WhatsApp: *{whats_loja}*",
        ]
    )

    return "\n".join(linhas)


def tela_login(lojas_ativas: list[dict]):
    st.markdown("## ðŸ” Acesso ao Sistema Multi-Loja")
    st.caption("Entre com seu usuÃ¡rio, senha e selecione a loja.")

    col_esq, col_centro, col_dir = st.columns([1, 1.4, 1])
    with col_centro:
        with st.container(border=True):
            st.markdown("### Entrar")
            mapa_lojas = {f"{l['nome_sistema']} ({l['codigo_loja']})": l for l in lojas_ativas}
            with st.form("form_login"):
                loja_sel_label = st.selectbox("Loja / Unidade", list(mapa_lojas.keys()))
                usuario = st.text_input("UsuÃ¡rio")
                senha = st.text_input("Senha", type="password")
                entrar = st.form_submit_button("Acessar Sistema", use_container_width=True)

            if entrar:
                if not usuario.strip() or not senha:
                    st.warning("Preencha usuÃ¡rio e senha.")
                else:
                    resultado = autenticar_usuario(usuario, senha)
                    if resultado is None:
                        st.error("UsuÃ¡rio ou senha invÃ¡lidos.")
                    elif resultado.get("bloqueado"):
                        st.error("Este usuÃ¡rio estÃ¡ desativado. Fale com o administrador.")
                    else:
                        loja_escolhida = mapa_lojas[loja_sel_label]
                        loja_vinculada_id = resultado.get("loja_id")
                        if loja_vinculada_id and int(loja_vinculada_id) != int(loja_escolhida["id"]) and resultado["usuario"] != "admin":
                            loja_real = obter_loja_por_id(int(loja_vinculada_id))
                            if loja_real and loja_real["ativa"]:
                                loja_escolhida = loja_real
                        st.session_state["usuario_logado"] = resultado
                        st.session_state["loja_ativa_id"] = int(loja_escolhida["id"])
                        st.rerun()

            st.info("Primeiro acesso padrÃ£o: usuÃ¡rio **admin** | senha **admin123**")


try:
    criar_tabelas()
    lojas_disponiveis = listar_lojas(apenas_ativas=True)
    if not lojas_disponiveis:
        lojas_disponiveis = listar_lojas(apenas_ativas=False)
except Exception as e:
    st.error(f"Erro ao iniciar o banco mestre: {e}")
    st.stop()

if "usuario_logado" not in st.session_state:
    tela_login(lojas_disponiveis)
    st.stop()

usuario_atual = st.session_state["usuario_logado"]
eh_admin = usuario_atual["perfil"] == "admin"
perfil_label = "Administrador" if eh_admin else "Vendedor"

loja_ativa_id = st.session_state.get("loja_ativa_id") or usuario_atual.get("loja_id") or lojas_disponiveis[0]["id"]
loja_atual = obter_loja_por_id(int(loja_ativa_id)) or lojas_disponiveis[0]

try:
    criar_tabelas_loja(loja_atual)
    conn = conectar_loja(loja_atual)
    inicializar_tabelas_fiscais(conn, loja_atual)
    cfg_fiscal = buscar_config_fiscal(conn)
    pasta_fotos = obter_pasta_fotos_segura(loja_atual["codigo_loja"])
except Exception as e:
    st.error(f"Erro ao conectar ao banco da loja '{loja_atual['nome_sistema']}': {e}")
    st.stop()

nome_sistema_loja = str(loja_atual.get("nome_sistema") or "Revenda Pro").strip()
codigo_loja_atual = sanitizar_codigo_loja(loja_atual.get("codigo_loja") or "loja_principal")
tem_db_proprio = bool((loja_atual.get("db_url") or "").strip())

with st.sidebar:
    st.markdown(f"## ðŸª {nome_sistema_loja}")
    st.caption(f"Banco da loja: {'PostgreSQL dedicado' if tem_db_proprio else f'SQLite ({codigo_loja_atual})'}")
    st.divider()

    st.markdown(f"### ðŸ‘¤ {usuario_atual['nome']}")
    st.caption(f"Perfil: **{perfil_label}** (`@{usuario_atual['usuario']}`)")

    if eh_admin and len(lojas_disponiveis) > 1:
        mapa_troca = {f"{l['nome_sistema']} ({l['codigo_loja']})": int(l["id"]) for l in lojas_disponiveis}
        labels_troca = list(mapa_troca.keys())
        label_atual = next((k for k, v in mapa_troca.items() if v == int(loja_atual["id"])), labels_troca[0])
        novo_label_loja = st.selectbox("Trocar Loja Ativa", labels_troca, index=labels_troca.index(label_atual))
        novo_loja_id = mapa_troca[novo_label_loja]
        if novo_loja_id != int(loja_atual["id"]):
            st.session_state["loja_ativa_id"] = novo_loja_id
            st.rerun()

    if eh_admin:
        opcoes_menu = [
            "VisÃ£o Geral",
            "Estoque & PreparaÃ§Ã£o",
            "Comprar / Captar Carro",
            "LanÃ§ar Despesa no Carro",
            "Clientes",
            "Vender / Trocar",
            "Nota Fiscal (NF-e)",
            "Lojas & Bancos",
            "UsuÃ¡rios & PermissÃµes",
        ]
    else:
        opcoes_menu = [
            "Estoque & PreparaÃ§Ã£o",
            "Clientes",
            "Vender / Trocar",
        ]

    if "ir_para" in st.session_state and st.session_state["ir_para"] in opcoes_menu:
        st.session_state["menu_radio"] = st.session_state["ir_para"]
        del st.session_state["ir_para"]

    if "menu_radio" not in st.session_state or st.session_state["menu_radio"] not in opcoes_menu:
        st.session_state["menu_radio"] = opcoes_menu[0]

    menu = st.radio("MÃ³dulos do Sistema", opcoes_menu, key="menu_radio")

    st.divider()
    if st.button("ðŸšª Sair do Sistema", use_container_width=True):
        del st.session_state["usuario_logado"]
        st.session_state.pop("loja_ativa_id", None)
        st.session_state.pop("menu_radio", None)
        st.rerun()

col_tit, col_badge = st.columns([4, 1])
with col_tit:
    st.title(f"ðŸš˜ {nome_sistema_loja}")
    if loja_atual.get("subtitulo"):
        st.caption(loja_atual["subtitulo"])
with col_badge:
    st.markdown("")
    st.info(f"**Perfil:** {perfil_label}")

st.divider()

if menu == "VisÃ£o Geral":
    if not eh_admin:
        st.warning("Acesso restrito a Administradores.")
        st.stop()

    st.subheader(f"Resumo Financeiro e Operacional â€” {nome_sistema_loja}")

    col_a, col_b, col_c, col_d = st.columns(4)
    if col_a.button("âž• Comprar / Captar Carro", use_container_width=True):
        st.session_state["ir_para"] = "Comprar / Captar Carro"
        st.rerun()
    if col_b.button("ðŸ› ï¸ LanÃ§ar Despesa", use_container_width=True):
        st.session_state["ir_para"] = "LanÃ§ar Despesa no Carro"
        st.rerun()
    if col_c.button("ðŸ’° Fechar Venda", use_container_width=True):
        st.session_state["ir_para"] = "Vender / Trocar"
        st.rerun()
    if col_d.button("ðŸ§¾ Nota Fiscal (NF-e)", use_container_width=True):
        st.session_state["ir_para"] = "Nota Fiscal (NF-e)"
        st.rerun()

    df_v = ler_df("SELECT * FROM veiculos", conn)
    df_d = ler_df("SELECT * FROM despesas_veiculo", conn)
    df_vendas = ler_df("SELECT * FROM vendas", conn)

    em_estoque = (
        df_v[df_v["status"].isin(["DisponÃ­vel", "Em PreparaÃ§Ã£o", "Reservado"])]
        if not df_v.empty
        else pd.DataFrame()
    )
    custo_compra_estoque = em_estoque["valor_compra"].sum() if not em_estoque.empty else 0.0
    despesas_estoque = (
        df_d[df_d["veiculo_id"].isin(em_estoque["id"])]["valor"].sum()
        if (not df_d.empty and not em_estoque.empty)
        else 0.0
    )

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Carros no PÃ¡tio/Oficina", len(em_estoque))
    c2.metric("Investido no PÃ¡tio", formatar_brl(custo_compra_estoque + despesas_estoque))
    c3.metric("Total Vendido", formatar_brl(df_vendas["valor_venda_final"].sum() if not df_vendas.empty else 0.0))
    c4.metric("Lucro LÃ­quido Realizado", formatar_brl(df_vendas["lucro_liquido"].sum() if not df_vendas.empty else 0.0))

    st.markdown("### Carros Ativos no PÃ¡tio")
    if em_estoque.empty:
        st.info("Nenhum veÃ­culo ativo no momento.")
    else:
        st.dataframe(
            em_estoque[["id", "origem", "marca", "modelo", "ano_fab_mod", "placa", "valor_compra", "valor_venda", "status"]],
            use_container_width=True,
            hide_index=True,
        )

    st.markdown("### Ãšltimas Vendas Registradas")
    if df_vendas.empty:
        st.caption("Nenhuma venda registrada atÃ© o momento.")
    else:
        st.dataframe(
            df_vendas[["id", "data_venda", "vendedor_usuario", "valor_venda_final", "forma_pagamento", "lucro_liquido"]],
            use_container_width=True,
            hide_index=True,
        )

elif menu == "Estoque & PreparaÃ§Ã£o":
    st.subheader(f"Estoque e PreparaÃ§Ã£o de VeÃ­culos â€” {nome_sistema_loja}")

    query = """
    SELECT v.id, v.origem, v.marca, v.modelo, v.ano_fab_mod, v.placa,
           v.renavam, v.chassi, v.cor, v.km,
           v.observacoes_avaria, v.foto_path,
           v.valor_compra,
           COALESCE((SELECT SUM(valor) FROM despesas_veiculo d WHERE d.veiculo_id = v.id), 0) AS gastos_oficina,
           (v.valor_compra + COALESCE((SELECT SUM(valor) FROM despesas_veiculo d WHERE d.veiculo_id = v.id), 0)) AS custo_total,
           v.valor_venda,
           v.status
    FROM veiculos v
    WHERE v.status != 'Vendido'
    """
    df_estoque = ler_df(query, conn)

    if df_estoque.empty:
        st.info("Nenhum veÃ­culo disponÃ­vel ou em preparaÃ§Ã£o no momento.")
    else:
        f1, f2, f3 = st.columns([2, 1.5, 1.5])
        busca_texto = f1.text_input("Buscar por marca, modelo ou placa").strip().lower()
        filtro_status = f2.selectbox("Status", ["Todos", "Em PreparaÃ§Ã£o", "DisponÃ­vel", "Reservado"])
        filtro_origem = f3.selectbox("Modalidade", ["Todas", "Compra Direta", "Consignado", "Troca"])

        df_filtrado = df_estoque.copy()
        if filtro_status != "Todos":
            df_filtrado = df_filtrado[df_filtrado["status"] == filtro_status]
        if filtro_origem != "Todas":
            df_filtrado = df_filtrado[df_filtrado["origem"] == filtro_origem]
        if busca_texto:
            mascara = (
                df_filtrado["marca"].fillna("").str.lower().str.contains(busca_texto)
                | df_filtrado["modelo"].fillna("").str.lower().str.contains(busca_texto)
                | df_filtrado["placa"].fillna("").str.lower().str.contains(busca_texto)
            )
            df_filtrado = df_filtrado[mascara]

        if df_filtrado.empty:
            st.warning("Nenhum veÃ­culo corresponde aos filtros selecionados.")
        else:
            df_exibicao = df_filtrado.rename(columns={"ano_fab_mod": "ano", "valor_venda": "preco_loja"})
            if eh_admin:
                colunas_visiveis = [
                    "id", "origem", "marca", "modelo", "ano", "placa", "cor", "km",
                    "valor_compra", "gastos_oficina", "custo_total", "preco_loja", "status"
                ]
            else:
                colunas_visiveis = [
                    "id", "origem", "marca", "modelo", "ano", "placa", "cor", "km",
                    "preco_loja", "status"
                ]

            st.dataframe(df_exibicao[colunas_visiveis], use_container_width=True, hide_index=True)

            st.divider()
            st.markdown("### ðŸ“² Gerar AnÃºncio Pronto para WhatsApp")
            opcoes_anuncio = {
                f"{r['placa']} â€” {r['marca']} {r['modelo']} ({r['ano_fab_mod']}) | {formatar_brl(r['valor_venda'])}": r
                for _, r in df_filtrado.iterrows()
            }
            carro_anuncio_sel = st.selectbox("Escolha o veÃ­culo para montar o anÃºncio", list(opcoes_anuncio.keys()))
            dados_anuncio = opcoes_anuncio[carro_anuncio_sel]

            col_img, col_txt = st.columns([1, 2])
            with col_img:
                if foto_exibivel(dados_anuncio.get("foto_path")):
                    st.image(dados_anuncio["foto_path"], use_container_width=True, caption=f"Placa {dados_anuncio['placa']}")
                else:
                    st.caption("Sem foto cadastrada para este veÃ­culo.")

            with col_txt:
                texto_anuncio = montar_anuncio_whatsapp(dados_anuncio, loja_atual)
                st.text_area(
                    "Texto formatado para copiar e colar no WhatsApp",
                    value=texto_anuncio,
                    height=240,
                )

            if eh_admin:
                st.divider()
                st.markdown("### ðŸ”„ Alterar Status (Em PreparaÃ§Ã£o / DisponÃ­vel / Reservado)")
                lista_status = ["Em PreparaÃ§Ã£o", "DisponÃ­vel", "Reservado"]
                opcoes_status_rapido = {
                    f"{r['placa']} â€” {r['marca']} {r['modelo']} [Atual: {r['status']}]": r
                    for _, r in df_estoque.iterrows()
                }
                col_s1, col_s2, col_s3 = st.columns([2.5, 1.5, 1])
                carro_status_sel = col_s1.selectbox("VeÃ­culo", list(opcoes_status_rapido.keys()), key="sel_status_rapido")
                r_status = opcoes_status_rapido[carro_status_sel]
                idx_status_atual = lista_status.index(r_status["status"]) if r_status["status"] in lista_status else 1
                novo_status = col_s2.selectbox("Novo Status", lista_status, index=idx_status_atual, key="novo_status_rapido")

                if col_s3.button("Salvar Status", use_container_width=True, key="btn_salvar_status"):
                    conn.execute("UPDATE veiculos SET status = ? WHERE id = ?", (novo_status, int(r_status["id"])))
                    conn.commit()
                    st.success(f"Placa {r_status['placa']} alterada para '{novo_status}'.")
                    st.rerun()

                st.divider()
                st.markdown("### âœï¸ Editar Dados do VeÃ­culo")
                opcoes_editar = {
                    f"{r['placa']} â€” {r['marca']} {r['modelo']} ({r['ano_fab_mod']})": r
                    for _, r in df_estoque.iterrows()
                }
                carro_edit_sel = st.selectbox("Selecione o veÃ­culo para editar", list(opcoes_editar.keys()), key="sel_carro_editar")
                dados_edit = opcoes_editar[carro_edit_sel]
                v_edit_id = int(dados_edit["id"])

                origens_op = ["Compra Direta", "Consignado", "Troca"]
                idx_origem = origens_op.index(dados_edit["origem"]) if dados_edit["origem"] in origens_op else 0
                idx_status_edit = lista_status.index(dados_edit["status"]) if dados_edit["status"] in lista_status else 1

                with st.form(f"form_editar_veiculo_{v_edit_id}"):
                    e1, e2, e3, e4 = st.columns(4)
                    e_origem = e1.selectbox("Modalidade", origens_op, index=idx_origem)
                    e_marca = e2.text_input("Marca", value=str(dados_edit["marca"] or ""))
                    e_modelo = e3.text_input("Modelo Completo", value=str(dados_edit["modelo"] or ""))
                    e_ano = e4.text_input("Ano Fab/Mod", value=str(dados_edit["ano_fab_mod"] or ""))

                    e5, e6, e7, e8 = st.columns(4)
                    e_placa = e5.text_input("Placa", value=str(dados_edit["placa"] or "")).upper().strip()
                    e_renavam = e6.text_input("Renavam", value=str(dados_edit["renavam"] or ""))
                    e_chassi = e7.text_input("Chassi", value=str(dados_edit["chassi"] or ""))
                    e_cor = e8.text_input("Cor", value=str(dados_edit["cor"] or ""))

                    e9, e10, e11, e12 = st.columns(4)
                    e_km = e9.number_input("KM Atual", min_value=0, step=1000, value=int(dados_edit["km"] or 0))
                    e_v_compra = e10.number_input("Valor Pago / Repasse (R$)", min_value=0.0, step=500.0, value=float(dados_edit["valor_compra"] or 0.0))
                    e_v_venda = e11.number_input("PreÃ§o de Venda (R$)", min_value=0.0, step=500.0, value=float(dados_edit["valor_venda"] or 0.0))
                    e_status = e12.selectbox("Status", lista_status, index=idx_status_edit)

                    e_obs = st.text_area("ObservaÃ§Ãµes / AvaliaÃ§Ã£o", value=str(dados_edit["observacoes_avaria"] or ""))
                    e_foto = st.file_uploader("Trocar Foto do VeÃ­culo (opcional)", type=["jpg", "png", "jpeg"], key=f"foto_edit_{v_edit_id}")

                    if st.form_submit_button("ðŸ’¾ Salvar AlteraÃ§Ãµes do VeÃ­culo"):
                        if e_marca.strip() and e_modelo.strip() and e_placa:
                            novo_foto_path = dados_edit["foto_path"] or ""
                            destino_msg = ""
                            if e_foto is not None:
                                novo_foto_path, destino_foto = salvar_foto_veiculo(e_foto, e_placa, pasta_fotos, codigo_loja_atual)
                                destino_msg = " na nuvem" if destino_foto == "nuvem" else " no disco local"
                            try:
                                conn.execute(
                                    """
                                    UPDATE veiculos
                                    SET origem = ?, marca = ?, modelo = ?, ano_fab_mod = ?,
                                        placa = ?, renavam = ?, chassi = ?, cor = ?, km = ?,
                                        valor_compra = ?, valor_venda = ?, observacoes_avaria = ?,
                                        status = ?, foto_path = ?
                                    WHERE id = ?
                                    """,
                                    (
                                        e_origem,
                                        e_marca.strip(),
                                        e_modelo.strip(),
                                        e_ano.strip(),
                                        e_placa,
                                        e_renavam.strip(),
                                        e_chassi.strip(),
                                        e_cor.strip(),
                                        int(e_km),
                                        float(e_v_compra),
                                        float(e_v_venda),
                                        e_obs.strip(),
                                        e_status,
                                        novo_foto_path,
                                        v_edit_id,
                                    ),
                                )
                                conn.commit()
                                st.success(f"VeÃ­culo {e_placa} atualizado com sucesso{destino_msg}!")
                                st.rerun()
                            except Exception as exc:
                                st.error(f"Erro ao atualizar veÃ­culo: {exc}")
                        else:
                            st.warning("Marca, Modelo e Placa sÃ£o obrigatÃ³rios.")

                st.divider()
                st.markdown("### ðŸ—‘ï¸ Excluir VeÃ­culo")
                carro_del_sel = st.selectbox("Selecione o veÃ­culo para excluir", list(opcoes_editar.keys()), key="sel_carro_excluir")
                dados_del = opcoes_editar[carro_del_sel]
                v_del_id = int(dados_del["id"])
                confirmar_del = st.checkbox(
                    f"Confirmo a exclusÃ£o definitiva de {dados_del['marca']} {dados_del['modelo']} (Placa {dados_del['placa']}) e suas despesas vinculadas.",
                    key=f"chk_del_{v_del_id}",
                )
                if st.button("ðŸ—‘ï¸ Excluir VeÃ­culo Definitivamente", type="secondary", key=f"btn_del_{v_del_id}"):
                    if not confirmar_del:
                        st.warning("Marque a caixa de confirmaÃ§Ã£o antes de excluir.")
                    else:
                        tem_venda = conn.execute(
                            "SELECT COUNT(*) FROM vendas WHERE veiculo_vendido_id = ?",
                            (v_del_id,),
                        ).fetchone()[0]
                        if tem_venda > 0:
                            st.error("Este veÃ­culo possui venda registrada no histÃ³rico e nÃ£o pode ser excluÃ­do.")
                        else:
                            conn.execute("DELETE FROM despesas_veiculo WHERE veiculo_id = ?", (v_del_id,))
                            conn.execute("DELETE FROM veiculos WHERE id = ?", (v_del_id,))
                            conn.commit()
                            st.success(f"VeÃ­culo placa {dados_del['placa']} excluÃ­do com sucesso.")
                            st.rerun()

elif menu == "Comprar / Captar Carro":
    if not eh_admin:
        st.warning("Acesso restrito a Administradores.")
        st.stop()

    st.subheader(f"Entrada de VeÃ­culo Usado â€” {nome_sistema_loja}")
    with st.form("form_entrada", clear_on_submit=True):
        c1, c2, c3, c4 = st.columns(4)
        origem = c1.selectbox("Modalidade", ["Compra Direta", "Consignado", "Troca"])
        marca = c2.text_input("Marca")
        modelo = c3.text_input("Modelo Completo")
        ano = c4.text_input("Ano Fab/Mod (Ex: 2019/2020)")

        c5, c6, c7, c8 = st.columns(4)
        placa = c5.text_input("Placa").upper().strip()
        renavam = c6.text_input("Renavam")
        chassi = c7.text_input("Chassi")
        cor = c8.text_input("Cor")

        c9, c10, c11, c12 = st.columns(4)
        km = c9.number_input("KM Atual", min_value=0, step=1000)
        valor_compra = c10.number_input("Valor Pago / Repasse (R$)", min_value=0.0, step=500.0)
        valor_venda = c11.number_input("PreÃ§o de Venda (R$)", min_value=0.0, step=500.0)
        status_ini = c12.selectbox("Status Inicial", ["Em PreparaÃ§Ã£o", "DisponÃ­vel"])

        avarias = st.text_area("ObservaÃ§Ãµes / AvaliaÃ§Ã£o")
        foto = st.file_uploader("Foto do VeÃ­culo", type=["jpg", "png", "jpeg"])

        submitted = st.form_submit_button("Salvar VeÃ­culo no Estoque")
        if submitted:
            if marca and modelo and placa:
                foto_path = ""
                destino_msg = ""
                if foto:
                    foto_path, destino_foto = salvar_foto_veiculo(foto, placa, pasta_fotos, codigo_loja_atual)
                    destino_msg = " (foto salva na nuvem)" if destino_foto == "nuvem" else " (foto salva localmente)"
                try:
                    conn.execute(
                        """
                        INSERT INTO veiculos (origem, marca, modelo, ano_fab_mod, placa, renavam, chassi, cor, km, valor_compra, valor_venda, observacoes_avaria, status, foto_path)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (origem, marca, modelo, ano, placa, renavam, chassi, cor, km, valor_compra, valor_venda, avarias, status_ini, foto_path),
                    )
                    conn.commit()
                    st.success(f"VeÃ­culo {marca} {modelo} ({placa}) salvo em {nome_sistema_loja}{destino_msg}!")
                except Exception as e:
                    st.error(f"Erro ao salvar (verifique se a placa jÃ¡ existe nesta loja): {e}")
            else:
                st.warning("Preencha Marca, Modelo e Placa.")

elif menu == "LanÃ§ar Despesa no Carro":
    if not eh_admin:
        st.warning("Acesso restrito a Administradores.")
        st.stop()

    st.subheader(f"Despesas por VeÃ­culo â€” {nome_sistema_loja}")
    carros = ler_df("SELECT id, placa, marca, modelo FROM veiculos WHERE status != 'Vendido'", conn)
    if carros.empty:
        st.info("Cadastre um veÃ­culo primeiro para lanÃ§ar despesas.")
    else:
        mapa_carros = {f"{r['placa']} - {r['marca']} {r['modelo']}": r["id"] for _, r in carros.iterrows()}
        carro_escolhido = st.selectbox("Selecione o VeÃ­culo", list(mapa_carros.keys()))
        v_id = int(mapa_carros[carro_escolhido])

        with st.form("form_despesa", clear_on_submit=True):
            c1, c2 = st.columns([3, 1])
            desc = c1.text_input("DescriÃ§Ã£o do ServiÃ§o/PeÃ§a")
            val = c2.number_input("Valor (R$)", min_value=0.0, step=50.0)
            if st.form_submit_button("Adicionar Despesa"):
                if desc and val > 0:
                    conn.execute(
                        "INSERT INTO despesas_veiculo (veiculo_id, descricao, valor, data_gasto) VALUES (?, ?, ?, ?)",
                        (v_id, desc, val, str(date.today())),
                    )
                    conn.commit()
                    st.success("Despesa lanÃ§ada!")

        df_gastos = ler_df(
            f"SELECT data_gasto AS Data, descricao AS Servico, valor AS Valor FROM despesas_veiculo WHERE veiculo_id = {v_id}",
            conn,
        )
        st.dataframe(df_gastos, use_container_width=True, hide_index=True)

elif menu == "Clientes":
    st.subheader(f"Cadastro de Clientes e Leads â€” {nome_sistema_loja}")
    with st.form("form_cli", clear_on_submit=True):
        c1, c2, c3 = st.columns(3)
        nome = c1.text_input("Nome Completo")
        cpf = c2.text_input("CPF / CNPJ")
        tel = c3.text_input("Telefone / WhatsApp")
        end = st.text_input("EndereÃ§o Completo")
        busca = st.text_input("Interesse de Compra")

        if st.form_submit_button("Salvar Cliente"):
            if nome.strip() and tel.strip():
                conn.execute(
                    "INSERT INTO clientes (nome, cpf_cnpj, telefone, endereco, perfil_busca) VALUES (?, ?, ?, ?, ?)",
                    (nome.strip(), cpf.strip(), tel.strip(), end.strip(), busca.strip()),
                )
                conn.commit()
                st.success("Cliente salvo!")
                st.rerun()
            else:
                st.warning("Informe pelo menos Nome e Telefone.")

    df_clientes = ler_df("SELECT * FROM clientes ORDER BY id DESC", conn)
    if df_clientes.empty:
        st.info("Nenhum cliente cadastrado ainda.")
    else:
        st.dataframe(df_clientes, use_container_width=True, hide_index=True)

        opcoes_clientes_edit = {
            f"#{r['id']} â€” {r['nome']} ({r['telefone']})": r
            for _, r in df_clientes.iterrows()
        }

        st.divider()
        st.markdown("### âœï¸ Editar Cliente")
        cli_edit_sel = st.selectbox("Selecione o cliente para editar", list(opcoes_clientes_edit.keys()), key="sel_cli_editar")
        dados_cli_edit = opcoes_clientes_edit[cli_edit_sel]
        c_edit_id = int(dados_cli_edit["id"])

        with st.form(f"form_editar_cliente_{c_edit_id}"):
            ce1, ce2, ce3 = st.columns(3)
            ce_nome = ce1.text_input("Nome Completo", value=str(dados_cli_edit["nome"] or ""))
            ce_cpf = ce2.text_input("CPF / CNPJ", value=str(dados_cli_edit["cpf_cnpj"] or ""))
            ce_tel = ce3.text_input("Telefone / WhatsApp", value=str(dados_cli_edit["telefone"] or ""))
            ce_end = st.text_input("EndereÃ§o Completo", value=str(dados_cli_edit["endereco"] or ""))
            ce_busca = st.text_input("Interesse de Compra", value=str(dados_cli_edit["perfil_busca"] or ""))

            if st.form_submit_button("ðŸ’¾ Salvar AlteraÃ§Ãµes do Cliente"):
                if ce_nome.strip() and ce_tel.strip():
                    conn.execute(
                        """
                        UPDATE clientes
                        SET nome = ?, cpf_cnpj = ?, telefone = ?, endereco = ?, perfil_busca = ?
                        WHERE id = ?
                        """,
                        (ce_nome.strip(), ce_cpf.strip(), ce_tel.strip(), ce_end.strip(), ce_busca.strip(), c_edit_id),
                    )
                    conn.commit()
                    st.success(f"Cliente '{ce_nome.strip()}' atualizado!")
                    st.rerun()
                else:
                    st.warning("Nome e Telefone sÃ£o obrigatÃ³rios.")

        st.divider()
        st.markdown("### ðŸ—‘ï¸ Excluir Cliente")
        cli_del_sel = st.selectbox("Selecione o cliente para excluir", list(opcoes_clientes_edit.keys()), key="sel_cli_excluir")
        dados_cli_del = opcoes_clientes_edit[cli_del_sel]
        c_del_id = int(dados_cli_del["id"])
        confirmar_cli_del = st.checkbox(
            f"Confirmo a exclusÃ£o do cliente {dados_cli_del['nome']} ({dados_cli_del['telefone']}).",
            key=f"chk_del_cli_{c_del_id}",
        )
        if st.button("ðŸ—‘ï¸ Excluir Cliente", type="secondary", key=f"btn_del_cli_{c_del_id}"):
            if not confirmar_cli_del:
                st.warning("Marque a caixa de confirmaÃ§Ã£o antes de excluir.")
            else:
                tem_venda_cli = conn.execute(
                    "SELECT COUNT(*) FROM vendas WHERE cliente_id = ?",
                    (c_del_id,),
                ).fetchone()[0]
                if tem_venda_cli > 0:
                    st.error("Este cliente possui venda registrada no histÃ³rico e nÃ£o pode ser excluÃ­do.")
                else:
                    conn.execute("DELETE FROM clientes WHERE id = ?", (c_del_id,))
                    conn.commit()
                    st.success(f"Cliente '{dados_cli_del['nome']}' excluÃ­do com sucesso.")
                    st.rerun()

elif menu == "Vender / Trocar":
    st.subheader(f"Fechamento de Venda, Contrato PDF e NF-e â€” {nome_sistema_loja}")
    query_disp = """
    SELECT v.*, COALESCE((SELECT SUM(valor) FROM despesas_veiculo d WHERE d.veiculo_id = v.id), 0) AS gastos_oficina
    FROM veiculos v WHERE v.status IN ('DisponÃ­vel', 'Reservado')
    """
    veiculos_disp = ler_df(query_disp, conn)
    clientes_disp = ler_df("SELECT * FROM clientes", conn)

    if veiculos_disp.empty or clientes_disp.empty:
        st.info("Para fechar uma venda, tenha ao menos 1 veÃ­culo disponÃ­vel e 1 cliente cadastrado.")
    else:
        op_v = {
            f"{r['placa']} - {r['marca']} {r['modelo']} ({formatar_brl(r['valor_venda'])})": r
            for _, r in veiculos_disp.iterrows()
        }
        op_c = {f"{r['nome']} - {r['cpf_cnpj']}": r for _, r in clientes_disp.iterrows()}

        v_sel = st.selectbox("VeÃ­culo Vendido", list(op_v.keys()))
        c_sel = st.selectbox("Comprador", list(op_c.keys()))

        v_dados = op_v[v_sel]
        c_dados = op_c[c_sel]

        c1, c2 = st.columns(2)
        valor_final = c1.number_input("Valor Final da Venda (R$)", value=float(v_dados["valor_venda"]), step=500.0)
        forma_pgto = c2.selectbox(
            "Forma de Pagamento",
            [
                "Ã€ Vista (PIX/TED)",
                "Financiamento BancÃ¡rio",
                "Entrada + Financiamento",
                "Troca + Volta",
                "Troca + Financiamento",
            ],
        )

        c3, c4 = st.columns(2)
        troca_placa = c3.text_input("Placa na Troca (opcional)").upper().strip()
        valor_troca = c4.number_input("Valor na Troca (R$)", min_value=0.0, step=500.0)

        emitir_nfe_na_venda = st.checkbox(
            f"Emitir / Transmitir NF-e #{int(cfg_fiscal.get('proximo_numero') or 1):09d} ({cfg_fiscal.get('ambiente', 'Homologacao')}) ao confirmar a venda",
            value=True,
        )

        custo_total_carro = float(v_dados["valor_compra"]) + float(v_dados["gastos_oficina"])
        lucro_real = float(valor_final) - custo_total_carro

        if eh_admin:
            st.info(f"**Custo Total:** {formatar_brl(custo_total_carro)} | **Lucro LÃ­quido:** {formatar_brl(lucro_real)}")
        else:
            st.info(f"**Valor Final da OperaÃ§Ã£o:** {formatar_brl(valor_final)}")

        if st.button("Confirmar Venda, Contrato PDF e NF-e"):
            cur = conn.cursor()
            cur.execute(
                """
                INSERT INTO vendas (veiculo_vendido_id, cliente_id, vendedor_usuario, data_venda, valor_venda_final, forma_pagamento, veiculo_troca_placa, valor_abatido_troca, lucro_liquido)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    int(v_dados["id"]),
                    int(c_dados["id"]),
                    usuario_atual["usuario"],
                    str(date.today()),
                    valor_final,
                    forma_pgto,
                    troca_placa,
                    valor_troca,
                    lucro_real,
                ),
            )
            venda_id_gerada = cur.lastrowid
            cur.execute("UPDATE veiculos SET status = 'Vendido' WHERE id = ?", (int(v_dados["id"]),))
            conn.commit()

            pacote_venda = {
                "veiculo_id": int(v_dados["id"]),
                "cliente_id": int(c_dados["id"]),
                "cliente_nome": c_dados["nome"],
                "cliente_cpf": c_dados["cpf_cnpj"],
                "cliente_endereco": c_dados["endereco"] or "Nao informado",
                "cliente_tel": c_dados["telefone"],
                "marca": v_dados["marca"],
                "modelo": v_dados["modelo"],
                "ano": v_dados["ano_fab_mod"],
                "cor": v_dados["cor"],
                "placa": v_dados["placa"],
                "renavam": v_dados["renavam"] or "Nao informado",
                "chassi": v_dados["chassi"] or "Nao informado",
                "km": v_dados["km"],
                "valor_final": valor_final,
                "forma_pgto": forma_pgto,
                "troca_placa": troca_placa,
                "valor_troca": valor_troca,
            }

            arquivo_pdf = gerar_contrato_venda(pacote_venda)
            st.success("Venda registrada com sucesso!")

            with open(arquivo_pdf, "rb") as f:
                st.download_button("ðŸ“„ Baixar Contrato PDF", f, file_name=os.path.basename(arquivo_pdf), mime="application/pdf")

            if emitir_nfe_na_venda:
                cfg_atual = buscar_config_fiscal(conn)
                chave, protocolo, xml_path, pdf_danfe, resumo_ret = emitir_nota_para_venda(
                    conn, cfg_atual, pacote_venda, venda_id_gerada, codigo_loja_atual
                )
                st.info(f"**NF-e:** `{chave}` | **Protocolo:** `{protocolo}` | {resumo_ret}")
                col_d1, col_d2 = st.columns(2)
                with open(pdf_danfe, "rb") as f_pdf:
                    col_d1.download_button(
                        "ðŸ§¾ Baixar DANFE (PDF)",
                        f_pdf,
                        file_name=os.path.basename(pdf_danfe),
                        mime="application/pdf",
                    )
                with open(xml_path, "rb") as f_xml:
                    col_d2.download_button(
                        "ðŸ“¥ Baixar XML da NF-e",
                        f_xml,
                        file_name=os.path.basename(xml_path),
                        mime="application/xml",
                    )

elif menu == "Nota Fiscal (NF-e)":
    if not eh_admin:
        st.warning("Acesso restrito a Administradores.")
        st.stop()

    st.subheader(f"ConfiguraÃ§Ã£o Fiscal e NF-e 4.00 â€” {nome_sistema_loja}")
    st.caption(f"Arquivos XML e DANFE salvos em: `{obter_pasta_notas(codigo_loja_atual)}`")

    pfx_ok, pfx_msg = inspecionar_certificado_pfx(
        cfg_fiscal.get("certificado_pfx_path") or "",
        cfg_fiscal.get("certificado_senha") or "",
    )
    if pfx_ok:
        st.success(f"Certificado A1: {pfx_msg}")
    else:
        st.warning(f"Certificado A1: {pfx_msg}")

    with st.form("form_config_fiscal"):
        st.markdown("#### Dados da Empresa Emitente")
        f1, f2, f3 = st.columns(3)
        razao = f1.text_input("RazÃ£o Social", value=str(cfg_fiscal.get("razao_social") or ""))
        fantasia = f2.text_input("Nome Fantasia", value=str(cfg_fiscal.get("nome_fantasia") or ""))
        cnpj_emp = f3.text_input("CNPJ", value=str(cfg_fiscal.get("cnpj") or ""))

        f4, f5, f6, f7, f8 = st.columns(5)
        ie_emp = f4.text_input("InscriÃ§Ã£o Estadual (IE)", value=str(cfg_fiscal.get("ie") or ""))
        uf_emp = f5.text_input("UF", value=str(cfg_fiscal.get("uf") or "RN")).upper().strip()
        cmun_emp = f6.text_input("CÃ³d. MunicÃ­pio IBGE", value=str(cfg_fiscal.get("codigo_mun") or "2408102"))
        mun_emp = f7.text_input("MunicÃ­pio", value=str(cfg_fiscal.get("municipio") or "Natal"))
        regime_emp = f8.selectbox(
            "Regime TributÃ¡rio",
            ["Simples Nacional", "Lucro Presumido", "Lucro Real"],
            index=["Simples Nacional", "Lucro Presumido", "Lucro Real"].index(cfg_fiscal.get("regime_tributario"))
            if cfg_fiscal.get("regime_tributario") in ["Simples Nacional", "Lucro Presumido", "Lucro Real"]
            else 0,
        )

        end_emp = st.text_input("EndereÃ§o Completo da Loja", value=str(cfg_fiscal.get("endereco") or ""))

        st.markdown("#### ParÃ¢metros Fiscais de VeÃ­culo Usado e NumeraÃ§Ã£o")
        p1, p2, p3, p4, p5 = st.columns(5)
        cfop_val = p1.text_input("CFOP PadrÃ£o", value=str(cfg_fiscal.get("cfop_padrao") or "5102"))
        ncm_val = p2.text_input("NCM VeÃ­culo", value=str(cfg_fiscal.get("ncm_padrao") or "87032310"))
        cst_val = p3.text_input("CSOSN / CST", value=str(cfg_fiscal.get("csosn_cst") or "102"))
        serie_val = p4.number_input("SÃ©rie NF-e", min_value=1, max_value=999, value=int(cfg_fiscal.get("serie_nfe") or 1))
        prox_num_val = p5.number_input("PrÃ³ximo NÃºmero", min_value=1, value=int(cfg_fiscal.get("proximo_numero") or 1))

        st.markdown("#### Certificado Digital A1 (.pfx), Ambiente e Endpoint SEFAZ")
        a1, a2, a3 = st.columns(3)
        amb_val = a1.selectbox(
            "Ambiente",
            ["Homologacao", "Producao"],
            index=0 if (cfg_fiscal.get("ambiente") or "Homologacao") == "Homologacao" else 1,
        )
        pfx_path_val = a2.text_input("Caminho do Certificado A1 (.pfx)", value=str(cfg_fiscal.get("certificado_pfx_path") or ""))
        pfx_senha_val = a3.text_input("Senha do Certificado", type="password", value=str(cfg_fiscal.get("certificado_senha") or ""))

        url_sefaz_val = st.text_input(
            "URL SOAP SEFAZ NFeAutorizacao4 (opcional â€” deixa vazio para usar padrÃ£o da UF)",
            value=str(cfg_fiscal.get("url_sefaz_custom") or ""),
        )

        if st.form_submit_button("ðŸ’¾ Salvar ConfiguraÃ§Ã£o Fiscal"):
            conn.execute(
                """
                UPDATE config_fiscal
                SET razao_social = ?, nome_fantasia = ?, cnpj = ?, ie = ?, uf = ?,
                    codigo_mun = ?, municipio = ?, endereco = ?, regime_tributario = ?,
                    cfop_padrao = ?, ncm_padrao = ?, csosn_cst = ?, serie_nfe = ?,
                    proximo_numero = ?, ambiente = ?, certificado_pfx_path = ?,
                    certificado_senha = ?, url_sefaz_custom = ?
                WHERE id = 1
                """,
                (
                    razao.strip(),
                    fantasia.strip(),
                    cnpj_emp.strip(),
                    ie_emp.strip(),
                    uf_emp,
                    cmun_emp.strip(),
                    mun_emp.strip(),
                    end_emp.strip(),
                    regime_emp,
                    cfop_val.strip(),
                    ncm_val.strip(),
                    cst_val.strip(),
                    int(serie_val),
                    int(prox_num_val),
                    amb_val,
                    pfx_path_val.strip(),
                    pfx_senha_val,
                    url_sefaz_val.strip(),
                ),
            )
            conn.commit()
            st.success("ConfiguraÃ§Ãµes fiscais salvas!")
            st.rerun()

    st.divider()
    st.markdown("### ðŸ§¾ Emitir / Transmitir NF-e de Venda Registrada")
    vendas_nfe = ler_df(
        """
        SELECT vd.id AS venda_id, vd.data_venda, vd.valor_venda_final, vd.forma_pagamento,
               v.id AS veiculo_id, v.marca, v.modelo, v.ano_fab_mod, v.cor, v.placa, v.chassi, v.renavam, v.km,
               c.id AS cliente_id, c.nome AS cliente_nome, c.cpf_cnpj AS cliente_cpf, c.telefone AS cliente_tel, c.endereco AS cliente_endereco
        FROM vendas vd
        JOIN veiculos v ON v.id = vd.veiculo_vendido_id
        JOIN clientes c ON c.id = vd.cliente_id
        ORDER BY vd.id DESC
        """,
        conn,
    )
    if vendas_nfe.empty:
        st.info("Nenhuma venda registrada ainda para emitir NF-e.")
    else:
        mapa_vnfe = {
            f"Venda #{r['venda_id']} â€” {r['placa']} ({r['marca']} {r['modelo']}) | Cliente: {r['cliente_nome']} | {formatar_brl(r['valor_venda_final'])}": r
            for _, r in vendas_nfe.iterrows()
        }
        escolha_vnfe = st.selectbox("Selecione a venda", list(mapa_vnfe.keys()))
        rv = mapa_vnfe[escolha_vnfe]
        if st.button("ðŸ§¾ Emitir / Transmitir NF-e (XML + DANFE PDF) para Esta Venda"):
            cfg_atual = buscar_config_fiscal(conn)
            pacote = {
                "veiculo_id": int(rv["veiculo_id"]),
                "cliente_id": int(rv["cliente_id"]),
                "cliente_nome": rv["cliente_nome"],
                "cliente_cpf": rv["cliente_cpf"],
                "cliente_endereco": rv["cliente_endereco"] or "Nao informado",
                "cliente_tel": rv["cliente_tel"],
                "marca": rv["marca"],
                "modelo": rv["modelo"],
                "ano": rv["ano_fab_mod"],
                "cor": rv["cor"],
                "placa": rv["placa"],
                "renavam": rv["renavam"] or "Nao informado",
                "chassi": rv["chassi"] or "Nao informado",
                "km": rv["km"],
                "valor_final": float(rv["valor_venda_final"]),
                "forma_pgto": rv["forma_pagamento"],
            }
            chave, protocolo, xml_path, pdf_danfe, resumo_ret = emitir_nota_para_venda(
                conn, cfg_atual, pacote, int(rv["venda_id"]), codigo_loja_atual
            )
            st.info(f"**NF-e:** `{chave}` | **Protocolo:** `{protocolo}` | {resumo_ret}")
            col_a1, col_a2 = st.columns(2)
            with open(pdf_danfe, "rb") as f_p:
                col_a1.download_button("ðŸ“„ Baixar DANFE (PDF)", f_p, file_name=os.path.basename(pdf_danfe), mime="application/pdf")
            with open(xml_path, "rb") as f_x:
                col_a2.download_button("ðŸ“¥ Baixar XML da NF-e", f_x, file_name=os.path.basename(xml_path), mime="application/xml")

    st.divider()
    st.markdown("### ðŸ“‹ HistÃ³rico de Notas Fiscais")
    df_notas = ler_df(
        "SELECT id, data_emissao, numero_nfe, serie, ambiente, cfop, ncm, valor_total, chave_acesso, protocolo, status, observacoes FROM notas_fiscais ORDER BY id DESC",
        conn,
    )
    if df_notas.empty:
        st.caption("Nenhuma nota fiscal emitida atÃ© o momento.")
    else:
        st.dataframe(
            df_notas[["id", "data_emissao", "numero_nfe", "serie", "ambiente", "cfop", "ncm", "valor_total", "chave_acesso", "protocolo", "status", "observacoes"]],
            use_container_width=True,
            hide_index=True,
        )

elif menu == "Lojas & Bancos":
    if not eh_admin:
        st.warning("Acesso restrito a Administradores.")
        st.stop()

    st.subheader("Criar Lojas, Bancos de Dados Separados e Nomes do Sistema")
    st.caption("Cada loja pode ter seu prÃ³prio nome de sistema, WhatsApp e banco de dados PostgreSQL (`db_url`) separado.")

    conn_m = conectar_mestre()
    todas_lojas = listar_lojas(apenas_ativas=False)

    with st.form("form_nova_loja", clear_on_submit=True):
        st.markdown("#### âž• Criar Nova Loja")
        nl1, nl2, nl3 = st.columns(3)
        nl_nome_sistema = nl1.text_input("Nome do Sistema da Loja (Ex: Auto Center Sul)")
        nl_codigo = nl2.text_input("CÃ³digo / Identificador (Ex: loja_sul)")
        nl_whats = nl3.text_input("WhatsApp da Loja (Ex: (84) 98803-3455)")

        nl4, nl5 = st.columns([3, 1])
        nl_db_url = nl4.text_input("URL do Banco de Dados Separado desta Loja (postgresql://... â€” opcional)")
        nl_ativa = nl5.selectbox("Status Inicial", ["Ativa", "Inativa"])

        nl_subtitulo = st.text_input("SubtÃ­tulo / Slogan exibido no topo do sistema (opcional)")

        if st.form_submit_button("Criar Loja e Inicializar Banco"):
            cod_final = sanitizar_codigo_loja(nl_codigo or nl_nome_sistema)
            nome_final = (nl_nome_sistema or "").strip()
            if not nome_final:
                st.warning("Informe o Nome do Sistema da Loja.")
            else:
                try:
                    conn_m.execute(
                        """
                        INSERT INTO lojas (codigo_loja, nome_sistema, subtitulo, whatsapp_contato, db_url, ativa)
                        VALUES (?, ?, ?, ?, ?, ?)
                        """,
                        (
                            cod_final,
                            nome_final,
                            (nl_subtitulo or "").strip(),
                            (nl_whats or "").strip(),
                            (nl_db_url or "").strip(),
                            1 if nl_ativa == "Ativa" else 0,
                        ),
                    )
                    conn_m.commit()
                    nova_loja_obj = {
                        "codigo_loja": cod_final,
                        "nome_sistema": nome_final,
                        "db_url": (nl_db_url or "").strip(),
                    }
                    criar_tabelas_loja(nova_loja_obj)
                    c_nova = conectar_loja(nova_loja_obj)
                    inicializar_tabelas_fiscais(c_nova, nova_loja_obj)
                    c_nova.close()
                    st.success(f"Loja '{nome_final}' ({cod_final}) criada e banco inicializado!")
                    st.rerun()
                except Exception as exc:
                    st.error(f"Erro ao criar loja (verifique se o cÃ³digo jÃ¡ existe ou se a URL do banco estÃ¡ vÃ¡lida): {exc}")

    st.divider()
    st.markdown("### ðŸ“‹ Lojas Cadastradas")
    if todas_lojas:
        df_lojas_view = pd.DataFrame([
            {
                "id": l["id"],
                "codigo_loja": l["codigo_loja"],
                "nome_sistema": l["nome_sistema"],
                "whatsapp": l["whatsapp_contato"],
                "banco_separado": "Sim (PostgreSQL)" if l["db_url"] else "Local / Isolado",
                "ativa": "Ativa" if l["ativa"] else "Inativa",
            }
            for l in todas_lojas
        ])
        st.dataframe(df_lojas_view, use_container_width=True, hide_index=True)

        st.markdown("### âœï¸ Editar Nome do Sistema, WhatsApp ou Banco da Loja")
        mapa_ed_loja = {f"#{l['id']} â€” {l['nome_sistema']} ({l['codigo_loja']})": l for l in todas_lojas}
        sel_ed_loja = st.selectbox("Selecione a loja para editar", list(mapa_ed_loja.keys()), key="sel_ed_loja")
        l_ed = mapa_ed_loja[sel_ed_loja]

        with st.form(f"form_editar_loja_{l_ed['id']}"):
            el1, el2, el3 = st.columns(3)
            el_nome = el1.text_input("Nome do Sistema", value=l_ed["nome_sistema"])
            el_whats = el2.text_input("WhatsApp da Loja", value=l_ed["whatsapp_contato"])
            el_ativa = el3.selectbox("SituaÃ§Ã£o", ["Ativa", "Inativa"], index=0 if l_ed["ativa"] else 1)

            el_sub = st.text_input("SubtÃ­tulo do Sistema", value=l_ed["subtitulo"])
            el_db = st.text_input("URL do Banco de Dados Separado (postgresql://...)", value=l_ed["db_url"])

            col_b1, col_b2 = st.columns(2)
            salvar_loja = col_b1.form_submit_button("ðŸ’¾ Salvar AlteraÃ§Ãµes da Loja")
            ativar_e_entrar = col_b2.form_submit_button("âš¡ Salvar e Abrir Esta Loja Agora")

            if salvar_loja or ativar_e_entrar:
                if not el_nome.strip():
                    st.warning("O Nome do Sistema nÃ£o pode ficar vazio.")
                else:
                    try:
                        conn_m.execute(
                            """
                            UPDATE lojas
                            SET nome_sistema = ?, subtitulo = ?, whatsapp_contato = ?, db_url = ?, ativa = ?
                            WHERE id = ?
                            """,
                            (
                                el_nome.strip(),
                                el_sub.strip(),
                                el_whats.strip(),
                                el_db.strip(),
                                1 if el_ativa == "Ativa" else 0,
                                int(l_ed["id"]),
                            ),
                        )
                        conn_m.commit()
                        loja_pos_edit = {
                            "id": int(l_ed["id"]),
                            "codigo_loja": l_ed["codigo_loja"],
                            "nome_sistema": el_nome.strip(),
                            "db_url": el_db.strip(),
                        }
                        criar_tabelas_loja(loja_pos_edit)
                        c_pos = conectar_loja(loja_pos_edit)
                        inicializar_tabelas_fiscais(c_pos, loja_pos_edit)
                        c_pos.close()
                        if ativar_e_entrar:
                            st.session_state["loja_ativa_id"] = int(l_ed["id"])
                        st.success(f"Loja '{el_nome.strip()}' atualizada com sucesso!")
                        st.rerun()
                    except Exception as exc:
                        st.error(f"Erro ao salvar loja: {exc}")

    conn_m.close()

elif menu == "UsuÃ¡rios & PermissÃµes":
    if not eh_admin:
        st.warning("Acesso restrito a Administradores.")
        st.stop()

    st.subheader("GestÃ£o de UsuÃ¡rios por Loja")
    conn_m = conectar_mestre()
    todas_lojas_u = listar_lojas(apenas_ativas=False)
    mapa_id_nome_loja = {int(l["id"]): f"{l['nome_sistema']} ({l['codigo_loja']})" for l in todas_lojas_u}
    opcoes_loja_u = {f"{l['nome_sistema']} ({l['codigo_loja']})": int(l["id"]) for l in todas_lojas_u}
    labels_loja_u = list(opcoes_loja_u.keys())

    with st.form("form_novo_usuario", clear_on_submit=True):
        u1, u2, u3, u4, u5 = st.columns(5)
        nome_u = u1.text_input("Nome Completo")
        login_u = u2.text_input("UsuÃ¡rio de Login").strip().lower()
        senha_u = u3.text_input("Senha Inicial", type="password")
        perfil_u = u4.selectbox("Perfil", ["vendedor", "admin"])
        loja_u_label = u5.selectbox("Loja Vinculada", labels_loja_u)

        if st.form_submit_button("Criar UsuÃ¡rio"):
            if nome_u.strip() and login_u and len(senha_u) >= 4:
                try:
                    conn_m.execute(
                        "INSERT INTO usuarios (nome, usuario, senha_hash, perfil, ativo, loja_id) VALUES (?, ?, ?, ?, 1, ?)",
                        (nome_u.strip(), login_u, hash_senha(senha_u), perfil_u, opcoes_loja_u[loja_u_label]),
                    )
                    conn_m.commit()
                    st.success(f"UsuÃ¡rio @{login_u} ({perfil_u}) criado com sucesso!")
                    st.rerun()
                except Exception as exc:
                    st.error(f"Erro ao criar usuÃ¡rio (verifique se o login jÃ¡ existe): {exc}")
            else:
                st.warning("Preencha nome, login e uma senha com pelo menos 4 caracteres.")

    df_usuarios = ler_df(
        "SELECT id, nome, usuario, perfil, ativo, loja_id FROM usuarios ORDER BY id ASC",
        conn_m,
    )

    if df_usuarios.empty:
        st.info("Nenhum usuÃ¡rio cadastrado.")
    else:
        df_usuarios["status_conta"] = df_usuarios["ativo"].map({1: "Ativo", 0: "Inativo"})
        df_usuarios["loja_nome"] = df_usuarios["loja_id"].map(
            lambda x: mapa_id_nome_loja.get(int(x), "PadrÃ£o") if pd.notna(x) else "PadrÃ£o"
        )
        st.dataframe(
            df_usuarios[["id", "nome", "usuario", "perfil", "loja_nome", "status_conta"]],
            use_container_width=True,
            hide_index=True,
        )

        opcoes_usuarios = {
            f"#{r['id']} â€” {r['nome']} (@{r['usuario']} | {r['perfil']} | {r['status_conta']})": r
            for _, r in df_usuarios.iterrows()
        }

        st.divider()
        st.markdown("### âœï¸ Editar UsuÃ¡rio")
        user_edit_label = st.selectbox(
            "Selecione o usuÃ¡rio para editar",
            list(opcoes_usuarios.keys()),
            key="sel_usuario_editar",
        )
        dados_u_edit = opcoes_usuarios[user_edit_label]
        u_edit_id = int(dados_u_edit["id"])

        perfis_lista = ["vendedor", "admin"]
        idx_perfil_u = perfis_lista.index(dados_u_edit["perfil"]) if dados_u_edit["perfil"] in perfis_lista else 0
        idx_ativo_u = 0 if int(dados_u_edit["ativo"]) == 1 else 1
        loja_id_u = int(dados_u_edit["loja_id"]) if pd.notna(dados_u_edit["loja_id"]) else todas_lojas_u[0]["id"]
        label_loja_u_atual = mapa_id_nome_loja.get(loja_id_u, labels_loja_u[0])
        idx_loja_u = labels_loja_u.index(label_loja_u_atual) if label_loja_u_atual in labels_loja_u else 0

        with st.form(f"form_editar_usuario_{u_edit_id}"):
            eu1, eu2, eu3 = st.columns(3)
            eu_nome = eu1.text_input("Nome Completo", value=str(dados_u_edit["nome"] or ""))
            eu_login = eu2.text_input("UsuÃ¡rio de Login", value=str(dados_u_edit["usuario"] or "")).strip().lower()
            eu_nova_senha = eu3.text_input("Nova Senha (deixe em branco para manter)", type="password")

            eu4, eu5, eu6 = st.columns(3)
            eu_perfil = eu4.selectbox("Perfil", perfis_lista, index=idx_perfil_u)
            eu_situacao = eu5.selectbox("SituaÃ§Ã£o", ["Ativo", "Inativo"], index=idx_ativo_u)
            eu_loja = eu6.selectbox("Loja Vinculada", labels_loja_u, index=idx_loja_u)

            if st.form_submit_button("ðŸ’¾ Salvar AlteraÃ§Ãµes do UsuÃ¡rio"):
                if not eu_nome.strip() or not eu_login:
                    st.warning("Nome e UsuÃ¡rio de Login sÃ£o obrigatÃ³rios.")
                elif eu_nova_senha and len(eu_nova_senha) < 4:
                    st.warning("A nova senha deve ter pelo menos 4 caracteres.")
                elif dados_u_edit["usuario"] == usuario_atual["usuario"] and eu_situacao == "Inativo":
                    st.error("VocÃª nÃ£o pode desativar o prÃ³prio usuÃ¡rio enquanto estÃ¡ logado.")
                elif dados_u_edit["usuario"] == usuario_atual["usuario"] and eu_perfil != "admin":
                    st.error("VocÃª nÃ£o pode remover seu prÃ³prio perfil de administrador enquanto estÃ¡ logado.")
                else:
                    ativo_int = 1 if eu_situacao == "Ativo" else 0
                    nova_loja_u_id = opcoes_loja_u[eu_loja]
                    try:
                        if eu_nova_senha:
                            conn_m.execute(
                                """
                                UPDATE usuarios
                                SET nome = ?, usuario = ?, senha_hash = ?, perfil = ?, ativo = ?, loja_id = ?
                                WHERE id = ?
                                """,
                                (eu_nome.strip(), eu_login, hash_senha(eu_nova_senha), eu_perfil, ativo_int, nova_loja_u_id, u_edit_id),
                            )
                        else:
                            conn_m.execute(
                                """
                                UPDATE usuarios
                                SET nome = ?, usuario = ?, perfil = ?, ativo = ?, loja_id = ?
                                WHERE id = ?
                                """,
                                (eu_nome.strip(), eu_login, eu_perfil, ativo_int, nova_loja_u_id, u_edit_id),
                            )
                        conn_m.commit()
                        if dados_u_edit["usuario"] == usuario_atual["usuario"]:
                            st.session_state["usuario_logado"]["nome"] = eu_nome.strip()
                            st.session_state["usuario_logado"]["usuario"] = eu_login
                            st.session_state["usuario_logado"]["loja_id"] = nova_loja_u_id
                            st.session_state["loja_ativa_id"] = nova_loja_u_id
                        st.success(f"UsuÃ¡rio @{eu_login} atualizado com sucesso!")
                        st.rerun()
                    except Exception as exc:
                        st.error(f"Erro ao atualizar usuÃ¡rio (verifique se o login jÃ¡ existe): {exc}")

        st.divider()
        st.markdown("### ðŸ—‘ï¸ Excluir UsuÃ¡rio")
        user_del_label = st.selectbox(
            "Selecione o usuÃ¡rio para excluir",
            list(opcoes_usuarios.keys()),
            key="sel_usuario_excluir",
        )
        dados_u_del = opcoes_usuarios[user_del_label]
        u_del_id = int(dados_u_del["id"])

        confirmar_u_del = st.checkbox(
            f"Confirmo a exclusÃ£o definitiva do usuÃ¡rio {dados_u_del['nome']} (@{dados_u_del['usuario']}).",
            key=f"chk_del_user_{u_del_id}",
        )

        if st.button("ðŸ—‘ï¸ Excluir UsuÃ¡rio Definitivamente", type="secondary", key=f"btn_del_user_{u_del_id}"):
            if not confirmar_u_del:
                st.warning("Marque a caixa de confirmaÃ§Ã£o antes de excluir.")
            elif dados_u_del["usuario"] == usuario_atual["usuario"]:
                st.error("VocÃª nÃ£o pode excluir o prÃ³prio usuÃ¡rio que estÃ¡ logado no momento.")
            else:
                total_admins_ativos = conn_m.execute(
                    "SELECT COUNT(*) FROM usuarios WHERE perfil = 'admin' AND ativo = 1"
                ).fetchone()[0]
                if dados_u_del["perfil"] == "admin" and int(dados_u_del["ativo"]) == 1 and total_admins_ativos <= 1:
                    st.error("NÃ£o Ã© possÃ­vel excluir o Ãºnico administrador ativo do sistema.")
                else:
                    conn_m.execute("DELETE FROM usuarios WHERE id = ?", (u_del_id,))
                    conn_m.commit()
                    st.success(f"UsuÃ¡rio @{dados_u_del['usuario']} excluÃ­do com sucesso!")
                    st.rerun()

    conn_m.close()