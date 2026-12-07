"""Google / Microsoft sign-in used to verify a user's e-mail address.

Student Microsoft sign-in requires a college tenant and a linked directory object.
Students can link their college sign-in name on first login or be provisioned in advance.

Configuration (environment variables; a provider is off unless both are set):

* ``GOOGLE_CLIENT_ID`` / ``GOOGLE_CLIENT_SECRET``
* ``GOOGLE_HOSTED_DOMAIN``   optional, e.g. ``aditya.ac.in``; only that Workspace
                              domain is accepted when set.
* ``MICROSOFT_CLIENT_ID`` / ``MICROSOFT_CLIENT_SECRET``
* ``MICROSOFT_TENANT_ID``    optional. A tenant GUID restricts sign-in to the
                              college's Microsoft tenant. Unset (or ``common``)
                              accepts any Microsoft account, including personal
                              Outlook.com ones, so set it in production.

Microsoft ID tokens are verified against tenant signing keys before their claims are used.
"""
import base64
import hmac
import json
import os
import re
import threading
import time
import urllib.parse
import urllib.request
from http.client import HTTPException

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa


GOOGLE = 'google'
MICROSOFT = 'microsoft'
PROVIDERS = (GOOGLE, MICROSOFT)
_TIMEOUT = 10


class SSOError(Exception):
    """A sign-in could not be used to verify an e-mail (message is user-facing)."""


def _cfg(name):
    return (os.environ.get(name) or '').strip()


def client_credentials(provider):
    if provider == GOOGLE:
        return _cfg('GOOGLE_CLIENT_ID'), _cfg('GOOGLE_CLIENT_SECRET')
    if provider == MICROSOFT:
        return _cfg('MICROSOFT_CLIENT_ID'), _cfg('MICROSOFT_CLIENT_SECRET')
    return '', ''


def enabled(provider):
    client_id, secret = client_credentials(provider)
    return bool(provider in PROVIDERS and client_id and secret)


def enabled_providers():
    return [p for p in PROVIDERS if enabled(p)]


def student_microsoft_ready():
    """Microsoft sign-in for students needs the college tenant GUID.

    Without it the multi-tenant endpoint would accept an e-mail claim from any Azure
    tenant, which proves nothing about who the student is.
    """
    return enabled(MICROSOFT) and _is_tenant_guid(_microsoft_tenant())


def providers_for(role):
    """Sign-in options offered to a role. Students: college Microsoft account only."""
    if role == 'student':
        return [MICROSOFT] if student_microsoft_ready() else []
    return enabled_providers()


RECOVERY_ROLES = ('student', 'hod', 'dean')


def recovery_providers_for(role):
    """Sign-in options for lost-device recovery (Student/Teacher/HOD/Dean; never Admin).

    Stricter than :func:`providers_for`: Microsoft is offered to EVERY role only when the
    college tenant GUID is configured (otherwise a token from any Azure tenant could carry
    any e-mail). Google is for staff only, when enabled; ``verified_email`` still requires
    ``email_verified`` and the optional hosted domain. Students: college Microsoft only.
    """
    if role not in RECOVERY_ROLES:
        return []
    out = [MICROSOFT] if student_microsoft_ready() else []
    if role != 'student' and enabled(GOOGLE):
        out.append(GOOGLE)
    return out


def _microsoft_tenant():
    return _cfg('MICROSOFT_TENANT_ID') or 'common'


def _is_tenant_guid(value):
    return isinstance(value, str) and bool(re.fullmatch(
        r'[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}', value))


def matches_state(expected, actual):
    return (isinstance(expected, str) and bool(expected) and expected.isascii()
            and isinstance(actual, str) and actual.isascii()
            and hmac.compare_digest(expected, actual))


