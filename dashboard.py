import os
import json
import datetime
import asyncio
import tornado.ioloop
import tornado.web
from dotenv import load_dotenv

from db_connector import executar_query_sqlserver
from database import DataBase
from prazos_config import carregar_config_prazos, salvar_config_prazos
import liberar_licencas

load_dotenv()

PORT = int(os.getenv("DASHBOARD_PORT", os.getenv("PORT", 8080)))

# Consultas SQL Versionadas
QUERY_LICENCAS_AGREGADA_V1 = """
SELECT 
    CASE 
        WHEN cardholder.CHType = 1 THEN 'VISITANTE'
        WHEN cardholder.CHType = 3 AND aux.AuxLst01 <> 5 THEN 'COLABORADOR'
        WHEN cardholder.CHType = 3 AND aux.AuxLst01 = 5 THEN 'DOCENTE'
        WHEN cardholder.CHType = 7 THEN 'ACOMPANHANTE'
        WHEN cardholder.CHType = 8 THEN 'ESTUDANTE'
        WHEN cardholder.CHType = 2 THEN 'PACIENTE'
        ELSE 'DESCONHECIDO'
    END AS tipo,
    COUNT(DISTINCT cardholder.chid) AS total_ativos,
    SUM(CASE WHEN (transito.EventDateTime IS NULL AND (aux.AUXDTE10 IS NULL OR DATEDIFF(day, aux.AUXDTE10, GETDATE()) > 90) AND (cardholder.CHSTARTVALIDITYDATETIME IS NULL OR DATEDIFF(day, cardholder.CHSTARTVALIDITYDATETIME, GETDATE()) > 90)) OR (transito.EventDateTime IS NOT NULL AND DATEDIFF(day, transito.EventDateTime, GETDATE()) > 90) THEN 1 ELSE 0 END) AS sem_transito_90d,
    SUM(CASE WHEN (transito.EventDateTime IS NULL AND (aux.AUXDTE10 IS NULL OR DATEDIFF(day, aux.AUXDTE10, GETDATE()) > 180) AND (cardholder.CHSTARTVALIDITYDATETIME IS NULL OR DATEDIFF(day, cardholder.CHSTARTVALIDITYDATETIME, GETDATE()) > 180)) OR (transito.EventDateTime IS NOT NULL AND DATEDIFF(day, transito.EventDateTime, GETDATE()) > 180) THEN 1 ELSE 0 END) AS sem_transito_180d,
    SUM(CASE WHEN (transito.EventDateTime IS NULL AND (aux.AUXDTE10 IS NULL OR DATEDIFF(day, aux.AUXDTE10, GETDATE()) > 365) AND (cardholder.CHSTARTVALIDITYDATETIME IS NULL OR DATEDIFF(day, cardholder.CHSTARTVALIDITYDATETIME, GETDATE()) > 365)) OR (transito.EventDateTime IS NOT NULL AND DATEDIFF(day, transito.EventDateTime, GETDATE()) > 365) THEN 1 ELSE 0 END) AS sem_transito_365d
FROM dbo.CHMAIN as cardholder
JOIN dbo.chcards card ON card.chid = cardholder.chid AND card.CardState = 0
LEFT JOIN dbo.CHLastTransit transito ON cardholder.chid = transito.CHID
LEFT JOIN dbo.CHAUX aux ON aux.CHID = cardholder.CHID 
WHERE cardholder.chstate = 0
GROUP BY 
    CASE 
        WHEN cardholder.CHType = 1 THEN 'VISITANTE'
        WHEN cardholder.CHType = 3 AND aux.AuxLst01 <> 5 THEN 'COLABORADOR'
        WHEN cardholder.CHType = 3 AND aux.AuxLst01 = 5 THEN 'DOCENTE'
        WHEN cardholder.CHType = 7 THEN 'ACOMPANHANTE'
        WHEN cardholder.CHType = 8 THEN 'ESTUDANTE'
        WHEN cardholder.CHType = 2 THEN 'PACIENTE'
        ELSE 'DESCONHECIDO'
    END
ORDER BY tipo;
"""

QUERY_LICENCAS_DETALHADA_V2 = """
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
    cardholder.CHEndValidityDateTime as validade,
    COALESCE(aux.AUXDTE10, cardholder.CHSTARTVALIDITYDATETIME) as inicio, 
    transito.EventDateTime as transito
FROM dbo.CHMAIN as cardholder
JOIN dbo.chcards card on card.chid = cardholder.chid and card.CardState = 0
LEFT JOIN dbo.CHLastTransit transito on cardholder.chid = transito.CHID
LEFT JOIN dbo.CHAUX aux ON aux.CHID = cardholder.CHID 
WHERE cardholder.chstate = 0;
"""


def obter_prontuarios_livre_acesso():
    try:
        sql = DataBase.readSQL("liberacao_pacientes_livre_acesso")
        pacientes = DataBase.runQuery(sql)
        return {str(p["prontuario"]).strip() for p in pacientes if p.get("prontuario")}
    except Exception as e:
        print(f"Erro ao consultar AGHU para livre acesso: {e}")
        return set()


def calcular_estatisticas_completas():
    config = carregar_config_prazos()
    res_agregado = executar_query_sqlserver(QUERY_LICENCAS_AGREGADA_V1)
    res_detalhado = executar_query_sqlserver(QUERY_LICENCAS_DETALHADA_V2)
    prontuarios_livre = obter_prontuarios_livre_acesso()
    agora = datetime.datetime.now()
    
    candidatos_por_tipo = {}
    pacientes_livre_ativos = 0
    pacientes_temporarios_ativos = 0
    
    for item in res_detalhado:
        tipo = item["tipo"]
        id_number = str(item.get("idnumber") or "").strip()
        
        if tipo == "PACIENTE":
            if id_number in prontuarios_livre:
                pacientes_livre_ativos += 1
                # Paciente com Livre Acesso nunca é candidato a liberação
                continue
            else:
                pacientes_temporarios_ativos += 1
                
        cfg = config.get(tipo, {"dias_inatividade": 365, "ativo_para_liberacao": False})
        if not cfg.get("ativo_para_liberacao", False):
            continue
            
        dias_limite = int(cfg.get("dias_inatividade", 365))
        data_ref = item["transito"] or item["inicio"]
        
        if data_ref:
            dias_sem_ativ = (agora - data_ref).days
            if dias_sem_ativ > dias_limite:
                candidatos_por_tipo[tipo] = candidatos_por_tipo.get(tipo, 0) + 1
    
    categorias = []
    totais = {
        "total_ativos": 0,
        "sem_transito_90d": 0,
        "sem_transito_180d": 0,
        "sem_transito_365d": 0,
        "candidatos_liberacao": 0,
        "saldo_projetado": 0
    }
    
    for row in res_agregado:
        tipo = row["tipo"]
        cfg = config.get(tipo, {"dias_inatividade": 365, "ativo_para_liberacao": False, "descricao": ""})
        candidatos = candidatos_por_tipo.get(tipo, 0)
        total_ativos = int(row["total_ativos"])
        sem_90d = int(row["sem_transito_90d"])
        sem_180d = int(row["sem_transito_180d"])
        sem_365d = int(row["sem_transito_365d"])
        saldo = total_ativos - candidatos
        
        detalhes_extra = ""
        if tipo == "PACIENTE":
            detalhes_extra = f"Permanentes: {pacientes_livre_ativos} | Temporários: {pacientes_temporarios_ativos}"
            
        categorias.append({
            "tipo": tipo,
            "total_ativos": total_ativos,
            "sem_transito_90d": sem_90d,
            "sem_transito_180d": sem_180d,
            "sem_transito_365d": sem_365d,
            "dias_configurados": cfg.get("dias_inatividade", 0),
            "ativo_para_liberacao": cfg.get("ativo_para_liberacao", False),
            "descricao": cfg.get("descricao", ""),
            "detalhes_extra": detalhes_extra,
            "candidatos_liberacao": candidatos,
            "saldo_projetado": saldo
        })
        
        totais["total_ativos"] += total_ativos
        totais["sem_transito_90d"] += sem_90d
        totais["sem_transito_180d"] += sem_180d
        totais["sem_transito_365d"] += sem_365d
        totais["candidatos_liberacao"] += candidatos
        totais["saldo_projetado"] += saldo
        
    return {
        "categorias": categorias,
        "totais": totais,
        "pacientes_breakdown": {
            "total_ativos": pacientes_livre_ativos + pacientes_temporarios_ativos,
            "livre_acesso_permanente": pacientes_livre_ativos,
            "temporarios_ambulatoriais": pacientes_temporarios_ativos,
            "total_elegiveis_aghu": len(prontuarios_livre)
        },
        "config": config,
        "atualizado_em": agora.strftime("%d/%m/%Y %H:%M:%S")
    }


