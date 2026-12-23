"""Endpoint-security policy, scratch group and device-membership operations (v2).

Policies are Intune settings-catalog policies (Graph beta configurationPolicies),
assigned to Entra security groups. Devices get policies through group membership.
Every write is refused unless the target object's display name starts with
SCRATCH_PREFIX, so a playbook cannot change a tenant default or another team's
policy. Dropdown operations return "Name [id]" strings; the action side accepts
that or a bare GUID (the bare id is sent to Graph).
"""
import re

from pydantic import ValidationError

from connectors.core.connector import ConnectorError, get_logger

from .auth import graph_base
from .graph import request
from .typed import policy_models as P

logger = get_logger('microsoft-intune-v2')

SCRATCH_PREFIX = 'SOC Scratch'
GUID = re.compile(r'^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$')
BRACKET_ID = re.compile(r'\[([0-9a-fA-F-]{36})\]\s*$')
MAX_PAGES = 20
# Intune PolicyStatus codes (settings-catalog non-compliance report). Labels are from the Intune UI.
POLICY_STATUS = {0: 'unknown', 1: 'notApplicable', 2: 'succeeded', 3: 'error', 4: 'conflict'}


def _validate(model, params):
    try:
        return model.model_validate(params or {})
    except ValidationError as err:
        first = err.errors()[0]
        field = '.'.join(str(x) for x in first.get('loc', ())) or 'input'
        raise ConnectorError('Invalid input: {0}: {1}'.format(field, first.get('msg')))


def _id(value, field):
    """Accept a bare GUID or a dropdown value 'Name [GUID]'."""
    text = str(value or '').strip()
    m = BRACKET_ID.search(text)
    if m:
        text = m.group(1)
    if not GUID.match(text):
        raise ConnectorError('{0} must be a GUID or a "Name [GUID]" choice'.format(field))
    return text


def _scratch(name, what):
    if not str(name or '').startswith(SCRATCH_PREFIX):
        raise ConnectorError('Refused: {0} "{1}" is not a "{2}" object. Writes are limited to scratch objects.'
                             .format(what, name, SCRATCH_PREFIX))


def _paged(config, path, beta=False, params=None):
    items, first = [], True
    for _ in range(MAX_PAGES):
        _, body = request(config, 'GET', path, params=params if first else None, beta=beta)
        first = False
        body = body or {}
        items.extend(body.get('value', []))
        nxt = body.get('@odata.nextLink')
        if not nxt:
            break
        marker = '/beta' if beta else '/v1.0'
        path = nxt.split(marker, 1)[1] if marker in nxt else nxt
    return items


def _get_policy(config, policy_id):
    _, body = request(config, 'GET', '/deviceManagement/configurationPolicies/' + policy_id, beta=True)
    return body or {}


def _assigned_groups(config, policy_id):
    items = _paged(config, '/deviceManagement/configurationPolicies/%s/assignments' % policy_id, beta=True)
    out = []
    for a in items:
        gid = (a.get('target') or {}).get('groupId')
        if gid and gid not in out:
            out.append(gid)
    return out


def _set_assignments(config, policy_id, group_ids):
    body = {'assignments': [{'target': {'@odata.type': '#microsoft.graph.groupAssignmentTarget', 'groupId': g}}
                            for g in group_ids]}
    status, _ = request(config, 'POST', '/deviceManagement/configurationPolicies/%s/assign' % policy_id,
                        json_body=body, beta=True)
    return status


def _summary(p):
    tref = p.get('templateReference') or {}
    return {'id': p.get('id'), 'name': p.get('name'), 'description': p.get('description'),
            'platforms': p.get('platforms'), 'technologies': p.get('technologies'),
            'settingCount': p.get('settingCount'), 'templateDisplayName': tref.get('templateDisplayName'),
            'templateFamily': tref.get('templateFamily')}


# --- policies ---------------------------------------------------------------

