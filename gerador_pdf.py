<<<<<<< HEAD
import os
from datetime import date
from fpdf import FPDF
from caminhos import obter_pasta_contratos


def gerar_contrato_venda(dados_venda):
    pdf = FPDF()
    pdf.add_page()
    pdf.set_auto_page_break(auto=True, margin=15)

    pdf.set_font("Arial", "B", 14)
    pdf.cell(0, 10, "CONTRATO DE COMPRA E VENDA DE VEICULO USADO", ln=True, align="C")
    pdf.ln(5)

    pdf.set_font("Arial", "", 10)
    texto_intro = (
        f"Pelo presente instrumento particular, de um lado a REVENDA DE VEICULOS (VENDEDORA), e de outro lado "
        f"{dados_venda['cliente_nome']}, inscrito no CPF/CNPJ sob n. {dados_venda['cliente_cpf']}, residente em "
        f"{dados_venda['cliente_endereco']}, telefone {dados_venda['cliente_tel']} (COMPRADOR), tem entre si justo e contratado o seguinte:"
    )
    pdf.multi_cell(0, 6, texto_intro.encode("latin-1", "replace").decode("latin-1"))
    pdf.ln(4)

    pdf.set_font("Arial", "B", 11)
    pdf.cell(0, 8, "1. DO OBJETO DA VENDA", ln=True)
    pdf.set_font("Arial", "", 10)
    texto_carro = (
        f"Veiculo: {dados_venda['marca']} {dados_venda['modelo']} | Ano: {dados_venda['ano']} | "
        f"Cor: {dados_venda['cor']} | Placa: {dados_venda['placa']} | Renavam: {dados_venda['renavam']} | "
        f"Chassi: {dados_venda['chassi']} | KM atual: {dados_venda['km']} km."
    )
    pdf.multi_cell(0, 6, texto_carro.encode("latin-1", "replace").decode("latin-1"))
    pdf.ln(4)

    pdf.set_font("Arial", "B", 11)
    pdf.cell(0, 8, "2. DO PRECO E FORMA DE PAGAMENTO", ln=True)
    pdf.set_font("Arial", "", 10)
    texto_pgto = (
        f"O valor total ajustado e de R$ {dados_venda['valor_final']:,.2f}, pago mediante: {dados_venda['forma_pgto']}."
    )
    if dados_venda.get("troca_placa"):
        texto_pgto += (
            f" Foi dado como parte de pagamento o veiculo placa {dados_venda['troca_placa']} "
            f"avaliado em R$ {dados_venda['valor_troca']:,.2f}."
        )
    pdf.multi_cell(0, 6, texto_pgto.encode("latin-1", "replace").decode("latin-1"))
    pdf.ln(4)

    pdf.set_font("Arial", "B", 11)
    pdf.cell(0, 8, "3. DA GARANTIA E RESPONSABILIDADE SOBRE MULTAS", ln=True)
    pdf.set_font("Arial", "", 10)
    texto_garantia = (
        "3.1. A VENDEDORA responsabiliza-se por eventuais debitos, impostos ou infracoes de transito ocorridas ate a data e hora da entrega do veiculo.\n"
        "3.2. A partir da assinatura deste termo, o COMPRADOR assume total responsabilidade civil e criminal pelo veiculo, obrigando-se a transferir a propriedade junto ao DETRAN no prazo legal de 30 dias.\n"
        "3.3. Conforme Codigo de Defesa do Consumidor, o veiculo possui garantia legal de 90 (noventa) dias estritamente para itens internos de MOTOR E CAMBIO, nao cobrindo pecas de desgaste natural (pastilhas, embreagem, pneus, bateria, correias) ou mau uso."
    )
    pdf.multi_cell(0, 6, texto_garantia.encode("latin-1", "replace").decode("latin-1"))
    pdf.ln(12)

    data_hoje = date.today().strftime("%d/%m/%Y")
    pdf.cell(0, 8, f"Data: {data_hoje}", ln=True, align="R")
    pdf.ln(15)
    pdf.cell(90, 6, "_________________________________________", align="C")
    pdf.cell(10, 6, "")
    pdf.cell(90, 6, "_________________________________________", ln=True, align="C")
    pdf.cell(90, 6, "VENDEDORA (Loja)", align="C")
    pdf.cell(10, 6, "")
    pdf.cell(90, 6, "COMPRADOR", ln=True, align="C")

    pasta_pdf = obter_pasta_contratos()
    nome_arquivo = f"Contrato_{dados_venda['placa']}_{date.today()}.pdf"
    caminho_completo = os.path.join(pasta_pdf, nome_arquivo)
    pdf.output(caminho_completo)
