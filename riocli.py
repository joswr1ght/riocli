#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.9"
# dependencies = [
#     "requests",
#     "jsonschema>=4.18",
#     "pyyaml",
# ]
# ///

import sys
import os
import json
import pathlib
import re
import tempfile
import argparse
import configparser
from datetime import datetime, timezone
from typing import Callable, NamedTuple
import requests
import jsonschema
import yaml
from referencing import Registry
from referencing.exceptions import NoSuchResource, Unresolvable


__version__ = '1.0.0'
apiurl = 'https://ranges.io/api/v1'
apipackage = '/package'
credentialfiledefault = pathlib.Path.home() / '.rio' / 'credentials'
apiserver = 'https://ranges.io'
debug = False
debrieftitle = 'Answers and Hints'
# Never fold long lines; each paragraph stays on one line of the YAML source
yamlwidth = 1 << 20
# Fields whose strings are group or challenge IDs
referencefields = ('targets', 'groups', 'pointsTo')


class RiocliError(Exception):
    """A command could not be completed; the message is shown to the user."""


def _request(operation: str, method: str, path: str, token: str, data: str = None) -> str:
    """Send a request to the Ranges.io API and return the response body.

    Raise RiocliError if the request fails or the server returns invalid data or an error.
    Error messages follow the AWS CLI format, naming the operation rather than the URL;
    use --debug to see the request and response.

    Parameters
    ----------
    operation: str, required
        The API operation name for error messages, such as GetPackage

    method: str, required
        The HTTP method, such as GET or PUT

    path: str, required
        The API path below apiurl, such as /package/{uuid}

    token: str, required
        The token for author package access.

    data: str, optional
        The request body
    """

    url = f'{apiurl}{path}'
    if debug:
        sys.stderr.write(f'DEBUG: {operation}: {method} {url}\n')
    try:
        response = requests.request(method, url,
                                    headers={'Authorization': f'Bearer {token}'},
                                    data=data, timeout=(10, 60))
    except requests.ConnectTimeout:
        raise RiocliError(f'Connect timeout on endpoint URL: "{url}"')
    except requests.ReadTimeout:
        raise RiocliError(f'Read timeout on endpoint URL: "{url}"')
    except requests.ConnectionError:
        raise RiocliError(f'Could not connect to the endpoint URL: "{url}"')
    except requests.RequestException as e:
        raise RiocliError(f'An error occurred when calling the {operation} operation: {e}')

    if debug:
        sys.stderr.write(f'DEBUG: HTTP {response.status_code} {response.reason}\n{response.text}\n')

    # Error responses carry an `errors` list; report it in preference to the HTTP status.
    if not 200 <= response.status_code < 300:
        try:
            messages = [_errormessage(operation, error) for error in json.loads(response.text)['errors']]
        except (ValueError, TypeError, KeyError, AttributeError):
            messages = []
        if not messages:
            messages = [f'An error occurred ({response.status_code}) when calling the {operation} operation: '
                        f'{response.reason}']
        raise RiocliError('\n'.join(messages))

    # Write requests may succeed without returning a response body.
    if not response.text.strip() and method != 'GET':
        return response.text

    invalid = f'Invalid response when calling the {operation} operation'
    try:
        responsedata = json.loads(response.text)
    except json.JSONDecodeError as e:
        raise RiocliError(f'{invalid}: {e}')

    if not isinstance(responsedata, dict):
        raise RiocliError(f'{invalid} (expected a JSON object).')

    errors = responsedata.get('errors', [])
    if not isinstance(errors, list):
        raise RiocliError(f'{invalid} (errors must be a list).')
    for error in errors:
        if not isinstance(error, dict):
            raise RiocliError(f'{invalid} (error must be an object).')
    if errors:
        raise RiocliError('\n'.join(_errormessage(operation, error) for error in errors))

    return response.text


def _errormessage(operation: str, error: dict) -> str:
    """Format one API error object the way the AWS CLI reports service errors.

    Schema validation errors name the offending field in metadata.field.pointer;
    append it so the user can find the problem in the package.
    """
    code = error.get('code', 'Unknown')
    detail = error.get('detail') or error.get('title', '')
    message = f'An error occurred ({code}) when calling the {operation} operation: {detail}'.strip()
    field = (error.get('metadata') or {}).get('field') or {}
    if field.get('pointer'):
        message += f' (at {field["pointer"]})'
    return message


def _validatepackage(package: dict) -> None:
    """Check the package structure before uploading or changing its contents."""
    if not isinstance(package, dict):
        raise RiocliError('Package must be a JSON object.')
    if not isinstance(package.get('groups'), list):
        raise RiocliError('Package groups must be a list.')
    for group in package['groups']:
        if not isinstance(group, dict) or not isinstance(group.get('challenges'), list):
            raise RiocliError('Each package group must contain a challenges list.')
        for challenge in group['challenges']:
            if not isinstance(challenge, dict):
                raise RiocliError('Each challenge must be a JSON object.')
            if 'debriefs' in challenge and not isinstance(challenge['debriefs'], list):
                raise RiocliError('Challenge debriefs must be a list.')


def readpackagefile(packagefile: str, validate: bool = True) -> dict:
    """Read a raw package export or the full API response envelope."""
    try:
        with open(packagefile, 'r', encoding='utf-8') as f:
            package = json.load(f)
    except OSError as e:
        raise RiocliError(f'Cannot read package file {packagefile}: {e.strerror}')
    except (json.JSONDecodeError, UnicodeError) as e:
        raise RiocliError(f'Invalid package data in {packagefile}: {e}')

    if isinstance(package, dict) and isinstance(package.get('package'), dict):
        package = package['package'].get('export')
    if validate:
        try:
            _validatepackage(package)
        except RiocliError as e:
            raise RiocliError(f'Invalid package data in {packagefile}: {e}')
    return package


def _readschema(schemafile: str = None):
    """Load the package JSON Schema: schemafile, or the copy bundled with riocli."""
    path = pathlib.Path(schemafile) if schemafile is not None else (
        pathlib.Path(__file__).resolve().parent / 'riocli_schema' / 'package.schema.v2.json')
    try:
        with path.open('r', encoding='utf-8') as f:
            schema = json.load(f)
    except OSError as e:
        guidance = ''
        if schemafile is None:
            guidance = (' The schema bundled with riocli is missing; reinstall riocli, '
                        'or specify --schema-file FILE.')
        raise RiocliError(f'Cannot read schema file {path}: {e.strerror}.{guidance}')
    except (json.JSONDecodeError, UnicodeError) as e:
        raise RiocliError(f'Invalid JSON in schema file {path}: {e}')

    if not isinstance(schema, dict) or not isinstance(schema.get('$schema'), str):
        raise RiocliError(f'Invalid schema file {path}: expected a JSON Schema with a declared $schema draft, '
                          'not the OpenAPI document.')
    validator = jsonschema.validators.validator_for(schema, default=None)
    if validator is None:
        raise RiocliError(f'Unsupported schema draft in {path}: {schema["$schema"]}')
    try:
        validator.check_schema(schema)
    except jsonschema.exceptions.SchemaError as e:
        raise RiocliError(f'Invalid schema file {path}: {e.message}')
    return schema, validator


def _noremotereference(uri):
    """Prevent schema validation from retrieving external resources."""
    raise NoSuchResource(ref=uri)


def _semanticerrors(package: dict) -> list:
    """Check IDs and pointer targets after schema validation succeeds."""
    errors = []
    groupids = set()
    challenges = {}
    pointers = []
    for groupindex, group in enumerate(package['groups']):
        grouppath = f'groups.{groupindex}'
        groupid = group.get('id')
        if not isinstance(groupid, str):
            errors.append(f'Group ID must be a string (at {grouppath}.id)')
        elif groupid in groupids:
            errors.append(f'Duplicate group ID {groupid!r} (at {grouppath}.id)')
        else:
            groupids.add(groupid)
        for challengeindex, challenge in enumerate(group['challenges']):
            path = f'{grouppath}.challenges.{challengeindex}'
            challengeid = challenge.get('id')
            if not isinstance(challengeid, str):
                errors.append(f'Challenge ID must be a string (at {path}.id)')
            elif challengeid in challenges:
                errors.append(f'Duplicate challenge ID {challengeid!r} (at {path}.id)')
            else:
                challenges[challengeid] = challenge
            if 'pointsTo' in challenge:
                pointers.append((path, challenge['pointsTo']))
    for path, target in pointers:
        if not isinstance(target, str):
            errors.append(f'Pointer target must be a string (at {path}.pointsTo)')
        elif target not in challenges:
            errors.append(f'Pointer target {target!r} does not exist (at {path}.pointsTo)')
        elif 'pointsTo' in challenges[target]:
            errors.append(f'Pointer target {target!r} is another pointer (at {path}.pointsTo)')
    return errors


