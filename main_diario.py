#!/usr/bin/env python

# Import necessary modules
import json
import os
import settings
from sys import argv, exit
from combolists import ComboList
from accesslevel import AccessLevel
from dotenv import load_dotenv
import warnings
from colaborador import Colaborador
from estudante import Estudante
from paciente import Paciente
from acompanhante import Acompanhante
from helperfunctions import api_check, helper
from database import DataBase
from datetime import datetime
from sincronizar_datas import sincronizar as sincronizar_datas
from reconciliar_pacientes import reconcile

# Ignore warnings
warnings.filterwarnings("ignore")

# Load environment variables
load_dotenv()

# Initialize settings
settings.init()

DAILY_STATUS_PATH = os.path.join(os.path.dirname(__file__), "status_diario.json")


def initialize_dependencies():
  combofields = ComboList.getComboLists()
  if not combofields:
    helper.printRed("Falha ao carregar ComboFields. Encerrando")
    return False
  settings.combofields = combofields

  accesslevels = AccessLevel.getAccessLevels()
  if not accesslevels:
    helper.printRed("Falha ao carregar AccessLevels. Encerrando")
    return False
  settings.accesslevels = accesslevels
  return True


def daily_run_completed():
  try:
    with open(DAILY_STATUS_PATH, "r") as status_file:
      status = json.load(status_file)
    return status.get("date") == datetime.now().strftime("%Y-%m-%d")
  except (OSError, ValueError):
    return False


def save_daily_status(summary):
  status = {
    "date": datetime.now().strftime("%Y-%m-%d"),
    "completed_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    **summary,
  }
  temporary_path = f"{DAILY_STATUS_PATH}.tmp"
  with open(temporary_path, "w") as status_file:
    json.dump(status, status_file)
  os.replace(temporary_path, DAILY_STATUS_PATH)


def main():

  # Falhas nas rotinas de estudantes não devem impedir a ativação dos pacientes.
  try:
    sincronizar_datas()
  except Exception as error:
    helper.printRed(f"Erro ao sincronizar datas dos estudantes: {error}")

  try:
    Estudante.ativarCartoesEstudantes()
  except Exception as error:
    helper.printRed(f"Erro ao ativar cartões dos estudantes: {error}")

  # A reconciliação persiste as pendências e confirma cada visita na API.
  return reconcile()


if __name__ == "__main__":
    force = "--force" in argv
    if daily_run_completed() and not force:
      exit()

    if not api_check(settings.baseUrl):
      exit(1)

    if not initialize_dependencies():
      exit(1)

    currentDate = DataBase.getTime()
    summary = main()
    save_daily_status(summary)
    print(currentDate)
    exit()
