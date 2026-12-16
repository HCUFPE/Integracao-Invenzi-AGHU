import os
import re
from dotenv import load_dotenv

load_dotenv()


def get_sqlserver_connection():
    """
    Retorna uma conexão com o SQL Server usando pytds (ou pyodbc se disponível).
    """
    conn_str = os.getenv("SQLSERVER", "")
    server_m = re.search(r"SERVER=\{?([^};]+)\}?", conn_str)
    database_m = re.search(r"DATABASE=\{?([^};]+)\}?", conn_str)
    uid_m = re.search(r"UID=\{?([^};]+)\}?", conn_str)
    pwd_m = re.search(r"PWD=\{?([^};]+)\}?", conn_str)

    server = server_m.group(1) if server_m else "10.34.0.16"
    database = database_m.group(1) if database_m else "W_ACCESS"
    uid = uid_m.group(1) if uid_m else "zabbixuser"
    pwd = pwd_m.group(1) if pwd_m else ""

    try:
        import pytds
        return pytds.connect(server=server, database=database, user=uid, password=pwd, autocommit=True, timeout=10)
    except Exception:
        try:
            import pyodbc
            return pyodbc.connect(conn_str, timeout=10)
        except Exception as e:
            raise RuntimeError(f"Falha ao conectar no SQL Server: {e}")


def executar_query_sqlserver(query: str) -> list:
    """
    Executa uma query no SQL Server e retorna uma lista de dicionários.
    """
    conn = get_sqlserver_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(query)
        colunas = [c[0] for c in cursor.description]
        rows = cursor.fetchall()
        return [dict(zip(colunas, row)) for row in rows]
    finally:
        conn.close()