def authorize_url(provider, redirect_uri, state, nonce, login_hint=None):
    client_id, _ = client_credentials(provider)
    params = {
        'client_id': client_id,
        'redirect_uri': redirect_uri,
        'response_type': 'code',
        'scope': 'openid email profile',
        'state': state,
        'nonce': nonce,
    }
    if provider == GOOGLE:
        base = 'https://accounts.google.com/o/oauth2/v2/auth'
        params['prompt'] = 'select_account'
        domain = _cfg('GOOGLE_HOSTED_DOMAIN')
        if domain:
            params['hd'] = domain
    elif provider == MICROSOFT:
        base = f'https://login.microsoftonline.com/{_microsoft_tenant()}/oauth2/v2.0/authorize'
        params['prompt'] = 'select_account'
        if login_hint:
            params['login_hint'] = login_hint
    else:
        raise SSOError('Unknown sign-in provider.')
    return base + '?' + urllib.parse.urlencode(params)


def _token_endpoint(provider):
    if provider == GOOGLE:
        return 'https://oauth2.googleapis.com/token'
    return f'https://login.microsoftonline.com/{_microsoft_tenant()}/oauth2/v2.0/token'


_KEY_LOCK = threading.Lock()
_KEY_CACHE = {}


def _unpack(segment):
    return base64.b64decode(segment + '=' * (-len(segment) % 4), altchars=b'-_', validate=True)


def _signing_key(kid, tenant):
    # Trust only the configured Microsoft host. Limit unknown-kid refreshes.
    authority = _microsoft_tenant()
    with _KEY_LOCK:
        stamp, keys = _KEY_CACHE.get(authority, (-float('inf'), []))
        age = time.monotonic() - stamp
        if age >= 3600 or (age >= 60 and not any(k.get('kid') == kid for k in keys)):
            url = f'https://login.microsoftonline.com/{authority}/discovery/v2.0/keys'
            with urllib.request.urlopen(url, timeout=_TIMEOUT) as response:
                keys = json.loads(response.read(1048576))['keys']
            if not isinstance(keys, list) or not all(isinstance(k, dict) for k in keys):
                raise ValueError('Invalid key set')
            _KEY_CACHE[authority] = time.monotonic(), keys
    issuer = f'https://login.microsoftonline.com/{tenant}/v2.0'
    for key in keys:
        if (key.get('kid') == kid and key.get('kty') == 'RSA'
                and key.get('use', 'sig') == 'sig' and key.get('alg', 'RS256') == 'RS256'
                and key.get('issuer', issuer) in (issuer, issuer.replace(tenant, '{tenantid}'))):
            n = int.from_bytes(_unpack(key['n']), 'big')
            e = int.from_bytes(_unpack(key['e']), 'big')
            if n.bit_length() >= 2048:
                return rsa.RSAPublicNumbers(e, n).public_key()
    raise ValueError('Unknown signing key')


def _decode_jwt_payload(token, provider):
    try:
        if not isinstance(token, str) or len(token) > 65536:
            raise ValueError('Invalid token')
        head, payload, signature = token.split('.')
        claims = json.loads(_unpack(payload))
        if not isinstance(claims, dict):
            raise ValueError('Invalid claims')
        if provider == MICROSOFT:
            header = json.loads(_unpack(head))
            tenant = claims.get('tid')
            if (not _is_tenant_guid(tenant) or not isinstance(header, dict)
                    or header.get('alg') != 'RS256' or not isinstance(header.get('kid'), str)
                    or not header['kid'] or header.get('crit')):
                raise ValueError('Invalid Microsoft token')
            key = _signing_key(header['kid'], tenant)
            key.verify(_unpack(signature), (head + '.' + payload).encode('ascii'),
                       padding.PKCS1v15(), hashes.SHA256())
        return claims
    except (ValueError, KeyError, TypeError, OSError, HTTPException, RecursionError, OverflowError, InvalidSignature) as exc:
        raise SSOError('The sign-in response was not valid. Please try again.') from exc


