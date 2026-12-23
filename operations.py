"""Operations for the Microsoft Intune connector (v2, 2.0.0).

Every operation validates its input against typed/models.py before any network
call, sends one Graph request (paging for the list), and maps the result to its
output model. Device actions return the Graph status (204 accepted) and never
treat an error status as success.
"""
import re

from pydantic import ValidationError

from connectors.core.connector import ConnectorError, get_logger

from . import constant
from .graph import request
from .typed import models as M

logger = get_logger('microsoft-intune-v2')

GUID = re.compile(r'^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$')
MAX_PAGES = 20


def _validate(model, params):
    try:
        return model.model_validate(params or {})
    except ValidationError as err:
        first = err.errors()[0]
        field = '.'.join(str(x) for x in first.get('loc', ())) or 'input'
        raise ConnectorError('Invalid input: {0}: {1}'.format(field, first.get('msg')))


def _device_path(device_id):
    if not GUID.match(device_id):
        raise ConnectorError('managedDeviceId must be a GUID')
    return '/deviceManagement/managedDevices/' + device_id


def list_managed_devices(config, params, **kwargs):
    _validate(M.EmptyIn, params)
    path = '/deviceManagement/managedDevices'
    items = []
    for _ in range(MAX_PAGES):
        _, body = request(config, 'GET', path)
        body = body or {}
        items.extend(body.get('value', []))
        next_link = body.get('@odata.nextLink')
        if not next_link:
            break
        path = next_link.split('/v1.0', 1)[1] if '/v1.0' in next_link else next_link
    return M.ManagedDeviceList(value=items, count=len(items)).model_dump()


def get_managed_device_details(config, params, **kwargs):
    p = _validate(M.ManagedDeviceIn, params)
    _, body = request(config, 'GET', _device_path(p.managedDeviceId))
    return M.ManagedDevice.model_validate(body or {}).model_dump()


def get_managed_device_options(config, params, **kwargs):
    """Device names for the Managed Device ID dropdowns: "name [id]", one page, at most 200 devices."""
    p = _validate(M.PickerIn, params)
    _, body = request(config, 'GET', '/deviceManagement/managedDevices',
                      params={'$select': 'id,deviceName', '$top': p.top})
    rows = (body or {}).get('value', [])
    return ['{0} [{1}]'.format(str(r.get('deviceName') or '').strip() or r['id'], r['id'])
            for r in rows if r.get('id')]


def _action(name):
    segment, body_field = constant.ACTIONS[name]

    def run(config, params, **kwargs):
        model = M.ACTION_INPUTS[name]
        p = _validate(model, params)
        body = {body_field: getattr(p, body_field)} if body_field else None
        status, _ = request(config, 'POST', _device_path(p.managedDeviceId) + '/' + segment, json_body=body)
        return M.OPERATION_MODELS[name][1](managedDeviceId=p.managedDeviceId, action=name, http_status=status,
                                           accepted=status in (200, 202, 204)).model_dump()
    run.__name__ = name
    return run


def execute_api_request(config, params, **kwargs):
    p = _validate(M.ExecuteApiRequestIn, params)
    endpoint = p.endpoint.strip()
    if not endpoint.startswith(constant.ALLOWED_PREFIX) or '..' in endpoint:
        raise ConnectorError('endpoint must start with /deviceManagement/ and contain no ..')
    status, body = request(config, 'GET', endpoint, params=p.query or None, raise_for_status=False)
    return M.ExecuteApiRequestOut(status_code=status, body=body).model_dump()


def check_health_ex(config):
    request(config, 'GET', '/deviceManagement/managedDevices', params={'$top': '1'})
    return True


operations = {'list_managed_devices': list_managed_devices,
              'get_managed_device_details': get_managed_device_details,
              'execute_api_request': execute_api_request}
for _name in constant.ACTIONS:
    operations[_name] = _action(_name)
operations['get_managed_device_options'] = get_managed_device_options

# Endpoint-security policies, scratch groups and device membership (policies.py).
from . import policies as _policies  # noqa: E402

operations.update(_policies.OPERATIONS)
