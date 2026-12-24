/** Keep original runtime status for diagnostics; presentation uses a stable vocabulary. */
export function normalizeTaskStatus(status) {
  const normalized={PENDING:'queued',QUEUED:'queued',RUNNING:'running',EXECUTING:'running',COMPLETED:'completed',DONE:'completed',FAILED:'failed',BLOCKED:'blocked'};
  return {originalStatus:status,status:normalized[String(status).toUpperCase()]||'unknown'};
}
