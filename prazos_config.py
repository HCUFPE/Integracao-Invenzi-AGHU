import json
import os

CONFIG_PATH = os.path.join(os.path.dirname(__file__), "config_prazos.json")

DEFAULT_CONFIG = {
    "ACOMPANHANTE": {
        "dias_inatividade": 3,
        "ativo_para_liberacao": True,
        "descricao": "Acompanhantes com trânsito nulo ou anterior ao prazo"
    },
    "COLABORADOR": {
        "dias_inatividade": 60,
        "ativo_para_liberacao": True,
        "descricao": "Colaboradores com trânsito nulo ou anterior ao prazo"
    },
    "ESTUDANTE": {
        "dias_inatividade": 180,
        "ativo_para_liberacao": True,
        "descricao": "Estudantes com trânsito nulo ou anterior ao prazo"
    },
    "VISITANTE": {
        "dias_inatividade": 365,
        "ativo_para_liberacao": True,
        "descricao": "Visitantes com trânsito nulo ou anterior ao prazo"
    },
    "DOCENTE": {
        "dias_inatividade": 180,
        "ativo_para_liberacao": False,
        "descricao": "Docentes (geralmente não elegíveis para inativação automática)"
    },
    "PACIENTE": {
        "dias_inatividade": 30,
        "ativo_para_liberacao": False,
        "descricao": "Pacientes (geralmente não elegíveis para inativação automática)"
    },
    "DESCONHECIDO": {
        "dias_inatividade": 365,
        "ativo_para_liberacao": False,
        "descricao": "Cadastros não classificados"
    }
}


def carregar_config_prazos() -> dict:
    """
    Carrega as configurações de prazos de inatividade do arquivo JSON.
    Se o arquivo não existir, recria com os valores padrão.
    """
    if not os.path.exists(CONFIG_PATH):
        salvar_config_prazos(DEFAULT_CONFIG)
        return DEFAULT_CONFIG.copy()
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            config = json.load(f)
            # Garante que todas as chaves padrão existam
            for k, v in DEFAULT_CONFIG.items():
                if k not in config:
                    config[k] = v
            return config
    except Exception as e:
        print(f"Erro ao carregar {CONFIG_PATH}, usando padrão: {e}")
        return DEFAULT_CONFIG.copy()


def salvar_config_prazos(nova_config: dict) -> bool:
    """
    Salva as configurações de prazos de inatividade no arquivo JSON.
    """
    try:
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(nova_config, f, indent=2, ensure_ascii=False)
        return True
    except Exception as e:
        print(f"Erro ao salvar {CONFIG_PATH}: {e}")
        return False
