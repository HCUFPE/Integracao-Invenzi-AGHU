import datetime
import json
import logging
from time import sleep
import warnings
from dotenv import load_dotenv
import requests

import settings
from helperfunctions import api_check
from prazos_config import carregar_config_prazos
from db_connector import executar_query_sqlserver
from database import DataBase

warnings.filterwarnings("ignore")
load_dotenv()
settings.init()

# Consulta SQL Versionada para buscar titulares ativos e dados de trânsito
QUERY_LIBERAR_LICENCAS_V2 = """
SELECT 
    cardholder.chid,
    cardholder.idnumber,
    CASE 
        WHEN cardholder.CHType = 1 THEN 'VISITANTE'
        WHEN cardholder.CHType = 3 AND aux.AuxLst01 <> 5 THEN 'COLABORADOR'
        WHEN cardholder.CHType = 3 AND aux.AuxLst01 = 5 THEN 'DOCENTE'
        WHEN cardholder.CHType = 7 THEN 'ACOMPANHANTE'
        WHEN cardholder.CHType = 8 THEN 'ESTUDANTE'
        WHEN cardholder.CHType = 2 THEN 'PACIENTE'
        ELSE 'DESCONHECIDO'
    END AS tipo,
    CASE 
        WHEN (card.cardstate = 0 and cardholder.chstate = 0) THEN 'ATIVO'
        ELSE 'INATIVO'
    END AS ativo,
    cardholder.CHEndValidityDateTime as validade,
    COALESCE(aux.AUXDTE10, cardholder.CHSTARTVALIDITYDATETIME) as inicio, 
    transito.EventDateTime as transito
FROM dbo.CHMAIN as cardholder
LEFT JOIN dbo.chcards card on card.chid = cardholder.chid and card.CardState <> 2
LEFT JOIN dbo.CHLastTransit transito on cardholder.chid = transito.CHID
LEFT JOIN dbo.CHAUX aux ON aux.CHID = cardholder.CHID 
WHERE cardholder.chstate = 0
"""


def buscar_titulares_ativos():
    """Executa a consulta SQL e retorna apenas titulares ativos."""
    resultados = executar_query_sqlserver(QUERY_LIBERAR_LICENCAS_V2)
    return [r for r in resultados if r.get("ativo") == "ATIVO"]


def obter_prontuarios_livre_acesso():
    """Retorna os prontuários de pacientes com Livre Acesso no AGHU."""
    try:
        sql = DataBase.readSQL("liberacao_pacientes_livre_acesso")
        pacientes = DataBase.runQuery(sql)
        return {str(p["prontuario"]).strip() for p in pacientes if p.get("prontuario")}
    except Exception as e:
        print(f"Erro ao consultar AGHU para livre acesso: {e}")
        return set()


def filtrar_por_tipo(resultados, tipo, dias_inativos, prontuarios_protegidos=None):
    """
    Filtra usuários de uma determinada categoria que excederam o prazo de inatividade.
    Considera o último trânsito ou a data de início/criação caso nunca tenham transitado.
    Para PACIENTES, ignora automaticamente aqueles com Livre Acesso no AGHU.
    """
    agora = datetime.datetime.now()
    filtrados = []
    
    for resultado in resultados:
        if resultado.get("tipo") != tipo:
            continue
            
        # Proteção de Pacientes de Livre Acesso
        if tipo == "PACIENTE" and prontuarios_protegidos:
            pront = str(resultado.get("idnumber") or "").strip()
            if pront in prontuarios_protegidos:
                # Paciente permanente: NUNCA desativar
                continue
            
        data_ref = resultado.get("transito") or resultado.get("inicio")
        if data_ref:
            dias_sem_atividade = (agora - data_ref).days
            if dias_sem_atividade > dias_inativos:
                filtrados.append(resultado)
    return filtrados


def emit(callback, event_type, data):
    """Auxiliar para emitir eventos de log/progresso caso um callback tenha sido fornecido."""
    if callback:
        try:
            callback(event_type, data)
        except Exception:
            pass


