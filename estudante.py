from datetime import datetime, timedelta
import re
from time import sleep
import requests
import json
from helperfunctions import helper
from card import Card
from combolists import ComboList
import settings
from database import DataBase
from accesslevel import AccessLevel
from colaborador import Colaborador
from decorators import verificar_resposta

class Estudante:
    @staticmethod
    def getEstudanteByIdNumber(IdNumber):
        try:
            colaborador = requests.get(
                f"{settings.baseUrl}/cardholders?IdNumber={IdNumber}&ChType=8&includeTables=Cards",
                verify=False,
                timeout=30
            )
            colaborador.raise_for_status()

            return colaborador.json()
        except Exception as error:
            helper.printRed(f"Erro Ao Buscar Colaborador: {error}")
            return []

    @staticmethod
    def getEstudantes(colaboradores):
        return [
            colaborador for colaborador in (colaboradores) if colaborador["CHType"] == 8
        ]

    @staticmethod
    def updateEstudantes(estudantes):
        for estudante in estudantes:
            invenziEstudante = Estudante.getEstudanteByIdNumber(
                estudante.get("IdNumber")
            )
            if not invenziEstudante:
                newEstudante = Estudante.createEstudante(estudante)
                if newEstudante:
                    Estudante.updateEstudante(newEstudante, estudante)
            else:
                Estudante.updateEstudante(invenziEstudante[0], estudante)
            sleep(settings.api_delay)
        return estudantes

    @staticmethod
    def updateEstudante(estudanteInvenzi, estudanteAGHU):
        helper.printOrange(
            f'Verificando Estudante: {estudanteInvenzi.get("FirstName", "")} - {estudanteInvenzi.get("IdNumber")}'
        )
        if estudanteInvenzi["Cards"]:
            if (
                estudanteInvenzi["Cards"][0]["CardState"] != 0
                and estudanteInvenzi["CHState"] == 0
            ):
                Card.activateCard(estudanteInvenzi["Cards"][0])
        AccessLevel.addAccessLevel(estudanteInvenzi["CHID"], "Acesso estudante")
        if estudanteAGHU["AuxLst01"] == "RESIDENTE":
            AccessLevel.addAccessLevel(estudanteInvenzi["CHID"], "Acesso Refeitório")

        campos_mapeados = {
            "IdNumber": estudanteAGHU["IdNumber"],
            "FirstName": estudanteAGHU["FirstName"],
            "AuxText02": estudanteAGHU["AuxText02"],
            "AuxText04": estudanteAGHU["AuxText04"],
            "AuxDte02": estudanteAGHU["AuxDte02"],
            "AuxDte03": estudanteAGHU["AuxDte03"],
            "CHState": estudanteAGHU["CHState"],
            "AuxLst01": ComboList.getIndex(8, "AuxLst01", estudanteAGHU["AuxLst01"]),
            "AuxLst02": ComboList.getIndex(8, "AuxLst02", estudanteAGHU["AuxLst02"])
        }

        precisa_atualizar = False
        for chave, valor_novo in campos_mapeados.items():
            valor_atual = estudanteInvenzi.get(chave)
            if str(valor_atual).replace('T', ' ') != str(valor_novo).replace('T', ' '):
                estudanteInvenzi[chave] = valor_novo
                precisa_atualizar = True

        if not precisa_atualizar:
            helper.printGreen(f"Skip Estudante: {estudanteAGHU.get('FirstName', '')} - {estudanteAGHU.get('IdNumber')} (Já sincronizado)")
            return True

        try:
            max_retries = 3
            for attempt in range(max_retries):
                try:
                    response = requests.put(
                        f"{settings.baseUrl}/cardholders",
                        data=json.dumps(estudanteInvenzi, default=str),
                        headers={"Content-Type": "application/json"},
                        verify=False,
                        timeout=60
                    )
                    break
                except (requests.exceptions.ReadTimeout, requests.exceptions.ConnectTimeout) as e:
                    if attempt < max_retries - 1:
                        helper.printOrange(f"Timeout ao atualizar Estudante: {estudanteInvenzi.get('FirstName', '')} - {estudanteInvenzi.get('IdNumber')}. Tentando novamente ({attempt + 1}/{max_retries})...")
                        sleep(2)
                    else:
                        raise e

            if response.status_code == 204:
                helper.printGreen(f"Atualizado Estudante: {estudanteInvenzi.get('FirstName', '')} - {estudanteInvenzi.get('IdNumber')}")
                return True
            else:
                return False
        except Exception as error:
            helper.printRed(f"Erro ao atualizar Estudante: {estudanteInvenzi.get('FirstName', '')} - {estudanteInvenzi.get('IdNumber')} | {error}")
            return False

    @staticmethod
    def createEstudante(estudante):
        estudanteData = {
            "ChType": 8,
            "IdNumber": estudante["IdNumber"],
            "FirstName": estudante["FirstName"],
            "AuxText02": estudante["AuxText02"],
            "AuxText04": estudante["AuxText04"],
            "AuxDte02": estudante["AuxDte02"],
            "AuxDte03": estudante["AuxDte03"],
            # "AuxDte10": estudante["AuxDte10"],
            "CHState": estudante["CHState"],
            "AuxLst01": ComboList.getIndex(8, "AuxLst01", estudante["AuxLst01"]),
            "AuxLst02": ComboList.getIndex(8, "AuxLst02", estudante["AuxLst02"]),
        }
        helper.printOrange(
            f'Criando Estudante: {estudante.get("FirstName", "")} - {estudante.get("IdNumber")}'
        )
        try:
            requestEstudante = requests.post(
                f"{settings.baseUrl}/cardholders",
                data=json.dumps(estudanteData, default=str),
                headers={"Content-Type": "application/json"},
                verify=False,
                timeout=30
            )
            if requestEstudante.status_code == 201:
                helper.printGreen(f"Criado Estudante: {estudante.get('FirstName', '')} - {estudante.get('IdNumber')}")
                return requestEstudante.json()
            else:
                helper.printRed(
                    f'Erro ao criar Estudante: {estudante.get("FirstName", "")} - {estudante.get("IdNumber")}'
                )
                helper.printRed(requestEstudante.text)
                return None
        except requests.exceptions.RequestException as error:
            helper.printRed(error)
            return None
    @staticmethod
    def activateEstudante(user):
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
        except requests.exceptions.RequestException as error:
            helper.printRed(error)
            return False
        
    @staticmethod
    def ativarCartoesEstudantes():
        estudantes = requests.get(
            f"{settings.baseUrl}/cardholders/searchGeneric?filter.cHType=8&filter.cHState=0&limit=10000&includeTables=Cards",
            verify=False,
            timeout=30
        )

        estudantes = estudantes.json()
        # estudantes =  estudantes where estudante[LastModifDateTime] < datetime.now() - timedelta(days=5)
        estudantes = [estudante for estudante in estudantes if datetime.fromisoformat(estudante["LastModifDateTime"]) > datetime.now() - timedelta(days=5)]

        for estudante in estudantes:
            
            AccessLevel.addAccessLevel(estudante["CHID"], "Acesso Estudante")
            if estudante["Cards"]:
                if estudante["Cards"][0]["CardState"] != 0:
                    helper.printOrange(
                        f'Ativando Cartão: {estudante["FirstName"]} - {estudante["IdNumber"]}'
                    )
                    Card.activateCard(estudante["Cards"][0])
            sleep(settings.api_delay)
