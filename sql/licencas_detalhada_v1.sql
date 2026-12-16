-- ============================================================================
-- Consulta Detalhada de Titulares Ativos - Versão 1 (QUERY_LICENCAS_DETALHADA_V1)
-- Finalidade: Retorna cada titular ativo com sua data de início e último trânsito
-- para cálculo dinâmico de elegibilidade à liberação de licença.
-- ============================================================================

SELECT 
    cardholder.chid,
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
