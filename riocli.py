#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.9"
# dependencies = [
#     "requests",
# ]
# ///

import sys
import json
import pathlib
import argparse
import requests


apiurl = 'https://ranges.io/api/v1'
apipackage = '/package'
credentialfiledefault = pathlib.Path.home() / '.rio' / 'credentials'
apiserver = 'https://ranges.io'
debug = False
debrieftitle = 'Answers and Hints'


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


def _summarizechallenge(challenge):
    """
    Accept a challenge object and make opinionated summary decisions,
    returning a multi-line string.

    Parameters
    ----------
    challenge: str, required
        The challenge object from the package
    """
    # challengetitle = f'{group["name"]} - {challenge["longTitle"]}'
    # challengebriefing = f'{challenge["briefing"]}'

    challengeanswers = ''
    for answer in challenge.get('answer', {}).get('answers', []):
        # Sometimes answer['value'] is an empty string
        if answer['correct'] and answer['value']:
            # Ranges.io doesn't store the flag in flag format;
            # reconstruct flag format for player
            if challenge['answer']['mode'] == 'Prefixed':
                challengeanswers += f"* {challenge['answer']['prefix']}{{{answer['value']}}}, "
            else:
                challengeanswers += f"* {answer['value']}, "
    challengeanswers = challengeanswers[:-2]

    challengehints = ''
    for hint in challenge.get('hints', {}).get('options', []):
        challengehints += f"{hint['title']} -- {hint['content']}\n\n"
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
        # I don't think there will be a time when there are hints but no answer /shrug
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
    package = _getpackageexport(token, uuid)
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
    try:
        with open(packagefile, 'r', encoding='utf-8') as f:
            package = json.loads(f.read())
    except OSError as e:
        raise RiocliError(f'Cannot read package file {packagefile}: {e.strerror}')
    except (json.JSONDecodeError, UnicodeError) as e:
        raise RiocliError(f'Invalid package data in {packagefile}: {e}')

    # Downloading a package from the web UI returns a different format than
    # retrieving the same package from the API. Handle either data format.
    if isinstance(package, dict) and isinstance(package.get('package'), dict):
        package = package['package'].get('export')

    try:
        _validatepackage(package)
    except RiocliError as e:
        raise RiocliError(f'Invalid package data in {packagefile}: {e}')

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
    package = _getpackageexport(token, uuid)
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


def getpackagelist(token: str) -> str:
    """Get the list of Ranges.io packages for the supplied token

    Request and return the JSON for the package list endpoint.

    Parameters
    ----------
    token: str, required
        The token for author package access.
    """

    return _request('ListPackages', 'GET', apipackage, token)


def getpermissions(token: str) -> list:
    """Get the Ranges.io permissions for the specified token.

    Return a list of the Ranges.io permissions for the specified token.

    Parameters
    ----------
    token: str, required
        The token for author package access.
    """

    packagedata = json.loads(getpackagelist(token))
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

    packagedata = json.loads(getpackagelist(token))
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


def _getpackageexport(token: str, uuid: str) -> dict:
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
    """

    p = json.loads(getpackage(token, uuid))

    if not isinstance(p.get('package'), dict):
        raise RiocliError('Invalid package response (missing package object).')
    package = p['package'].get('export')
    _validatepackage(package)
    return package


def printpackage(package: str) -> None:
    """Print the packages returned by getpackage() as pretty JSON

    Use the response from getpackage() and print the JSON data.

    Parameters
    ----------
    package: str, required
        The JSON data from the /package/{UUID} API endpoint, retrieved by getpackage()
    """
    print(json.dumps(json.loads(package), indent=4))


def printpackagelist(response: str) -> None:
    """Print the list of packages returned by getpackagelist() as {UUID} -- Package Name

    Use the response JSON data from getpackagelist(), retrieve a list of package
    UUID values and package names. Display the package list using the format
    UUID -- Package Name.

    Parameters
    ----------
    response: str, required
        The JSON response from the /package API endpoint, retrieved by getpackagelist()
    """

    packagedata = json.loads(response)
    if not isinstance(packagedata.get('packages'), list):
        raise RiocliError('Invalid package list response (missing packages list).')
    for package in packagedata['packages']:
        if not isinstance(package, dict) or 'id' not in package or 'name' not in package:
            raise RiocliError('Invalid package list response (package must have an id and name).')
        print(f'{package["id"]} -- {package["name"]}')


def readcredentials(credfile="") -> str:
    """ Get the token value from the specified credentials file

    Reads the token from the credentials file. Reads from ~/.rio/credentials
    unless otherwise specified.

    Parameters
    ----------
    credfile: str, optional
        The credentials file name; defaults to ~/.rio/credentials
    """

    if (credfile == ""):
        credfile = credentialfiledefault

    try:
        with open(credfile, 'r', encoding='utf-8') as fp:
            token = fp.readline().strip()
    except OSError as e:
        raise RiocliError(f'Cannot read credentials file {credfile}: {e.strerror}')
    except UnicodeError as e:
        raise RiocliError(f'Invalid credentials file {credfile}: {e}')

    if not token:
        raise RiocliError(f'Credentials file {credfile} does not contain an API token.')
    return token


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

       --debug (boolean)

       Write each API request and response to stderr.

AVAILABLE SERVICES

       o add-debrief-hints
       o delete-debriefs
       o get-package
       o add-package
       o get-user-identity
       o list-packages
       o list-permissions
"""


def _parser_listpackages_help(parser):
    return f"""
DESCRIPTION

        list-packages will display a list of the packages available with the
        calling token including the ID and package name information.

USAGE

        {parser.format_usage()}

EXAMPLE

        riocli list-packages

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

USAGE

        {parser.format_usage()}

EXAMPLE

        riocli delete-debriefs --packageid 9a511970-485d-471c-ab3f-b7214319a8b3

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
    parser.add_argument('--debug', action='store_true')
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
    parser_listpackages.epilog = _parser_listpackages_help(parser_listpackages)

    # list-permissions
    parser_listpermissions = packagesubparser.add_parser('list-permissions',
                                                         formatter_class=argparse.RawTextHelpFormatter)
    parser_listpermissions.epilog = _parser_listpermissions_help(parser_listpermissions)

    # get-package
    parser_getpackage = packagesubparser.add_parser('get-package',
                                                    formatter_class=argparse.RawTextHelpFormatter)
    parser_getpackage.add_argument('-p', '--packageid', type=str, required=True)
    parser_getpackage.epilog = _parser_getpackage_help(parser_getpackage)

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
        token = readcredentials(args.config)

        if args.command == 'add-debrief-hints':
            print(adddebriefhints(token, args.packageid))
        elif args.command == 'add-package':
            print(addpackage(token, args.packagefile))
        elif args.command == 'list-packages':
            printpackagelist(getpackagelist(token))
        elif args.command == 'list-permissions':
            printpermissions(getpermissions(token))
        elif args.command == 'get-user-identity':
            printuser(getuser(token))
        elif args.command == 'get-package':
            printpackage(getpackage(token, args.packageid))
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
