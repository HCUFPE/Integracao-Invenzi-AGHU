#!/usr/bin/env python

"""Reconcilia as liberações do AGHU com as visitas ativas no Invenzi.

A fila SQLite mantém as pendências entre execuções. Assim, uma indisponibilidade
temporária da API atrasa a ativação, mas não faz o prontuário ser esquecido.
"""

import os
import sqlite3
import sys
import time
from datetime import datetime, timedelta
from uuid import uuid4

import requests
from dotenv import load_dotenv

import settings
from accesslevel import AccessLevel
from combolists import ComboList
from helperfunctions import api_check, helper
from paciente import Paciente

load_dotenv()

QUEUE_PATH = os.path.join(os.path.dirname(__file__), "temp", "reconciliacao_pacientes.db")
VERIFY_AFTER_MINUTES = int(os.getenv("RECONCILIATION_VERIFY_MINUTES", "180"))


def initialize_dependencies():
    combofields = ComboList.getComboLists()
    if not combofields:
        helper.printRed("Falha ao carregar ComboFields. Reconciliação adiada")
        return False
    settings.combofields = combofields

    accesslevels = AccessLevel.getAccessLevels()
    if not accesslevels:
        helper.printRed("Falha ao carregar AccessLevels. Reconciliação adiada")
        return False
    settings.accesslevels = accesslevels
    return True


