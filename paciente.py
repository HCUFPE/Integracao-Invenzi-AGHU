import time
import requests
import json
from accesslevel import AccessLevel
from helperfunctions import helper
from datetime import datetime, timedelta
from card import Card
from combolists import ComboList
import settings
from database import DataBase
from decorators import verificar_resposta

class Paciente:
    """
    Classe responsável por lidar com pacientes no sistema Invenzi.
    """

    @verificar_resposta
    @staticmethod
    def getPacienteByIdNumber(IdNumber):
        """
        Obtém um paciente pelo número de identificação.

        Args:
            IdNumber (int): O número de identificação do paciente.

        Returns:
            dict: O paciente, ou None se não for encontrado.
        """

        try:
            pacienteRequest = requests.get(
                f"{settings.baseUrl}/cardholders?IdNumber={IdNumber}&ChType=2&includeTables=Cards",
                verify=False,
                timeout=30
            )
            if not pacienteRequest.ok:
                helper.printRed(
                    f"Erro ao encontrar o paciente: {IdNumber}\n{pacienteRequest.text}"
                )
                return None
            return pacienteRequest.json()
        except Exception as error:
            helper.printRed(f"Erro ao encontrar o paciente: {IdNumber}\n{error}")
            return None

    @staticmethod
    def getPacientes(lastUpdated):
        """
        Obtém os pacientes desde a última atualização.

        Args:
            lastUpdated (str): A data da última atualização.

        Returns:
            list: Os pacientes.
        """

        sql = DataBase.readSQL("paciente")
        sql = str.format(sql, lastUpdated, lastUpdated)
        pacientes = DataBase.runQuery(sql)
        return pacientes

    @staticmethod
    def getPacienteAGHUByIdNumber(idNumber):
        """Obtém no AGHU os dados necessários para importar um prontuário."""

        try:
            idNumber = int(idNumber)
        except (TypeError, ValueError):
            return None

        sql = DataBase.readSQL("paciente_por_prontuario").format(idNumber)
        pacientes = DataBase.runQuery(sql)
        return pacientes[0] if pacientes else None

    @staticmethod
    def updatePacientes(pacientes):
        """
        Atualiza os pacientes no sistema Invenzi.

        Args:
            pacientes (list): A lista de pacientes.
        """

        for paciente in pacientes:
            if not paciente.get("IdNumber"):
                helper.printRed(
                    f"Paciente ignorado por não possuir prontuário: "
                    f"{paciente.get('FirstName', '')}"
                )
                continue

            pacienteInvenzi = Paciente.getPacienteByIdNumber(paciente["IdNumber"])
            if not pacienteInvenzi:
                newPaciente = Paciente.createPaciente(paciente)
                if newPaciente:
                    Paciente.updatePaciente(newPaciente, paciente)
                    time.sleep(settings.api_delay)
            else:
                Paciente.updatePaciente(pacienteInvenzi[0], paciente)
                time.sleep(settings.api_delay)

    @staticmethod
    def updatePaciente(pacienteInvenzi, pacienteAGHU):
        """
        Atualiza um paciente no sistema Invenzi.

        Args:
            pacienteInvenzi (dict): O paciente no sistema Invenzi.
            pacienteAGHU (dict): O paciente no sistema AGHU.
        """

        if not pacienteAGHU.get("IdNumber"):
            helper.printRed(
                f"Paciente ignorado por não possuir prontuário: "
                f"{pacienteAGHU.get('FirstName', '')}"
            )
            return False

        helper.printOrange(f"Verificando Paciente: {pacienteInvenzi.get('FirstName', '')} - {pacienteInvenzi.get('IdNumber')}")

        novo_aux_lst_05 = ComboList.getIndex(
            2, "AuxLst05", pacienteAGHU["AuxLst05"]
        )

        campos_mapeados = {
            "IdNumber": pacienteAGHU["IdNumber"],
            "FirstName": pacienteAGHU["FirstName"],
            "AuxText02": pacienteAGHU["AuxText02"],
            "AuxText04": pacienteAGHU["AuxText04"],
            "AuxText06": pacienteAGHU["AuxText06"],
            "AuxLst05": novo_aux_lst_05
        }

        precisa_atualizar = False
        for chave, valor_novo in campos_mapeados.items():
            valor_atual = pacienteInvenzi.get(chave)
            if str(valor_atual).replace('T', ' ') != str(valor_novo).replace('T', ' '):
                pacienteInvenzi[chave] = valor_novo
                precisa_atualizar = True

        AccessLevel.addAccessLevel(pacienteInvenzi["CHID"], "Acesso paciente")

        if not precisa_atualizar:
            helper.printGreen(f"Skip Paciente: {pacienteAGHU.get('FirstName', '')} - {pacienteAGHU.get('IdNumber')} (Já sincronizado)")
            return

        max_retries = 3
        for attempt in range(max_retries):
            try:
                requestPaciente = requests.put(
                    f"{settings.baseUrl}/cardholders",
                    data=json.dumps(pacienteInvenzi),
                    headers={"Content-Type": "application/json"},
                    verify=False,
                    timeout=60
                )
                break
            except (requests.exceptions.ReadTimeout, requests.exceptions.ConnectTimeout) as e:
                if attempt < max_retries - 1:
                    helper.printOrange(f"Timeout ao atualizar Paciente: {pacienteInvenzi.get('FirstName', '')} - {pacienteInvenzi.get('IdNumber')}. Tentando novamente ({attempt + 1}/{max_retries})...")
                    time.sleep(2)
                else:
                    helper.printRed(f"Erro de timeout persistente ao atualizar Paciente: {pacienteInvenzi.get('FirstName', '')} - {pacienteInvenzi.get('IdNumber')}: {e}")
                    return
            except requests.exceptions.RequestException as e:
                helper.printRed(f"Erro na requisição ao atualizar Paciente: {pacienteInvenzi.get('FirstName', '')} - {pacienteInvenzi.get('IdNumber')}: {e}")
                return

        if not requestPaciente.ok:
            helper.printRed(
                f"Erro ao atualizar Paciente: {pacienteInvenzi.get('FirstName', '')} - {pacienteInvenzi.get('IdNumber')}\n{requestPaciente.text}"
            )
        else:
            helper.printGreen(f"Atualizado Paciente: {pacienteInvenzi.get('FirstName', '')} - {pacienteInvenzi.get('IdNumber')}")

    @staticmethod
    def createPaciente(paciente):
        """
        Cria um paciente no sistema Invenzi.

        Args:
            paciente (dict): O paciente.

        Returns:
            dict: O paciente criado, ou None se não foi possível criar.
        """

        if not paciente.get("IdNumber"):
            helper.printRed(
                f"Paciente não criado por não possuir prontuário: "
                f"{paciente.get('FirstName', '')}"
            )
            return None

        helper.printOrange(f"Criando Paciente: {paciente.get('FirstName', '')} - {paciente.get('IdNumber')}")
        pacienteData = {
            "CHType": 2,
            "CHState": 1,
            "FirstName": paciente["FirstName"],
            "AuxText02": paciente["AuxText02"],
            "AuxText04": paciente["AuxText04"],
            "AuxDte02": paciente["AuxDte02"],
            "IdNumber": paciente["IdNumber"],
            "AuxLst05": ComboList.getIndex(2, "AuxLst05", paciente["AuxLst05"]),
        }
        requestPaciente = requests.post(
            f"{settings.baseUrl}/cardholders",
            data=json.dumps(pacienteData, default=str),
            headers={"Content-Type": "application/json"},
            verify=False,
            timeout=30
        )

        if not requestPaciente.ok:
            helper.printRed(
                f"Erro ao criar Paciente: {paciente.get('FirstName', '')} - {paciente.get('IdNumber')}\n{requestPaciente.text}"
            )
            helper.printRed(requestPaciente.text)
            return None
        else:
            helper.printGreen(f"Criado Paciente: {paciente.get('FirstName', '')} - {paciente.get('IdNumber')}")
            return requestPaciente.json()

    @staticmethod
    def getLiberacoes(lastUpdated):
        """
        Obtém as liberações de pacientes desde a última atualização.

        Args:
            lastUpdated (str): A data da última atualização.

        Returns:
            list: As liberações de pacientes.
        """

        sql = DataBase.readSQL("liberacao_pacientes")
        sql = sql.format(lastUpdated, lastUpdated, lastUpdated, lastUpdated, lastUpdated)
        pacientes = DataBase.runQuery(sql)
        return pacientes

    @staticmethod
    def getLiberacoesDiarias():
        """
        Obtém as liberações de pacientes do dia.

        Returns:
            list: As liberações de pacientes.
        """

        sql = DataBase.readSQL("liberacao_pacientes_diaria")
        sql = str.format(sql)
        pacientes = DataBase.runQuery(sql)
        return pacientes

    @staticmethod
    def getLiberacoesLivreAcesso():
        """
        Obtém as liberações de pacientes com livre acesso.

        Returns:
            list: As liberações de pacientes.
        """

        sql = DataBase.readSQL("liberacao_pacientes_livre_acesso")
        sql = str.format(sql)
        pacientes = DataBase.runQuery(sql)
        return pacientes

    @staticmethod
    def _confirmarVisitaAtiva(active_visit_url, headers, tentativas=3):
        """Confirma na API que a visita ficou efetivamente ativa."""

        for tentativa in range(tentativas):
            try:
                response = requests.get(
                    active_visit_url,
                    headers=headers,
                    verify=False,
                    timeout=30,
                )
                if response.ok and response.json():
                    return True
            except (requests.exceptions.RequestException, ValueError):
                pass

            if tentativa < tentativas - 1:
                time.sleep(0.5)
        return False

    @staticmethod
    def ativarPaciente(idNumber: int):
        """
        Ativa um paciente no sistema Invenzi.

        A operação é idempotente: se já existir uma visita ativa, ela é
        considerada um sucesso e uma segunda visita não é criada.

        Args:
            idNumber (int): O número de identificação do paciente.

        Returns:
            bool: True se o paciente está ativo ao final da operação.
        """

        headers = {"Content-Type": "application/json"}
        dt = datetime.now()
        dts = dt.replace(hour=0, minute=0, second=0, microsecond=0)
        dts = dts + timedelta(hours=3)
        dte = dt.replace(hour=23, minute=59, second=59, microsecond=999)
        dte = dte + timedelta(hours=3)
        paciente = Paciente.getPacienteByIdNumber(idNumber)

        if not paciente:
            helper.printRed(f"Paciente não encontrado: {idNumber}")
            return False

        paciente = paciente[0]
        chid = paciente["CHID"]
        nome = paciente["FirstName"]
        active_visit_url = f"{settings.baseUrl}/cardholders/{chid}/activeVisit"

        try:
            active_visit_response = requests.get(
                active_visit_url,
                headers=headers,
                verify=False,
                timeout=30,
            )
        except requests.exceptions.RequestException as error:
            helper.printRed(
                f"Erro ao consultar visita ativa: {nome} - {idNumber}: {error}"
            )
            return False

        if not active_visit_response.ok:
            helper.printRed(
                f"Erro ao consultar visita ativa: {nome} - {idNumber} "
                f"(HTTP {active_visit_response.status_code}): "
                f"{active_visit_response.text}"
            )
            return False

        try:
            active_visit = active_visit_response.json()
        except ValueError:
            helper.printRed(
                f"Resposta inválida ao consultar visita ativa: {nome} - {idNumber}: "
                f"{active_visit_response.text}"
            )
            return False

        expired_visit = paciente.get("CHState") == 8

        if active_visit and not expired_visit:
            helper.printGreen(f"Visita já ativa: {nome} - {idNumber}")
            return True

        if expired_visit:
            try:
                end_visit = requests.delete(
                    active_visit_url,
                    headers=headers,
                    verify=False,
                    timeout=30,
                )
            except requests.exceptions.RequestException as error:
                helper.printRed(
                    f"Erro ao encerrar visita expirada: {nome} - {idNumber}: {error}"
                )
                return False

            if not end_visit.ok:
                helper.printRed(
                    f"Erro ao encerrar visita expirada: {nome} - {idNumber} "
                    f"(HTTP {end_visit.status_code}): {end_visit.text}"
                )
                return False

        visit_json = {
            "VisitStart": dts.strftime("%Y-%m-%dT%H:%M:%S"),
            "VisitEnd": dte.strftime("%Y-%m-%dT%H:%M:%S"),
        }

        try:
            start_visit = requests.post(
                active_visit_url,
                headers=headers,
                json=visit_json,
                verify=False,
                timeout=30,
            )
        except requests.exceptions.RequestException as error:
            helper.printRed(
                f"Erro ao iniciar visita: {nome} - {idNumber}: {error}"
            )
            return False

        if start_visit.ok:
            if Paciente._confirmarVisitaAtiva(active_visit_url, headers):
                helper.printGreen(f"Visita iniciada e confirmada: {nome} - {idNumber}")
                return True
            helper.printRed(f"Ativação não confirmada: {nome} - {idNumber}")
            return False

        try:
            message = start_visit.json().get("Message", start_visit.text)
        except ValueError:
            message = start_visit.text
        message = str(message or start_visit.text)

        # Outra execução ou um operador pode ter iniciado a visita entre o GET
        # e o POST. Nesse caso, o estado desejado já foi alcançado.
        if "já está iniciada" in message.lower():
            if Paciente._confirmarVisitaAtiva(active_visit_url, headers):
                helper.printGreen(f"Visita já ativa: {nome} - {idNumber}")
                return True
            helper.printRed(f"Ativação não confirmada: {nome} - {idNumber}")
            return False

        helper.printRed(
            f"Erro ao iniciar visita: {nome} - {idNumber} "
            f"(HTTP {start_visit.status_code}): {message}"
        )
        return False
    
    @staticmethod
    def desativarPaciente(idNumber: int):
        """
        Desativa um paciente no sistema Invenzi.

        Args:
            idNumber (int): O número de identificação do paciente.
        """

        print(f"Desativando Paciente {idNumber}")
        paciente = Paciente.getPacienteByIdNumber(idNumber)
        if paciente:
            chid = paciente[0]["CHID"]
            requests.delete(
                url=f'{settings.baseUrl}/cardholders/{chid}/activeVisit',
                verify=False,
                timeout=30
            )
