"""Opt-in provider probe. Credentials only from environment; never log bodies/keys."""
import json
import time
import urllib.error
import urllib.request
from email.utils import parsedate_to_datetime

GROQ_MODEL = 'openai/gpt-oss-120b'
TRANSIENT = {429, 500, 502, 503, 504}


def retry_delay(headers, body, attempt, now=None):
    delay = 2 ** attempt
    value = headers.get('Retry-After', '')
    if value:
        try:
            hint = float(value)
        except ValueError:
            try:
                hint = parsedate_to_datetime(value).timestamp() - (time.time() if now is None else now)
            except (ValueError, TypeError, OverflowError):
                hint = 0
        if hint >= 0:
            delay = max(delay, hint)
    try:
        for detail in json.loads(body).get('error', {}).get('details', []):
            if detail.get('@type') == 'type.googleapis.com/google.rpc.RetryInfo':
                value = detail.get('retryDelay', '')
                if value.endswith('s'):
                    delay = max(delay, float(value[:-1]))
    except (ValueError, TypeError, AttributeError):
        pass
    return delay


def probe(provider, key, model='', opener=urllib.request.urlopen, sleep=time.sleep):
    if provider == 'groq':
        model = model or GROQ_MODEL
        url = 'https://api.groq.com/openai/v1/chat/completions'
        headers = {'Authorization': 'Bearer ' + key}
        payload = {'model': model, 'messages': [{'role': 'user', 'content': 'Reply with exactly OK'}],
                   'max_completion_tokens': 256}
    elif provider == 'gemini' and model:
        from urllib.parse import quote
        url = 'https://generativelanguage.googleapis.com/v1beta/models/' + quote(model, safe='') + ':generateContent'
        headers = {'x-goog-api-key': key}
        payload = {'contents': [{'parts': [{'text': 'Reply with exactly OK'}]}],
                   'generationConfig': {'maxOutputTokens': 256}}
    else:
        raise ValueError('Provider or explicit Gemini model missing')
    headers.update({'Content-Type': 'application/json', 'User-Agent': 'Astralab-QA/1.0'})
    request = urllib.request.Request(url, data=json.dumps(payload).encode(), headers=headers)
    for attempt in range(3):
        try:
            with opener(request, timeout=30) as response:
                answer = json.load(response)
            if not answer.get('choices' if provider == 'groq' else 'candidates'):
                raise RuntimeError('Provider response contains no candidates')
            return
        except urllib.error.HTTPError as error:
            body = error.read(8192)
            status, response_headers = error.code, error.headers
            error.close()
            if status in TRANSIENT and attempt < 2:
                delay = retry_delay(response_headers, body, attempt)
                if delay <= 10:
                    sleep(delay)
                    continue
            raise RuntimeError(f'{provider} HTTP {status}; no response body logged') from None
        except (urllib.error.URLError, TimeoutError):
            raise RuntimeError('Provider network/timeout failure; no retry') from None