def validatepackage(packagefile: str, schemafile: str = None) -> dict:
    """Validate a local export with the package JSON Schema and known ID rules."""
    package = readpackagefile(packagefile, validate=False)
    schema, validator = _readschema(schemafile)
    try:
        errors = []
        checker = validator(schema, registry=Registry(retrieve=_noremotereference),
                            format_checker=jsonschema.FormatChecker())
        for error in checker.iter_errors(package):
            path = '.'.join(str(part) for part in error.absolute_path) or '$'
            errors.append(f'{error.message} (at {path})')
    except Unresolvable as e:
        raise RiocliError(f'Cannot resolve schema reference {e.ref!r}; external references are not downloaded.')
    if errors:
        raise RiocliError('Package validation failed:\n' + '\n'.join(errors))
    _validatepackage(package)
    errors = _semanticerrors(package)
    if errors:
        raise RiocliError('Package validation failed:\n' + '\n'.join(errors))
    return package


def _summarizechallenge(challenge):
    """
    Accept a challenge object and make opinionated summary decisions,
    returning a multi-line string.

    Parameters
    ----------
    challenge: str, required
        The challenge object from the package
    """
    answeroptions = challenge.get('answer', {})
    mode = answeroptions.get('mode')
    if 'answer' in answeroptions:
        answers = [answeroptions['answer']]
    else:
        answers = [answer.get('value') for answer in answeroptions.get('answers', []) if answer.get('correct')]

    formattedanswers = []
    if mode != 'Acknowledged':
        for answer in answers:
            # Empty text is not a useful answer, but integer zero is valid.
            if answer is None or answer == '':
                continue
            if mode == 'Prefixed':
                formattedanswers.append(f"* {answeroptions.get('prefix', '')}{{{answer}}}")
            elif mode == 'Regex':
                formattedanswers.append(f'* Regex pattern: `{answer}`')
            else:
                formattedanswers.append(f'* {answer}')
    challengeanswers = '\n'.join(formattedanswers)

    challengehints = ''
    for hint in challenge.get('hints', {}).get('options', []):
        challengehints += hint['title']
        if hint.get('content'):
            challengehints += f" -- {hint['content']}"
        challengehints += '\n\n'
    challengehints = challengehints[:-1]

    if challengeanswers and challengehints:
        debrief = f"""
## Answer(s)

{challengeanswers}

## Hint(s)

{challengehints}
"""
    elif challengeanswers and not challengehints:
        debrief = f"""
## Answer(s)

{challengeanswers}
"""
    elif challengehints and not challengeanswers:
        debrief = f"""
## Hint(s)

{challengehints}
"""
    else:
        # No answers and no hints
        debrief = ''

    # Remove Windows CRLF before returning
    return debrief.replace('\r\n', '\n')


def _isgenerateddebrief(debrief: dict) -> bool:
    """Return True if add-debrief-hints generated the debrief.

    Earlier versions titled the debrief `Debrief: {briefing}`; match those by the
    title prefix and the generated `## Answer(s)` content so they are updated too.
    """
    if not isinstance(debrief, dict):
        return False
    title = debrief.get('title', '')
    if title == debrieftitle:
        return True
    return title.startswith('Debrief: ') and debrief.get('content', '').lstrip().startswith('## Answer(s)')


def _backuppackage(package: dict, uuid: str) -> pathlib.Path:
    """Save the unmodified export before a PUT; a failed backup prevents the write."""
    if not uuid or pathlib.Path(uuid).name != uuid or '\\' in uuid or uuid in ('.', '..'):
        raise RiocliError('Cannot back up package: invalid package ID for the backup filename.')
    directory = pathlib.Path.home() / '.rio' / 'backups'
    timestamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S.%fZ')
    backupfile = directory / f'{uuid}-{timestamp}.json'
    try:
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        with open(backupfile, 'x', encoding='utf-8', opener=lambda path, flags: os.open(path, flags, 0o600)) as backup:
            json.dump(package, backup, indent=4)
            backup.write('\n')
    except (OSError, UnicodeError, TypeError, ValueError) as e:
        raise RiocliError(f'Cannot write package backup {backupfile}: {e}')
    sys.stderr.write(f'Backup saved to {backupfile}\n')
    return backupfile


def deletedebriefs(token: str, uuid: str) -> None:
    """Retrieve the Ranges.io package using token and uuid and modify the JSON
    to remove debrief fields.

    Return None

    Parameters
    ----------
    token: str, required
        The token for author package access.

    uuid: str, required
        The Ranges.io package ID
    """
    package = _getpackageexport(token, uuid, edit=True)
    _backuppackage(package, uuid)
    for group in package['groups']:
        for challenge in group['challenges']:
            challenge['debriefs'] = []

    _request('UpdatePackage', 'PUT', f'{apipackage}/{uuid}', token, json.dumps(package))


def addpackage(token: str, packagefile: str) -> str:
    """Add the package JSON file packagefile as a package.

    Return server response summary.

    Parameters
    ----------
    token: str, required
        The token for author package access.

    packagefile: str, required
        The Ranges.io package to upload as a file name
    """
    package = readpackagefile(packagefile)
    return _request('AddPackage', 'POST', apipackage, token, json.dumps(package))


def adddebriefhints(token: str, uuid: str) -> str:
    """Retrieve the Ranges.io package using token and uuid and modify the JSON
    to add or update a debrief with answers and hints while preserving other debriefs.

    Return the server response

    Parameters
    ----------
    token: str, required
        The token for author package access.

    uuid: str, required
        The Ranges.io package ID
    """
    package = _getpackageexport(token, uuid, edit=True)
    _backuppackage(package, uuid)
    for group in package['groups']:
        for challenge in group['challenges']:
            # Challenges that point to another challenge have no answers or debriefs of their own
            if 'pointsTo' in challenge:
                continue

            # Only generate a debrief when the challenge has at least one answer
            content = _summarizechallenge(challenge)
            debrief = None
            if '## Answer(s)' in content:
                debrief = {'title': debrieftitle,
                           'activationMode': 'Any correct answer',
                           'content': content}

            # Replace the generated debrief in place, leaving hand-written debriefs untouched
            debriefs = []
            for existing in challenge.get('debriefs', []):
                if not _isgenerateddebrief(existing):
                    debriefs.append(existing)
                elif debrief:
                    debriefs.append(debrief)
                    debrief = None
            if debrief:
                debriefs.append(debrief)
            if debriefs or 'debriefs' in challenge:
                challenge['debriefs'] = debriefs

    return _request('UpdatePackage', 'PUT', f'{apipackage}/{uuid}', token, json.dumps(package))


def _listids(items: list):
    """Return the item IDs if every item is an object with a unique scalar ID, otherwise None."""
    ids = [item.get('id') if isinstance(item, dict) else None for item in items]
    if not ids or not all(isinstance(i, (str, int)) and not isinstance(i, bool) for i in ids) or \
            len(set(ids)) != len(ids):
        return None
    return ids