=======
import os
from datetime import date
from fpdf import FPDF
from caminhos import obter_pasta_contratos


def gerar_contrato_venda(dados_venda):
    pdf = FPDF()
    pdf.add_page()
    pdf.set_auto_page_break(auto=True, margin=15)

    pdf.set_font("Arial", "B", 14)
    pdf.cell(0, 10, "CONTRATO DE COMPRA E VENDA DE VEICULO USADO", ln=True, align="C")
    pdf.ln(5)

    pdf.set_font("Arial", "", 10)
    texto_intro = (
        f"Pelo presente instrumento particular, de um lado a REVENDA DE VEICULOS (VENDEDORA), e de outro lado "
        f"{dados_venda['cliente_nome']}, inscrito no CPF/CNPJ sob n. {dados_venda['cliente_cpf']}, residente em "
        f"{dados_venda['cliente_endereco']}, telefone {dados_venda['cliente_tel']} (COMPRADOR), tem entre si justo e contratado o seguinte:"
    )
    pdf.multi_cell(0, 6, texto_intro.encode("latin-1", "replace").decode("latin-1"))
    pdf.ln(4)

    pdf.set_font("Arial", "B", 11)
    pdf.cell(0, 8, "1. DO OBJETO DA VENDA", ln=True)
    pdf.set_font("Arial", "", 10)
    texto_carro = (
        f"Veiculo: {dados_venda['marca']} {dados_venda['modelo']} | Ano: {dados_venda['ano']} | "
        f"Cor: {dados_venda['cor']} | Placa: {dados_venda['placa']} | Renavam: {dados_venda['renavam']} | "
        f"Chassi: {dados_venda['chassi']} | KM atual: {dados_venda['km']} km."
    )
    pdf.multi_cell(0, 6, texto_carro.encode("latin-1", "replace").decode("latin-1"))
    pdf.ln(4)

    pdf.set_font("Arial", "B", 11)
    pdf.cell(0, 8, "2. DO PRECO E FORMA DE PAGAMENTO", ln=True)
    pdf.set_font("Arial", "", 10)
    texto_pgto = (
        f"O valor total ajustado e de R$ {dados_venda['valor_final']:,.2f}, pago mediante: {dados_venda['forma_pgto']}."
    )
    if dados_venda.get("troca_placa"):
        texto_pgto += (
            f" Foi dado como parte de pagamento o veiculo placa {dados_venda['troca_placa']} "
            f"avaliado em R$ {dados_venda['valor_troca']:,.2f}."
        )
    pdf.multi_cell(0, 6, texto_pgto.encode("latin-1", "replace").decode("latin-1"))
    pdf.ln(4)

    pdf.set_font("Arial", "B", 11)
    pdf.cell(0, 8, "3. DA GARANTIA E RESPONSABILIDADE SOBRE MULTAS", ln=True)
    pdf.set_font("Arial", "", 10)
    texto_garantia = (
        "3.1. A VENDEDORA responsabiliza-se por eventuais debitos, impostos ou infracoes de transito ocorridas ate a data e hora da entrega do veiculo.\n"
        "3.2. A partir da assinatura deste termo, o COMPRADOR assume total responsabilidade civil e criminal pelo veiculo, obrigando-se a transferir a propriedade junto ao DETRAN no prazo legal de 30 dias.\n"
        "3.3. Conforme Codigo de Defesa do Consumidor, o veiculo possui garantia legal de 90 (noventa) dias estritamente para itens internos de MOTOR E CAMBIO, nao cobrindo pecas de desgaste natural (pastilhas, embreagem, pneus, bateria, correias) ou mau uso."
    )
    pdf.multi_cell(0, 6, texto_garantia.encode("latin-1", "replace").decode("latin-1"))
    pdf.ln(12)

    data_hoje = date.today().strftime("%d/%m/%Y")
    pdf.cell(0, 8, f"Data: {data_hoje}", ln=True, align="R")
    pdf.ln(15)
    pdf.cell(90, 6, "_________________________________________", align="C")
    pdf.cell(10, 6, "")
    pdf.cell(90, 6, "_________________________________________", ln=True, align="C")
    pdf.cell(90, 6, "VENDEDORA (Loja)", align="C")
    pdf.cell(10, 6, "")
    pdf.cell(90, 6, "COMPRADOR", ln=True, align="C")

    pasta_pdf = obter_pasta_contratos()
    nome_arquivo = f"Contrato_{dados_venda['placa']}_{date.today()}.pdf"
    caminho_completo = os.path.join(pasta_pdf, nome_arquivo)
    pdf.output(caminho_completo)
>>>>>>> 8a5c3c8 (Sincroniza Revenda Pro multi-loja e nuvem)
    return caminho_completo