def list_endpoint_security_policies(config, params, **kwargs):
    p = _validate(P.TopIn, params)
    items = _paged(config, '/deviceManagement/configurationPolicies', beta=True, params={'$top': str(p.top)})
    rows = [_summary(x) for x in items][:p.top]
    return P.PolicyList(value=rows, count=len(rows)).model_dump()


def get_endpoint_security_policy(config, params, **kwargs):
    p = _validate(P.PolicyIn, params)
    pid = _id(p.policyId, 'policyId')
    pol = _get_policy(config, pid)
    _, sbody = request(config, 'GET', '/deviceManagement/configurationPolicies/%s/settings' % pid, beta=True)
    settings = (sbody or {}).get('value', [])
    out = _summary(pol)
    out.update({'settings': settings, 'assignedGroupIds': _assigned_groups(config, pid)})
    return P.PolicyDetail.model_validate(out).model_dump()


def list_endpoint_security_templates(config, params, **kwargs):
    _validate(P.TopIn, params)
    items = _paged(config, '/deviceManagement/configurationPolicyTemplates', beta=True, params={'$top': '100'})
    rows = []
    for t in items:
        if 'windows10' not in str(t.get('platforms', '')):
            continue
        rows.append({'id': t.get('id'), 'displayName': t.get('displayName'),
                     'templateFamily': t.get('templateFamily') or t.get('templateType'),
                     'platforms': t.get('platforms'), 'technologies': t.get('technologies')})
    return P.TemplateList(value=rows, count=len(rows)).model_dump()


def create_endpoint_security_policy(config, params, **kwargs):
    p = _validate(P.CreatePolicyIn, params)
    _scratch(p.name, 'policy')
    import json
    if isinstance(p.settingsJson, str):
        try:
            settings = json.loads(p.settingsJson)
        except ValueError:
            raise ConnectorError('settingsJson must be a JSON array of Graph settingInstance objects')
    else:
        settings = p.settingsJson
    if not isinstance(settings, list) or not settings:
        raise ConnectorError('settingsJson must be a non-empty JSON array')
    body = {'name': p.name, 'description': p.description, 'platforms': p.platforms,
            'technologies': p.technologies, 'templateReference': {'templateId': p.templateId},
            'settings': settings}
    _, created = request(config, 'POST', '/deviceManagement/configurationPolicies', json_body=body, beta=True)
    created = created or {}
    return P.PolicyChange(policyId=created.get('id', ''), name=created.get('name'), action='create',
                          accepted=bool(created.get('id')), assignedGroupIds=[]).model_dump()


def delete_endpoint_security_policy(config, params, **kwargs):
    p = _validate(P.PolicyIn, params)
    pid = _id(p.policyId, 'policyId')
    pol = _get_policy(config, pid)
    _scratch(pol.get('name'), 'policy')
    status, _ = request(config, 'DELETE', '/deviceManagement/configurationPolicies/' + pid, beta=True)
    return P.PolicyChange(policyId=pid, name=pol.get('name'), action='delete',
                          accepted=status in (200, 202, 204)).model_dump()


def assign_endpoint_security_policy(config, params, **kwargs):
    p = _validate(P.AssignIn, params)
    pid, gid = _id(p.policyId, 'policyId'), _id(p.groupId, 'groupId')
    pol = _get_policy(config, pid)
    _scratch(pol.get('name'), 'policy')
    group = _group(config, gid)
    groups = _assigned_groups(config, pid)
    if gid not in groups:
        groups.append(gid)
    status = _set_assignments(config, pid, groups)
    return P.PolicyChange(policyId=pid, name=pol.get('name'), action='assign:' + group.get('displayName', ''),
                          accepted=status in (200, 204), assignedGroupIds=groups).model_dump()


