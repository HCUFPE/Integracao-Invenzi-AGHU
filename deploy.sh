#!/bin/bash

# Configurações
REMOTE_USER="root"
REMOTE_HOST="10.34.0.71"
REMOTE_PATH="/var/app"
APP_DIR="pyvenzi"
LOCAL_TAR="pyvenzi.tar.gz"

echo "📦 Criando tarball local (excluindo .venv, __pycache__, logs)..."
tar -czf "$LOCAL_TAR" --exclude='.venv' --exclude='__pycache__' --exclude='log' --exclude='pacientes.txt' --exclude='*.log' --exclude="$LOCAL_TAR" .

echo "🚀 Transferindo para o servidor $REMOTE_HOST..."
scp "$LOCAL_TAR" "${REMOTE_USER}@${REMOTE_HOST}:${REMOTE_PATH}/"

echo "📂 Extraindo arquivos remotamente em ${REMOTE_PATH}/${APP_DIR}..."
ssh "${REMOTE_USER}@${REMOTE_HOST}" "mkdir -p ${REMOTE_PATH}/${APP_DIR} && tar -xzf ${REMOTE_PATH}/${LOCAL_TAR} -C ${REMOTE_PATH}/${APP_DIR} && rm ${REMOTE_PATH}/${LOCAL_TAR}"

echo "🧹 Limpando arquivo temporário local..."
rm "$LOCAL_TAR"

echo "✅ Deploy concluído com sucesso!"