def _packagedifferences(remote, local, path='', keepremote=()) -> list:
    """Describe changed field paths without printing answer values.

    Keys named in keepremote that the local package omits are not reported; the
    server generates them (tokens) when a package arrives without them.
    """
    changes = []
    if isinstance(remote, dict) and isinstance(local, dict):
        for key in sorted(remote.keys() | local.keys()):
            field = f'{path}.{key}' if path else key
            if key not in remote:
                changes.append(f'Added: {field}')
            elif key not in local:
                if key not in keepremote:
                    changes.append(f'Removed: {field}')
            else:
                changes.extend(_packagedifferences(remote[key], local[key], field, keepremote))
    elif isinstance(remote, list) and isinstance(local, list) and \
            _listids(remote) is not None and _listids(local) is not None:
        # Match items by ID so an insertion does not report every later item as changed
        remoteids, localids = _listids(remote), _listids(local)
        for index, itemid in enumerate(localids):
            field = f'{path}.{index}'
            if itemid not in remoteids:
                changes.append(f'Added: {field} (id {itemid!r})')
            else:
                changes.extend(_packagedifferences(remote[remoteids.index(itemid)], local[index], field, keepremote))
        for index, itemid in enumerate(remoteids):
            if itemid not in localids:
                changes.append(f'Removed: {path}.{index} (id {itemid!r})')
        if [i for i in remoteids if i in localids] != [i for i in localids if i in remoteids]:
            changes.append(f'Reordered: {path}')
    elif isinstance(remote, list) and isinstance(local, list):
        for index in range(max(len(remote), len(local))):
            field = f'{path}.{index}'
            if index >= len(remote):
                changes.append(f'Added: {field}')
            elif index >= len(local):
                changes.append(f'Removed: {field}')
            else:
                changes.extend(_packagedifferences(remote[index], local[index], field, keepremote))
    elif type(remote) is not type(local) or remote != local:
        changes.append(f'Changed: {path or "package"}')
    return changes


def updatepackage(token: str, uuid: str, packagefile: str, schemafile=None, dryrun=False, keepremote=()):
    """Validate, compare, back up, and replace a complete remote package.

    Return the freshly retrieved stored response, or None for a dry run or when
    nothing changed. keepremote names server-generated keys whose absence from the
    local file is not a change. A PUT is never retried, including when the service
    may have accepted it.
    """
    package = validatepackage(packagefile, schemafile)
    remote = json.loads(getpackage(token, uuid))
    summary = remote.get('package')
    if not isinstance(summary, dict):
        raise RiocliError('Invalid package response (missing package object).')
    if not isinstance(summary.get('status'), str) or not summary['status']:
        raise RiocliError('Invalid package response (missing package status).')
    if summary['status'] == 'archived':
        raise RiocliError(f'Cannot update archived package {uuid}.')
    _requireedit(remote, uuid)
    original = summary.get('export')
    _validatepackage(original)
    changes = _packagedifferences(original, package, keepremote=keepremote)
    # Skip the write entirely; a PUT lets the server renumber IDs and drop empty fields
    if not changes:
        print('No differences found; the package was not replaced.')
        return None
    print('\n'.join(changes))
    if dryrun:
        print('Dry run: no backup or replacement was written.')
        return None

    _backuppackage(original, uuid)
    _request('UpdatePackage', 'PUT', f'{apipackage}/{uuid}', token, json.dumps(package))
    try:
        stored = getpackage(token, uuid)
        result = json.loads(stored).get('package')
        if not isinstance(result, dict) or not isinstance(result.get('status'), str) or not result['status']:
            raise RiocliError('Invalid package response (missing package status).')
        _validatepackage(result.get('export'))
    except RiocliError as e:
        raise RiocliError(f'Package {uuid} was replaced, but verification failed: {e}. '
                          'Retrieve it with export-package before making another replacement.')
    return stored


def deletepackage(token: str, uuid: str) -> str:
    """Delete the package specified by UUID.

    Return server response message (if any)

    Parameters
    ----------
    token: str, required
        The token for author package access.

    uuid: str, required
        The Ranges.io package ID
    """
    return _request('DeletePackage', 'DELETE', f'{apipackage}/{uuid}', token)


def getpackagelist(token: str, orderby: str = 'name', orderdirection: str = 'asc') -> str:
    """Get the list of Ranges.io packages for the supplied token

    Request every page and return one JSON response containing all packages.

    Parameters
    ----------
    token: str, required
        The token for author package access.

    orderby: str, optional
        The sort field: id, name, created_at, or updated_at

    orderdirection: str, optional
        The sort direction: asc or desc
    """

    page = 1
    requestedpages = set()
    returnedpages = set()
    result = None
    while page not in requestedpages:
        requestedpages.add(page)
        path = f'{apipackage}?limit=1000&page={page}&orderBy={orderby}&orderDirection={orderdirection}'
        data = json.loads(_request('ListPackages', 'GET', path, token))
        if not isinstance(data.get('packages'), list):
            raise RiocliError('Invalid package list response (missing packages list).')
        request = data.get('request', {})
        if not isinstance(request, dict):
            raise RiocliError('Invalid package list response (request must be an object).')
        pagination = request.get('pagination', {})
        if not isinstance(pagination, dict):
            raise RiocliError('Invalid package list response (pagination must be an object).')
        returnedpage = pagination.get('page', page)
        if not isinstance(returnedpage, int) or isinstance(returnedpage, bool) or returnedpage < 0:
            raise RiocliError('Invalid package list response (page must be a nonnegative integer).')
        if returnedpage in returnedpages:
            break
        returnedpages.add(returnedpage)
        if result is None:
            result = data
        else:
            result['packages'].extend(data['packages'])
        page = pagination.get('nextPage')
        if page is None:
            break
        if not isinstance(page, int) or isinstance(page, bool) or page < 1:
            raise RiocliError('Invalid package list response (nextPage must be a positive integer or null).')

    return json.dumps(result)


def getpermissions(token: str) -> list:
    """Get the Ranges.io permissions for the specified token.

    Return a list of the Ranges.io permissions for the specified token.

    Parameters
    ----------
    token: str, required
        The token for author package access.
    """

    packagedata = json.loads(_request('ListPackages', 'GET', f'{apipackage}?limit=1', token))
    if not isinstance(packagedata.get('permissions'), list):
        raise RiocliError('Invalid permissions response (missing permissions list).')
    return packagedata['permissions']


def printpermissions(permissions: list) -> None:
    """Print the list of permissions returned by getpermissions()

    Use the list from getpermissionslist(), print the permissions one per line.

    Parameters
    ----------
    permissions: list, required
        The list of permissions as returned by getpermissions()
    """

    for permission in permissions:
        print(permission)


def getuser(token: str) -> dict:
    """Get the Ranges.io user for the specified token.

    Return the user details associated with the specified token.

    Parameters
    ----------
    token: str, required
        The token for author package access.
    """

    packagedata = json.loads(_request('ListPackages', 'GET', f'{apipackage}?limit=1', token))
    request = packagedata.get('request')
    if not isinstance(request, dict) or not isinstance(request.get('requester'), dict):
        raise RiocliError('Invalid user response (missing requester object).')
    user = request['requester']
    for field in ['displayName', 'realName', 'email', 'id']:
        if field not in user:
            raise RiocliError(f'Invalid user response (missing {field}).')
    return user


def printuser(user: dict) -> None:
    """Print the user detailed returned by getuser()

    Use the dict from getuser(), print the user information details, one per line.

    Parameters
    ----------
    user: dict, required
        The dict of user details as returned by getuser()
    """

    print(f'Username:  {user["displayName"]}')
    print(f'Full name: {user["realName"]}')
    print(f'Email:     {user["email"]}')
    print(f'ID:        {user["id"]}')


def getpackage(token: str, uuid: str) -> str:
    """Get the specified Ranges.io package for the supplied package id and token

    Request and return the JSON for the Ranges.io package specified by the UUID
    (Ranges.io calls this the package ID).

    Parameters
    ----------
    token: str, required
        The token for author package access.

    uuid: str, required
        The Ranges.io package ID
    """

    return _request('GetPackage', 'GET', f'{apipackage}/{uuid}', token)


def _requireedit(response: dict, uuid: str) -> None:
    """Raise RiocliError before a PUT that the key is not permitted to make.

    The service rejects a forbidden write with a generic APIKEYFORB error, but the
    package response lists the key's permissions, including package.edit, in advance.
    The check is skipped when the response carries no permissions list.
    """
    permissions = response.get('permissions')
    if isinstance(permissions, list) and 'package.edit' not in permissions:
        raise RiocliError(f'Cannot update package {uuid}: the API key does not have the package.edit permission '
                          f'for it (package status: {response["package"].get("status")}).')


def getfiles(token: str) -> list:
    """Get the files uploaded by the API key's user.

    Return the list of file objects. Files uploaded by other organisation members
    do not appear, so a missing file does not prove a package reference is invalid.

    Parameters
    ----------
    token: str, required
        The token for author package access.
    """

    filedata = json.loads(_request('ListFiles', 'GET', '/files', token))
    if not isinstance(filedata.get('files'), list):
        raise RiocliError('Invalid file list response (missing files list).')
    for file in filedata['files']:
        if not isinstance(file, dict) or 'id' not in file or 'name' not in file:
            raise RiocliError('Invalid file list response (file must have an id and name).')
    return filedata['files']