def fetch_claims(provider, code, redirect_uri):
    """Exchange an authorization code for the ID-token claims.

    Raises SSOError if the provider refuses the code or the request fails.
    """
    client_id, secret = client_credentials(provider)
    body = urllib.parse.urlencode({
        'client_id': client_id,
        'client_secret': secret,
        'code': code,
        'redirect_uri': redirect_uri,
        'grant_type': 'authorization_code',
    }).encode()
    req = urllib.request.Request(_token_endpoint(provider), data=body,
                                 headers={'Content-Type': 'application/x-www-form-urlencoded'})
    try:
        with urllib.request.urlopen(req, timeout=_TIMEOUT) as resp:
            data = json.loads(resp.read(1048576).decode())
    except (OSError, HTTPException, ValueError, RecursionError):
        raise SSOError('We could not reach the sign-in provider. Please try again.')
    id_token = data.get('id_token') if isinstance(data, dict) else None
    if not id_token:
        raise SSOError('The sign-in provider did not return your identity. Please try again.')
    return _decode_jwt_payload(id_token, provider)


def _validate_claims(provider, claims, expected_nonce, expected_client_id):
    if not isinstance(claims, dict) or not matches_state(expected_nonce, claims.get('nonce')):
        raise SSOError('This sign-in link has expired. Please try again.')
    aud = claims.get('aud')
    audiences = aud if isinstance(aud, list) else [aud]
    if expected_client_id not in audiences:
        raise SSOError('The sign-in response was for a different application.')

    if provider == GOOGLE:
        if claims.get('iss') not in ('https://accounts.google.com', 'accounts.google.com'):
            raise SSOError('The sign-in response was not from Google.')
        if str(claims.get('email_verified')).lower() != 'true':
            raise SSOError('Google has not verified this email address. Use another account.')
        domain = _cfg('GOOGLE_HOSTED_DOMAIN').lower()
        if domain and (claims.get('hd') or '').lower() != domain:
            raise SSOError(f'Please sign in with your {domain} Google account.')
    else:
        tenant = _microsoft_tenant()
        tid = claims.get('tid')
        if not _is_tenant_guid(tid) or (_is_tenant_guid(tenant) and tid.lower() != tenant.lower()):
            raise SSOError('Please sign in with your college Microsoft account.')
        now = time.time()
        if (claims.get('iss') != f'https://login.microsoftonline.com/{tid}/v2.0'
                or audiences != [expected_client_id]
                or claims.get('azp', expected_client_id) != expected_client_id
                or not isinstance(claims.get('sub'), str) or not claims['sub'].strip()
                or any(type(claims.get(k)) is not int for k in ('exp', 'iat', 'nbf'))
                or claims['exp'] <= now or max(claims['iat'], claims['nbf']) > now + 60):
            raise SSOError('Microsoft could not verify this sign-in. Please try again.')


def verified_student_identity(claims, nonce):
    if not student_microsoft_ready():
        raise SSOError('College sign-in is unavailable.')
    _validate_claims(MICROSOFT, claims, nonce, client_credentials(MICROSOFT)[0])
    return student_identity(claims)


def verified_email(provider, claims, expected_nonce, expected_client_id):
    _validate_claims(provider, claims, expected_nonce, expected_client_id)
    email = claims.get('email') or ''
    if provider == MICROSOFT and not email and isinstance(claims.get('preferred_username'), str):
        email = claims['preferred_username']
    email = email.strip().lower() if isinstance(email, str) else ''
    if not email or '@' not in email:
        raise SSOError('This account does not have an email address we can use.')
    return email


def student_identity(claims):
    tid, oid = claims.get('tid'), claims.get('oid')
    if not _is_tenant_guid(tid) or not _is_tenant_guid(oid):
        raise SSOError('Microsoft did not supply a valid student identity.')
    return tid.lower() + '/' + oid.lower()


def student_matches(user, claims):
    try:
        identity = student_identity(claims)
    except SSOError:
        return False
    return (student_microsoft_ready() and user['microsoft_identity'] == identity
            and bool(user['roll']) and user['microsoft_provisioned_roll'] == user['roll'])
