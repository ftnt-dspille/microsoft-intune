"""App-only (client credentials) token for Microsoft Graph, cached per tenant and client.

A 401 from Graph drops the cached token; the caller retries once with a fresh
token read from the current config (so a rotated client secret is picked up on
the next call after it is re-entered).
"""
import hashlib
import time

from urllib.parse import urlsplit

import requests

from connectors.core.connector import ConnectorError, get_logger

from . import constant

logger = get_logger('microsoft-intune-v2')

_cache = {}


def _key(config):
    raw = "{0}|{1}|{2}".format(config.get('tenant_id', ''), config.get('client_id', ''), config.get('client_secret', ''))
    if config.get('auth_base_url'):
        raw += "|" + str(config.get('auth_base_url'))
    return hashlib.sha256(raw.encode()).hexdigest()


def override_base(value, default, label):
    """The base URL of an optional override field. Empty means the real service (``default``); anything else
    must be an http(s) URL with no credentials, query or fragment, so a mock server or proxy can stand in."""
    value = str(value or '').strip()
    if not value:
        return default
    try:
        parts = urlsplit(value)
        valid = (parts.scheme in ('http', 'https') and bool(parts.hostname) and not parts.username
                 and not parts.password and not parts.query and not parts.fragment)
    except ValueError:
        valid = False
    if not valid:
        raise ConnectorError('{0} must be an http or https URL without credentials, query or fragment: {1!r}'
                             .format(label, value))
    return value.rstrip('/')


def login_base(config):
    return override_base(config.get('auth_base_url'), constant.LOGIN_BASE, 'Authority base URL (override)')


def graph_base(config):
    return override_base(config.get('api_base_url'), constant.GRAPH_BASE, 'API base URL (override)')


def check_resource(config):
    resource = (config.get('resource') or constant.GRAPH_BASE).rstrip('/')
    if resource != constant.GRAPH_BASE:
        raise ConnectorError('Server URL must be {0}'.format(constant.GRAPH_BASE))
    return resource


def get_token(config, force=False):
    for field in ('tenant_id', 'client_id', 'client_secret'):
        if not config.get(field):
            raise ConnectorError('Configuration is missing {0}'.format(field))
    key = _key(config)
    cached = _cache.get(key)
    if cached and not force and cached['expires_at'] > time.time() + 60:
        return cached['token']
    url = '{0}/{1}/oauth2/v2.0/token'.format(login_base(config), config['tenant_id'])
    try:
        resp = requests.post(url, data={
            'grant_type': 'client_credentials',
            'client_id': config['client_id'],
            'client_secret': config['client_secret'],
            'scope': constant.SCOPE,
        }, verify=bool(config.get('verify_ssl', True)), timeout=constant.REQUEST_TIMEOUT)
    except requests.exceptions.RequestException as err:
        raise ConnectorError('Could not reach the login service: {0}'.format(err))
    body = resp.json() if resp.content else {}
    if resp.status_code != 200 or 'access_token' not in body:
        err = body.get('error_description') or body.get('error') or 'HTTP {0}'.format(resp.status_code)
        raise ConnectorError('Token request failed: {0}'.format(str(err).split('\r\n')[0][:300]))
    _cache[key] = {'token': body['access_token'], 'expires_at': time.time() + int(body.get('expires_in', 3600))}
    return _cache[key]['token']


def drop_token(config):
    _cache.pop(_key(config), None)
