-- The document store (ADR-207): scans BP keeps as more than one page row, and how many rows.
-- Used to re-queue stored ones read before every page was read. No params.
SELECT DOCUMENTID, COUNT(*) AS PageRows
FROM DOCUMENTPAGES
GROUP BY DOCUMENTID
HAVING COUNT(*) > 1