def printfiles(files: list) -> None:
    """Print the files returned by getfiles(), one file per block.

    The upload time has no timezone in the API, so it is printed as returned.

    Parameters
    ----------
    files: list, required
        The list of file objects as returned by getfiles()
    """

    for file in files:
        print(f'{file["id"]} -- {file["name"]}')
        print(f'    Size: {file.get("size")} bytes, uploaded: {file.get("uploadedAt")} (no timezone), '
              f'uploaded by: {file.get("uploadedBy")}')
        for filehash in file.get('hashes') or []:
            if isinstance(filehash, dict):
                print(f'    {filehash.get("type")}: {filehash.get("value")}')


def _getpackageexport(token: str, uuid: str, edit: bool = False) -> dict:
    """Get the package contents for the supplied package id and token

    Return the `export` object holding the package itself, rather than the
    server response data wrapped around it.

    Raise RiocliError if the server returns an invalid package.

    Parameters
    ----------
    token: str, required
        The token for author package access.

    uuid: str, required
        The Ranges.io package ID

    edit: bool, optional
        Raise RiocliError unless the key may edit the package
    """

    p = json.loads(getpackage(token, uuid))

    if not isinstance(p.get('package'), dict):
        raise RiocliError('Invalid package response (missing package object).')
    if edit:
        _requireedit(p, uuid)
    package = p['package'].get('export')
    _validatepackage(package)
    return package


def exportpackage(token: str, uuid: str) -> dict:
    """Return the package export without the API response envelope."""
    return _getpackageexport(token, uuid)


def printexport(package: dict, outputfile: str = None) -> None:
    """Print an export as JSON, or save it without overwriting an existing file."""
    content = json.dumps(package, indent=4) + '\n'
    if outputfile is None:
        print(content, end='')
        return
    try:
        with open(outputfile, 'x', encoding='utf-8') as fp:
            fp.write(content)
    except FileExistsError:
        raise RiocliError(f'Output file {outputfile} already exists; refusing to overwrite it.')
    except (OSError, UnicodeError) as e:
        raise RiocliError(f'Cannot write output file {outputfile}: {e}')


class _YamlDumper(yaml.SafeDumper):
    """Write multi-line text as literal blocks so briefings and hints read as Markdown.

    PyYAML refuses block style for text with tabs or trailing spaces, which
    Markdown uses, and falls back to one long quoted line. A literal block keeps
    both exactly, so allow it; _dumpyaml() checks the round trip regardless.
    """

    def analyze_scalar(self, scalar):
        analysis = super().analyze_scalar(scalar)
        if '\n' in scalar and '\r' not in scalar and \
                all(ch.isprintable() or ch in '\n\t' for ch in scalar):
            analysis.allow_block = True
        return analysis


def _representstr(dumper, value):
    style = '|' if '\n' in value else None
    return dumper.represent_scalar('tag:yaml.org,2002:str', value, style=style)


_YamlDumper.add_representer(str, _representstr)


def _dumpyaml(data) -> str:
    """Serialize data as YAML, using literal blocks for text where they load back unchanged."""
    text = yaml.dump(data, Dumper=_YamlDumper, sort_keys=False, allow_unicode=True, width=yamlwidth)
    if yaml.safe_load(text) != data:
        text = yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=yamlwidth)
    return text


class _UniqueKeyLoader(yaml.SafeLoader):
    """A safe loader that rejects duplicate mapping keys instead of keeping the last value."""

    def construct_mapping(self, node, deep=False):
        seen = set()
        for keynode, _ in node.value:
            key = self.construct_object(keynode, deep=deep)
            if key in seen:
                raise yaml.constructor.ConstructorError(
                    None, None, f'duplicate key {key!r}', keynode.start_mark)
            seen.add(key)
        return super().construct_mapping(node, deep)


def _loadyaml(path: pathlib.Path) -> dict:
    """Read one YAML source file, which must hold a mapping with no duplicate keys."""
    try:
        with path.open('r', encoding='utf-8') as f:
            data = yaml.load(f, Loader=_UniqueKeyLoader)  # noqa: S506 - a SafeLoader subclass
    except OSError as e:
        raise RiocliError(f'Cannot read YAML file {path}: {e.strerror}')
    except (yaml.YAMLError, UnicodeError) as e:
        raise RiocliError(f'Invalid YAML in {path}: {e}')
    if not isinstance(data, dict):
        raise RiocliError(f'Invalid YAML in {path}: expected a mapping.')
    return data


def _slug(title: str, taken: set) -> str:
    """Return a file-safe name for a title, unique within taken."""
    base = re.sub(r'[^a-z0-9]+', '-', str(title).lower()).strip('-')[:60].rstrip('-') or 'item'
    slug, number = base, 2
    while slug in taken:
        slug, number = f'{base}-{number}', number + 1
    taken.add(slug)
    return slug


def _maptext(node, function):
    """Apply function to every string in a JSON structure, returning a new structure."""
    if isinstance(node, dict):
        return {key: _maptext(value, function) for key, value in node.items()}
    if isinstance(node, list):
        return [_maptext(value, function) for value in node]
    if isinstance(node, str):
        return function(node)
    return node


def _mapreferences(node, function):
    """Apply function to the strings in fields that hold group or challenge IDs.

    Trigger conditions and effects name IDs in targets, progressive unlocks in
    groups, and pointer challenges in pointsTo. Other strings are left alone, so
    an answer that happens to equal an ID is never rewritten.
    """
    if isinstance(node, list):
        return [_mapreferences(value, function) for value in node]
    if not isinstance(node, dict):
        return node
    mapped = {}
    for key, value in node.items():
        if key in referencefields:
            mapped[key] = _maptext(value, function)
        else:
            mapped[key] = _mapreferences(value, function)
    return mapped


def _ordered(challenge: dict) -> dict:
    """Put the fields an author edits most at the top of a challenge file."""
    first = ['shortTitle', 'longTitle', 'difficulty', 'briefing', 'answer', 'hints', 'debriefs', 'penalty']
    keys = [key for key in first if key in challenge] + [key for key in challenge if key not in first]
    return {key: challenge[key] for key in keys}


def exportyaml(package: dict, outputdir: str, packageid: str = '') -> list:
    """Write a package as a YAML source directory and return the files written.

    Groups and challenges become one file each, named by a slug of their title
    and ordered by the lists in package.yaml and group.yaml. Their IDs and the
    server-generated tokens are dropped: buildyaml() assigns positional IDs,
    as the server does. Strings that refer to a group or challenge ID become
    ref:group:<group> and ref:challenge:<group>/<challenge>.
    """
    _validatepackage(package)
    root = pathlib.Path(outputdir)
    if root.exists() and any(root.iterdir()):
        raise RiocliError(f'Output directory {outputdir} is not empty; refusing to overwrite it.')

    linebreaks = set()

    def detectlinebreaks(text):
        if '\r\n' in text:
            linebreaks.add('crlf')
        if '\n' in text.replace('\r\n', ''):
            linebreaks.add('lf')
        return text

    _maptext(package, detectlinebreaks)
    lineendings = 'mixed' if len(linebreaks) > 1 else next(iter(linebreaks), 'lf')
    if lineendings == 'crlf':
        package = _maptext(package, lambda text: text.replace('\r\n', '\n'))

    references = {}
    groupslugs = set()
    layout = []
    for group in package['groups']:
        groupslug = _slug(group.get('name') or group.get('id'), groupslugs)
        references[group.get('id')] = f'ref:group:{groupslug}'
        challengeslugs = set()
        challenges = []
        for challenge in group['challenges']:
            slug = _slug(challenge.get('shortTitle') or challenge.get('id'), challengeslugs)
            references[challenge.get('id')] = f'ref:challenge:{groupslug}/{slug}'
            challenges.append((slug, challenge))
        layout.append((groupslug, group, challenges))
    references.pop(None, None)

    def withrefs(node):
        return _mapreferences(node, lambda text: references.get(text, text))

    files = {}
    top = {'riocli': {'packageId': packageid or '', 'lineEndings': lineendings}}
    for key, value in package.items():
        if key == 'groups':
            top['groups'] = [groupslug for groupslug, _, _ in layout]
        elif key != 'token':
            top[key] = withrefs(value)
    files[root / 'package.yaml'] = top
    for groupslug, group, challenges in layout:
        groupdir = root / 'groups' / groupslug
        groupdata = {}
        for key, value in group.items():
            if key == 'challenges':
                groupdata['challenges'] = [slug for slug, _ in challenges]
            elif key != 'id':
                groupdata[key] = withrefs(value)
        files[groupdir / 'group.yaml'] = groupdata
        for slug, challenge in challenges:
            fields = {key: value for key, value in challenge.items() if key not in ('id', 'token')}
            files[groupdir / f'{slug}.yaml'] = withrefs(_ordered(fields))

    try:
        for path, data in files.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(_dumpyaml(data), encoding='utf-8')
    except (OSError, UnicodeError) as e:
        raise RiocliError(f'Cannot write YAML source in {outputdir}: {e}')
    return list(files)