def unassign_endpoint_security_policy(config, params, **kwargs):
    p = _validate(P.AssignIn, params)
    pid, gid = _id(p.policyId, 'policyId'), _id(p.groupId, 'groupId')
    pol = _get_policy(config, pid)
    _scratch(pol.get('name'), 'policy')
    groups = [g for g in _assigned_groups(config, pid) if g != gid]
    status = _set_assignments(config, pid, groups)
    return P.PolicyChange(policyId=pid, name=pol.get('name'), action='unassign', accepted=status in (200, 204),
                          assignedGroupIds=groups).model_dump()


def get_endpoint_security_policy_status(config, params, **kwargs):
    p = _validate(P.PolicyDeviceStatusIn, params)
    pid = _id(p.policyId, 'policyId')
    body = {'select': ['DeviceName', 'PolicyStatus'], 'filter': "(PolicyId eq '%s')" % pid,
            'skip': 0, 'top': 200}
    _, rep = request(config, 'POST', '/deviceManagement/reports/getConfigurationPolicyNonComplianceReport',
                     json_body=body, beta=True)
    rep = rep or {}
    schema = [c.get('Column') for c in rep.get('Schema', [])]
    rows = [dict(zip(schema, v)) for v in rep.get('Values', [])]
    for r in rows:
        r['PolicyStatusLabel'] = POLICY_STATUS.get(r.get('PolicyStatus'), 'unmapped')
    if p.deviceName:
        rows = [r for r in rows if (r.get('DeviceName') or '').lower() == p.deviceName.lower()]
    note = ('Intune reports a row per device with a non-succeeded policy state. A device with no row '
            'has no reported problem; check the device record for a succeeded state.')
    return P.PolicyDeviceStatusOut(policyId=pid, deviceName=p.deviceName, count=len(rows), rows=rows,
                                   reported=rep.get('TotalRowCount') is not None, note=note).model_dump()


# --- groups and membership ---------------------------------------------------

def _group(config, gid):
    _, body = request(config, 'GET', '/groups/%s?$select=id,displayName,securityEnabled' % gid)
    return body or {}


def list_scratch_groups(config, params, **kwargs):
    _validate(P.TopIn, params)
    items = _paged(config, '/groups', params={'$filter': "startswith(displayName,'%s')" % SCRATCH_PREFIX,
                                              '$select': 'id,displayName,securityEnabled', '$top': '100'})
    rows = [{'id': g['id'], 'displayName': g.get('displayName'), 'securityEnabled': g.get('securityEnabled')}
            for g in items]
    return P.GroupList(value=rows, count=len(rows)).model_dump()


def create_scratch_group(config, params, **kwargs):
    p = _validate(P.GroupIn, params)
    _scratch(p.displayName, 'group')
    nick = re.sub(r'[^a-z0-9]', '', p.displayName.lower())[:60] or 'socscratch'
    body = {'displayName': p.displayName, 'mailNickname': nick, 'mailEnabled': False,
            'securityEnabled': True, 'groupTypes': []}
    _, created = request(config, 'POST', '/groups', json_body=body)
    created = created or {}
    return P.ScratchGroupOut(id=created.get('id', ''), displayName=created.get('displayName', p.displayName)).model_dump()


def list_group_members(config, params, **kwargs):
    p = _validate(P.GroupIdIn, params)
    gid = _id(p.groupId, 'groupId')
    items = _paged(config, '/groups/%s/members?$select=id,displayName' % gid)
    return P.GroupMemberList(value=items, count=len(items)).model_dump()


def _member_check(config, params):
    p = _validate(P.GroupMemberIn, params)
    gid, did = _id(p.groupId, 'groupId'), _id(p.deviceId, 'deviceId')
    _scratch(_group(config, gid).get('displayName'), 'group')
    return gid, did


