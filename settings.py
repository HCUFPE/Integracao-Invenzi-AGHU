from dotenv import load_dotenv
import os
import json
import sys

# Default values in case init() is not called
api_delay = float(os.getenv("API_DELAY_SECONDS", 0.2))


def init():
    """
    Inicializa as variáveis de ambiente.
    """

    global combofields
    combofields = []
    global accesslevels
    accesslevels = []
    global baseUrl
    baseUrl = os.getenv("BASE_URL")
    global api_delay
    api_delay = float(os.getenv("API_DELAY_SECONDS", 0.2))
    global lastUpdated
    with open(os.path.join(sys.path[0], "update.json")) as update_file:
        data = json.load(update_file)
        lastUpdated = data["lastUpdated"]
    global salt
    salt = os.getenv("SALT")
    global sql_server 
    sql_server = os.getenv("SQLSERVER")