def _slugs(data: dict, key: str, path: pathlib.Path) -> list:
    """Return the ordered list of slugs under key, rejecting duplicates."""
    slugs = data.get(key)
    if not isinstance(slugs, list) or not all(isinstance(slug, str) and slug for slug in slugs):
        raise RiocliError(f'{path}: {key} must be a list of file names without the .yaml extension.')
    duplicates = sorted({slug for slug in slugs if slugs.count(slug) > 1})
    if duplicates:
        raise RiocliError(f'{path}: {key} lists {", ".join(duplicates)} more than once.')
    return slugs


def _unlisted(directory: pathlib.Path, listed: list, ignore: set) -> list:
    """Return YAML files in directory that the ordering list does not name."""
    return sorted(path.name for path in directory.glob('*.yaml')
                  if path.stem not in listed and path.name not in ignore)


def buildyaml(sourcedir: str):
    """Assemble a YAML source directory into a package export.

    Return (package, riocli settings). Raise RiocliError for missing or unlisted
    files and for ref: strings that name no group or challenge.
    """
    root = pathlib.Path(sourcedir)
    packagefile = root / 'package.yaml'
    top = _loadyaml(packagefile)
    settings = top.pop('riocli', None) or {}
    if not isinstance(settings, dict) or settings.get('lineEndings', 'lf') not in ('lf', 'crlf', 'mixed'):
        raise RiocliError(f'{packagefile}: riocli.lineEndings must be lf or crlf or mixed.')
    groupslugs = _slugs(top, 'groups', packagefile)
    extra = sorted(path.name for path in (root / 'groups').glob('*') if path.is_dir() and path.name not in groupslugs)
    if extra:
        raise RiocliError(f'{packagefile}: groups does not list the directories {", ".join(extra)}.')

    packageid = top.get('id') or 'package_1'
    references = {}
    groups = []
    for groupnumber, groupslug in enumerate(groupslugs, start=1):
        groupdir = root / 'groups' / groupslug
        groupfile = groupdir / 'group.yaml'
        group = _loadyaml(groupfile)
        challengeslugs = _slugs(group, 'challenges', groupfile)
        extra = _unlisted(groupdir, challengeslugs, {'group.yaml'})
        if extra:
            raise RiocliError(f'{groupfile}: challenges does not list {", ".join(extra)}.')
        groupid = f'{packageid}_group_{groupnumber}'
        references[f'ref:group:{groupslug}'] = groupid
        challenges = []
        for challengenumber, slug in enumerate(challengeslugs, start=1):
            challengeid = f'{groupid}_challenge_{challengenumber}'
            references[f'ref:challenge:{groupslug}/{slug}'] = challengeid
            challenges.append({'id': challengeid, **_loadyaml(groupdir / f'{slug}.yaml')})
        group['challenges'] = challenges
        groups.append({'id': groupid, **group})
    top['groups'] = groups

    unresolved = set()

    def resolve(text):
        if text.startswith('ref:') and text not in references:
            unresolved.add(text)
        return references.get(text, text)

    package = _mapreferences(top, resolve)
    if settings.get('lineEndings') == 'crlf':
        package = _maptext(package, lambda text: text.replace('\r\n', '\n').replace('\n', '\r\n'))
    if unresolved:
        raise RiocliError('Unresolved references (no such group or challenge file):\n' + '\n'.join(sorted(unresolved)))
    _validatepackage(package)
    return package, settings


def _writejson(package: dict, outputfile: str) -> None:
    """Write a built package as JSON, replacing any earlier build output."""
    try:
        with open(outputfile, 'w', encoding='utf-8') as fp:
            fp.write(json.dumps(package, indent=4) + '\n')
    except (OSError, UnicodeError) as e:
        raise RiocliError(f'Cannot write output file {outputfile}: {e}')


def buildsourcefile(sourcedir: str, outputfile: str = None, schemafile: str = None,
                    sourceformat: str = 'yaml') -> dict:
    """Build a source directory, validate it with the schema, and write or print the JSON."""
    package, _ = sourceformats[sourceformat].build(sourcedir)
    with tempfile.TemporaryDirectory() as directory:
        built = os.path.join(directory, 'package.json')
        _writejson(package, built)
        validatepackage(built, schemafile)
    if outputfile:
        _writejson(package, outputfile)
    else:
        print(json.dumps(package, indent=4))
    return package


def _setpackageidyaml(sourcedir: str, packageid: str) -> pathlib.Path:
    """Record a new package ID in package.yaml without rewriting the rest of the file."""
    packagefile = pathlib.Path(sourcedir) / 'package.yaml'
    text = packagefile.read_text(encoding='utf-8')
    updated, count = re.subn(r'^(  packageId:).*$', rf"\g<1> '{packageid}'", text, count=1, flags=re.MULTILINE)
    if count != 1:
        raise RiocliError(f'Created package {packageid}, but could not find riocli.packageId in {packagefile}. '
                          'Add it by hand before publishing again.')
    packagefile.write_text(updated, encoding='utf-8')
    return packagefile


class SourceFormat(NamedTuple):
    """The functions that read and write one source directory format."""

    export: Callable  # (package, outputdir, packageid) -> list of written paths
    build: Callable  # (sourcedir) -> (package, riocli settings)
    setpackageid: Callable  # (sourcedir, packageid) -> path of the file updated


sourceformats = {
    'yaml': SourceFormat(exportyaml, buildyaml, _setpackageidyaml),
}


def publishsource(token: str, sourcedir: str, schemafile: str = None, dryrun: bool = False,
                  sourceformat: str = 'yaml'):
    """Build a source directory and replace the package it names, or create one.

    When riocli.packageId is set, replace that package with update-package's
    checks, diff, and backup. When it is empty, import a new package and record
    its ID in the source. Return a package response, or None when nothing was written.
    """
    handler = sourceformats[sourceformat]
    package, settings = handler.build(sourcedir)
    packageid = settings.get('packageId') or ''
    with tempfile.TemporaryDirectory() as directory:
        built = os.path.join(directory, 'package.json')
        _writejson(package, built)
        if packageid:
            return updatepackage(token, packageid, built, schemafile, dryrun, keepremote=('token',))
        validatepackage(built, schemafile)
    if dryrun:
        print('Dry run: riocli.packageId is empty, so publishing would create a new package.')
        return None
    response = _request('AddPackage', 'POST', apipackage, token, json.dumps(package))
    try:
        packageid = json.loads(response)['package']['id']
    except (ValueError, TypeError, KeyError):
        raise RiocliError('A package may have been created, but the response has no package ID. '
                          'Find it with list-packages and add it to riocli.packageId before publishing again.')
    try:
        recorded = handler.setpackageid(sourcedir, packageid)
    except (OSError, UnicodeError) as e:
        raise RiocliError(f'Created package {packageid}, but could not record its ID: {e}. '
                          'Add this ID to riocli.packageId before publishing again; '
                          'retrying without it would create another package.')
    print(f'Created package {packageid} and recorded it in {recorded}.')
    return response


def markpackageready(token: str, uuid: str) -> str:
    """Mark a package ready, returning the service response unchanged."""
    return _request('MarkPackageReady', 'PATCH', f'{apipackage}/{uuid}/ready', token)