def add_device_to_group(config, params, **kwargs):
    gid, did = _member_check(config, params)
    body = {'@odata.id': graph_base(config) + '/v1.0/directoryObjects/' + did}
    try:
        status, _ = request(config, 'POST', '/groups/%s/members/$ref' % gid, json_body=body)
    except ConnectorError as err:
        # Graph answers 400 "added object references already exist" for a device that is already a
        # member. The group already holds the device, so the add has the effect it asked for.
        if 'already exist' not in str(err):
            raise
        return P.GroupChange(groupId=gid, deviceId=did, action='add', accepted=True,
                             alreadyMember=True).model_dump()
    return P.GroupChange(groupId=gid, deviceId=did, action='add', accepted=status in (200, 204)).model_dump()


def remove_device_from_group(config, params, **kwargs):
    gid, did = _member_check(config, params)
    status, _ = request(config, 'DELETE', '/groups/%s/members/%s/$ref' % (gid, did))
    return P.GroupChange(groupId=gid, deviceId=did, action='remove', accepted=status in (200, 204)).model_dump()


def resolve_entra_device(config, params, **kwargs):
    p = _validate(P.ResolveDeviceIn, params)
    name = p.deviceName.replace("'", "''")
    _, body = request(config, 'GET', '/devices', params={'$filter': "displayName eq '%s'" % name,
                                                          '$select': 'id,displayName,operatingSystem'})
    hits = (body or {}).get('value', [])
    if not hits:
        return P.DeviceFound(found=False).model_dump()
    d = hits[0]
    return P.DeviceFound(found=True, deviceId=d.get('id'), displayName=d.get('displayName'),
                         operatingSystem=d.get('operatingSystem')).model_dump()


# --- dropdowns ----------------------------------------------------------------

def _options(items, label, key='id'):
    return ['%s [%s]' % (i.get(label) or i.get(key), i[key]) for i in items if i.get(key)]


def get_endpoint_security_policy_options(config, params, **kwargs):
    items = _paged(config, '/deviceManagement/configurationPolicies', beta=True, params={'$top': '100'})
    return _options(items, 'name')


def get_endpoint_security_template_options(config, params, **kwargs):
    items = _paged(config, '/deviceManagement/configurationPolicyTemplates', beta=True, params={'$top': '100'})
    return _options([t for t in items if 'windows10' in str(t.get('platforms', ''))], 'displayName')


def get_scratch_group_options(config, params, **kwargs):
    items = _paged(config, '/groups', params={'$filter': "startswith(displayName,'%s')" % SCRATCH_PREFIX,
                                              '$select': 'id,displayName', '$top': '100'})
    return _options(items, 'displayName')


def get_entra_device_options(config, params, **kwargs):
    top = int((params or {}).get('top', 50))
    if top < 1 or top > 200:
        raise ConnectorError('top must be between 1 and 200')
    _, body = request(config, 'GET', '/devices', params={'$select': 'id,displayName', '$top': str(top)})
    return _options((body or {}).get('value', []), 'displayName')


OPERATIONS = {
    'list_endpoint_security_policies': list_endpoint_security_policies,
    'get_endpoint_security_policy': get_endpoint_security_policy,
    'list_endpoint_security_templates': list_endpoint_security_templates,
    'create_endpoint_security_policy': create_endpoint_security_policy,
    'delete_endpoint_security_policy': delete_endpoint_security_policy,
    'assign_endpoint_security_policy': assign_endpoint_security_policy,
    'unassign_endpoint_security_policy': unassign_endpoint_security_policy,
    'get_endpoint_security_policy_status': get_endpoint_security_policy_status,
    'list_scratch_groups': list_scratch_groups,
    'create_scratch_group': create_scratch_group,
    'list_group_members': list_group_members,
    'add_device_to_group': add_device_to_group,
    'remove_device_from_group': remove_device_from_group,
    'resolve_entra_device': resolve_entra_device,
    'get_endpoint_security_policy_options': get_endpoint_security_policy_options,
    'get_endpoint_security_template_options': get_endpoint_security_template_options,
    'get_scratch_group_options': get_scratch_group_options,
    'get_entra_device_options': get_entra_device_options,
}

OPERATION_MODELS = P.OPERATION_MODELS
