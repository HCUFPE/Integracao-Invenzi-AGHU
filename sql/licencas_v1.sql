-- ============================================================================
-- Consulta de Licenças e Inatividade - Versão 1 (QUERY_LICENCAS_V1)
-- Finalidade: Totalizar titulares ativos por categoria e por janelas de inatividade
-- (sem trânsito há mais de 90 dias, 180 dias e 365 dias).
-- ============================================================================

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