def printpackagestatus(response: str) -> None:
    """Print the status from a package summary or full package response."""
    try:
        package = json.loads(response)['package']
        status = package['status']
    except (ValueError, TypeError, KeyError):
        raise RiocliError('Invalid package response (missing package status).')
    if not isinstance(status, str) or not status:
        raise RiocliError('Invalid package response (missing package status).')
    print(f'Package status: {status}')


def printpackagesummary(response: str) -> None:
    """Print the ID, name, and status from a package summary response."""
    try:
        package = json.loads(response)['package']
        fields = [('Package ID', package['id']), ('Name', package['name']), ('Status', package['status'])]
    except (ValueError, TypeError, KeyError):
        raise RiocliError('Invalid package response (missing package ID, name, or status).')
    for label, value in fields:
        print(f'{label}: {value}')


def printpackage(package: str) -> None:
    """Print the packages returned by getpackage() as pretty JSON

    Use the response from getpackage() and print the JSON data.

    Parameters
    ----------
    package: str, required
        The JSON data from the /package/{UUID} API endpoint, retrieved by getpackage()
    """
    print(json.dumps(json.loads(package), indent=4))


def printpackagelist(response: str, detail: bool = False) -> None:
    """Print the list of packages returned by getpackagelist() as {UUID} -- Package Name

    Use the response JSON data from getpackagelist(), retrieve a list of package
    UUID values and package names. Display the package list using the format
    UUID -- Package Name.

    Parameters
    ----------
    response: str, required
        The JSON response from the /package API endpoint, retrieved by getpackagelist()

    detail: bool, optional
        Also print the status, counts, and timestamps for each package
    """

    packagedata = json.loads(response)
    if not isinstance(packagedata.get('packages'), list):
        raise RiocliError('Invalid package list response (missing packages list).')
    for package in packagedata['packages']:
        if not isinstance(package, dict) or 'id' not in package or 'name' not in package:
            raise RiocliError('Invalid package list response (package must have an id and name).')
        print(f'{package["id"]} -- {package["name"]}')
        if detail:
            print(f'    Status: {package.get("status")}, challenges: {package.get("numberOfChallenges")}, '
                  f'snapshots: {package.get("numberOfSnapshots")}, events run: {package.get("numberOfEventsRun")}')
            print(f'    Created: {package.get("createdAt")}, updated: {package.get("updatedAt")}')


def _readprofiles(credfile) -> dict:
    """Return the API key for each profile in a credentials file, keyed by profile name.

    A file without [section] headers is the original single-token format: its
    first line is the API key for the default profile. Parse errors never
    include line contents, which could be an API key.
    """
    try:
        with open(credfile, 'r', encoding='utf-8') as fp:
            content = fp.read()
    except OSError as e:
        raise RiocliError(f'Cannot read credentials file {credfile}: {e.strerror}')
    except UnicodeError as e:
        raise RiocliError(f'Invalid credentials file {credfile}: {e}')

    lines = content.splitlines()
    if not any(line.strip().startswith('[') for line in lines):
        token = lines[0].strip() if lines else ''
        if not token:
            raise RiocliError(f'Credentials file {credfile} does not contain an API token.')
        return {'default': token}

    config = configparser.ConfigParser(interpolation=None)
    try:
        config.read_string(content, source=str(credfile))
    except configparser.Error as e:
        lineno = getattr(e, 'lineno', None)
        location = f' at line {lineno}' if lineno else ''
        raise RiocliError(f'Invalid credentials file {credfile}{location} ({type(e).__name__}).')
    return {name: config[name].get('api_key', '').strip() for name in config.sections()}


def readcredentials(credfile="", profile="default") -> str:
    """ Get the API key for a profile from the specified credentials file

    Reads from ~/.rio/credentials unless otherwise specified. Profiles are INI
    sections holding an api_key value, as in the AWS CLI credentials file.

    Parameters
    ----------
    credfile: str, optional
        The credentials file name; defaults to ~/.rio/credentials

    profile: str, optional
        The profile name; defaults to default
    """

    if (credfile == ""):
        credfile = credentialfiledefault

    profiles = _readprofiles(credfile)
    if profile not in profiles:
        raise RiocliError(f'Profile {profile!r} not found in credentials file {credfile} '
                          f'(available: {", ".join(profiles) or "none"}).')
    if not profiles[profile]:
        raise RiocliError(f'Profile {profile!r} in credentials file {credfile} has no api_key.')
    return profiles[profile]


def listprofiles(credfile="") -> list:
    """Return the profile names in the credentials file, without their API keys."""
    return list(_readprofiles(credfile or credentialfiledefault))


def _parser_help(parser):
    """ Display help information

    Return help information.

    Parameters
    ----------
    None
    """

    return f"""
NAME
       riocli

DESCRIPTION
       The Range.io Command Line Interface (riocli) is a tool to manage and
       manipulate your Ranges.io packages.

SYNOPSIS

       riocli [options] <command> [parameters]

       Use riocli <command> help for information on a specific command. The
       synopsis for each command shows its parameters and their usage. Optional
       parameters are shown in square brackets.

USAGE

       {parser.format_usage()}

OPTIONS
       -c|--config (string)

       Specify an Ranges.io credentials file with the API token. Defaults to
       ~/.rio/credentials.

       --profile (string)

       Use the API key from the named profile in the credentials file.
       Defaults to the RIO_PROFILE environment variable, then default.

       --debug (boolean)

       Write each API request and response to stderr.

       --version (boolean)

       Print the riocli version and exit.

AVAILABLE SERVICES

       o add-debrief-hints
       o delete-debriefs
       o get-package
       o export-package
       o add-package
       o validate-package
       o update-package
       o export-source
       o build-source
       o publish-source
       o mark-package-ready
       o get-user-identity
       o list-files
       o list-packages
       o list-permissions
       o list-profiles
"""


def _parser_listpackages_help(parser):
    return f"""
DESCRIPTION

        list-packages will display a list of the packages available with the
        calling token including the ID and package name information.
        All pages are retrieved automatically.

        The list includes only packages authored by the calling token's user;
        packages by other organisation members and snapshots are excluded.

        --detail adds the status, challenge, snapshot, and events-run counts,
        and the created and updated times for each package.

        --order-by sorts on id, name, created_at, or updated_at (default
        name); --order-direction is asc (default) or desc.

USAGE

        {parser.format_usage()}

EXAMPLE

        riocli list-packages --detail --order-by updated_at --order-direction desc

"""


def _parser_getpackage_help(parser):
    return f"""
DESCRIPTION

        get-package will display the specified package contents. You must
        specify the ID value as a UUID.

        You can get a list of your packages using list-packages.

USAGE

        {parser.format_usage()}

EXAMPLE

        riocli get-package --packageid 9a511970-485d-471c-ab3f-b7214319a8b3

"""


def _parser_addpackage_help(parser):
    return f"""
DESCRIPTION

        add-package will add a new package from a specified JSON file.

USAGE

        {parser.format_usage()}

EXAMPLE

        riocli add-package --packagefile package.json

"""


def _parser_exportpackage_help(parser):
    return f"""
DESCRIPTION

        export-package returns only the package export, suitable for editing
        and version control. Without --output-file, write JSON to stdout.
        An existing output file is never overwritten.

USAGE

        {parser.format_usage()}

EXAMPLE

        riocli export-package --packageid ID --output-file package.json

"""


def _parser_validatepackage_help(parser):
    return f"""
DESCRIPTION

        validate-package checks a local export or API envelope without an API
        token or network access. All validation errors use dotted field paths.

        Validation uses the package JSON Schema bundled with riocli, a copy of
        https://ranges.io/schema/package.schema.v2.json. --schema-file selects
        another copy of that schema (not the OpenAPI document). A missing
        schema is an error; validation is never skipped.

USAGE

        {parser.format_usage()}

EXAMPLE

        riocli validate-package --packagefile package.json

"""


def _parser_updatepackage_help(parser):
    return f"""
DESCRIPTION

        update-package validates a complete local export or API envelope and
        compares it with a fresh remote export. --dry-run shows changed paths
        without writing a backup or replacing the package. When nothing has
        changed, nothing is written.

        Validation uses the bundled package JSON Schema, or --schema-file;
        see validate-package. Both dry runs and writes validate the package.

        A replacement saves the original export in ~/.rio/backups/, sends a
        full replacement, then retrieves the stored package and reports status.
        Omitted fields are removed. Archived packages cannot be replaced.
        Import and replacement do not mark a package ready automatically.

        There are no conditional writes: another author's changes between the
        GET and PUT can be overwritten. A timed-out PUT is not retried because
        it may have succeeded. Export the stored package to check the result
        and use it as the next baseline; the server can renumber IDs and remove
        empty fields during replacement.

USAGE

        {parser.format_usage()}

EXAMPLE

        riocli update-package --packageid ID --packagefile package.json --dry-run

"""


