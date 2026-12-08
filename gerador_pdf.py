from datetime import datetime
from io import BytesIO

try:
    from fpdf import FPDF
    HAS_FPDF = True
except Exception:
    FPDF = None
    HAS_FPDF = False


def _limpar_texto(texto: str) -> str:
    if texto is None:
        return ""
    return str(texto).encode("latin-1", "replace").decode("latin-1")


def gerar_contrato_venda(dados=None, *args, **kwargs) -> bytes:
    """Gera um contrato de compra e venda de veiculo em PDF (bytes)."""
    linhas = [
        "CONTRATO DE COMPRA E VENDA DE VEICULO",
        f"Emitido em: {datetime.now().strftime('%d/%m/%Y %H:%M')}",
        "-" * 68,
    ]

    if isinstance(dados, dict):
        for chave, valor in dados.items():
            linhas.append(f"{_limpar_texto(chave)}: {_limpar_texto(valor)}")
    elif dados is not None:
        linhas.append(_limpar_texto(dados))

    for k, v in kwargs.items():
        if v is not None:
            linhas.append(f"{_limpar_texto(k)}: {_limpar_texto(v)}")

    linhas.extend([
        "-" * 68,
        "CLAUSULAS GERAIS:",
        "1. O vendedor declara que o veiculo descrito esta livre de onus ou restricoes",
        "   conforme documentacao apresentada na data desta negociacao.",
        "2. O comprador assume a responsabilidade pela transferencia do veiculo junto",
        "   ao orgao de transito competente e eventuais despesas posteriores.",
        "",
        "",
        "____________________________________        ____________________________________",
        "         VENDEDOR / LOJA                               COMPRADOR",
    ])

    if HAS_FPDF and FPDF is not None:
        pdf = FPDF()
        pdf.set_auto_page_break(auto=True, margin=15)
        pdf.add_page()
        pdf.set_font("Arial", "B", 14)
        pdf.cell(0, 10, txt=_limpar_texto(linhas[0]), ln=True, align="C")
        pdf.set_font("Arial", size=10)
        pdf.cell(0, 7, txt=_limpar_texto(linhas[1]), ln=True, align="C")
        pdf.ln(3)

        for linha in linhas[2:]:
            if linha.startswith("CLAUSULAS"):
                pdf.ln(3)
                pdf.set_font("Arial", "B", 11)
                pdf.cell(0, 8, txt=_limpar_texto(linha), ln=True)
                pdf.set_font("Arial", size=10)
            else:
                pdf.cell(0, 6, txt=_limpar_texto(linha), ln=True)

        saida = pdf.output(dest="S")
        if isinstance(saida, str):
            return saida.encode("latin-1", "replace")
        return bytes(saida)

    buf = BytesIO()
    buf.write(("\n".join(linhas) + "\n").encode("utf-8", "replace"))
    return buf.getvalue()


def gerar_pdf_contrato(dados=None, *args, **kwargs) -> bytes:
    return gerar_contrato_venda(dados=dados, *args, **kwargs)