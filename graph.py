"""Microsoft Graph request helper: one place for URLs, auth, retries and error mapping.

Every error status becomes a ConnectorError with the Graph error code and message.
A 404 is an error, not a success message (the 1.0.0 stock connector returned
{"message": "Not Found"} as a success).
"""
import json
import time

import requests

from connectors.core.connector import ConnectorError, get_logger

from . import constant
from .auth import check_resource, drop_token, get_token, graph_base

logger = get_logger('microsoft-intune-v2')


def _clean_message(message):
    text = str(message or '').strip()
    if text.startswith('{'):
        # Device-service errors wrap the text in a JSON object with a "Message" field.
        try:
            inner = json.loads(text)
            text = str(inner.get('Message') or inner.get('message') or text)
        except ValueError:
            pass
    return ' '.join(text.split())[:300]


def _error_of(resp):
    try:
        err = resp.json().get('error') or {}
    except ValueError:
        err = {}
    code = err.get('code') or ''
    message = _clean_message(err.get('message') or resp.reason or '')
    return code, message


def request(config, method, path, params=None, json_body=None, raise_for_status=True, beta=False):
    """Call Graph /v1.0<path> (or /beta<path> with beta=True). Returns (status_code, parsed_body or None).

    With raise_for_status=False an error status is returned as data: (status, {"error": {...}}).
    """
    check_resource(config)
    version = constant.BETA_VERSION if beta else constant.API_VERSION
    url = graph_base(config) + '/' + version + path
    verify = bool(config.get('verify_ssl', True))
    refreshed = False
    attempts_429 = 0
    attempts_403 = 0
    while True:
        token = get_token(config)
        headers = {'Authorization': 'Bearer ' + token, 'Accept': 'application/json'}
        if json_body is not None:
            headers['Content-Type'] = 'application/json'
        try:
            resp = requests.request(method, url, headers=headers, params=params,
                                    json=json_body, verify=verify, timeout=constant.REQUEST_TIMEOUT)
        except requests.exceptions.SSLError:
            raise ConnectorError('An SSL error occurred.')
        except requests.exceptions.Timeout:
            raise ConnectorError('The request timed out.')
        except requests.exceptions.RequestException as err:
            raise ConnectorError('Request to Microsoft Graph failed: {0}'.format(err))

        if resp.status_code == 401 and not refreshed:
            drop_token(config)
            get_token(config, force=True)
            refreshed = True
            continue
        if resp.status_code == 403 and attempts_403 < constant.MAX_403_RETRIES:
            # Right after an app permission grant, Intune and Graph can answer 403 on some
            # tokens for a few minutes. A fresh token after a short wait clears it.
            attempts_403 += 1
            drop_token(config)
            time.sleep(constant.FORBIDDEN_RETRY_SECONDS)
            continue
        if resp.status_code == 429 and attempts_429 < constant.MAX_429_RETRIES:
            attempts_429 += 1
            time.sleep(min(int(resp.headers.get('Retry-After', '5') or 5), 30))
            continue
        if resp.status_code in (200, 201, 202, 204):
            body = resp.json() if resp.content and 'json' in resp.headers.get('Content-Type', '') else None
            return resp.status_code, body
        code, message = _error_of(resp)
        if not raise_for_status:
            return resp.status_code, {'error': {'code': code, 'message': message}}
        if resp.status_code == 401:
            raise ConnectorError('Microsoft Graph rejected the app token (401). Re-enter the client secret. {0}'.format(message))
        if resp.status_code == 403:
            raise ConnectorError('Forbidden ({0}): the app lacks the permission for this operation. {1}'.format(code, message))
        if resp.status_code == 404:
            raise ConnectorError('Not found ({0}): {1}'.format(code or 'NotFound', message))
        raise ConnectorError('Microsoft Graph returned {0} ({1}): {2}'.format(resp.status_code, code, message))