def _parser_exportsource_help(parser):
    return f"""
DESCRIPTION

        export-source writes a package as a source directory for editing and
        version control. Read the package from the service with --packageid,
        or from a local export with --packagefile. An existing, non-empty
        output directory is never overwritten. --format selects the file
        format; yaml, the default, is the only one.

        The yaml format writes package.yaml, then groups/<group>/group.yaml
        and one <challenge>.yaml file per challenge. package.yaml and
        group.yaml list the group and challenge file names in package order.
        Group and challenge IDs and server tokens are omitted; build-source
        assigns positional IDs, as the service does. References to a group or
        challenge become ref:group:<group> and ref:challenge:<group>/<challenge>.

        Multi-line text normally uses YAML literal blocks with LF line endings.
        riocli.lineEndings records the original line endings. Mixed LF and CRLF
        strings use quoted YAML escapes where needed. With --packageid,
        riocli.packageId records the package that publish-source replaces.

USAGE

        {parser.format_usage()}

EXAMPLE

        riocli export-source --packageid ID --output-dir package
        riocli export-source --packagefile package.json --output-dir package

"""


def _parser_buildsource_help(parser):
    return f"""
DESCRIPTION

        build-source assembles a source directory written by export-source
        into a package export, validates it like validate-package, and writes
        the JSON to stdout or to --output-file. The output file is build
        output and is replaced. --format must match the source; yaml is the
        default.

        Missing or unlisted group and challenge files, and ref: values that
        name no group or challenge, are errors.

USAGE

        {parser.format_usage()}

EXAMPLE

        riocli build-source --source-dir package --output-file package.json

"""


def _parser_publishsource_help(parser):
    return f"""
DESCRIPTION

        publish-source builds a source directory and sends it to the service.
        When riocli.packageId in the source is set, it replaces that package
        with the same validation, permission check, change summary, and backup
        as update-package. When riocli.packageId is empty, it imports a new
        package and writes the new ID into the source (package.yaml for the
        yaml format); commit that change so the next publish replaces the
        same package.

        --dry-run builds and validates, then shows the changes or reports
        that a new package would be created, without writing anything.
        Publishing never marks a package ready; use mark-package-ready.

USAGE

        {parser.format_usage()}

EXAMPLE

        riocli publish-source --source-dir package --dry-run
        riocli publish-source --source-dir package

"""


def _parser_markpackageready_help(parser):
    return f"""
DESCRIPTION

        mark-package-ready marks a draft package ready and reports its status.
        An already-ready package succeeds. Snapshots cannot be marked ready.

USAGE

        {parser.format_usage()}

EXAMPLE

        riocli mark-package-ready --packageid ID

"""


def _parser_deletepackage_help(parser):
    return f"""
DESCRIPTION

        delete-package will delete the package specified by the UUID.

        WARNING: This is not recoverable! Make a backup first.

USAGE

        {parser.format_usage()}

EXAMPLE

        riocli delete-package --packageid 9a511970-485d-471c-ab3f-b7214319a8b3

"""


def _parser_adddebriefhints_help(parser):
    return f"""
DESCRIPTION

        add-debrief-hints will add a debrief listing the answers and hints for
        each question, shown after any correct answer. Run it again after
        changing answers or hints to update the debrief in place. Other
        debriefs are preserved. Use delete-debriefs to remove all debriefs.
        The original export is saved in ~/.rio/backups/ before replacement.

        The generated debrief is titled "Answers and Hints" and uses the
        following format:

        ## Answer(s)

        {{answers}}

        ## Hint(s)

        Hint 1 -- {{hint1}}

        Hint 2 -- {{hint2}}

        ... repeated for all hints

USAGE

        {parser.format_usage()}

EXAMPLE

        riocli add-debrief-hints --packageid 9a511970-485d-471c-ab3f-b7214319a8b3

"""


def _parser_deletedebriefs_help(parser):
    return f"""
DESCRIPTION

        delete-debriefs will remove all debriefs from the specified package.
        The original export is saved in ~/.rio/backups/ before replacement.

USAGE

        {parser.format_usage()}

EXAMPLE

        riocli delete-debriefs --packageid 9a511970-485d-471c-ab3f-b7214319a8b3

"""


def _parser_listfiles_help(parser):
    return f"""
DESCRIPTION

        list-files will display the files uploaded by the calling token's user,
        with the ID to use in a package's files array, the size, the upload
        time, the uploader ID, and any checksums.

        Files uploaded by other organisation members, or through the web UI by
        anyone else, are not listed, so a file missing from this list may still
        be a valid package reference. The upload time has no timezone.

USAGE

        {parser.format_usage()}

EXAMPLE

        riocli list-files

"""


def _parser_listprofiles_help(parser):
    return f"""
DESCRIPTION

        list-profiles will display the profile names in the credentials file,
        one per line. API keys are never displayed. A credentials file holding
        only a single token has one profile, default.

        Each profile is an INI section with an api_key value:

        [default]
        api_key = ...

        [workspace2]
        api_key = ...

        Select a profile with --profile NAME or the RIO_PROFILE environment
        variable; otherwise default is used.

USAGE

        {parser.format_usage()}

EXAMPLE

        riocli list-profiles
        riocli --profile workspace2 list-packages

"""


def _parser_listpermissions_help(parser):
    return f"""
DESCRIPTION

        list-permissions will display the permissions granted to the calling
        token, one per line.

USAGE

        {parser.format_usage()}

EXAMPLE

        riocli list-permissions

"""


def _parser_getuseridentity_help(parser):
    return f"""
DESCRIPTION

        get-user-identity will display the username, full name, email address,
        and ID associated with the calling token.

USAGE

        {parser.format_usage()}

EXAMPLE

        riocli get-user-identity

"""


class RiocliParser(argparse.ArgumentParser):
    def error(self, message):
        # Match the AWS CLI: short usage, a pointer to help, then the error
        sys.stderr.write(f"""usage: riocli [options] <command> [parameters]
To see help text, you can run:

  riocli help
  riocli <command> help

riocli: error: {message}
""")
        sys.exit(2)


