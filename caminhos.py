<<<<<<< HEAD
import os


def obter_pasta_dados() -> str:
    """Retorna uma pasta gravável do usuário no Windows sem exigir admin."""
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        base_dir = os.path.join(local_app_data, "RevendaPro")
    else:
        base_dir = os.path.join(os.path.expanduser("~"), "RevendaPro")

    os.makedirs(base_dir, exist_ok=True)
    return base_dir


def obter_pasta_fotos() -> str:
    pasta = os.path.join(obter_pasta_dados(), "fotos_veiculos")
    os.makedirs(pasta, exist_ok=True)
    return pasta


def obter_pasta_contratos() -> str:
    pasta = os.path.join(obter_pasta_dados(), "contratos_pdf")
    os.makedirs(pasta, exist_ok=True)
    return pasta


def obter_caminho_banco() -> str:
=======
import os


def obter_pasta_dados() -> str:
    """Retorna uma pasta gravável do usuário no Windows sem exigir admin."""
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        base_dir = os.path.join(local_app_data, "RevendaPro")
    else:
        base_dir = os.path.join(os.path.expanduser("~"), "RevendaPro")

    os.makedirs(base_dir, exist_ok=True)
    return base_dir


def obter_pasta_fotos() -> str:
    pasta = os.path.join(obter_pasta_dados(), "fotos_veiculos")
    os.makedirs(pasta, exist_ok=True)
    return pasta


def obter_pasta_contratos() -> str:
    pasta = os.path.join(obter_pasta_dados(), "contratos_pdf")
    os.makedirs(pasta, exist_ok=True)
    return pasta


def obter_caminho_banco() -> str:
>>>>>>> 8a5c3c8 (Sincroniza Revenda Pro multi-loja e nuvem)
    return os.path.join(obter_pasta_dados(), "revenda_usados.db")