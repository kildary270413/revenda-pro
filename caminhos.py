from pathlib import Path
import os

def obter_pasta_fotos(loja_id=None):
    base = Path(os.environ.get("REVENDA_FOTOS_DIR", "/tmp/revenda_pro_fotos"))
    pasta = base / (f"loja_{loja_id}" if loja_id is not None else "padrao")
    pasta.mkdir(parents=True, exist_ok=True)
    return str(pasta)