class ApiStatsHandler(tornado.web.RequestHandler):
    async def get(self):
        try:
            loop = asyncio.get_event_loop()
            dados = await loop.run_in_executor(None, calcular_estatisticas_completas)
            self.set_header("Content-Type", "application/json; charset=utf-8")
            self.write(json.dumps(dados, ensure_ascii=False))
        except Exception as e:
            self.set_status(500)
            self.write(json.dumps({"error": str(e)}))


class ApiConfigHandler(tornado.web.RequestHandler):
    def get(self):
        config = carregar_config_prazos()
        self.set_header("Content-Type", "application/json; charset=utf-8")
        self.write(json.dumps(config, ensure_ascii=False))

    def post(self):
        try:
            body = json.loads(self.request.body)
            config_atual = carregar_config_prazos()
            
            for tipo, dados in body.items():
                if tipo in config_atual:
                    if "dias_inatividade" in dados:
                        config_atual[tipo]["dias_inatividade"] = int(dados["dias_inatividade"])
                    if "ativo_para_liberacao" in dados:
                        config_atual[tipo]["ativo_para_liberacao"] = bool(dados["ativo_para_liberacao"])
                    if "descricao" in dados:
                        config_atual[tipo]["descricao"] = str(dados["descricao"])
                else:
                    config_atual[tipo] = dados
            
            sucesso = salvar_config_prazos(config_atual)
            if sucesso:
                self.set_header("Content-Type", "application/json; charset=utf-8")
                self.write(json.dumps({"status": "success", "config": config_atual}))
            else:
                self.set_status(500)
                self.write(json.dumps({"status": "error", "message": "Falha ao gravar arquivo de configuração"}))
        except Exception as e:
            self.set_status(400)
            self.write(json.dumps({"status": "error", "message": str(e)}))


class ApiLiberarHandler(tornado.web.RequestHandler):
    async def post(self):
        self.set_header("Content-Type", "text/event-stream; charset=utf-8")
        self.set_header("Cache-Control", "no-cache")
        self.set_header("Connection", "keep-alive")
        self.set_header("X-Accel-Buffering", "no")

        try:
            body = json.loads(self.request.body or "{}")
        except Exception:
            body = {}
            
        simulacao = bool(body.get("simulacao", True))
        
        loop = asyncio.get_event_loop()
        queue = asyncio.Queue()
        
        def callback(event_type, data):
            loop.call_soon_threadsafe(queue.put_nowait, (event_type, data))
            
        async def worker():
            try:
                await loop.run_in_executor(None, lambda: liberar_licencas.liberar(simulacao=simulacao, callback=callback))
            except Exception as ex:
                callback("error", str(ex))
            finally:
                callback("done", None)
                
        asyncio.create_task(worker())
        
        while True:
            event_type, data = await queue.get()
            if event_type == "done":
                payload = json.dumps({"type": "done"})
                self.write(f"data: {payload}\n\n")
                await self.flush()
                break
            else:
                payload = json.dumps({"type": event_type, "data": data}, ensure_ascii=False, default=str)
                self.write(f"data: {payload}\n\n")
                await self.flush()



HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>Dashboard de Gestão e Liberação de Licenças</title>
  <script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.1/dist/chart.umd.min.js"></script>
  <style>
    :root {
      --bg: #0f172a;
      --surface: #1e293b;
      --surface-border: #334155;
      --text-main: #f8fafc;
      --text-muted: #94a3b8;
      --primary: #3b82f6;
      --primary-hover: #2563eb;
      --success: #10b981;
      --warning: #f59e0b;
      --danger: #ef4444;
      --accent: #8b5cf6;
      --radius: 12px;
    }
    * { box-sizing: border-box; margin: 0; padding: 0; }
    body {
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
      background: var(--bg);
      color: var(--text-main);
      line-height: 1.5;
      padding: 24px;
    }
    .container { max-width: 1440px; margin: 0 auto; }
    
    /* Header */
    header {
      display: flex;
      justify-content: space-between;
      align-items: center;
      padding: 20px 24px;
      background: var(--surface);
      border: 1px solid var(--surface-border);
      border-radius: var(--radius);
      margin-bottom: 24px;
      box-shadow: 0 4px 20px rgba(0,0,0,0.25);
    }
    .header-title { display: flex; flex-direction: column; gap: 4px; }
    .header-title h1 { 
      font-size: 22px; 
      font-weight: 700; 
      color: #fff; 
      display: flex; 
      align-items: center; 
      gap: 10px; 
    }
    .header-title p { color: var(--text-muted); font-size: 13px; }
    .header-actions { display: flex; gap: 12px; align-items: center; flex-wrap: wrap; }
    
    .svg-icon {
      display: inline-flex;
      align-items: center;
      justify-content: center;
      vertical-align: middle;
    }
    
    button {
      background: var(--primary);
      color: #fff;
      border: none;
      padding: 10px 16px;
      border-radius: 8px;
      font-size: 13px;
      font-weight: 600;
      cursor: pointer;
      display: inline-flex;
      align-items: center;
      gap: 8px;
      transition: all 0.2s;
    }
    button:hover { background: var(--primary-hover); transform: translateY(-1px); }
    button.btn-secondary { background: #334155; color: #e2e8f0; }
    button.btn-secondary:hover { background: #475569; }
    button.btn-success { background: var(--success); }
    button.btn-success:hover { background: #059669; }
    button.btn-warning { background: #f59e0b; color: #000; font-weight: 700; }
    button.btn-warning:hover { background: #d97706; }
    button.btn-danger { background: var(--danger); }
    button.btn-danger:hover { background: #dc2626; }
    
    /* Metrics Grid */
    .metrics-grid {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
      gap: 16px;
      margin-bottom: 24px;
    }
    .metric-card {
      background: var(--surface);
      border: 1px solid var(--surface-border);
      border-radius: var(--radius);
      padding: 20px;
      position: relative;
      overflow: hidden;
      display: flex;
      flex-direction: column;
      justify-content: space-between;
    }
    .metric-card::before {
      content: '';
      position: absolute;
      top: 0; left: 0; right: 0; height: 3px;
      background: var(--primary);
    }
    .metric-card.warning::before { background: var(--warning); }
    .metric-card.danger::before { background: var(--danger); }
    .metric-card.success::before { background: var(--success); }
    .metric-card.accent::before { background: var(--accent); }
    
    .metric-label { font-size: 13px; color: var(--text-muted); font-weight: 500; display: flex; align-items: center; gap: 6px; }
    .metric-value { font-size: 28px; font-weight: 750; color: #fff; margin: 4px 0 2px; }
    
    .progress-bar-container {
      width: 100%;
      height: 6px;
      background: rgba(255, 255, 255, 0.08);
      border-radius: 999px;
      overflow: hidden;
      margin: 8px 0 6px;
    }
    .progress-bar-fill {
      height: 100%;
      border-radius: 999px;
      background: var(--primary);
      width: 0%;
      transition: width 0.6s cubic-bezier(0.4, 0, 0.2, 1);
    }
    .progress-bar-fill.accent { background: var(--accent); }
    .progress-bar-fill.warning { background: var(--warning); }
    .progress-bar-fill.danger { background: var(--danger); }
    .progress-bar-fill.success { background: var(--success); }
    
    .metric-footer {
      display: flex;
      justify-content: space-between;
      align-items: center;
      font-size: 11px;
      color: var(--text-muted);
    }
    .metric-footer strong {
      color: #fff;
    }
    
    /* Info Banner Pacientes */
    .pacientes-banner {
      background: rgba(16, 185, 129, 0.08);
      border: 1px solid rgba(16, 185, 129, 0.25);
      border-radius: var(--radius);
      padding: 16px 20px;
      margin-bottom: 24px;
      display: flex;
      justify-content: space-between;
      align-items: center;
      flex-wrap: wrap;
      gap: 16px;
    }
    .pacientes-banner-info { display: flex; align-items: center; gap: 14px; }
    .pacientes-banner-stats { display: flex; gap: 16px; flex-wrap: wrap; }
    .stat-pill {
      background: rgba(0,0,0,0.25);
      border: 1px solid rgba(255,255,255,0.08);
      padding: 6px 14px;
      border-radius: 8px;
      font-size: 13px;
    }
    .stat-pill strong { color: #fff; margin-left: 4px; }
    
    /* Charts Grid */
    .charts-grid {
      display: grid;
      grid-template-columns: repeat(3, 1fr);
      gap: 20px;
      margin-bottom: 24px;
    }
    .chart-card {
      background: var(--surface);
      border: 1px solid var(--surface-border);
      border-radius: var(--radius);
      padding: 20px;
    }
    .chart-card h2 { 
      font-size: 15px; 
      font-weight: 600; 
      margin-bottom: 14px; 
      color: #e2e8f0;
      display: flex;
      justify-content: space-between;
      align-items: center;
    }
    .chart-card h2 .title-left {
      display: flex;
      align-items: center;
      gap: 8px;
    }
    .chart-card h2 span.total-tag {
      font-size: 12px;
      color: var(--text-muted);
      background: rgba(255, 255, 255, 0.06);
      padding: 2px 8px;
      border-radius: 4px;
    }
    .chart-wrapper {
      position: relative;
      height: 280px;
      width: 100%;
    }
    
    /* Table Section */
    .table-card {
      background: var(--surface);
      border: 1px solid var(--surface-border);
      border-radius: var(--radius);
      padding: 24px;
      margin-bottom: 24px;
      overflow-x: auto;
    }
    .table-header {
      display: flex;
      justify-content: space-between;
      align-items: center;
      margin-bottom: 18px;
    }
    .table-header h2 { font-size: 18px; font-weight: 600; display: flex; align-items: center; gap: 8px; }
    table {
      width: 100%;
      border-collapse: collapse;
      font-size: 14px;
    }
    th, td {
      padding: 12px 14px;
      text-align: right;
      border-bottom: 1px solid var(--surface-border);
    }
    th:first-child, td:first-child { text-align: left; }
    th {
      color: var(--text-muted);
      font-size: 12px;
      font-weight: 600;
      text-transform: uppercase;
      letter-spacing: 0.05em;
    }
    tbody tr:hover { background: rgba(255,255,255,0.03); }
    tr.total-row {
      font-weight: 750;
      border-top: 2px solid var(--surface-border);
      color: #fff;
    }
    .badge {
      display: inline-block;
      padding: 4px 10px;
      border-radius: 6px;
      font-size: 12px;
      font-weight: 600;
    }
    .badge-active { background: rgba(16, 185, 129, 0.2); color: #34d399; }
    .badge-disabled { background: rgba(148, 163, 184, 0.2); color: #94a3b8; }
    
    /* Modais */
    .modal-overlay {
      position: fixed;
      top: 0; left: 0; right: 0; bottom: 0;
      background: rgba(0, 0, 0, 0.75);
      backdrop-filter: blur(4px);
      display: none;
      align-items: center;
      justify-content: center;
      z-index: 1000;
      padding: 20px;
    }
    .modal-overlay.active { display: flex; }
    .modal {
      background: var(--surface);
      border: 1px solid var(--surface-border);
      border-radius: var(--radius);
      width: 100%;
      max-width: 720px;
      max-height: 90vh;
      display: flex;
      flex-direction: column;
      box-shadow: 0 20px 40px rgba(0,0,0,0.5);
    }
    .modal-header {
      padding: 20px 24px;
      border-bottom: 1px solid var(--surface-border);
      display: flex;
      justify-content: space-between;
      align-items: center;
    }
    .modal-header h2 { font-size: 18px; display: flex; align-items: center; gap: 8px; }
    .modal-body { padding: 24px; overflow-y: auto; }
    .modal-footer {
      padding: 16px 24px;
      border-top: 1px solid var(--surface-border);
      display: flex;
      justify-content: flex-end;
      gap: 12px;
    }
    .config-item {
      display: grid;
      grid-template-columns: 180px 120px 1fr;
      align-items: center;
      gap: 16px;
      padding: 12px 0;
      border-bottom: 1px solid rgba(255,255,255,0.06);
    }
    .config-item:last-child { border-bottom: none; }
    .config-item label { font-weight: 600; font-size: 14px; }
    .config-input {
      background: #0f172a;
      border: 1px solid var(--surface-border);
      border-radius: 6px;
      padding: 8px 12px;
      color: #fff;
      font-size: 14px;
      width: 100%;
      text-align: right;
    }
    .config-input:focus { outline: 2px solid var(--primary); border-color: transparent; }
    .switch-wrap { display: flex; align-items: center; gap: 8px; font-size: 13px; color: var(--text-muted); }
    .switch-wrap input[type="checkbox"] { width: 16px; height: 16px; cursor: pointer; }
    
    .terminal-box {
      background: #090d16;
      border: 1px solid #334155;
      border-radius: 8px;
      padding: 14px;
      font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
      font-size: 12px;
      color: #cbd5e1;
      height: 240px;
      overflow-y: auto;
      white-space: pre-wrap;
      line-height: 1.4;
      margin-top: 14px;
    }
    
    .toast {
      position: fixed;
      bottom: 24px;
      right: 24px;
      background: var(--success);
      color: #fff;
      padding: 12px 24px;
      border-radius: 8px;
      font-weight: 600;
      box-shadow: 0 6px 20px rgba(0,0,0,0.3);
      display: none;
      z-index: 2000;
    }
    
    @media (max-width: 1024px) {
      .charts-grid { grid-template-columns: 1fr; }
    }
    @media (max-width: 900px) {
      .config-item { grid-template-columns: 1fr; gap: 8px; }
    }
  </style>
</head>
<body>
  <div class="container">
    <header>
      <div class="header-title">
        <h1>
          <span class="svg-icon" style="color: var(--primary);">
            <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="18" y1="20" x2="18" y2="10"></line><line x1="12" y1="20" x2="12" y2="4"></line><line x1="6" y1="20" x2="6" y2="14"></line></svg>
          </span>
          Dashboard de Gestão de Licenças (W-Access)
        </h1>
        <p id="last-update">Carregando informações...</p>
      </div>
      <div class="header-actions">
        <button class="btn-warning" onclick="abrirExecutarModal()">
          <span class="svg-icon">
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"></polygon></svg>
          </span>
          Executar Liberação
        </button>
        <button class="btn-secondary" onclick="abrirConfigModal()">
          <span class="svg-icon">
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="3"></circle><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1 0 2.83 2 2 0 0 1-2.83 0l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-2 2 2 2 0 0 1-2-2v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83 0 2 2 0 0 1 0-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1-2-2 2 2 0 0 1 2-2h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 0-2.83 2 2 0 0 1 2.83 0l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 2-2 2 2 0 0 1 2 2v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 0 2 2 0 0 1 0 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 2 2 2 2 0 0 1-2 2h-.09a1.65 1.65 0 0 0-1.51 1z"></path></svg>
          </span>
          Configurar Prazos
        </button>
        <button onclick="carregarDados()">
          <span class="svg-icon">
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="23 4 23 10 17 10"></polyline><polyline points="1 20 1 14 7 14"></polyline><path d="M3.51 9a9 9 0 0 1 14.85-3.36L23 10M1 14l4.64 4.36A9 9 0 0 0 20.49 15"></path></svg>
          </span>
          Atualizar Dados
        </button>
      </div>
    </header>

    <!-- Cards de Métricas com Barras de Progresso -->
    <div class="metrics-grid">
      <!-- Card 1: Licenças Ativas Contratadas -->
      <div class="metric-card">
        <div class="metric-label">
          <span class="svg-icon">
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2"></path><circle cx="9" cy="7" r="4"></circle><path d="M23 21v-2a4 4 0 0 0-3-3.87"></path><path d="M16 3.13a4 4 0 0 1 0 7.75"></path></svg>
          </span>
          Licenças em Uso (Real)
        </div>
        <div class="metric-value" id="card-total-ativos">-</div>
        <div class="progress-bar-container">
          <div class="progress-bar-fill" id="bar-total-ativos" style="width: 0%;"></div>
        </div>
        <div class="metric-footer">
          <span id="sub-total-ativos">- de 12.000 contratadas</span>
          <strong id="pct-total-ativos" style="color: var(--primary); font-size: 12px;">-</strong>
        </div>
      </div>

      <!-- Card 2: Sem Trânsito > 3 Meses -->
      <div class="metric-card accent">
        <div class="metric-label">
          <span class="svg-icon">
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"></circle><polyline points="12 6 12 12 16 14"></polyline></svg>
          </span>
          Sem Trânsito &gt; 3 Meses
        </div>
        <div class="metric-value" id="card-sem-90d">-</div>
        <div class="progress-bar-container">
          <div class="progress-bar-fill accent" id="bar-sem-90d" style="width: 0%;"></div>
        </div>
        <div class="metric-footer">
          <span>Das licenças em uso</span>
          <strong id="pct-sem-90d" style="color: var(--accent); font-size: 12px;">-</strong>
        </div>
      </div>

      <!-- Card 3: Sem Trânsito > 6 Meses -->
      <div class="metric-card warning">
        <div class="metric-label">
          <span class="svg-icon">
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M5 22h14"></path><path d="M5 2h14"></path><path d="M17 22v-4.172a2 2 0 0 0-.586-1.414L12 12l-4.414 4.414A2 2 0 0 0 7 17.828V22"></path><path d="M7 2v4.172a2 2 0 0 0 .586 1.414L12 12l4.414-4.414A2 2 0 0 0 17 6.172V2"></path></svg>
          </span>
          Sem Trânsito &gt; 6 Meses
        </div>
        <div class="metric-value" id="card-sem-180d">-</div>
        <div class="progress-bar-container">
          <div class="progress-bar-fill warning" id="bar-sem-180d" style="width: 0%;"></div>
        </div>
        <div class="metric-footer">
          <span>Das licenças em uso</span>
          <strong id="pct-sem-180d" style="color: var(--warning); font-size: 12px;">-</strong>
        </div>
      </div>

      <!-- Card 4: Sem Trânsito > 1 Ano -->
      <div class="metric-card danger">
        <div class="metric-label">
          <span class="svg-icon">
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="18" rx="2" ry="2"></rect><line x1="16" y1="2" x2="16" y2="6"></line><line x1="8" y1="2" x2="8" y2="6"></line><line x1="3" y1="10" x2="21" y2="10"></line></svg>
          </span>
          Sem Trânsito &gt; 1 Ano
        </div>
        <div class="metric-value" id="card-sem-365d">-</div>
        <div class="progress-bar-container">
          <div class="progress-bar-fill danger" id="bar-sem-365d" style="width: 0%;"></div>
        </div>
        <div class="metric-footer">
          <span>Das licenças em uso</span>
          <strong id="pct-sem-365d" style="color: var(--danger); font-size: 12px;">-</strong>
        </div>
      </div>

      <!-- Card 5: Elegíveis para Liberação -->
      <div class="metric-card success">
        <div class="metric-label">
          <span class="svg-icon">
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M22 11.08V12a10 10 0 1 1-5.93-9.14"></path><polyline points="22 4 12 14.01 9 11.01"></polyline></svg>
          </span>
          Elegíveis p/ Liberação
        </div>
        <div class="metric-value" id="card-candidatos">-</div>
        <div class="progress-bar-container">
          <div class="progress-bar-fill success" id="bar-candidatos" style="width: 0%;"></div>
        </div>
        <div class="metric-footer">
          <span>Potencial de liberação</span>
          <strong id="pct-candidatos" style="color: var(--success); font-size: 12px;">-</strong>
        </div>
      </div>
    </div>

    <!-- Banner Informativo: Regra de Pacientes -->
    <div class="pacientes-banner">
      <div class="pacientes-banner-info">
        <span class="svg-icon" style="color: var(--success);">
          <svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"></path></svg>
        </span>
        <div>
          <strong style="color: #fff; font-size: 14px;">Regra de Proteção de Pacientes (Livre Acesso AGHU)</strong>
          <p style="color: var(--text-muted); font-size: 12px; margin-top: 2px;">
            Pacientes com tratamento contínuo (Hematologia, Oncologia, Transplante Renal ou Hemodiálise/Unidade 177) são protegidos e nunca são desativados.
          </p>
        </div>
      </div>
      <div class="pacientes-banner-stats">
        <div class="stat-pill">Livre Acesso Permanente: <strong id="pacientes-permanentes" style="color: var(--success);">-</strong></div>
        <div class="stat-pill">Temporários / Pontuais: <strong id="pacientes-temporarios" style="color: var(--warning);">-</strong></div>
        <div class="stat-pill">Total Pacientes Ativos: <strong id="pacientes-total-ativos">-</strong></div>
      </div>
    </div>

    <!-- Gráfico de Totais de Cada Categoria -->
    <div class="chart-card" style="margin-bottom: 24px;">
      <h2>
        <div class="title-left">
          <span class="svg-icon" style="color: var(--primary);">
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2"></path><circle cx="9" cy="7" r="4"></circle><path d="M23 21v-2a4 4 0 0 0-3-3.87"></path><path d="M16 3.13a4 4 0 0 1 0 7.75"></path></svg>
          </span>
          <span>Total de Licenças Ativas por Categoria</span>
        </div>
        <span class="total-tag" id="tag-total-ativos-chart">Total Geral: -</span>
      </h2>
      <div class="chart-wrapper" style="height: 300px;">
        <canvas id="chartTotais"></canvas>
      </div>
    </div>

    <!-- 3 Gráficos Separados de Inatividade (3, 6 e 12 meses) -->
    <div class="charts-grid">
      <div class="chart-card">
        <h2>
          <div class="title-left">
            <span class="svg-icon" style="color: var(--accent);">
              <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"></circle><polyline points="12 6 12 12 16 14"></polyline></svg>
            </span>
            <span>Inativos &gt; 3 Meses (90d)</span>
          </div>
          <span class="total-tag" id="tag-total-90d">Total: -</span>
        </h2>
        <div class="chart-wrapper">
          <canvas id="chart90d"></canvas>
        </div>
      </div>
      <div class="chart-card">
        <h2>
          <div class="title-left">
            <span class="svg-icon" style="color: var(--warning);">
              <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M5 22h14"></path><path d="M5 2h14"></path><path d="M17 22v-4.172a2 2 0 0 0-.586-1.414L12 12l-4.414 4.414A2 2 0 0 0 7 17.828V22"></path><path d="M7 2v4.172a2 2 0 0 0 .586 1.414L12 12l4.414-4.414A2 2 0 0 0 17 6.172V2"></path></svg>
            </span>
            <span>Inativos &gt; 6 Meses (180d)</span>
          </div>
          <span class="total-tag" id="tag-total-180d">Total: -</span>
        </h2>
        <div class="chart-wrapper">
          <canvas id="chart180d"></canvas>
        </div>
      </div>
      <div class="chart-card">
        <h2>
          <div class="title-left">
            <span class="svg-icon" style="color: var(--danger);">
              <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="18" rx="2" ry="2"></rect><line x1="16" y1="2" x2="16" y2="6"></line><line x1="8" y1="2" x2="8" y2="6"></line><line x1="3" y1="10" x2="21" y2="10"></line></svg>
            </span>
            <span>Inativos &gt; 12 Meses (365d)</span>
          </div>
          <span class="total-tag" id="tag-total-365d">Total: -</span>
        </h2>
        <div class="chart-wrapper">
          <canvas id="chart365d"></canvas>
        </div>
      </div>
    </div>

    <!-- Tabela Detalhada -->
    <div class="table-card">
      <div class="table-header">
        <h2>
          <span class="svg-icon" style="color: var(--primary);">
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="8" y1="6" x2="21" y2="6"></line><line x1="8" y1="12" x2="21" y2="12"></line><line x1="8" y1="18" x2="21" y2="18"></line><line x1="3" y1="6" x2="3.01" y2="6"></line><line x1="3" y1="12" x2="3.01" y2="12"></line><line x1="3" y1="18" x2="3.01" y2="18"></line></svg>
          </span>
          Detalhamento por Categoria
        </h2>
      </div>
      <table>
        <thead>
          <tr>
            <th>Categoria</th>
            <th>Licenças Ativas (Hoje)</th>
            <th>Sem Trânsito &gt; 3 Meses (90d)</th>
            <th>Sem Trânsito &gt; 6 Meses (180d)</th>
            <th>Sem Trânsito &gt; 1 Ano (365d)</th>
            <th>Prazo Configurado</th>
            <th>Status Liberação</th>
            <th>Candidatos Liberação</th>
            <th>Saldo Projetado (Após Execução)</th>
          </tr>
        </thead>
        <tbody id="table-body">
          <tr><td colspan="9" style="text-align: center; padding: 24px; color: var(--text-muted);">Carregando dados...</td></tr>
        </tbody>
      </table>
    </div>
  </div>

  <!-- Modal de Configuração -->
  <div class="modal-overlay" id="modal-config">
    <div class="modal">
      <div class="modal-header">
        <h2>
          <span class="svg-icon">
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="3"></circle><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1 0 2.83 2 2 0 0 1-2.83 0l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-2 2 2 2 0 0 1-2-2v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83 0 2 2 0 0 1 0-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1-2-2 2 2 0 0 1 2-2h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 0-2.83 2 2 0 0 1 2.83 0l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 2-2 2 2 0 0 1 2 2v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 0 2 2 0 0 1 0 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 2 2 2 2 0 0 1-2 2h-.09a1.65 1.65 0 0 0-1.51 1z"></path></svg>
          </span>
          Configuração de Prazos de Inatividade
        </h2>
        <button class="btn-secondary" style="padding: 6px 10px;" onclick="fecharConfigModal()">
          <span class="svg-icon">
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="18" y1="6" x2="6" y2="18"></line><line x1="6" y1="6" x2="18" y2="18"></line></svg>
          </span>
        </button>
      </div>
      <div class="modal-body">
        <p style="color: var(--text-muted); font-size: 13px; margin-bottom: 20px;">
          Defina o número de dias de inatividade necessários para que a licença seja elegível para liberação. 
          Estes valores são salvos em <code>config_prazos.json</code> e utilizados pelas rotinas de desativação.
        </p>
        <form id="config-form">
          <div id="config-inputs-container"></div>
        </form>
      </div>
      <div class="modal-footer">
        <button class="btn-secondary" onclick="fecharConfigModal()">Cancelar</button>
        <button class="btn-success" onclick="salvarConfigForm()">
          <span class="svg-icon">
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M19 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11l5 5v11a2 2 0 0 1-2 2z"></path><polyline points="17 21 17 13 7 13 7 21"></polyline><polyline points="7 3 7 8 15 8"></polyline></svg>
          </span>
          Salvar Alterações
        </button>
      </div>
    </div>
  </div>

  <!-- Modal de Execução de Liberação -->
  <div class="modal-overlay" id="modal-executar">
    <div class="modal" style="max-width: 800px;">
      <div class="modal-header">
        <h2>
          <span class="svg-icon" style="color: var(--warning);">
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"></polygon></svg>
          </span>
          Executar Liberação de Licenças
        </h2>
        <button class="btn-secondary" style="padding: 6px 10px;" onclick="fecharExecutarModal()">
          <span class="svg-icon">
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="18" y1="6" x2="6" y2="18"></line><line x1="6" y1="6" x2="18" y2="18"></line></svg>
          </span>
        </button>
      </div>
      <div class="modal-body">
        <p style="color: var(--text-muted); font-size: 13px; margin-bottom: 12px;">
          Esta rotina desativa os usuários inativos no sistema <strong>W-Access</strong> conforme as regras e prazos salvos. 
          Pacientes com <strong>Livre Acesso</strong> no AGHU permanecem protegidos e intocados.
        </p>
        
        <div style="display: flex; gap: 12px; margin-bottom: 14px;">
          <button class="btn-secondary" id="btn-simular" onclick="dispararLiberacao(true)" style="flex: 1; justify-content: center;">
            <span class="svg-icon">
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="11" cy="11" r="8"></circle><line x1="21" y1="21" x2="16.65" y2="16.65"></line></svg>
            </span>
            1. Simular Liberação (Tempo Real)
          </button>
          <button class="btn-danger" id="btn-executar-real" onclick="confirmarEExecutarReal()" style="flex: 1; justify-content: center;">
            <span class="svg-icon">
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"></polygon></svg>
            </span>
            2. Executar Desativação na API
          </button>
        </div>

        <!-- Barra de Progresso e Indicador de Usuário em Tempo Real -->
        <div id="exec-progress-box" style="display: none; background: rgba(30, 41, 59, 0.8); border: 1px solid var(--border); border-radius: 8px; padding: 12px; margin-bottom: 12px;">
          <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px;">
            <div style="font-size: 12px; font-weight: 600; color: var(--text-muted);">Progresso do Processamento:</div>
            <div id="exec-progress-text" style="font-size: 12px; font-weight: 700; color: var(--accent);">0 / 0 (0%)</div>
          </div>
          <div class="progress-track" style="margin-bottom: 8px; height: 8px; background: rgba(255,255,255,0.08);">
            <div id="exec-progress-bar" class="progress-fill" style="width: 0%; background: linear-gradient(90deg, #3b82f6, #10b981); transition: width 0.15s ease;"></div>
          </div>
          <div id="exec-current-item" style="font-size: 12px; color: #cbd5e1; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; font-family: monospace;">Aguardando início...</div>
        </div>

        <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 4px;">
          <div style="font-size: 12px; font-weight: 600; color: var(--text-muted);">Log Detalhado em Tempo Real:</div>
          <button class="btn-secondary" style="padding: 2px 8px; font-size: 11px;" onclick="document.getElementById('terminal-log').innerText = ''">Limpar Log</button>
        </div>
        <div class="terminal-box" id="terminal-log" style="max-height: 280px; overflow-y: auto;">Aguardando comando... Selecione "Simular Liberação" para pré-visualizar ou "Executar Desativação na API" para aplicar.</div>
      </div>
      <div class="modal-footer">
        <button class="btn-secondary" onclick="fecharExecutarModal()">Fechar</button>
      </div>
    </div>
  </div>

  <div class="toast" id="toast">Alterações salvas com sucesso!</div>

  <script>
    let chartTotaisInst = null;
    let chart90Inst = null;
    let chart180Inst = null;
    let chart365Inst = null;
    let dadosAtuais = null;

    const fmt = n => Number(n || 0).toLocaleString('pt-BR');

    function showToast(msg = "Alterações salvas com sucesso!") {
      const t = document.getElementById('toast');
      t.innerText = msg;
      t.style.display = 'block';
      setTimeout(() => { t.style.display = 'none'; }, 3500);
    }

    async function carregarDados() {
      try {
        document.getElementById('last-update').innerText = "Atualizando dados do SQL Server e AGHU...";
        const res = await fetch('/api/stats');
        const data = await res.json();
        dadosAtuais = data;

        document.getElementById('last-update').innerText = `Última atualização: ${data.atualizado_em} (Consulta direta ao SQL Server & Postgres AGHU)`;

        const TOTAL_CONTRATADAS = 12000;
        const totalAtivos = data.totais.total_ativos;
        const pctUso = ((totalAtivos / TOTAL_CONTRATADAS) * 100).toFixed(1);
        const pct90 = totalAtivos > 0 ? ((data.totais.sem_transito_90d / totalAtivos) * 100).toFixed(1) : "0.0";
        const pct180 = totalAtivos > 0 ? ((data.totais.sem_transito_180d / totalAtivos) * 100).toFixed(1) : "0.0";
        const pct365 = totalAtivos > 0 ? ((data.totais.sem_transito_365d / totalAtivos) * 100).toFixed(1) : "0.0";
        const pctCand = totalAtivos > 0 ? ((data.totais.candidatos_liberacao / totalAtivos) * 100).toFixed(1) : "0.0";

        // Atualizar Cards com Barras de Progresso
        document.getElementById('card-total-ativos').innerText = fmt(totalAtivos);
        document.getElementById('bar-total-ativos').style.width = Math.min(100, pctUso) + '%';
        document.getElementById('sub-total-ativos').innerText = `${fmt(totalAtivos)} de ${fmt(TOTAL_CONTRATADAS)} contratadas`;
        document.getElementById('pct-total-ativos').innerText = `${pctUso}%`;

        document.getElementById('card-sem-90d').innerText = fmt(data.totais.sem_transito_90d);
        document.getElementById('bar-sem-90d').style.width = Math.min(100, pct90) + '%';
        document.getElementById('pct-sem-90d').innerText = `${pct90}%`;

        document.getElementById('card-sem-180d').innerText = fmt(data.totais.sem_transito_180d);
        document.getElementById('bar-sem-180d').style.width = Math.min(100, pct180) + '%';
        document.getElementById('pct-sem-180d').innerText = `${pct180}%`;

        document.getElementById('card-sem-365d').innerText = fmt(data.totais.sem_transito_365d);
        document.getElementById('bar-sem-365d').style.width = Math.min(100, pct365) + '%';
        document.getElementById('pct-sem-365d').innerText = `${pct365}%`;

        document.getElementById('card-candidatos').innerText = fmt(data.totais.candidatos_liberacao);
        document.getElementById('bar-candidatos').style.width = Math.min(100, pctCand) + '%';
        document.getElementById('pct-candidatos').innerText = `${pctCand}%`;

        // Atualizar Banner de Pacientes
        if (data.pacientes_breakdown) {
          document.getElementById('pacientes-permanentes').innerText = fmt(data.pacientes_breakdown.livre_acesso_permanente);
          document.getElementById('pacientes-temporarios').innerText = fmt(data.pacientes_breakdown.temporarios_ambulatoriais);
          document.getElementById('pacientes-total-ativos').innerText = fmt(data.pacientes_breakdown.total_ativos);
        }

        renderTabela(data);
        
        try {
          if (typeof Chart !== 'undefined') {
            renderGraficos(data);
          } else {
            console.warn("Aviso: Biblioteca Chart.js não carregada.");
          }
        } catch (chartErr) {
          console.error("Erro ao renderizar gráficos:", chartErr);
        }

      } catch (err) {
        document.getElementById('last-update').innerText = "Erro ao carregar dados: " + err;
        console.error(err);
      }
    }

    const CORES_CATEGORIAS = {
      'ACOMPANHANTE': '#8b5cf6',
      'COLABORADOR':  '#3b82f6',
      'DOCENTE':      '#06b6d4',
      'ESTUDANTE':    '#f59e0b',
      'PACIENTE':     '#10b981',
      'VISITANTE':    '#ec4899',
      'DESCONHECIDO': '#64748b'
    };

    function getCor(tipo) {
      return CORES_CATEGORIAS[tipo] || '#94a3b8';
    }

    function renderTabela(data) {
      const tbody = document.getElementById('table-body');
      let html = '';

      data.categorias.forEach(cat => {
        const cor = getCor(cat.tipo);
        const statusBadge = cat.ativo_para_liberacao 
          ? `<span class="badge badge-active">Habilitado</span>`
          : `<span class="badge badge-disabled">Desabilitado</span>`;
          
        let extraInfo = '';
        if (cat.detalhes_extra) {
          extraInfo = `<div style="font-size: 11px; color: var(--text-muted); margin-top: 2px;">${cat.detalhes_extra}</div>`;
        }

        html += `
          <tr>
            <td>
              <div style="display: flex; align-items: center; gap: 8px;">
                <span style="width: 10px; height: 10px; border-radius: 50%; background-color: ${cor}; display: inline-block;"></span>
                <div>
                  <strong style="color: ${cor}">${cat.tipo}</strong>
                  ${extraInfo}
                </div>
              </div>
            </td>
            <td><strong>${fmt(cat.total_ativos)}</strong></td>
            <td>${fmt(cat.sem_transito_90d)}</td>
            <td>${fmt(cat.sem_transito_180d)}</td>
            <td>${fmt(cat.sem_transito_365d)}</td>
            <td>${cat.dias_configurados} dias</td>
            <td>${statusBadge}</td>
            <td style="color: var(--warning); font-weight: 700;">${fmt(cat.candidatos_liberacao)}</td>
            <td style="color: var(--success); font-weight: 700;">${fmt(cat.saldo_projetado)}</td>
          </tr>
        `;
      });

      html += `
        <tr class="total-row">
          <td>TOTAL GERAL</td>
          <td>${fmt(data.totais.total_ativos)}</td>
          <td>${fmt(data.totais.sem_transito_90d)}</td>
          <td>${fmt(data.totais.sem_transito_180d)}</td>
          <td>${fmt(data.totais.sem_transito_365d)}</td>
          <td>-</td>
          <td>-</td>
          <td style="color: var(--warning);">${fmt(data.totais.candidatos_liberacao)}</td>
          <td style="color: var(--success);">${fmt(data.totais.saldo_projetado)}</td>
        </tr>
      `;

      tbody.innerHTML = html;
    }

    function criarGraficoBarras(canvasId, instanciaAtual, labels, valores, cores, rotulo) {
      if (instanciaAtual) instanciaAtual.destroy();
      const ctx = document.getElementById(canvasId).getContext('2d');
      return new Chart(ctx, {
        type: 'bar',
        data: {
          labels: labels,
          datasets: [
            {
              label: rotulo,
              data: valores,
              backgroundColor: cores,
              borderRadius: 6
            }
          ]
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          plugins: {
            legend: { display: false },
            tooltip: {
              callbacks: {
                label: (ctx) => ` ${rotulo}: ${fmt(ctx.raw)}`
              }
            }
          },
          scales: {
            x: { 
              ticks: { color: '#94a3b8', font: { size: 11 } }, 
              grid: { color: '#334155' } 
            },
            y: { 
              ticks: { color: '#94a3b8', font: { size: 11 } }, 
              grid: { color: '#334155' } 
            }
          }
        }
      });
    }

    function renderGraficos(data) {
      const labels = data.categorias.map(c => c.tipo);
      const cores = labels.map(tipo => getCor(tipo));
      const ativos = data.categorias.map(c => c.total_ativos);
      const sem90 = data.categorias.map(c => c.sem_transito_90d);
      const sem180 = data.categorias.map(c => c.sem_transito_180d);
      const sem365 = data.categorias.map(c => c.sem_transito_365d);

      document.getElementById('tag-total-ativos-chart').innerText = `Total Geral: ${fmt(data.totais.total_ativos)}`;
      document.getElementById('tag-total-90d').innerText = `Total: ${fmt(data.totais.sem_transito_90d)}`;
      document.getElementById('tag-total-180d').innerText = `Total: ${fmt(data.totais.sem_transito_180d)}`;
      document.getElementById('tag-total-365d').innerText = `Total: ${fmt(data.totais.sem_transito_365d)}`;

      chartTotaisInst = criarGraficoBarras('chartTotais', chartTotaisInst, labels, ativos, cores, 'Licenças Ativas');
      chart90Inst = criarGraficoBarras('chart90d', chart90Inst, labels, sem90, cores, 'Inativos > 3 meses');
      chart180Inst = criarGraficoBarras('chart180d', chart180Inst, labels, sem180, cores, 'Inativos > 6 meses');
      chart365Inst = criarGraficoBarras('chart365d', chart365Inst, labels, sem365, cores, 'Inativos > 12 meses');
    }

    // Modal Config
    function abrirConfigModal() {
      if (!dadosAtuais || !dadosAtuais.config) return;
      const container = document.getElementById('config-inputs-container');
      let html = '';

      Object.keys(dadosAtuais.config).forEach(tipo => {
        const item = dadosAtuais.config[tipo];
        const isChecked = item.ativo_para_liberacao ? 'checked' : '';
        const cor = getCor(tipo);
        html += `
          <div class="config-item">
            <div style="display: flex; align-items: center; gap: 8px;">
              <span style="width: 10px; height: 10px; border-radius: 50%; background-color: ${cor}; display: inline-block;"></span>
              <label style="color: ${cor}">${tipo}</label>
            </div>
            <div style="display: flex; align-items: center; gap: 6px;">
              <input type="number" class="config-input" id="dias-${tipo}" value="${item.dias_inatividade}" min="1" max="3650" required>
              <span style="font-size: 12px; color: var(--text-muted);">dias</span>
            </div>
            <div class="switch-wrap">
              <input type="checkbox" id="ativo-${tipo}" ${isChecked}>
              <label for="ativo-${tipo}" style="font-weight: normal; cursor: pointer;">Habilitar liberação</label>
            </div>
          </div>
        `;
      });

      container.innerHTML = html;
      document.getElementById('modal-config').classList.add('active');
    }

    function fecharConfigModal() {
      document.getElementById('modal-config').classList.remove('active');
    }

    async function salvarConfigForm() {
      if (!dadosAtuais || !dadosAtuais.config) return;
      const novoPayload = {};

      Object.keys(dadosAtuais.config).forEach(tipo => {
        const diasEl = document.getElementById(`dias-${tipo}`);
        const ativoEl = document.getElementById(`ativo-${tipo}`);
        novoPayload[tipo] = {
          dias_inatividade: parseInt(diasEl.value, 10),
          ativo_para_liberacao: ativoEl.checked,
          descricao: dadosAtuais.config[tipo].descricao || ""
        };
      });

      try {
        const res = await fetch('/api/config', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(novoPayload)
        });
        const resp = await res.json();
        if (resp.status === 'success') {
          fecharConfigModal();
          showToast("Prazos de inatividade salvos com sucesso!");
          carregarDados();
        } else {
          alert("Erro ao salvar configuração: " + (resp.message || "Erro desconhecido"));
        }
      } catch (err) {
        alert("Erro na requisição: " + err);
      }
    }

    // Modal Executar Liberação
    function abrirExecutarModal() {
      document.getElementById('modal-executar').classList.add('active');
    }

    function fecharExecutarModal() {
      document.getElementById('modal-executar').classList.remove('active');
    }

    function confirmarEExecutarReal() {
      const confirmacao = confirm(`⚠️ ATENÇÃO: Esta ação desativará permanentemente os usuários inativos via API do W-Access.\n\nDeseja prosseguir com a execução?`);
      if (confirmacao) {
        dispararLiberacao(false);
      }
    }

    async function dispararLiberacao(isSimulacao) {
      const term = document.getElementById('terminal-log');
      const btnSim = document.getElementById('btn-simular');
      const btnReal = document.getElementById('btn-executar-real');
      const progBox = document.getElementById('exec-progress-box');
      const progBar = document.getElementById('exec-progress-bar');
      const progText = document.getElementById('exec-progress-text');
      const currItem = document.getElementById('exec-current-item');

      btnSim.disabled = true;
      btnReal.disabled = true;
      progBox.style.display = 'block';
      progBar.style.width = '0%';
      progText.innerText = 'Iniciando...';
      currItem.innerText = isSimulacao ? 'Iniciando simulação...' : 'Iniciando desativações na API...';
      term.innerText = (isSimulacao 
        ? "⏳ Iniciando simulação de liberação... Consultando dados e regras...\n" 
        : "🚀 Executando desativações na API do W-Access... Aguarde...\n");

      try {
        const response = await fetch('/api/liberar', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ simulacao: isSimulacao })
        });

        const reader = response.body.getReader();
        const decoder = new TextDecoder('utf-8');
        let buffer = '';

        while (true) {
          const { done, value } = await reader.read();
          if (done) break;

          buffer += decoder.decode(value, { stream: true });
          const parts = buffer.split('\n\n');
          buffer = parts.pop(); // guarda fragmento incompleto

          for (const part of parts) {
            const lines = part.split('\n');
            for (const line of lines) {
              if (!line.startsWith('data:')) continue;
              const jsonStr = line.substring(5).trim();
              if (!jsonStr) continue;

              try {
                const msg = JSON.parse(jsonStr);
                if (msg.type === 'log') {
                  term.innerText += msg.data + '\n';
                  term.scrollTop = term.scrollHeight;
                } else if (msg.type === 'progress') {
                  const p = msg.data;
                  const pct = Math.round((p.atual / p.total) * 100);
                  progBar.style.width = pct + '%';
                  progText.innerText = `${fmt(p.atual)} / ${fmt(p.total)} (${pct}%)`;
                  currItem.innerHTML = `<strong>${p.tipo}</strong> | CHID: <code>${p.chid}</code> | ID: <code>${p.idnumber}</code> | Sem trânsito há ${p.dias} dias`;
                  term.innerText += (p.msg || `[${p.atual}/${p.total}] ${p.tipo} CHID: ${p.chid}`) + '\n';
                  term.scrollTop = term.scrollHeight;
                } else if (msg.type === 'error') {
                  term.innerText += `\n❌ ERRO: ${msg.data}\n`;
                  term.scrollTop = term.scrollHeight;
                } else if (msg.type === 'done') {
                  progBar.style.width = '100%';
                  currItem.innerText = isSimulacao ? '✅ Simulação concluída!' : '✅ Processamento finalizado!';
                }
              } catch (e) {
                console.error("Erro no parser SSE:", e, line);
              }
            }
          }
        }

        if (!isSimulacao) {
          showToast("Liberação executada na API! Recarregando dados...");
          carregarDados();
        }
      } catch (err) {
        term.innerText += `\n❌ Falha na conexão com o servidor:\n${err}\n`;
      } finally {
        btnSim.disabled = false;
        btnReal.disabled = false;
      }
    }

    window.addEventListener('DOMContentLoaded', () => {
      carregarDados();
    });
  </script>
</body>
</html>
"""


class MainDashboardHandler(tornado.web.RequestHandler):
    def get(self):
        self.set_header("Content-Type", "text/html; charset=utf-8")
        self.write(HTML_TEMPLATE)


def make_app():
    return tornado.web.Application([
        (r"/", MainDashboardHandler),
        (r"/api/stats", ApiStatsHandler),
        (r"/api/config", ApiConfigHandler),
        (r"/api/liberar", ApiLiberarHandler),
    ])


if __name__ == "__main__":
    app = make_app()
    app.listen(PORT)
    print(f"🚀 Dashboard de Licenças iniciado com sucesso na porta {PORT}!")
    print(f"👉 Acesse: http://localhost:{PORT}")
    try:
        tornado.ioloop.IOLoop.current().start()
    except KeyboardInterrupt:
        print("\nServidor finalizado pelo usuário.")