def _parse_process():

    parser = RiocliParser(formatter_class=argparse.RawTextHelpFormatter)

    # These are core arguments to riocli
    parser.add_argument('-c', '--config', type=str)
    parser.add_argument('--profile', type=str)
    parser.add_argument('--debug', action='store_true')
    parser.add_argument('--version', action='version', version=f'riocli {__version__}')
    # TODO
    # parser.add_argument('-u','--endpoint-url', type=str, nargs='?', const=apiserver)
    parser.set_defaults(config=credentialfiledefault)

    # Add the subparser for riocli package commands
    packagesubparser = parser.add_subparsers(dest='command', required=True)

    # add-debrief-hints
    parser_adddebriefhints = packagesubparser.add_parser('add-debrief-hints',
                                                         formatter_class=argparse.RawTextHelpFormatter)
    parser_adddebriefhints.add_argument('-p', '--packageid', type=str, required=True)
    parser_adddebriefhints.epilog = _parser_adddebriefhints_help(parser_adddebriefhints)

    # delete-debriefs
    parser_deletedebriefs = packagesubparser.add_parser('delete-debriefs',
                                                        formatter_class=argparse.RawTextHelpFormatter)
    parser_deletedebriefs.add_argument('-p', '--packageid', type=str, required=True)
    parser_deletedebriefs.epilog = _parser_deletedebriefs_help(parser_deletedebriefs)

    # add-package
    parser_addpackage = packagesubparser.add_parser('add-package',
                                                    formatter_class=argparse.RawTextHelpFormatter)
    parser_addpackage.add_argument('-f', '--packagefile', type=str, required=True)
    parser_addpackage.epilog = _parser_addpackage_help(parser_addpackage)

    # list-packages
    parser_listpackages = packagesubparser.add_parser('list-packages',
                                                      formatter_class=argparse.RawTextHelpFormatter)
    parser_listpackages.add_argument('--detail', action='store_true')
    parser_listpackages.add_argument('--order-by', choices=['id', 'name', 'created_at', 'updated_at'], default='name')
    parser_listpackages.add_argument('--order-direction', choices=['asc', 'desc'], default='asc')
    parser_listpackages.epilog = _parser_listpackages_help(parser_listpackages)

    # list-files
    parser_listfiles = packagesubparser.add_parser('list-files',
                                                   formatter_class=argparse.RawTextHelpFormatter)
    parser_listfiles.epilog = _parser_listfiles_help(parser_listfiles)

    # list-permissions
    parser_listpermissions = packagesubparser.add_parser('list-permissions',
                                                         formatter_class=argparse.RawTextHelpFormatter)
    parser_listpermissions.epilog = _parser_listpermissions_help(parser_listpermissions)

    # list-profiles
    parser_listprofiles = packagesubparser.add_parser('list-profiles',
                                                      formatter_class=argparse.RawTextHelpFormatter)
    parser_listprofiles.epilog = _parser_listprofiles_help(parser_listprofiles)

    # get-package
    parser_getpackage = packagesubparser.add_parser('get-package',
                                                    formatter_class=argparse.RawTextHelpFormatter)
    parser_getpackage.add_argument('-p', '--packageid', type=str, required=True)
    parser_getpackage.epilog = _parser_getpackage_help(parser_getpackage)

    # export-package
    parser_exportpackage = packagesubparser.add_parser('export-package',
                                                       formatter_class=argparse.RawTextHelpFormatter)
    parser_exportpackage.add_argument('-p', '--packageid', type=str, required=True)
    parser_exportpackage.add_argument('--output-file', type=str)
    parser_exportpackage.epilog = _parser_exportpackage_help(parser_exportpackage)

    # validate-package
    parser_validatepackage = packagesubparser.add_parser('validate-package',
                                                         formatter_class=argparse.RawTextHelpFormatter)
    parser_validatepackage.add_argument('-f', '--packagefile', type=str, required=True)
    parser_validatepackage.add_argument('--schema-file', type=str)
    parser_validatepackage.epilog = _parser_validatepackage_help(parser_validatepackage)

    # update-package
    parser_updatepackage = packagesubparser.add_parser('update-package',
                                                       formatter_class=argparse.RawTextHelpFormatter)
    parser_updatepackage.add_argument('-p', '--packageid', type=str, required=True)
    parser_updatepackage.add_argument('-f', '--packagefile', type=str, required=True)
    parser_updatepackage.add_argument('--schema-file', type=str)
    parser_updatepackage.add_argument('--dry-run', action='store_true')
    parser_updatepackage.epilog = _parser_updatepackage_help(parser_updatepackage)

    # export-source
    parser_exportsource = packagesubparser.add_parser('export-source',
                                                      formatter_class=argparse.RawTextHelpFormatter)
    exportsourcefrom = parser_exportsource.add_mutually_exclusive_group(required=True)
    exportsourcefrom.add_argument('-p', '--packageid', type=str)
    exportsourcefrom.add_argument('-f', '--packagefile', type=str)
    parser_exportsource.add_argument('--output-dir', type=str, required=True)
    parser_exportsource.add_argument('--format', dest='sourceformat', choices=sorted(sourceformats), default='yaml')
    parser_exportsource.epilog = _parser_exportsource_help(parser_exportsource)

    # build-source
    parser_buildsource = packagesubparser.add_parser('build-source',
                                                     formatter_class=argparse.RawTextHelpFormatter)
    parser_buildsource.add_argument('--source-dir', type=str, required=True)
    parser_buildsource.add_argument('--output-file', type=str)
    parser_buildsource.add_argument('--schema-file', type=str)
    parser_buildsource.add_argument('--format', dest='sourceformat', choices=sorted(sourceformats), default='yaml')
    parser_buildsource.epilog = _parser_buildsource_help(parser_buildsource)

    # publish-source
    parser_publishsource = packagesubparser.add_parser('publish-source',
                                                       formatter_class=argparse.RawTextHelpFormatter)
    parser_publishsource.add_argument('--source-dir', type=str, required=True)
    parser_publishsource.add_argument('--schema-file', type=str)
    parser_publishsource.add_argument('--dry-run', action='store_true')
    parser_publishsource.add_argument('--format', dest='sourceformat', choices=sorted(sourceformats), default='yaml')
    parser_publishsource.epilog = _parser_publishsource_help(parser_publishsource)

    # mark-package-ready
    parser_markpackageready = packagesubparser.add_parser('mark-package-ready',
                                                          formatter_class=argparse.RawTextHelpFormatter)
    parser_markpackageready.add_argument('-p', '--packageid', type=str, required=True)
    parser_markpackageready.epilog = _parser_markpackageready_help(parser_markpackageready)

    # delete-package - not yet implemented by RIO 2023-03-23
    # parser_deletepackage = packagesubparser.add_parser('delete-package',
    #                                                    formatter_class=argparse.RawTextHelpFormatter)
    # parser_deletepackage.add_argument('-p', '--packageid', type=str, required=True)
    # parser_deletepackage.epilog = _parser_deletepackage_help(parser_deletepackage)

    # get-user-identity
    parser_getuseridentity = packagesubparser.add_parser('get-user-identity',
                                                         formatter_class=argparse.RawTextHelpFormatter)
    parser_getuseridentity.epilog = _parser_getuseridentity_help(parser_getuseridentity)

    parser.epilog = _parser_help(parser)

    # Like the AWS CLI, accept `riocli help` and `riocli <command> help`
    argv = sys.argv[1:]
    if argv and argv[-1] == 'help':
        argv[-1] = '--help'

    args = parser.parse_args(argv)

    global debug
    debug = args.debug

    try:
        if args.command == 'validate-package':
            validatepackage(args.packagefile, args.schema_file)
            print('Package is valid.')
            return 0

        if args.command == 'build-source':
            buildsourcefile(args.source_dir, args.output_file, args.schema_file, args.sourceformat)
            return 0

        if args.command == 'export-source' and args.packagefile:
            sourceformats[args.sourceformat].export(readpackagefile(args.packagefile), args.output_dir)
            print(f'Wrote {args.sourceformat} source to {args.output_dir}.')
            return 0

        if args.command == 'list-profiles':
            print('\n'.join(listprofiles(args.config)))
            return 0

        token = readcredentials(args.config, args.profile or os.environ.get('RIO_PROFILE') or 'default')

        if args.command == 'add-debrief-hints':
            printpackagesummary(adddebriefhints(token, args.packageid))
        elif args.command == 'add-package':
            printpackagesummary(addpackage(token, args.packagefile))
        elif args.command == 'list-packages':
            printpackagelist(getpackagelist(token, args.order_by, args.order_direction), args.detail)
        elif args.command == 'list-files':
            printfiles(getfiles(token))
        elif args.command == 'list-permissions':
            printpermissions(getpermissions(token))
        elif args.command == 'get-user-identity':
            printuser(getuser(token))
        elif args.command == 'get-package':
            printpackage(getpackage(token, args.packageid))
        elif args.command == 'export-package':
            printexport(exportpackage(token, args.packageid), args.output_file)
        elif args.command == 'update-package':
            stored = updatepackage(token, args.packageid, args.packagefile, args.schema_file, args.dry_run)
            if stored is not None:
                printpackagestatus(stored)
        elif args.command == 'export-source':
            sourceformats[args.sourceformat].export(exportpackage(token, args.packageid), args.output_dir,
                                                    args.packageid)
            print(f'Wrote {args.sourceformat} source to {args.output_dir}.')
        elif args.command == 'publish-source':
            stored = publishsource(token, args.source_dir, args.schema_file, args.dry_run, args.sourceformat)
            if stored is not None:
                printpackagestatus(stored)
        elif args.command == 'mark-package-ready':
            printpackagestatus(markpackageready(token, args.packageid))
        elif args.command == 'delete-debriefs':
            deletedebriefs(token, args.packageid)
        elif args.command == 'delete-package':
            deletepackage(token, args.packageid)
    except RiocliError as e:
        sys.stderr.write(f'{e}\n')
        return 1

    return 0


if __name__ == '__main__':

    sys.exit(_parse_process())
