import json
import os

import requests
from helperfunctions import helper
import settings


class ComboList:
    CACHE_PATH = os.path.join(os.path.dirname(__file__), "temp", "chComboFields.json")

    @staticmethod
    def getComboLists():
        """Obtém ComboFields da API, usando o último cache válido como fallback."""

        url = f"{settings.baseUrl}/chComboFields"
        try:
            response = requests.get(url, verify=False, timeout=30)
            if response.ok:
                combo_fields = response.json()
                if combo_fields:
                    ComboList._saveCache(combo_fields)
                    return combo_fields
                helper.printRed("A API retornou uma lista de ComboFields vazia")
            else:
                body = " ".join(response.text.split())[:200]
                helper.printRed(
                    f"Erro ao carregar ComboFields (HTTP {response.status_code}): {body}"
                )
        except (requests.RequestException, ValueError) as error:
            helper.printRed(f"Erro ao carregar ComboFields: {error}")

        cached_combo_fields = ComboList._loadCache()
        if cached_combo_fields:
            helper.printOrange("Usando o cache local de ComboFields")
        return cached_combo_fields

    @staticmethod
    def _saveCache(combo_fields):
        try:
            os.makedirs(os.path.dirname(ComboList.CACHE_PATH), exist_ok=True)
            temporary_path = f"{ComboList.CACHE_PATH}.tmp"
            with open(temporary_path, "w") as cache_file:
                json.dump(combo_fields, cache_file)
            os.replace(temporary_path, ComboList.CACHE_PATH)
        except OSError as error:
            helper.printRed(f"Erro ao salvar cache de ComboFields: {error}")

    @staticmethod
    def _loadCache():
        try:
            with open(ComboList.CACHE_PATH, "r") as cache_file:
                combo_fields = json.load(cache_file)
            return combo_fields if isinstance(combo_fields, list) else None
        except (OSError, ValueError):
            return None

    @staticmethod
    def getIndex(CHType: int, comboList: str, text: str):
        comboItem = [
            item
            for item in settings.combofields
            if ComboList._is_match(item, CHType, comboList, text)
        ]
        return comboItem[0]["ComboIndex"] if comboItem else None

    @staticmethod
    def _is_match(item, CHType, comboList, text) -> bool:
        fieldID = item["FieldID"].split("_")[1]
        # fieldValue = item["strLanguage2"].upper()
        fieldValue = item["strLanguage2"]
        return (
            CHType == item["CHType"] and comboList == fieldID and fieldValue == text
        )  # return
