"""Preview and approve exact college UPN matches outside the web process."""
import argparse
from collections import Counter
import hashlib
from http.client import HTTPException
import json
import os
from pathlib import Path
import re
import urllib.error
import urllib.parse
import urllib.request

from flask import Flask

from . import db, sso


class ProvisioningError(Exception):
    pass


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _request(request):
    try:
        with urllib.request.build_opener(_NoRedirect).open(request, timeout=15) as response:
            data = json.loads(response.read(1048576))
    except urllib.error.HTTPError as exc:
        if exc.code == 404 and request.get_method() == 'GET':
            return None
        raise ProvisioningError(f'Directory request failed (HTTP {exc.code}). Retry later.') from None
    except (OSError, HTTPException, ValueError, RecursionError):
        raise ProvisioningError('Directory request failed. Check connectivity and retry.') from None
    if not isinstance(data, dict):
        raise ProvisioningError('Invalid directory response.')
    return data


def directory_lookup(tenant):
    client = os.getenv('MS_PROVISION_CLIENT_ID')
    secret = os.getenv('MS_PROVISION_CLIENT_SECRET')
    if not client or not secret or client.lower() == os.getenv('MICROSOFT_CLIENT_ID', '').lower():
        raise ProvisioningError('Configure a separate provisioning application and credential.')
    body = urllib.parse.urlencode({
        'client_id': client, 'client_secret': secret, 'grant_type': 'client_credentials',
        'scope': 'https://graph.microsoft.com/.default',
    }).encode()
    url = f'https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token'
    token = _request(urllib.request.Request(url, data=body)).get('access_token')
    if not isinstance(token, str) or not token or '\n' in token or '\r' in token:
        raise ProvisioningError('Missing provisioning access token.')

    def lookup(upn):
        path = urllib.parse.quote(upn, safe='')
        fields = 'id,userPrincipalName,userType,accountEnabled'
        request = urllib.request.Request(
            f'https://graph.microsoft.com/v1.0/users/{path}?$select={fields}',
            headers={'Authorization': 'Bearer ' + token})
        return _request(request)

    return lookup


def _roster():
    return [dict(row) for row in db.query(
        "SELECT id, role, is_active, roll, email, microsoft_identity, microsoft_provisioned_roll "
        "FROM users ORDER BY id")]


def preview(tenant, lookup):
    if not sso._is_tenant_guid(tenant):
        raise ProvisioningError('A college tenant GUID is required.')
    roster = _roster()
    db.get_db().rollback()  # Release the PostgreSQL snapshot before network requests.
    rolls = Counter((r['roll'] or '').strip().upper() for r in roster if r['role'] == 'student')
    owners = {r['microsoft_identity']: r['id'] for r in roster if r['microsoft_identity']}
    emails = Counter((r['email'] or '').lower() for r in roster)
    results = []
    for row in roster:
        if row['role'] != 'student' or not row['is_active']:
            continue
        roll = row['roll'] or ''
        item = dict(id=row['id'], roll=roll, identity=None, status='invalid-roll')
        results.append(item)
        if not re.fullmatch('[a-zA-Z0-9]+', roll) or rolls[roll.upper()] != 1:
            continue
        upn = roll.lower() + '@adityauniversity.in'
        item['upn'] = upn
        account = lookup(upn)
        if account is None:
            item['status'] = 'missing'
            continue
        if (account.get('userType') != 'Member' or account.get('accountEnabled') is not True
                or not isinstance(account.get('userPrincipalName'), str)
                or account['userPrincipalName'].lower() != upn
                or not sso._is_tenant_guid(account.get('id'))):
            item['status'] = 'directory-review'
            continue
        identity = tenant.lower() + '/' + account['id'].lower()
        item['identity'] = identity
        email = (row['email'] or '').lower()
        if (row['microsoft_identity'] not in (None, identity)
                or row['microsoft_provisioned_roll'] not in (None, roll)
                or owners.get(identity, row['id']) != row['id']
                or email not in ('', upn) or emails[upn] > int(email == upn)):
            item['status'] = 'conflict'
        elif row['microsoft_identity'] == identity and row['microsoft_provisioned_roll'] == roll:
            item['status'] = 'verified'
        else:
            item['status'] = 'ready'
    counts = Counter(item['identity'] for item in results if item['identity'])
    for item in results:
        if counts[item['identity']] > 1:
            item['status'] = 'conflict'
    digest = hashlib.sha256(json.dumps([roster, results], sort_keys=True).encode()).hexdigest()
    return roster, results, digest


def apply_reviewed(batch, approval):
    roster, results, digest = batch
    if approval != digest:
        raise ProvisioningError('Review fingerprint changed. Preview again.')
    conn = db.get_db()
    try:
        if db.using_postgres():
            conn.execute('LOCK TABLE users IN SHARE ROW EXCLUSIVE MODE')
        else:
            conn.execute('BEGIN IMMEDIATE')
        if _roster() != roster:
            raise ProvisioningError('Roster changed. Preview again.')
        for item in results:
            if item['status'] == 'ready':
                conn.execute('UPDATE users SET microsoft_identity=?, microsoft_provisioned_roll=?, '
                             'email=?, email_verified=1 WHERE id=?',
                             (item['identity'], item['roll'], item['upn'], item['id']))
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply', metavar='REVIEWED_SHA256')
    args = parser.parse_args()
    tenant = os.getenv('MICROSOFT_TENANT_ID', '').strip()
    if not sso._is_tenant_guid(tenant):
        parser.error('Configure MICROSOFT_TENANT_ID with the college GUID.')
    target = os.getenv('DATABASE_URL') or os.getenv('SUPABASE_DB_URL') or os.getenv('FEEDBACK_DB')
    if not target or not (db.pg.is_postgres_url(target) or Path(target).is_file()):
        parser.error('Select an existing migrated database explicitly.')
    app = Flask(__name__)
    app.config['DATABASE'] = target
    db.init_app(app)
    with app.app_context():
        try:
            batch = preview(tenant, directory_lookup(tenant))
            if args.apply:
                apply_reviewed(batch, args.apply)
                print('Applied ready matches.')
            else:
                for item in batch[1]:
                    print(json.dumps(item))
                print('Review fingerprint', batch[2])
            print(dict(Counter(item['status'] for item in batch[1])))
        except ProvisioningError as exc:
            parser.error(str(exc))


if __name__ == '__main__':
    main()