def liberar(simulacao=False, callback=None):
    """
    Identifica usuários inativos conforme os prazos configurados em config_prazos.json
    e desativa via API (ou apenas simula).
    Suporta callback(event_type, data) para emissão em tempo real no dashboard.
    """
    settings.init()
    config = carregar_config_prazos()

    emit(callback, "log", "🔍 Buscando titulares ativos no SQL Server...")
    resultados = buscar_titulares_ativos()

    emit(callback, "log", "🔍 Consultando pacientes com Livre Acesso no AGHU...")
    prontuarios_protegidos = obter_prontuarios_livre_acesso()
    
    log = ""
    total_geral = 0
    filas_desativacao = []

    header = "=================================================================\n📋 ANÁLISE DE INATIVIDADE PARA LIBERAÇÃO DE LICENÇAS\n================================================================="
    print(header)
    log += header + "\n"
    emit(callback, "log", header)

    for tipo, cfg in config.items():
        if not cfg.get("ativo_para_liberacao", False):
            continue
            
        dias = int(cfg.get("dias_inatividade", 365))
        candidatos = filtrar_por_tipo(resultados, tipo, dias, prontuarios_protegidos=prontuarios_protegidos)
        qtd = len(candidatos)
        total_geral += qtd
        filas_desativacao.append((tipo, candidatos))

        extra_info = " (Livre Acesso protegido)" if tipo == "PACIENTE" else ""
        msg = f"{tipo} com trânsito nulo ou anterior a {dias} dias: {qtd}{extra_info}"
        print(msg)
        log += msg + "\n"
        emit(callback, "log", msg)

    msg_total = f"\n➡️ TOTAL GERAL DE CANDIDATOS: {total_geral}\n"
    print(msg_total)
    log += msg_total
    emit(callback, "log", msg_total)

    if total_geral == 0:
        msg_vazio = "Nenhum usuário inativo encontrado para liberação com as regras atuais."
        print(msg_vazio)
        log += msg_vazio + "\n"
        emit(callback, "log", msg_vazio)
        return log

    if simulacao:
        msg_sim = "🔍 Modo de simulação ativado: listando usuários candidatos em tempo real...\n"
        print(msg_sim)
        log += msg_sim + "\n"
        emit(callback, "log", msg_sim)

        agora = datetime.datetime.now()
        idx = 0
        for tipo, lista in filas_desativacao:
            for item in lista:
                idx += 1
                chid = item.get("chid")
                idnum = str(item.get("idnumber") or "N/A").strip()
                data_ref = item.get("transito") or item.get("inicio")
                dias_sem = (agora - data_ref).days if data_ref else "N/A"
                
                msg_item = f"[{idx}/{total_geral}] [SIMULAÇÃO] {tipo} - CHID: {chid} | ID/Pront: {idnum} | Sem trânsito há: {dias_sem} dias"
                print(msg_item)
                log += msg_item + "\n"
                emit(callback, "progress", {
                    "atual": idx,
                    "total": total_geral,
                    "tipo": tipo,
                    "chid": chid,
                    "idnumber": idnum,
                    "dias": dias_sem,
                    "status": "simulado",
                    "msg": msg_item
                })
        
        msg_fim_sim = f"\n✅ Simulação concluída! {total_geral} usuários seriam desativados."
        print(msg_fim_sim)
        log += msg_fim_sim + "\n"
        emit(callback, "log", msg_fim_sim)
        return log

    # Execução real das desativações via API
    agora = datetime.datetime.now()
    idx = 0
    desativados_sucesso = 0
    erros = 0

    for tipo, lista in filas_desativacao:
        for item in lista:
            idx += 1
            chid = item.get("chid")
            idnum = str(item.get("idnumber") or "N/A").strip()
            data_ref = item.get("transito") or item.get("inicio")
            dias_sem = (agora - data_ref).days if data_ref else "N/A"

            emit(callback, "progress", {
                "atual": idx,
                "total": total_geral,
                "tipo": tipo,
                "chid": chid,
                "idnumber": idnum,
                "dias": dias_sem,
                "status": "desativando",
                "msg": f"[{idx}/{total_geral}] Desativando {tipo} (CHID: {chid}, ID: {idnum})..."
            })

            try:
                resp_get = requests.get(
                    f"{settings.baseUrl}/cardholders/{chid}",
                    verify=False,
                    timeout=30
                )
                resp_get.raise_for_status()
                cardholder = resp_get.json()
                cardholder["CHState"] = 1

                resp_put = requests.put(
                    f"{settings.baseUrl}/cardholders",
                    verify=False,
                    headers={"Content-Type": "application/json"},
                    data=json.dumps(cardholder, default=str),
                    timeout=30
                )
                resp_put.raise_for_status()
                desativados_sucesso += 1

                msg_desat = f"[{idx}/{total_geral}] ✅ Desativado com sucesso: CHID {chid} ({tipo})"
                print(msg_desat)
                log += msg_desat + "\n"
                emit(callback, "log", msg_desat)
                sleep(settings.api_delay)
            except Exception as e:
                erros += 1
                msg_erro = f"[{idx}/{total_geral}] ❌ Erro ao desativar usuário {chid}: {e}"
                print(msg_erro)
                log += msg_erro + "\n"
                emit(callback, "log", msg_erro)

    resumo_exec = f"\n🎉 Processamento concluído! Sucesso: {desativados_sucesso} | Erros: {erros} | Total analisado: {total_geral}"
    print(resumo_exec)
    log += resumo_exec + "\n"
    emit(callback, "log", resumo_exec)
    return log


def main():
    import sys
    simulacao = "--simulacao" in sys.argv or "--dry-run" in sys.argv
    if simulacao:
        print("🔍 Executando em modo SIMULAÇÃO (nenhum usuário será alterado)...")
    liberar(simulacao=simulacao)



if __name__ == "__main__":
    if api_check(settings.baseUrl):
        main()

