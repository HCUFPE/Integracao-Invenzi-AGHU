import requests
import json
from time import sleep
from helperfunctions import helper
from card import Card
from combolists import ComboList
import settings
from database import DataBase
from accesslevel import AccessLevel


class Colaborador:
    @staticmethod
    def getColaboradorByIdNumber(IdNumber):
        try:
            colaborador = requests.get(
                f"{settings.baseUrl}/cardholders?IdNumber={IdNumber}&ChType=3&includeTables=Cards",
                verify=False,
                timeout=30
            )
            colaborador.raise_for_status()
            return colaborador.json()
        except Exception as error:
            helper.printRed(f"Erro Ao Buscar Colaborador: {error}")
            return []

    @staticmethod
    def getAllUpdates(lastUpdated):
        sql = DataBase.readSQL("colaborador")
        sql = DataBase.formatedquery(sql, lastUpdated)
        colaboradores = DataBase.runQuery(sql)
        return colaboradores

    @staticmethod
    def getColaboradores(colaboradores):
        return [
            colaborador
            for colaborador in colaboradores
            if colaborador.get("CHType") == 3
        ]

    @staticmethod
    def updateColaboradores(colaboradores):
        for colaborador in colaboradores:
            invenziColaborador = Colaborador.getColaboradorByIdNumber(
                colaborador["IdNumber"]
            )
            if not invenziColaborador:
                newColaborador = Colaborador.createColaborador(colaborador)
                if newColaborador:
                    Colaborador.updateColaborador(newColaborador, colaborador)
            else:
                Colaborador.updateColaborador(invenziColaborador[0], colaborador)
            sleep(settings.api_delay)
        return colaboradores

    @staticmethod
    def updateColaborador(colaboradorInvenzi, colaboradorAGHU):
        helper.printOrange(
            f'Verificando Colaborador: {colaboradorInvenzi.get("FirstName", "")} - {colaboradorInvenzi.get("IdNumber")}'
        )
        if colaboradorInvenzi["Cards"]:
            if (
                colaboradorInvenzi["Cards"][0]["CardState"] != 0
                and colaboradorInvenzi["CHState"] == 0
            ):
                Card.activateCard(colaboradorInvenzi["Cards"][0])
        access = AccessLevel.addAccessLevel(
            colaboradorInvenzi["CHID"], "Acesso colaborador"
        )
        if not access:
            helper.printRed(
                f"Erro ao adicionar acesso ao colaborador: {colaboradorInvenzi['CHID']}"
            )

        campos_mapeados = {
            "IdNumber": colaboradorAGHU["IdNumber"],
            "FirstName": colaboradorAGHU["FirstName"],
            "AuxText02": colaboradorAGHU["AuxText02"],
            "AuxText03": colaboradorAGHU["AuxText03"],
            "AuxText04": colaboradorAGHU["AuxText04"],
            "AuxDte02": colaboradorAGHU["AuxDte02"],
            "AuxDte03": colaboradorAGHU["AuxDte03"],
            "CHState": colaboradorAGHU["CHState"],
            "AuxLst02": ComboList.getIndex(3, "AuxLst02", colaboradorAGHU["AuxLst02"]),
            "AuxLst01": ComboList.getIndex(3, "AuxLst01", colaboradorAGHU["AuxLst01"]),
            "AuxLst03": ComboList.getIndex(3, "AuxLst03", colaboradorAGHU["AuxLst03"]),
            "AuxLst04": ComboList.getIndex(3, "AuxLst04", colaboradorAGHU["AuxLst04"])
        }

        precisa_atualizar = False
        for chave, valor_novo in campos_mapeados.items():
            valor_atual = colaboradorInvenzi.get(chave)
            if str(valor_atual).replace('T', ' ') != str(valor_novo).replace('T', ' '):
                colaboradorInvenzi[chave] = valor_novo
                precisa_atualizar = True

        if not precisa_atualizar:
            helper.printGreen(f"Skip Colaborador: {colaboradorAGHU.get('FirstName', '')} - {colaboradorAGHU.get('IdNumber')} (Já sincronizado)")
            return True

        try:
            max_retries = 3
            for attempt in range(max_retries):
                try:
                    response = requests.put(
                        f"{settings.baseUrl}/cardholders",
                        data=json.dumps(colaboradorInvenzi, default=str),
                        headers={"Content-Type": "application/json"},
                        verify=False,
                        timeout=60
                    )
                    break
                except (requests.exceptions.ReadTimeout, requests.exceptions.ConnectTimeout) as e:
                    if attempt < max_retries - 1:
                        helper.printOrange(f"Timeout ao atualizar Colaborador: {colaboradorInvenzi.get('FirstName', '')} - {colaboradorInvenzi.get('IdNumber')}. Tentando novamente ({attempt + 1}/{max_retries})...")
                        sleep(2)
                    else:
                        raise e

            if response.status_code == 204:
                helper.printGreen(f"Atualizado Colaborador: {colaboradorInvenzi.get('FirstName', '')} - {colaboradorInvenzi.get('IdNumber')}")
                return True
            else:
                return False
        except Exception as error:
            helper.printRed(f"Erro ao atualizar Colaborador: {colaboradorInvenzi.get('FirstName', '')} - {colaboradorInvenzi.get('IdNumber')} | {error}")
            return False

    @staticmethod
    def createColaborador(colaborador):
        colaboradorData = {
            "ChType": 3,
            "IdNumber": colaborador["IdNumber"],
            "FirstName": colaborador["FirstName"],
            "AuxText02": colaborador["AuxText02"],
            "AuxText03": colaborador["AuxText03"],
            "AuxText04": colaborador["AuxText04"],
            "AuxDte02": colaborador["AuxDte02"],
            "AuxDte03": colaborador["AuxDte03"],
            "CHState": colaborador["CHState"],
            "AuxLst01": ComboList.getIndex(3, "AuxLst01", colaborador["AuxLst01"]),
            "AuxLst02": ComboList.getIndex(3, "AuxLst02", colaborador["AuxLst02"]),
            "AuxLst03": ComboList.getIndex(3, "AuxLst03", colaborador["AuxLst03"]),
            "AuxLst04": ComboList.getIndex(3, "AuxLst04", colaborador["AuxLst04"]),
        }
        helper.printOrange(
            f'Criando Colaborador: {colaborador.get("FirstName", "")} - {colaborador.get("IdNumber")}'
        )
        try:
            requestColaborador = requests.post(
                f"{settings.baseUrl}/cardholders",
                data=json.dumps(colaboradorData, default=str),
                headers={"Content-Type": "application/json"},
                verify=False,
                timeout=30
            )
            if requestColaborador.status_code == 201:
                helper.printGreen(f"Criado Colaborador: {colaborador.get('FirstName', '')} - {colaborador.get('IdNumber')}")
                return requestColaborador.json()
            else:
                helper.printRed(
                    f'Erro ao criar Colaborador: {colaborador.get("FirstName", "")} - {colaborador.get("IdNumber")}'
                )
                helper.printRed(requestColaborador.text)
                return None
        except requests.exceptions as error:
            helper.printRed(error)
            return None
        except Exception as error:
            helper.printRed(error)
            return None

    @staticmethod
    def deactivateUser(user):
        user["CHState"] = 1
        try:
            response = requests.put(
                f"{settings.baseUrl}/cardholders",
                data=json.dumps(user, default=str),
                headers={"Content-Type": "application/json"},
                verify=False,
                timeout=30
            )
            return True
        except requests.exceptions as error:
            helper.printRed(error)
            return False

    # Cartões (QR-codes) são ativados automaticamente ao ativar o usuário
    @staticmethod
    def activateUser(user):
        user["CHState"] = 0
        try:
            response = requests.put(
                f"{settings.baseUrl}/cardholders",
                data=json.dumps(user, default=str),
                headers={"Content-Type": "application/json"},
                verify=False,
                timeout=30
            )
            return True
        except requests.exceptions as error:
            helper.printRed(error)
            return False
