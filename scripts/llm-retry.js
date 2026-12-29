/* Original Astralab bounded HTTP retry policy; no SDK/vendor source. */
(function (root) {
  'use strict';
  const TRANSIENT = new Set([429, 500, 502, 503, 504]);
  const MAX_DELAY_MS = 10000;
  function serverDelay(headers, text, now = Date.now()) {
    const raw = headers && headers.get('retry-after');
    let headerDelay = null;
    if (raw != null && raw.trim() !== '') {
      const seconds = Number(raw);
      headerDelay = Number.isFinite(seconds) && seconds >= 0
        ? seconds * 1000 : Date.parse(raw) - now;
      if (!Number.isFinite(headerDelay)) headerDelay = null;
      else headerDelay = Math.max(0, headerDelay);
    }
    let bodyDelay = null;
    try {
      const details = JSON.parse(text).error?.details;
      for (const detail of Array.isArray(details) ? details : []) {
        if (detail['@type'] !== 'type.googleapis.com/google.rpc.RetryInfo') continue;
        const match = /^(\d+(?:\.\d+)?)s$/.exec(detail.retryDelay);
        if (match) bodyDelay = Math.max(bodyDelay || 0, Number(match[1]) * 1000);
      }
    } catch (_) { /* Error body is optional and never logged. */ }
    return headerDelay == null ? bodyDelay : Math.max(headerDelay, bodyDelay || 0);
  }
  async function request(fetcher, url, init, options = {}) {
    const sleep = options.sleep || (ms => new Promise(resolve => setTimeout(resolve, ms)));
    const timeoutMs = Math.min(30000, Math.max(1, options.timeoutMs || 30000));
    for (let attempt = 0; attempt < 3; attempt++) {
      const controller = new AbortController();
      let timer;
      let result;
      try {
        result = await Promise.race([
          (async () => {
            const response = await fetcher(url, { ...init, signal: controller.signal });
            return { response, text: await response.text() };
          })(),
          new Promise((_, reject) => {
            timer = setTimeout(() => {
              controller.abort();
              reject(new Error('Provider request timed out'));
            }, timeoutMs);
          })
        ]);
      } finally {
        clearTimeout(timer);
      }
      // Network/timeout/abort errors are terminal: native transports may not
      // cancel promptly, so never launch an overlapping retry after a timeout.
      if (!TRANSIENT.has(result.response.status) || attempt === 2) return result;
      const hint = serverDelay(result.response.headers, result.text);
      const delay = Math.max(1000 * (2 ** attempt), hint || 0);
      // Do not retry earlier than a long server hint just to fit our budget.
      if (delay > MAX_DELAY_MS) return result;
      await sleep(delay);
    }
  }
  root.carBattleRetryRequest = request;
  if (typeof module !== 'undefined' && module.exports) module.exports = { request, serverDelay };
})(typeof window !== 'undefined' ? window : globalThis);
