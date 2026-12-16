from datetime import datetime, timedelta
import settings
import json
import os
import sys
from requests import get


__all__ = ["api_check", "helper"]

class helper:
    @staticmethod
    def printRed(text):
        print(f"\033[31m{text}\033[0m")

    @staticmethod
    def printGreen(text):
        print(f"\033[32m{text}\033[0m")

    @staticmethod
    def printOrange(text):
        print(f"\033[33m{text}\033[0m")

    @staticmethod
    def formatDate():
        date = datetime.now() - timedelta(hours=3)
        return date.strftime("%y%m%d")

    @staticmethod
    def encrypt(number):
        return number ^ settings.salt

    @staticmethod
    def decrypt(number):
        return number ^ settings.salt

    @staticmethod
    def updateTime(updatedDate):
        with open(os.path.join(sys.path[0], "update.json"), "w") as update_file:
            data = {"lastUpdated": updatedDate}
            json.dump(data, update_file)

def api_check(api_url):
    """Verifica a API e mantém o estado online/offline em arquivo.

    A mensagem é emitida apenas quando o estado muda, evitando uma linha de
    erro idêntica a cada execução do cron.
    """

    status_path = os.path.join(sys.path[0], "status")
    try:
        with open(status_path, "r") as file:
            previous_status = file.read().strip()
    except OSError:
        previous_status = ""

    error_detail = ""
    try:
        result = get(
            f"{api_url}/cardholders?limit=1",
            verify=False,
            timeout=10,
        )
        online = result.ok
        if not online:
            body = " ".join(result.text.split())[:200]
            error_detail = f"HTTP {result.status_code}: {body}"
    except Exception as error:
        online = False
        error_detail = str(error)

    current_status = "online" if online else "offline"
    try:
        with open(status_path, "w") as file:
            file.write(current_status)
    except OSError as error:
        helper.printRed(f"Erro ao atualizar status da API: {error}")

    if current_status != previous_status:
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        if online:
            helper.printGreen(f"{timestamp} - API online novamente")
        else:
            helper.printRed(f"{timestamp} - API offline: {error_detail}")

    return online