def open_queue():
    os.makedirs(os.path.dirname(QUEUE_PATH), exist_ok=True)
    connection = sqlite3.connect(QUEUE_PATH)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS patient_reconciliation (
            date TEXT NOT NULL,
            prontuario INTEGER NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending',
            attempts INTEGER NOT NULL DEFAULT 0,
            last_error TEXT,
            next_attempt TEXT,
            desired_run TEXT,
            verified_at TEXT,
            updated_at TEXT NOT NULL,
            PRIMARY KEY (date, prontuario)
        )
        """
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_patient_reconciliation_pending "
        "ON patient_reconciliation(date, status, next_attempt)"
    )
    connection.commit()
    return connection


def enqueue_daily_patients(connection, patients, date, run_token):
    now = datetime.now().isoformat(timespec="seconds")
    for patient in patients:
        prontuario = patient.get("prontuario")
        if not prontuario:
            continue
        connection.execute(
            """
            INSERT INTO patient_reconciliation
                (date, prontuario, status, attempts, desired_run, updated_at)
            VALUES (?, ?, 'pending', 0, ?, ?)
            ON CONFLICT(date, prontuario) DO UPDATE SET
                desired_run = excluded.desired_run,
                updated_at = excluded.updated_at
            """,
            (date, int(prontuario), run_token, now),
        )
    connection.execute(
        "DELETE FROM patient_reconciliation WHERE date < ?",
        ((datetime.now().date() - timedelta(days=14)).isoformat(),),
    )
    connection.commit()


def get_due_patients(connection, date, run_token):
    now = datetime.now()
    verification_limit = (now - timedelta(minutes=VERIFY_AFTER_MINUTES)).isoformat(
        timespec="seconds"
    )
    return connection.execute(
        """
        SELECT *
        FROM patient_reconciliation
        WHERE date = ?
          AND desired_run = ?
          AND (
                (status != 'success' AND (next_attempt IS NULL OR next_attempt <= ?))
                OR
                (status = 'success' AND (verified_at IS NULL OR verified_at <= ?))
          )
        ORDER BY CASE WHEN status = 'success' THEN 1 ELSE 0 END, attempts, prontuario
        """,
        (date, run_token, now.isoformat(timespec="seconds"), verification_limit),
    ).fetchall()


def mark_success(connection, date, prontuario):
    now = datetime.now().isoformat(timespec="seconds")
    connection.execute(
        """
        UPDATE patient_reconciliation
        SET status = 'success', last_error = NULL, next_attempt = NULL,
            verified_at = ?, updated_at = ?
        WHERE date = ? AND prontuario = ?
        """,
        (now, now, date, prontuario),
    )
    connection.commit()


def mark_failure(connection, date, prontuario, attempts, error):
    attempts += 1
    delay_minutes = min(30, 2 ** min(attempts, 5))
    now = datetime.now()
    connection.execute(
        """
        UPDATE patient_reconciliation
        SET status = 'pending', attempts = ?, last_error = ?, next_attempt = ?,
            updated_at = ?
        WHERE date = ? AND prontuario = ?
        """,
        (
            attempts,
            str(error)[:500],
            (now + timedelta(minutes=delay_minutes)).isoformat(timespec="seconds"),
            now.isoformat(timespec="seconds"),
            date,
            prontuario,
        ),
    )
    connection.commit()


def ensure_patient_registered(prontuario):
    try:
        response = requests.get(
            f"{settings.baseUrl}/cardholders",
            params={"IdNumber": prontuario, "ChType": 2, "includeTables": "Cards"},
            verify=False,
            timeout=30,
        )
    except requests.RequestException as error:
        return False, f"Erro ao consultar paciente no Invenzi: {error}"

    if not response.ok:
        return False, (
            f"Erro ao consultar paciente no Invenzi (HTTP {response.status_code}): "
            f"{' '.join(response.text.split())[:200]}"
        )

    try:
        registered = response.json()
    except ValueError:
        return False, "Resposta inválida ao consultar paciente no Invenzi"

    if registered:
        return True, None

    patient_aghu = Paciente.getPacienteAGHUByIdNumber(prontuario)
    if not patient_aghu:
        return False, "Paciente não encontrado no AGHU"

    try:
        created = Paciente.createPaciente(patient_aghu)
        if not created:
            return False, "Não foi possível criar o paciente no Invenzi"
        Paciente.updatePaciente(created, patient_aghu)
        time.sleep(settings.api_delay)
        return True, None
    except Exception as error:
        return False, f"Erro ao importar paciente: {error}"


def reconcile():
    current_date = datetime.now().date().isoformat()
    run_token = f"{current_date}-{uuid4()}"
    daily_patients = Paciente.getLiberacoesDiarias()

    connection = open_queue()
    try:
        enqueue_daily_patients(connection, daily_patients, current_date, run_token)
        due_patients = get_due_patients(connection, current_date, run_token)
        activated_or_confirmed = 0
        failures = 0
        interrupted = False

        print(
            f"{datetime.now():%Y-%m-%d %H:%M:%S} - Reconciliação: "
            f"esperados={len(daily_patients)}, processar={len(due_patients)}"
        )

        for item in due_patients:
            prontuario = item["prontuario"]
            registered, registration_error = ensure_patient_registered(prontuario)
            if not registered:
                failures += 1
                mark_failure(
                    connection,
                    current_date,
                    prontuario,
                    item["attempts"],
                    registration_error,
                )
                if not api_check(settings.baseUrl):
                    interrupted = True
                    break
                continue

            try:
                active = Paciente.ativarPaciente(prontuario)
            except Exception as error:
                active = False
                registration_error = str(error)

            if active:
                activated_or_confirmed += 1
                mark_success(connection, current_date, prontuario)
            else:
                failures += 1
                mark_failure(
                    connection,
                    current_date,
                    prontuario,
                    item["attempts"],
                    registration_error or "Ativação não confirmada",
                )
                if not api_check(settings.baseUrl):
                    interrupted = True
                    break

            time.sleep(settings.api_delay)

        pending = connection.execute(
            """
            SELECT COUNT(*)
            FROM patient_reconciliation
            WHERE date = ? AND desired_run = ? AND status != 'success'
            """,
            (current_date, run_token),
        ).fetchone()[0]

        summary = {
            "total": len(daily_patients),
            "processed": activated_or_confirmed,
            "failures": failures,
            "pending": pending,
            "interrupted": interrupted,
        }
        print(
            f"{datetime.now():%Y-%m-%d %H:%M:%S} - Reconciliação concluída: "
            f"total={summary['total']}, confirmados={summary['processed']}, "
            f"falhas={summary['failures']}, pendentes={summary['pending']}, "
            f"interrompida={summary['interrupted']}"
        )
        return summary
    finally:
        connection.close()


def main():
    load_dotenv()
    settings.init()

    if not api_check(settings.baseUrl):
        return 1
    if not initialize_dependencies():
        return 1

    reconcile()
    return 0


if __name__ == "__main__":
    sys.exit(main())
