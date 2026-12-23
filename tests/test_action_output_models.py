"""Every device action has its own typed output model, and what the connector returns validates against it."""

import importlib
import json
from pathlib import Path

import pytest

from test_base_url_override import package, stub  # noqa: F401  (the fixture)

MAPPINGS = Path(__file__).resolve().parent / 'mockpack' / 'mappings'
BASE = {'tenant_id': 'tenant-1', 'client_id': 'app', 'client_secret': 'secret-1', 'resource': 'https://graph.microsoft.com'}
DEVICE = '11111111-2222-3333-4444-555555555555'
EXTRA = {'clean_windows_device': {'keepUserData': True}, 'delete_user_from_shared_apple_device': {'userPrincipalName': 'a@b.example'},
         'windows_defender_scan': {'quickScan': True},
         'update_windows_device_account': {'updateWindowsDeviceAccountActionParameter': {'deviceAccount': {'password': 'x'}}}}


def _mods(package):
    return (importlib.import_module(package.__name__ + '.typed.models'), importlib.import_module(package.__name__ + '.operations'),
            importlib.import_module(package.__name__ + '.constant'))


def test_each_action_has_its_own_output_model(package):
    models, _, constant = _mods(package)
    outs = [models.OPERATION_MODELS[op][1] for op in constant.ACTIONS]
    assert len(outs) == len(constant.ACTIONS) == len({o for o in outs}), 'one distinct output model per action'
    for op in constant.ACTIONS:
        assert models.OPERATION_MODELS[op][1](managedDeviceId=DEVICE, action=op, http_status=204, accepted=True)
        other = next(a for a in constant.ACTIONS if a != op)
        with pytest.raises(Exception):
            models.OPERATION_MODELS[op][1](managedDeviceId=DEVICE, action=other, http_status=204, accepted=True)


@pytest.mark.parametrize('op', ['retire_device', 'wipe_device', 'reset_passcode_of_device', 'remote_lock_of_device',
                                'request_remote_assistance_of_device', 'disable_lost_mode_of_device', 'locate_device',
                                'bypass_activation_lock_of_device', 'reboot_device', 'shutdown_device',
                                'recover_passcode_of_device', 'clean_windows_device', 'logout_shared_apple_device_active_user',
                                'delete_user_from_shared_apple_device', 'sync_device', 'windows_defender_scan',
                                'windows_defender_update_signature', 'update_windows_device_account'])
def test_the_connector_result_validates_against_the_action_model(package, stub, op):
    models, ops, constant = _mods(package)
    segment = constant.ACTIONS[op][0]
    stub.route('POST', r'/graph/v1\.0/deviceManagement/managedDevices/%s/%s' % (DEVICE, segment), None, status=204)
    config = {**BASE, 'auth_base_url': stub.url + '/login', 'api_base_url': stub.url + '/graph/'}
    result = ops.operations[op](config, {'managedDeviceId': DEVICE, **EXTRA.get(op, {})})
    models.OPERATION_MODELS[op][1].model_validate(result)
    assert result == {'managedDeviceId': DEVICE, 'action': op, 'http_status': 204, 'accepted': True}


def test_recorded_action_mocks_agree_with_the_model():
    """A recorded or derived success stub for an action answers 204, the status the model reports as accepted."""
    seen = 0
    for f in MAPPINGS.glob('*--ok-*.json'):
        meta = json.loads(f.read_text())['metadata']['mockpack']
        if meta['operation'] in ('retire_device', 'wipe_device', 'sync_device', 'reboot_device') and meta['kind'] == 'success':
            req = json.loads(f.read_text())['request']
            if req['method'] == 'POST' and '/oauth2/' not in json.dumps(req):  # not the sign-in call
                assert json.loads(f.read_text())['response']['status'] == 204
                seen += 1
    assert seen
