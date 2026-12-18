# /// script
# requires-python = ">=3.9"
# dependencies = [
#     "requests",
#     "jsonschema>=4.18",
#     "pyyaml",
# ]
# ///

import contextlib
import copy
import io
import json
import os
import pathlib
import tempfile
import unittest
from unittest.mock import Mock, patch

import requests

import riocli


def response(body='{}', status=200):
    return Mock(text=body, status_code=status, reason='Test response')


class RequestTests(unittest.TestCase):
    def test_request_options_and_response(self):
        with patch.object(requests, 'request', return_value=response()) as request:
            self.assertEqual(riocli._request('UpdatePackage', 'PUT', '/package/example', 'token', '{}'), '{}')
        request.assert_called_once_with(
            'PUT', f'{riocli.apiurl}/package/example',
            headers={'Authorization': 'Bearer token'}, data='{}', timeout=(10, 60))

    def test_http_failures(self):
        for status in [302, 401, 500]:
            with self.subTest(status=status):
                with patch.object(requests, 'request', return_value=response('Failure', status)):
                    with self.assertRaisesRegex(riocli.RiocliError,
                                                rf'^An error occurred \({status}\) when calling the ListPackages'):
                        riocli.getpackagelist('token')

    def test_transport_failures(self):
        cases = [(requests.ConnectTimeout('Timed out'), 'Connect timeout on endpoint URL'),
                 (requests.ReadTimeout('Timed out'), 'Read timeout on endpoint URL'),
                 (requests.ConnectionError('Connection failed'), 'Could not connect to the endpoint URL')]
        for error, expected in cases:
            with self.subTest(error=error):
                with patch.object(requests, 'request', side_effect=error):
                    with self.assertRaisesRegex(riocli.RiocliError, expected):
                        riocli.getpackagelist('token')

    def test_invalid_responses(self):
        bodies = ['', '<html>Maintenance</html>', 'null', '[]',
                  '{"errors": null}', '{"errors": "Failure"}', '{"errors": [null]}']
        for body in bodies:
            with self.subTest(body=body):
                with patch.object(requests, 'request', return_value=response(body)):
                    with self.assertRaises(riocli.RiocliError):
                        riocli.getpackagelist('token')

    def test_error_bodies_on_http_failures(self):
        cases = [
            (403, {'errors': [{'code': 'APIKEYFORB', 'title': 'API key forbidden', 'detail': 'No permission'}]},
             r'^An error occurred \(APIKEYFORB\) when calling the AddPackage operation: No permission$'),
            (400, {'errors': [{'code': 'FIELDINVALID', 'title': 'Invalid field', 'detail': 'Must be a string',
                               'metadata': {'field': {'pointer': 'groups.0.challenges.2.id'}}},
                              {'code': 'FIELDUNKNOWN', 'title': 'Unknown field', 'detail': ''}]},
             r'^An error occurred \(FIELDINVALID\) when calling the AddPackage operation: Must be a string '
             r'\(at groups\.0\.challenges\.2\.id\)\n'
             r'An error occurred \(FIELDUNKNOWN\) when calling the AddPackage operation: Unknown field$'),
            (500, {'errors': []}, r'^An error occurred \(500\) when calling the AddPackage operation: Test response$'),
            (500, {'errors': ['Failure']}, r'^An error occurred \(500\)'),
        ]
        for status, body, expected in cases:
            with self.subTest(status=status, body=body):
                with patch.object(requests, 'request', return_value=response(json.dumps(body), status)):
                    with self.assertRaisesRegex(riocli.RiocliError, expected):
                        riocli._request('AddPackage', 'POST', '/package', 'token', '{}')

    def test_empty_write_responses(self):
        for method in ['POST', 'PUT', 'DELETE']:
            with self.subTest(method=method):
                with patch.object(requests, 'request', return_value=response('', 204)):
                    self.assertEqual(riocli._request('Example', method, '/package/example', 'token'), '')

    def test_api_errors_for_every_method(self):
        body = json.dumps({'errors': [{'code': 'PKGNOTFOUND', 'title': 'Not found', 'detail': 'Package not found'}]})
        for method in ['GET', 'POST', 'PUT', 'DELETE']:
            with self.subTest(method=method):
                with patch.object(requests, 'request', return_value=response(body)):
                    with self.assertRaisesRegex(riocli.RiocliError, r'^An error occurred \(PKGNOTFOUND\) when '
                                                'calling the Example operation: Package not found$'):
                        riocli._request('Example', method, '/package/example', 'token')


class PackageTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        home = patch.object(pathlib.Path, 'home', return_value=pathlib.Path(directory.name))
        home.start()
        self.addCleanup(home.stop)
        stderr = contextlib.redirect_stderr(io.StringIO())
        stderr.__enter__()
        self.addCleanup(stderr.__exit__, None, None, None)
        self.package = {
            'name': 'Example package',
            'extra': {'keep': True},
            'groups': [{'name': 'Example group', 'challenges': [{
                'id': '7',
                'briefing': 'A question',
                'answer': {'mode': 'Prefixed', 'prefix': 'flag',
                           'answers': [{'correct': True, 'value': 'answer'}]},
                'hints': {'options': [{'title': 'Hint', 'content': 'A hint'}]},
                'debriefs': [{'title': 'Walkthrough', 'content': 'Preserve this'}],
                'extra': {'keep': True},
            }]}],
        }

    def test_add_package_accepts_both_formats(self):
        for data in [self.package, {'package': {'export': self.package}}]:
            with self.subTest(data=data):
                with tempfile.TemporaryDirectory() as directory:
                    path = pathlib.Path(directory) / 'package.json'
                    path.write_text(json.dumps(data), encoding='utf-8')
                    with patch.object(riocli, '_request', return_value='{}') as request:
                        self.assertEqual(riocli.addpackage('token', str(path)), '{}')
                    self.assertEqual(json.loads(request.call_args.args[4]), self.package)

    def test_add_package_rejects_invalid_data_without_uploading(self):
        data = [None, [], 1, {}, {'package': None}, {'package': {'export': None}},
                {'groups': None}, {'groups': [None]}, {'groups': [{}]},
                {'groups': [{'challenges': None}]}, {'groups': [{'challenges': [None]}]},
                {'groups': [{'challenges': [{'debriefs': None}]}]}]
        bodies = [json.dumps(value).encode('utf-8') for value in data]
        bodies.extend([b'{', b'\xff'])
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / 'package.json'
            for body in bodies:
                with self.subTest(body=body):
                    path.write_bytes(body)
                    with patch.object(riocli, '_request') as request:
                        with self.assertRaisesRegex(riocli.RiocliError, 'Invalid package data'):
                            riocli.addpackage('token', str(path))
                        request.assert_not_called()

    def adddebriefs(self):
        with patch.object(riocli, '_getpackageexport', return_value=self.package):
            with patch.object(riocli, '_request', return_value='{}') as request:
                riocli.adddebriefhints('token', 'example')
        return json.loads(request.call_args.args[4])

    def test_add_debriefs_preserves_other_content(self):
        original = copy.deepcopy(self.package)
        saved = self.adddebriefs()
        debriefs = saved['groups'][0]['challenges'][0]['debriefs']
        self.assertEqual(len(debriefs), 2)
        self.assertEqual(debriefs[1]['title'], 'Answers and Hints')
        self.assertEqual(debriefs[1]['activationMode'], 'Any correct answer')
        self.assertIn('flag{answer}', debriefs[1]['content'])
        self.assertIn('A hint', debriefs[1]['content'])
        debriefs.pop()
        self.assertEqual(saved, original)

    def test_add_debriefs_updates_generated_debrief_in_place(self):
        self.package = self.adddebriefs()
        challenge = self.package['groups'][0]['challenges'][0]
        challenge['debriefs'].append({'title': 'Later', 'content': 'Keep last'})
        challenge['hints']['options'][0]['content'] = 'A changed hint'
        debriefs = self.adddebriefs()['groups'][0]['challenges'][0]['debriefs']
        self.assertEqual([d['title'] for d in debriefs], ['Walkthrough', 'Answers and Hints', 'Later'])
        self.assertIn('A changed hint', debriefs[1]['content'])
        self.assertNotIn('A hint', debriefs[1]['content'])

    def test_add_debriefs_replaces_legacy_title(self):
        challenge = self.package['groups'][0]['challenges'][0]
        challenge['debriefs'] = [
            {'title': 'Debrief: An old briefing', 'activationMode': 'Any correct answer',
             'content': '\n## Answer(s)\n\n* flag{old}\n'},
            {'title': 'Debrief: Written by hand', 'content': 'Not generated'},
            {'title': 'Debrief', 'content': '## Answer(s) written by hand'},
        ]
        debriefs = self.adddebriefs()['groups'][0]['challenges'][0]['debriefs']
        self.assertEqual([d['title'] for d in debriefs],
                         ['Answers and Hints', 'Debrief: Written by hand', 'Debrief'])
        self.assertIn('flag{answer}', debriefs[0]['content'])

    def test_add_debriefs_removes_generated_debrief_without_answers(self):
        challenge = self.package['groups'][0]['challenges'][0]
        challenge['debriefs'].append({'title': 'Answers and Hints', 'content': 'Stale'})
        challenge['answer']['answers'] = []
        debriefs = self.adddebriefs()['groups'][0]['challenges'][0]['debriefs']
        self.assertEqual([d['title'] for d in debriefs], ['Walkthrough'])

    def test_add_debriefs_handles_optional_fields(self):
        challenges = self.package['groups'][0]['challenges']
        del challenges[0]['debriefs']
        del challenges[0]['hints']
        challenges.append({'id': '8', 'shortTitle': 'Alias', 'longTitle': 'Alias', 'pointsTo': '7'})
        challenges.append({'id': '9', 'shortTitle': 'Empty', 'longTitle': 'Empty'})
        saved = self.adddebriefs()['groups'][0]['challenges']
        self.assertEqual(saved[0]['debriefs'][0]['title'], 'Answers and Hints')
        self.assertNotIn('Hint(s)', saved[0]['debriefs'][0]['content'])
        self.assertNotIn('debriefs', saved[1])
        self.assertNotIn('debriefs', saved[2])

    def test_delete_debriefs_preserves_other_content(self):
        expected = copy.deepcopy(self.package)
        expected['groups'][0]['challenges'][0]['debriefs'] = []
        with patch.object(riocli, '_getpackageexport', return_value=self.package):
            with patch.object(riocli, '_request', return_value='{}') as request:
                riocli.deletedebriefs('token', 'example')
        self.assertEqual(json.loads(request.call_args.args[4]), expected)

    def test_invalid_package_responses_are_not_written(self):
        for data in [{}, {'package': None}, {'package': {'export': {'groups': None}}}]:
            for command in [riocli.adddebriefhints, riocli.deletedebriefs]:
                with self.subTest(data=data, command=command.__name__):
                    with patch.object(requests, 'request', return_value=response(json.dumps(data))) as request:
                        with self.assertRaises(riocli.RiocliError):
                            command('token', 'example')
                        self.assertEqual(request.call_count, 1)
                        self.assertEqual(request.call_args.args[0], 'GET')


class CliTests(unittest.TestCase):
    def runcommand(self, arguments, body='{}'):
        stdout, stderr = io.StringIO(), io.StringIO()
        with patch('sys.argv', ['riocli', *arguments]), \
                patch.object(riocli, 'readcredentials', return_value='token'), \
                patch.object(requests, 'request', return_value=response(body)), \
                contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            try:
                status = riocli._parse_process()
            except SystemExit as error:
                status = error.code
        return status, stdout.getvalue(), stderr.getvalue()

    def test_api_errors_exit_one(self):
        body = '{"errors": [{"code": "PKGNOTFOUND", "title": "Not found", "detail": "Not found"}]}'
        commands = [['get-package', '-p', 'example'], ['list-packages'], ['list-permissions'],
                    ['get-user-identity'], ['add-debrief-hints', '-p', 'example'],
                    ['delete-debriefs', '-p', 'example'], ['export-package', '-p', 'example'],
                    ['mark-package-ready', '-p', 'example']]
        for command in commands:
            with self.subTest(command=command):
                status, stdout, stderr = self.runcommand(command, body)
                self.assertEqual(status, 1)
                self.assertEqual(stdout, '')
                self.assertIn('PKGNOTFOUND', stderr)

    def test_malformed_responses_exit_one(self):
        cases = [(['list-packages'], '<html>Maintenance</html>'), (['list-packages'], '{}'),
                 (['list-packages'], '{"packages": [null]}'), (['list-permissions'], '{}'),
                 (['get-user-identity'], '{}'), (['get-user-identity'], '{"request": {"requester": {}}}')]
        for command, body in cases:
            with self.subTest(command=command, body=body):
                status, stdout, stderr = self.runcommand(command, body)
                self.assertEqual(status, 1)
                self.assertEqual(stdout, '')
                self.assertNotEqual(stderr, '')

    def test_successful_read_commands(self):
        cases = [(['list-packages'], {'packages': [{'id': 'example', 'name': 'Example'}]}, 'example -- Example'),
                 (['list-permissions'], {'permissions': ['read', 'write']}, 'read\nwrite'),
                 (['get-user-identity'], {'request': {'requester': {
                     'displayName': 'author', 'realName': 'An Author', 'email': 'author@example.com', 'id': 1,
                 }}}, 'Username:  author\nFull name: An Author\nEmail:     author@example.com\nID:        1'),
                 (['get-package', '-p', 'example'], {'package': {'export': {'groups': []}}}, None)]
        for command, data, expected in cases:
            with self.subTest(command=command):
                status, stdout, stderr = self.runcommand(command, json.dumps(data))
                self.assertEqual(status, 0)
                self.assertEqual(stderr, '')
                if expected is None:
                    self.assertEqual(json.loads(stdout), data)
                else:
                    self.assertEqual(stdout.strip(), expected)

    def test_add_package_prints_summary(self):
        fixture = str(pathlib.Path(__file__).parent / 'tests' / 'fixtures' / 'package.json')
        body = json.dumps({'request': {'requester': {'email': 'author@example.com'}},
                           'package': {'id': 'new-id', 'name': 'Example', 'status': 'draft',
                                       'author': {'email': 'author@example.com'}}})
        status, stdout, stderr = self.runcommand(['add-package', '-f', fixture], body)
        self.assertEqual(status, 0)
        self.assertEqual(stderr, '')
        self.assertEqual(stdout, 'Package ID: new-id\nName: Example\nStatus: draft\n')

    def test_add_debrief_hints_prints_summary(self):
        body = json.dumps({'package': {'id': 'example', 'name': 'Example', 'status': 'ready'}})
        with patch.object(riocli, 'adddebriefhints', return_value=body) as add:
            status, stdout, stderr = self.runcommand(['add-debrief-hints', '-p', 'example'])
        add.assert_called_once_with('token', 'example')
        self.assertEqual(status, 0)
        self.assertEqual(stderr, '')
        self.assertEqual(stdout, 'Package ID: example\nName: Example\nStatus: ready\n')

    def test_add_package_malformed_response(self):
        fixture = str(pathlib.Path(__file__).parent / 'tests' / 'fixtures' / 'package.json')
        for body in ['{}', '{"package": null}', '{"package": {"id": "new-id"}}']:
            with self.subTest(body=body):
                status, stdout, stderr = self.runcommand(['add-package', '-f', fixture], body)
                self.assertEqual(status, 1)
                self.assertEqual(stdout, '')
                self.assertIn('missing package ID, name, or status', stderr)

    def test_help(self):
        for arguments in [['help'], ['--help'], ['-c', 'unused', 'help'], ['list-permissions', 'help'],
                          ['get-package', 'help'], ['get-user-identity', '--help'],
                          ['export-package', 'help'], ['validate-package', 'help'],
                          ['update-package', 'help'], ['mark-package-ready', 'help']]:
            with self.subTest(arguments=arguments):
                status, stdout, stderr = self.runcommand(arguments)
                self.assertEqual(status, 0)
                self.assertIn('DESCRIPTION', stdout)
                self.assertNotIn('TODO', stdout)
                self.assertEqual(stderr, '')

    def test_version(self):
        status, stdout, stderr = self.runcommand(['--version'])
        self.assertEqual(status, 0)
        self.assertEqual(stdout, f'riocli {riocli.__version__}\n')
        self.assertEqual(stderr, '')

    def test_usage_errors(self):
        cases = [([], 'required: command'), (['--config', 'unused'], 'required: command'),
                 (['bogus'], 'invalid choice'), (['get-package'], 'required: -p/--packageid')]
        for arguments, expected in cases:
            with self.subTest(arguments=arguments):
                status, stdout, stderr = self.runcommand(arguments)
                self.assertEqual(status, 2)
                self.assertEqual(stdout, '')
                self.assertTrue(stderr.startswith('usage: riocli [options] <command> [parameters]\n'))
                self.assertIn('  riocli <command> help\n', stderr)
                self.assertIn(f'riocli: error: the following arguments are {expected}'
                              if 'required' in expected else expected, stderr)

    def test_validation_cli_needs_neither_credentials_nor_network(self):
        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory)
            packagefile, schemafile = root / 'package.json', root / 'schema.json'
            packagefile.write_text('{"name": "Example", "groups": []}', encoding='utf-8')
            schemafile.write_text(json.dumps({
                '$schema': 'https://json-schema.org/draft/2020-12/schema', 'type': 'object',
                'required': ['name'], 'properties': {'name': {'type': 'string'}},
            }), encoding='utf-8')
            args = ['riocli', '--config', 'missing', 'validate-package', '--packagefile', str(packagefile),
                    '--schema-file', str(schemafile)]
            for valid in [True, False]:
                if not valid:
                    packagefile.write_text('{"groups": []}', encoding='utf-8')
                stdout, stderr = io.StringIO(), io.StringIO()
                with patch('sys.argv', args), \
                        patch.object(riocli, 'readcredentials', side_effect=AssertionError('Credentials read')), \
                        patch.object(requests, 'request', side_effect=AssertionError('Network used')), \
                        contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                    status = riocli._parse_process()
                self.assertEqual(status, 0 if valid else 1)
                self.assertIn('Package is valid.' if valid else 'Package validation failed',
                              stdout.getvalue() if valid else stderr.getvalue())

    def test_new_api_command_dispatch(self):
        status, stdout, stderr = self.runcommand(
            ['export-package', '-p', 'example'], '{"package": {"export": {"groups": []}}}')
        self.assertEqual((status, stderr), (0, ''))
        self.assertEqual(json.loads(stdout), {'groups': []})
        ready = '{"package": {"id": "example", "name": "Example", "status": "ready"}}'
        status, stdout, stderr = self.runcommand(['mark-package-ready', '-p', 'example'], ready)
        self.assertEqual((status, stdout, stderr), (0, 'Package ID: example\nName: Example\nStatus: ready\n', ''))
        stored = '{"package": {"id": "example", "name": "Example", "status": "draft"}}'
        with patch.object(riocli, 'updatepackage', return_value=stored) as update:
            status, stdout, stderr = self.runcommand(['update-package', '-p', 'example', '-f', 'local.json',
                                                     '--schema-file', 'schema.json', '--dry-run'])
        self.assertEqual((status, stderr), (0, ''))
        update.assert_called_once_with('token', 'example', 'local.json', 'schema.json', True)

    def test_credentials(self):
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / 'credentials'
            for body in [b'', b'\n', b'   \n', b'\xff']:
                with self.subTest(body=body):
                    path.write_bytes(body)
                    with self.assertRaises(riocli.RiocliError):
                        riocli.readcredentials(path)
            path.write_text('token\nignored\n', encoding='utf-8')
            self.assertEqual(riocli.readcredentials(path), 'token')


class ProfileTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = pathlib.Path(directory.name) / 'credentials'
        self.path.write_text('[default]\napi_key = key-default\n\n[workspace2]\napi_key = key-two%\n'
                             '\n[empty]\n', encoding='utf-8')

    def test_profiles(self):
        self.assertEqual(riocli.readcredentials(self.path), 'key-default')
        self.assertEqual(riocli.readcredentials(self.path, 'workspace2'), 'key-two%')
        self.assertEqual(riocli.listprofiles(self.path), ['default', 'workspace2', 'empty'])

    def test_single_token_file_is_default_profile(self):
        self.path.write_text('legacy-token\n', encoding='utf-8')
        self.assertEqual(riocli.readcredentials(self.path), 'legacy-token')
        self.assertEqual(riocli.listprofiles(self.path), ['default'])
        with self.assertRaisesRegex(riocli.RiocliError, r"Profile 'workspace2' not found .*available: default"):
            riocli.readcredentials(self.path, 'workspace2')

    def test_profile_errors(self):
        with self.assertRaisesRegex(riocli.RiocliError, r"Profile 'missing' not found .*default, workspace2, empty"):
            riocli.readcredentials(self.path, 'missing')
        with self.assertRaisesRegex(riocli.RiocliError, "Profile 'empty' .* has no api_key"):
            riocli.readcredentials(self.path, 'empty')

    def test_parse_errors_do_not_show_file_contents(self):
        for body in ['secret-key\n[default]\napi_key = x\n', '[default]\napi_key = x\n[default]\napi_key = y\n',
                     '[default]\nsecret-key\n']:
            with self.subTest(body=body):
                self.path.write_text(body, encoding='utf-8')
                with self.assertRaises(riocli.RiocliError) as raised:
                    riocli.readcredentials(self.path)
                self.assertNotIn('secret-key', str(raised.exception))
                self.assertIn('Invalid credentials file', str(raised.exception))

    def runcommand(self, arguments, environment=None):
        stdout, stderr = io.StringIO(), io.StringIO()
        with patch('sys.argv', ['riocli', '--config', str(self.path), *arguments]), \
                patch.dict(os.environ, environment or {}, clear=False), \
                patch.object(riocli, 'getpermissions', return_value=[]) as getpermissions, \
                contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            if environment is None:
                os.environ.pop('RIO_PROFILE', None)
            status = riocli._parse_process()
        return status, stdout.getvalue(), stderr.getvalue(), getpermissions

    def test_profile_selection_precedence(self):
        cases = [([], None, 'key-default'), ([], {'RIO_PROFILE': 'workspace2'}, 'key-two%'),
                 (['--profile', 'default'], {'RIO_PROFILE': 'workspace2'}, 'key-default'),
                 (['--profile', 'workspace2'], None, 'key-two%')]
        for options, environment, expected in cases:
            with self.subTest(options=options, environment=environment):
                status, _, _, getpermissions = self.runcommand([*options, 'list-permissions'], environment)
                self.assertEqual(status, 0)
                getpermissions.assert_called_once_with(expected)

    def test_list_profiles_needs_no_token_and_hides_keys(self):
        with patch.object(riocli, 'readcredentials', side_effect=AssertionError('Credentials read')):
            status, stdout, stderr, _ = self.runcommand(['list-profiles'])
        self.assertEqual((status, stdout, stderr), (0, 'default\nworkspace2\nempty\n', ''))
        self.assertNotIn('key-', stdout)


class PaginationTests(unittest.TestCase):
    def page(self, page, nextpage, packages):
        return json.dumps({'packages': packages,
                           'request': {'pagination': {'page': page, 'nextPage': nextpage}}})

    def test_fetches_every_page(self):
        first = {'id': 'first', 'name': 'First'}
        second = {'id': 'second', 'name': 'Second'}
        pages = [self.page(1, 2, [first]), self.page(2, None, [second])]
        with patch.object(riocli, '_request', side_effect=pages) as request:
            data = json.loads(riocli.getpackagelist('token'))
        self.assertEqual(data['packages'], [first, second])
        self.assertEqual([call.args[2] for call in request.call_args_list],
                         ['/package?limit=1000&page=1&orderBy=name&orderDirection=asc',
                          '/package?limit=1000&page=2&orderBy=name&orderDirection=asc'])

    def test_order_options_are_sent(self):
        with patch.object(riocli, '_request', return_value=self.page(1, None, [])) as request:
            riocli.getpackagelist('token', 'updated_at', 'desc')
        self.assertEqual(request.call_args.args[2],
                         '/package?limit=1000&page=1&orderBy=updated_at&orderDirection=desc')

    def test_repeated_next_page_stops(self):
        with patch.object(riocli, '_request', return_value=self.page(1, 1, [])) as request:
            self.assertEqual(json.loads(riocli.getpackagelist('token'))['packages'], [])
        self.assertEqual(request.call_count, 1)

    def test_clamped_page_is_not_appended_again(self):
        package = {'id': 'first', 'name': 'First'}
        pages = [self.page(1, 2, [package]), self.page(1, 2, [package])]
        with patch.object(riocli, '_request', side_effect=pages) as request:
            self.assertEqual(json.loads(riocli.getpackagelist('token'))['packages'], [package])
        self.assertEqual(request.call_count, 2)

    def test_empty_page_zero(self):
        with patch.object(riocli, '_request', return_value=self.page(0, None, [])):
            self.assertEqual(json.loads(riocli.getpackagelist('token'))['packages'], [])

    def test_malformed_pagination(self):
        bodies = [{'packages': [], 'request': None},
                  {'packages': [], 'request': {'pagination': None}},
                  {'packages': [], 'request': {'pagination': {'page': []}}},
                  {'packages': [], 'request': {'pagination': {'nextPage': '2'}}},
                  {'packages': [], 'request': {'pagination': {'nextPage': 0}}}]
        for body in bodies:
            with self.subTest(body=body):
                with patch.object(riocli, '_request', return_value=json.dumps(body)):
                    with self.assertRaises(riocli.RiocliError):
                        riocli.getpackagelist('token')

    def test_envelope_commands_request_one_result(self):
        body = json.dumps({'permissions': ['read'], 'request': {'requester': {
            'displayName': 'author', 'realName': 'An Author', 'email': 'author@example.com', 'id': 'author'},
            'pagination': {'page': 1, 'nextPage': 2}}})
        for command in [riocli.getpermissions, riocli.getuser]:
            with self.subTest(command=command.__name__):
                with patch.object(riocli, '_request', return_value=body) as request:
                    command('token')
                request.assert_called_once_with('ListPackages', 'GET', '/package?limit=1', 'token')


class ExportReadyTests(unittest.TestCase):
    def test_export_without_envelope(self):
        package = {'groups': [], 'name': 'Example'}
        body = json.dumps({'package': {'export': package}, 'permissions': ['read']})
        with patch.object(riocli, 'getpackage', return_value=body):
            self.assertEqual(riocli.exportpackage('token', 'example'), package)

    def test_export_to_stdout(self):
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            riocli.printexport({'groups': []})
        self.assertEqual(json.loads(stdout.getvalue()), {'groups': []})

    def test_export_file_without_overwrite(self):
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / 'export.json'
            stdout = io.StringIO()
            with contextlib.redirect_stdout(stdout):
                riocli.printexport({'groups': []}, str(path))
            self.assertEqual(json.loads(path.read_text()), {'groups': []})
            self.assertEqual(stdout.getvalue(), '')
            with self.assertRaisesRegex(riocli.RiocliError, 'refusing to overwrite'):
                riocli.printexport({'groups': [1]}, str(path))
            self.assertEqual(json.loads(path.read_text()), {'groups': []})

    def test_export_write_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / 'missing' / 'export.json'
            with self.assertRaisesRegex(riocli.RiocliError, 'Cannot write output file'):
                riocli.printexport({'groups': []}, str(path))

    def test_ready_sends_patch_without_body(self):
        body = json.dumps({'package': {'status': 'ready'}})
        with patch.object(riocli, '_request', return_value=body) as request:
            self.assertEqual(riocli.markpackageready('token', 'example'), body)
        request.assert_called_once_with('MarkPackageReady', 'PATCH', '/package/example/ready', 'token')

    def test_ready_reports_status(self):
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            riocli.printpackagesummary('{"package": {"id": "example", "name": "Example", "status": "ready"}}')
        self.assertEqual(stdout.getvalue(), 'Package ID: example\nName: Example\nStatus: ready\n')

    def test_ready_passes_through_snapshot_error(self):
        body = json.dumps({'errors': [{'code': 'PKGSNAPSHOT', 'detail': 'Snapshots cannot be marked ready'}]})
        response = Mock(text=body, status_code=400, reason='Bad request')
        with patch.object(riocli.requests, 'request', return_value=response):
            with self.assertRaisesRegex(riocli.RiocliError, 'PKGSNAPSHOT.*MarkPackageReady'):
                riocli.markpackageready('token', 'example')

    def test_invalid_status_response(self):
        valid = {'id': 'example', 'name': 'Example', 'status': 'ready'}
        bodies = ['', '{}', 'null', '{"package": null}']
        for field in valid:
            for value in [None, '', 1]:
                bodies.append(json.dumps({'package': {**valid, field: value}}))
        for body in bodies:
            with self.subTest(body=body):
                with self.assertRaisesRegex(riocli.RiocliError, 'missing package ID, name, or status'):
                    riocli.printpackagesummary(body)


class AnswerModeTests(unittest.TestCase):
    def test_each_answer_mode_in_both_shapes(self):
        cases = [
            ('Acknowledged', '', None),
            ('Case insensitive', 'mixedCase', 'mixedCase'),
            ('Case sensitive', 'Exact', 'Exact'),
            ('Date time', '2026-11-03 09:00:00', '2026-11-03 09:00:00'),
            ('Integer', 0, '* 0'),
            ('IPv4', '192.0.2.5', '192.0.2.5'),
            ('Multiple choice', 'Correct option', 'Correct option'),
            ('Prefixed', 'answer', 'flag{answer}'),
            ('Regex', '^flag\\{[a-z]+\\}$', 'Regex pattern: `^flag\\{[a-z]+\\}$`'),
            ('API case sensitive', 'api-answer', 'api-answer'),
        ]
        for mode, value, expected in cases:
            for shape in ['answer', 'answers']:
                with self.subTest(mode=mode, shape=shape):
                    answer = {'mode': mode, 'prefix': 'flag'}
                    if shape == 'answer':
                        answer['answer'] = value
                    else:
                        answer['answers'] = [{'value': value, 'correct': True, 'points': 10},
                                             {'value': 'wrong', 'correct': False, 'points': 0}]
                    summary = riocli._summarizechallenge({'answer': answer})
                    if expected is None:
                        self.assertEqual(summary, '')
                    else:
                        self.assertIn(expected, summary)
                        self.assertNotIn('wrong', summary)

    def test_multiple_answers_are_one_per_line(self):
        summary = riocli._summarizechallenge({'answer': {'mode': 'Case sensitive', 'answers': [
            {'value': 'first', 'correct': True}, {'value': 'second', 'correct': True}]}})
        self.assertIn('* first\n* second\n', summary)

    def test_multiple_choice_scalar_does_not_list_other_choices(self):
        summary = riocli._summarizechallenge({'answer': {
            'mode': 'Multiple choice', 'answer': 'Correct option',
            'choices': ['Correct option', 'Wrong option'], 'random': False}})
        self.assertIn('Correct option', summary)
        self.assertNotIn('Wrong option', summary)

    def test_acknowledged_and_optional_hint_content(self):
        summary = riocli._summarizechallenge({
            'answer': {'mode': 'Acknowledged', 'answer': '', 'text': 'Continue'},
            'hints': {'options': [{'title': 'Read the briefing'}, {'title': 'Hint', 'content': 'Line\r\nTwo'}]},
        })
        self.assertNotIn('Answer(s)', summary)
        self.assertIn('## Hint(s)', summary)
        self.assertIn('Read the briefing', summary)
        self.assertIn('Hint -- Line\nTwo', summary)

    def test_full_fixture_preserves_story_parameters_and_pointer(self):
        path = pathlib.Path(__file__).parent / 'tests' / 'fixtures' / 'package.json'
        package = json.loads(path.read_text(encoding='utf-8'))
        original = copy.deepcopy(package)
        with patch.object(riocli, '_getpackageexport', return_value=package), \
                patch.object(riocli, '_backuppackage') as backup, \
                patch.object(riocli, '_request', return_value='{}') as request:
            riocli.adddebriefhints('token', 'example')
        backup.assert_called_once()
        saved = json.loads(request.call_args.args[4])
        self.assertEqual(saved['stories'], original['stories'])
        self.assertEqual(saved['parameters'], original['parameters'])
        self.assertEqual(saved['groups'][0]['challenges'][-1], original['groups'][0]['challenges'][-1])
        for challenge, old in zip(saved['groups'][0]['challenges'], original['groups'][0]['challenges']):
            if 'pointsTo' in challenge:
                continue
            self.assertEqual(challenge['debriefs'][0], old['debriefs'][0])
            if challenge['answer']['mode'] == 'Acknowledged':
                self.assertEqual(challenge['debriefs'], old['debriefs'])
            else:
                self.assertEqual(challenge['debriefs'][-1]['title'], riocli.debrieftitle)


class BackupTests(unittest.TestCase):
    def test_backup_export_and_unique_paths(self):
        package = {'name': 'Before changes', 'groups': []}
        stderr = io.StringIO()
        with tempfile.TemporaryDirectory() as directory, \
                patch.object(pathlib.Path, 'home', return_value=pathlib.Path(directory)), \
                contextlib.redirect_stderr(stderr):
            first = riocli._backuppackage(package, 'example')
            second = riocli._backuppackage(package, 'example')
            self.assertNotEqual(first, second)
            self.assertEqual(first.parent, pathlib.Path(directory) / '.rio' / 'backups')
            self.assertEqual(json.loads(first.read_text(encoding='utf-8')), package)
            self.assertRegex(first.name, r'^example-\d{8}T\d{6}\.\d{6}Z\.json$')
            self.assertIn(str(first), stderr.getvalue())

    def test_existing_backup_is_never_overwritten(self):
        with tempfile.TemporaryDirectory() as directory, \
                patch.object(pathlib.Path, 'home', return_value=pathlib.Path(directory)), \
                patch.object(riocli, 'datetime') as timestamp, contextlib.redirect_stderr(io.StringIO()):
            timestamp.now.return_value.strftime.return_value = 'fixed-time'
            backup = riocli._backuppackage({'groups': []}, 'example')
            with self.assertRaisesRegex(riocli.RiocliError, 'Cannot write package backup'):
                riocli._backuppackage({'groups': [{'new': True}]}, 'example')
            self.assertEqual(json.loads(backup.read_text(encoding='utf-8')), {'groups': []})

    def test_both_commands_back_up_before_mutation(self):
        for command in [riocli.adddebriefhints, riocli.deletedebriefs]:
            with self.subTest(command=command.__name__):
                package = {'groups': [{'challenges': [{'id': '1', 'answer': {
                    'mode': 'Integer', 'answer': 0}, 'debriefs': [{'title': 'Keep'}]}]}]}
                original = copy.deepcopy(package)
                order = []

                def backup(data, uuid):
                    self.assertEqual(data, original)
                    order.append('backup')

                def request(*args):
                    order.append('PUT')
                    return '{}'

                with patch.object(riocli, '_getpackageexport', return_value=package), \
                        patch.object(riocli, '_backuppackage', side_effect=backup), \
                        patch.object(riocli, '_request', side_effect=request):
                    command('token', 'example')
                self.assertEqual(order, ['backup', 'PUT'])

    def test_backup_failure_prevents_put(self):
        for command in [riocli.adddebriefhints, riocli.deletedebriefs]:
            with self.subTest(command=command.__name__):
                with patch.object(riocli, '_getpackageexport', return_value={'groups': []}), \
                        patch.object(riocli, '_backuppackage', side_effect=riocli.RiocliError('No space')), \
                        patch.object(riocli, '_request') as request:
                    with self.assertRaisesRegex(riocli.RiocliError, 'No space'):
                        command('token', 'example')
                    request.assert_not_called()

    def test_backup_directory_failure_is_user_error(self):
        with tempfile.TemporaryDirectory() as directory, \
                patch.object(pathlib.Path, 'home', return_value=pathlib.Path(directory)):
            (pathlib.Path(directory) / '.rio').write_text('not a directory', encoding='utf-8')
            with self.assertRaisesRegex(riocli.RiocliError, 'Cannot write package backup'):
                riocli._backuppackage({'groups': []}, 'example')

    def test_package_id_cannot_escape_backup_directory(self):
        for uuid in ['../other', '/tmp/other', '..', 'folder\\other']:
            with self.subTest(uuid=uuid):
                with self.assertRaisesRegex(riocli.RiocliError, 'invalid package ID'):
                    riocli._backuppackage({'groups': []}, uuid)


class ValidationTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = pathlib.Path(self.directory.name)
        self.packagefile = self.root / 'package.json'
        self.schemafile = self.root / 'schema.json'
        self.package = {'name': 'Example', 'groups': [{'id': 'group', 'challenges': [
            {'id': 'challenge'}, {'id': 'pointer', 'pointsTo': 'challenge'}]}]}
        challengeschema = {'type': 'object', 'required': ['id'],
                           'properties': {'id': {'type': 'string'}, 'pointsTo': {'type': 'string'}}}
        groupschema = {'type': 'object', 'required': ['id', 'challenges'],
                       'properties': {'id': {'type': 'string'},
                                      'challenges': {'type': 'array', 'items': challengeschema}}}
        self.schema = {
            '$schema': 'https://json-schema.org/draft/2020-12/schema',
            'type': 'object', 'required': ['name', 'groups'],
            'properties': {
                'name': {'type': 'string'},
                'groups': {'type': 'array', 'items': groupschema}}}
        self.save()

    def save(self):
        self.packagefile.write_text(json.dumps(self.package), encoding='utf-8')
        self.schemafile.write_text(json.dumps(self.schema), encoding='utf-8')

    def validate(self):
        return riocli.validatepackage(str(self.packagefile), str(self.schemafile))

    def test_valid_package_and_envelope_without_network(self):
        for data in [self.package, {'package': {'export': self.package}}]:
            with self.subTest(data=data):
                self.packagefile.write_text(json.dumps(data), encoding='utf-8')
                with patch.object(riocli.requests, 'request', side_effect=AssertionError('Network used')), \
                        patch('urllib.request.urlopen', side_effect=AssertionError('Network used')):
                    self.assertEqual(self.validate(), self.package)

    def test_all_schema_failures_have_dotted_paths(self):
        self.package['name'] = 1
        self.package['groups'][0]['challenges'][0]['id'] = 7
        self.save()
        with self.assertRaises(riocli.RiocliError) as error:
            self.validate()
        self.assertIn('(at name)', str(error.exception))
        self.assertIn('(at groups.0.challenges.0.id)', str(error.exception))

    def test_missing_and_malformed_package(self):
        self.packagefile.unlink()
        with self.assertRaisesRegex(riocli.RiocliError, 'Cannot read package file'):
            self.validate()
        for data in [b'{', b'\xff']:
            self.packagefile.write_bytes(data)
            with self.assertRaisesRegex(riocli.RiocliError, 'Invalid package data'):
                self.validate()

    def test_nonobject_package_is_schema_failure(self):
        self.packagefile.write_text('null', encoding='utf-8')
        with self.assertRaisesRegex(riocli.RiocliError, r'Package validation failed:\n.*\(at \$\)'):
            self.validate()

    def test_missing_explicit_schema_does_not_fall_back(self):
        with self.assertRaisesRegex(riocli.RiocliError, 'Cannot read schema file'):
            riocli.validatepackage(str(self.packagefile), str(self.root / 'missing.json'))

    def test_explicit_schema_precedes_bundled(self):
        fallback = self.root / 'riocli_schema' / 'package.schema.v2.json'
        fallback.parent.mkdir()
        fallback.write_text('{', encoding='utf-8')
        with patch.object(riocli, '__file__', str(self.root / 'riocli.py')):
            self.assertEqual(self.validate(), self.package)

    def test_bundled_is_script_relative_and_explicit_path_is_cwd_relative(self):
        fallback = self.root / 'riocli_schema' / 'package.schema.v2.json'
        fallback.parent.mkdir()
        fallback.write_text(json.dumps(self.schema), encoding='utf-8')
        working = self.root / 'working'
        working.mkdir()
        (working / 'explicit.json').write_text(json.dumps(self.schema), encoding='utf-8')
        previous = pathlib.Path.cwd()
        try:
            os.chdir(working)
            with patch.object(riocli, '__file__', str(self.root / 'riocli.py')):
                self.assertEqual(riocli.validatepackage(str(self.packagefile)), self.package)
                self.assertEqual(riocli.validatepackage(str(self.packagefile), 'explicit.json'), self.package)
        finally:
            os.chdir(previous)

    def test_missing_bundled_schema_explains_reinstall_and_option(self):
        with patch.object(riocli, '__file__', str(self.root / 'riocli.py')):
            with self.assertRaises(riocli.RiocliError) as error:
                riocli.validatepackage(str(self.packagefile))
        self.assertIn('--schema-file', str(error.exception))
        self.assertIn('reinstall riocli', str(error.exception))

    def test_invalid_schema_files(self):
        for data in ['{', '\ufffd', 'null', '{}', '{"openapi": "3.1.1"}']:
            with self.subTest(data=data):
                self.schemafile.write_text(data, encoding='utf-8')
                with self.assertRaises(riocli.RiocliError):
                    self.validate()
        self.schemafile.write_bytes(b'\xff')
        with self.assertRaisesRegex(riocli.RiocliError, 'Invalid JSON in schema file'):
            self.validate()

    def test_invalid_and_unsupported_schema(self):
        self.schema['type'] = 'not-a-type'
        self.save()
        with self.assertRaisesRegex(riocli.RiocliError, 'Invalid schema file'):
            self.validate()
        self.schema['$schema'] = 'https://example.invalid/future-draft'
        self.save()
        with self.assertRaisesRegex(riocli.RiocliError, 'Unsupported schema draft'):
            self.validate()

    def test_draft7_schema(self):
        self.schema['$schema'] = 'http://json-schema.org/draft-07/schema#'
        self.save()
        self.assertEqual(self.validate(), self.package)

    def test_internal_references_work(self):
        self.schema['$defs'] = {'name': {'type': 'string'}}
        self.schema['properties']['name'] = {'$ref': '#/$defs/name'}
        self.save()
        self.assertEqual(self.validate(), self.package)

    def test_unresolved_references_do_not_fetch(self):
        for reference in ['https://example.invalid/schema', 'file:///not/a/schema', '#/$defs/missing']:
            with self.subTest(reference=reference):
                self.schema['properties']['name'] = {'$ref': reference}
                self.save()
                with patch('urllib.request.urlopen', side_effect=AssertionError('Network used')):
                    with self.assertRaisesRegex(riocli.RiocliError, 'Cannot resolve schema reference'):
                        self.validate()

    def test_duplicate_ids_across_groups_and_bad_pointers_report_together(self):
        group = copy.deepcopy(self.package['groups'][0])
        group['challenges'][1]['id'] = 'other-pointer'
        group['challenges'][1]['pointsTo'] = 'missing'
        self.package['groups'].append(group)
        self.package['groups'][0]['challenges'][1]['pointsTo'] = 'other-pointer'
        self.save()
        with self.assertRaises(riocli.RiocliError) as error:
            self.validate()
        message = str(error.exception)
        for expected in ['Duplicate group ID', '(at groups.1.id)', 'Duplicate challenge ID',
                         '(at groups.1.challenges.0.id)', 'does not exist', 'is another pointer']:
            self.assertIn(expected, message)

    def test_self_pointer_is_rejected(self):
        self.package['groups'][0]['challenges'][1]['pointsTo'] = 'pointer'
        self.save()
        with self.assertRaisesRegex(riocli.RiocliError, 'another pointer'):
            self.validate()

    def test_permissive_schema_does_not_allow_unhashable_ids(self):
        self.schema = {'$schema': 'https://json-schema.org/draft/2020-12/schema'}
        self.package['groups'][0]['id'] = []
        self.package['groups'][0]['challenges'][0]['id'] = {}
        self.package['groups'][0]['challenges'][1]['pointsTo'] = []
        self.save()
        with self.assertRaises(riocli.RiocliError) as error:
            self.validate()
        for path in ['groups.0.id', 'groups.0.challenges.0.id', 'groups.0.challenges.1.pointsTo']:
            self.assertIn(f'(at {path})', str(error.exception))

    def test_ipv4_format_is_checked(self):
        self.schema['properties']['name']['format'] = 'ipv4'
        self.save()
        with self.assertRaisesRegex(riocli.RiocliError, "not a 'ipv4'"):
            self.validate()

    def test_fixture_against_bundled_schema(self):
        repository = pathlib.Path(riocli.__file__).resolve().parent
        package = riocli.validatepackage(str(repository / 'tests' / 'fixtures' / 'package.json'))
        self.assertIn('stories', package)
        self.assertIn('parameters', package)

    def test_bundled_schema_accepts_periods_in_custom_tags(self):
        repository = pathlib.Path(riocli.__file__).resolve().parent
        package = json.loads((repository / 'tests' / 'fixtures' / 'package.json').read_text(encoding='utf-8'))
        package['groups'][0]['challenges'][0]['customTags'] = ['version:1.2.3']
        self.packagefile.write_text(json.dumps(package), encoding='utf-8')
        self.assertEqual(riocli.validatepackage(str(self.packagefile)), package)


class UpdateTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = pathlib.Path(self.directory.name)
        self.original = {'name': 'Old', 'groups': [], 'notes': 'Remove this',
                         'stories': [{'id': 'story', 'content': {'messages': ['Keep']}}]}
        self.local = copy.deepcopy(self.original)
        self.local['name'] = 'New'
        del self.local['notes']
        self.packagefile = self.path / 'package.json'
        self.packagefile.write_text(json.dumps(self.local), encoding='utf-8')
        self.schemafile = self.path / 'schema.json'
        self.schemafile.write_text(json.dumps({
            '$schema': 'https://json-schema.org/draft/2020-12/schema',
            'type': 'object', 'required': ['name', 'groups'],
            'properties': {'name': {'type': 'string'}, 'groups': {'type': 'array'}},
        }), encoding='utf-8')
        self.stdout, self.stderr = io.StringIO(), io.StringIO()
        for redirect in [contextlib.redirect_stdout(self.stdout), contextlib.redirect_stderr(self.stderr)]:
            redirect.__enter__()
            self.addCleanup(redirect.__exit__, None, None, None)

    def envelope(self, package=None, status='draft'):
        return json.dumps({'package': {'export': package or self.original, 'status': status}})

    def runupdate(self, dryrun=False):
        return riocli.updatepackage('token', 'example', str(self.packagefile), str(self.schemafile), dryrun)

    def test_dry_run_compares_fresh_export_without_backup_or_write(self):
        with patch.object(riocli, '_request', return_value=self.envelope()) as request, \
                patch.object(riocli, '_backuppackage') as backup:
            self.assertIsNone(self.runupdate(True))
        backup.assert_not_called()
        self.assertEqual(request.call_count, 1)
        self.assertEqual(request.call_args.args[:3], ('GetPackage', 'GET', '/package/example'))
        self.assertIn('Changed: name', self.stdout.getvalue())
        self.assertIn('Removed: notes', self.stdout.getvalue())

    def test_replace_backs_up_unmodified_export_and_gets_stored_content(self):
        stored = self.envelope(self.local, 'ready')
        events = []

        def request(operation, method, path, token, data=None):
            events.append(method)
            if method == 'PUT':
                self.assertEqual(json.loads(data), self.local)
                return '{}'
            return self.envelope() if len(events) == 1 else stored

        def backup(package, uuid):
            events.append('backup')
            self.assertEqual(package, self.original)

        with patch.object(riocli, '_request', side_effect=request), \
                patch.object(riocli, '_backuppackage', side_effect=backup):
            self.assertEqual(self.runupdate(), stored)
        self.assertEqual(events, ['GET', 'backup', 'PUT', 'GET'])

    def test_invalid_local_file_prevents_requests_and_backup(self):
        self.packagefile.write_text('{"groups": []}', encoding='utf-8')
        with patch.object(riocli, '_request') as request, patch.object(riocli, '_backuppackage') as backup:
            with self.assertRaisesRegex(riocli.RiocliError, 'validation failed'):
                self.runupdate()
        request.assert_not_called()
        backup.assert_not_called()

    def test_missing_schema_prevents_requests(self):
        self.schemafile.unlink()
        with patch.object(riocli, '_request') as request:
            with self.assertRaisesRegex(riocli.RiocliError, 'Cannot read schema'):
                self.runupdate(True)
        request.assert_not_called()

    def test_archived_package_never_written(self):
        with patch.object(riocli, '_request', return_value=self.envelope(status='archived')) as request, \
                patch.object(riocli, '_backuppackage') as backup:
            with self.assertRaisesRegex(riocli.RiocliError, 'archived'):
                self.runupdate()
        self.assertEqual(request.call_count, 1)
        backup.assert_not_called()

    def test_backup_failure_prevents_put(self):
        with patch.object(riocli, '_request', return_value=self.envelope()) as request, \
                patch.object(riocli, '_backuppackage', side_effect=riocli.RiocliError('Backup failed')):
            with self.assertRaisesRegex(riocli.RiocliError, 'Backup failed'):
                self.runupdate()
        self.assertEqual(request.call_count, 1)

    def test_missing_remote_status_prevents_put(self):
        for status in [None, '', [], {}]:
            with self.subTest(status=status), \
                    patch.object(riocli, '_request', return_value=self.envelope(status=status)) as request, \
                    patch.object(riocli, '_backuppackage') as backup:
                with self.assertRaisesRegex(riocli.RiocliError, 'package status'):
                    self.runupdate()
                self.assertEqual(request.call_count, 1)
                backup.assert_not_called()

    def test_unrecognized_remote_status_allows_put(self):
        responses = [self.envelope(status='scheduled'), '{}', self.envelope(self.local, 'scheduled')]
        with patch.object(riocli, '_request', side_effect=responses) as request, \
                patch.object(riocli, '_backuppackage'):
            self.assertIsNotNone(self.runupdate())
        self.assertEqual(request.call_args_list[1].args[1], 'PUT')

    def test_differences_match_list_items_by_id(self):
        def challenge(cid, title='Title'):
            return {'id': cid, 'shortTitle': title}
        remote = {'groups': [{'id': 'g', 'challenges': [challenge('a'), challenge('b'), challenge('c')]}]}
        cases = [
            ([challenge('new'), challenge('a'), challenge('b'), challenge('c')],
             ["Added: groups.0.challenges.0 (id 'new')"]),
            ([challenge('a'), challenge('c')], ["Removed: groups.0.challenges.1 (id 'b')"]),
            ([challenge('a'), challenge('b', 'Edited'), challenge('c')], ['Changed: groups.0.challenges.1.shortTitle']),
            ([challenge('b'), challenge('a'), challenge('c')], ['Reordered: groups.0.challenges']),
        ]
        for challenges, expected in cases:
            with self.subTest(expected=expected):
                local = {'groups': [{'id': 'g', 'challenges': challenges}]}
                self.assertEqual(riocli._packagedifferences(remote, local), expected)

    def test_differences_fall_back_to_position_without_unique_ids(self):
        remote = {'tags': ['a', 'b'], 'items': [{'id': 'x'}, {'id': 'x'}]}
        local = {'tags': ['b', 'a', 'c'], 'items': [{'id': 'x'}, {'id': 'y'}]}
        self.assertEqual(riocli._packagedifferences(remote, local),
                         ['Changed: items.1.id', 'Changed: tags.0', 'Changed: tags.1', 'Added: tags.2'])

    def test_missing_edit_permission_prevents_put(self):
        envelope = json.dumps({'package': {'export': self.original, 'status': 'ready'}, 'permissions': []})
        with patch.object(riocli, '_request', return_value=envelope) as request, \
                patch.object(riocli, '_backuppackage') as backup:
            with self.assertRaisesRegex(riocli.RiocliError, 'package.edit permission'):
                self.runupdate()
        self.assertEqual(request.call_count, 1)
        backup.assert_not_called()

    def test_no_differences_skips_backup_and_write(self):
        self.packagefile.write_text(json.dumps(self.original), encoding='utf-8')
        for dryrun in [False, True]:
            with self.subTest(dryrun=dryrun), \
                    patch.object(riocli, '_request', return_value=self.envelope()) as request, \
                    patch.object(riocli, '_backuppackage') as backup:
                self.assertIsNone(self.runupdate(dryrun))
                self.assertEqual(request.call_count, 1)
                backup.assert_not_called()
        self.assertIn('No differences found; the package was not replaced.', self.stdout.getvalue())

    def test_put_timeout_is_not_retried(self):
        response = Mock(text=self.envelope(), status_code=200, reason='OK')
        with patch.object(requests, 'request', side_effect=[response, requests.ReadTimeout()]) as request, \
                patch.object(riocli, '_backuppackage'):
            with self.assertRaisesRegex(riocli.RiocliError, 'Read timeout'):
                self.runupdate()
        self.assertEqual([call.args[0] for call in request.call_args_list], ['GET', 'PUT'])

    def test_verification_failure_identifies_successful_put(self):
        responses = [self.envelope(), '{}', riocli.RiocliError('GET failed')]
        with patch.object(riocli, '_request', side_effect=responses) as request, \
                patch.object(riocli, '_backuppackage'):
            with self.assertRaisesRegex(riocli.RiocliError, 'was replaced, but verification failed'):
                self.runupdate()
        self.assertEqual([call.args[1] for call in request.call_args_list], ['GET', 'PUT', 'GET'])

    def test_diff_paths_cover_nested_additions_removals_and_type_changes(self):
        self.assertEqual(riocli._packagedifferences({'a': [1, 2], 'b': True}, {'a': [3], 'b': 1, 'c': 0}),
                         ['Changed: a.0', 'Removed: a.1', 'Changed: b', 'Added: c'])


class ListingTests(unittest.TestCase):
    def capture(self, function, *arguments):
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            function(*arguments)
        return stdout.getvalue()

    def test_package_detail(self):
        response = json.dumps({'packages': [{
            'id': 'p1', 'name': 'Package', 'status': 'ready', 'numberOfChallenges': 98, 'numberOfSnapshots': 3,
            'numberOfEventsRun': 2, 'createdAt': '2024-12-17T18:32:14+00:00',
            'updatedAt': '2026-02-21T11:42:08+00:00'}]})
        self.assertEqual(self.capture(riocli.printpackagelist, response), 'p1 -- Package\n')
        self.assertEqual(self.capture(riocli.printpackagelist, response, True),
                         'p1 -- Package\n'
                         '    Status: ready, challenges: 98, snapshots: 3, events run: 2\n'
                         '    Created: 2024-12-17T18:32:14+00:00, updated: 2026-02-21T11:42:08+00:00\n')

    def test_list_files(self):
        body = json.dumps({'files': [{
            'id': 'f1', 'name': 'evidence.zip', 'size': 2048, 'uploadedAt': '2026-09-17 14:32:05',
            'uploadedBy': 'u1', 'hashes': [{'type': 'sha256', 'value': 'abc123'}]}]})
        with patch.object(riocli, '_request', return_value=body) as request:
            files = riocli.getfiles('token')
        self.assertEqual(request.call_args.args[:3], ('ListFiles', 'GET', '/files'))
        self.assertEqual(self.capture(riocli.printfiles, files),
                         'f1 -- evidence.zip\n'
                         '    Size: 2048 bytes, uploaded: 2026-09-17 14:32:05 (no timezone), uploaded by: u1\n'
                         '    sha256: abc123\n')

    def test_invalid_file_lists(self):
        for body in ['{}', '{"files": null}', '{"files": [null]}', '{"files": [{"id": "f1"}]}']:
            with self.subTest(body=body):
                with patch.object(riocli, '_request', return_value=body):
                    with self.assertRaises(riocli.RiocliError):
                        riocli.getfiles('token')


class EditPermissionTests(unittest.TestCase):
    def envelope(self, permissions):
        data = {'package': {'status': 'draft', 'export': {'groups': []}}}
        if permissions is not None:
            data['permissions'] = permissions
        return json.dumps(data)

    def test_debrief_commands_require_edit_permission_before_backup(self):
        for command in [riocli.adddebriefhints, riocli.deletedebriefs]:
            envelope = self.envelope(['package.view_authored'])
            with self.subTest(command=command.__name__), \
                    patch.object(riocli, '_request', return_value=envelope) as request, \
                    patch.object(riocli, '_backuppackage') as backup:
                with self.assertRaisesRegex(riocli.RiocliError, 'package.edit permission'):
                    command('token', 'example')
                self.assertEqual(request.call_count, 1)
                backup.assert_not_called()

    def test_edit_permission_or_missing_list_allows_write(self):
        for permissions in [['package.edit'], None]:
            with self.subTest(permissions=permissions), \
                    patch.object(riocli, '_request', side_effect=[self.envelope(permissions), '{}']) as request, \
                    patch.object(riocli, '_backuppackage'):
                riocli.deletedebriefs('token', 'example')
                self.assertEqual(request.call_args.args[1], 'PUT')


class YamlSourceTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = pathlib.Path(directory.name)
        self.source = self.root / 'source'
        home = patch.object(pathlib.Path, 'home', return_value=self.root)
        home.start()
        self.addCleanup(home.stop)
        stderr = contextlib.redirect_stderr(io.StringIO())
        stderr.__enter__()
        self.addCleanup(stderr.__exit__, None, None, None)
        self.schemafile = self.root / 'schema.json'
        self.schemafile.write_text(json.dumps({
            '$schema': 'https://json-schema.org/draft/2020-12/schema', 'type': 'object',
            'required': ['name', 'groups'], 'properties': {'name': {'type': 'string'}},
        }), encoding='utf-8')
        self.package = {
            'name': 'Example', 'id': 'package_1', 'token': 'server', 'notes': '',
            'groups': [
                {'id': 'g1', 'name': 'First Group', 'unlock': {'mode': 'Unlocked'}, 'challenges': [
                    {'id': '1', 'token': 'server', 'shortTitle': 'Lab 1.1 - Find It',
                     'briefing': 'Line one\r\n\r\n```\r\nlog\tfield  \r\n```',
                     'answer': {'mode': 'Case sensitive', 'answers': [{'correct': True, 'value': '1'}]},
                     'hints': {'options': [{'title': 'Hint 1', 'content': 'Look. '}], 'penalty': 1}},
                    {'id': '2', 'shortTitle': 'Lab 1.1 - Find It', 'briefing': 'Same title',
                     'answer': {'mode': 'Integer', 'answers': [{'correct': True, 'value': 3}]}},
                    {'id': '3', 'shortTitle': 'Pointer', 'pointsTo': '1'}]},
                {'id': 'g2', 'name': 'Second Group', 'challenges': [],
                 'unlock': {'mode': 'Progressive', 'groups': ['g1'], 'percentage': 100}}],
            'triggers': [{'id': 't1', 'conditions': [{'type': 'CHALLENGES', 'targets': ['2']}],
                          'effects': [{'type': 'GROUP_UNLOCK', 'targets': ['g2']}]}],
        }

    def expected(self):
        """The package as the service would store it: positional IDs and no tokens."""
        expected = copy.deepcopy(self.package)
        del expected['token']
        del expected['groups'][0]['challenges'][0]['token']
        ids = {'g1': 'package_1_group_1', 'g2': 'package_1_group_2', '1': 'package_1_group_1_challenge_1',
               '2': 'package_1_group_1_challenge_2', '3': 'package_1_group_1_challenge_3'}
        for group in expected['groups']:
            group['id'] = ids[group['id']]
            for challenge in group['challenges']:
                challenge['id'] = ids[challenge['id']]
        expected['groups'][0]['challenges'][2]['pointsTo'] = ids['1']
        expected['groups'][1]['unlock']['groups'] = [ids['g1']]
        expected['triggers'][0]['conditions'][0]['targets'] = [ids['2']]
        expected['triggers'][0]['effects'][0]['targets'] = [ids['g2']]
        return expected

    def export(self):
        riocli.exportyaml(copy.deepcopy(self.package), str(self.source), 'uuid-1')

    def test_round_trip_restores_text_ids_and_references(self):
        self.export()
        package, settings = riocli.buildyaml(str(self.source))
        self.assertEqual(package, self.expected())
        self.assertEqual(settings, {'packageId': 'uuid-1', 'lineEndings': 'crlf'})

    def test_layout_is_readable(self):
        self.export()
        top = (self.source / 'package.yaml').read_text(encoding='utf-8')
        self.assertTrue(top.startswith("riocli:\n  packageId: uuid-1\n  lineEndings: crlf\n"))
        self.assertIn('- first-group\n- second-group\n', top)
        self.assertIn('- ref:group:second-group', top)
        self.assertIn('- ref:challenge:first-group/lab-1-1-find-it-2', top)
        self.assertNotIn('token', top)
        group = self.source / 'groups' / 'first-group'
        self.assertEqual(sorted(path.name for path in group.iterdir()),
                         ['group.yaml', 'lab-1-1-find-it-2.yaml', 'lab-1-1-find-it.yaml', 'pointer.yaml'])
        challenge = (group / 'lab-1-1-find-it.yaml').read_text(encoding='utf-8')
        self.assertTrue(challenge.startswith('shortTitle: Lab 1.1 - Find It\nbriefing: |-\n  Line one\n'))
        self.assertIn("value: '1'", challenge)
        self.assertNotIn('\r', challenge)

    def test_lf_package_stays_lf(self):
        self.package['groups'][0]['challenges'][0]['briefing'] = 'One\nTwo'
        self.export()
        package, settings = riocli.buildyaml(str(self.source))
        self.assertEqual(settings['lineEndings'], 'lf')
        self.assertEqual(package['groups'][0]['challenges'][0]['briefing'], 'One\nTwo')

    def test_mixed_line_endings_round_trip(self):
        self.package['notes'] = 'LF\ntext'
        self.package['groups'][0]['challenges'][0]['briefing'] = 'CRLF\r\nthen LF\nend'
        self.export()
        package, settings = riocli.buildyaml(str(self.source))
        self.assertEqual(settings['lineEndings'], 'mixed')
        self.assertEqual(package, self.expected())

    def test_answer_equal_to_an_id_is_not_a_reference(self):
        self.export()
        challenge = self.source / 'groups' / 'first-group' / 'lab-1-1-find-it.yaml'
        self.assertIn("value: '1'", challenge.read_text(encoding='utf-8'))
        package, _ = riocli.buildyaml(str(self.source))
        self.assertEqual(package['groups'][0]['challenges'][0]['answer']['answers'][0]['value'], '1')

    def test_export_refuses_nonempty_directory(self):
        self.source.mkdir()
        (self.source / 'notes.txt').write_text('keep', encoding='utf-8')
        with self.assertRaisesRegex(riocli.RiocliError, 'not empty'):
            self.export()
        self.assertEqual((self.source / 'notes.txt').read_text(encoding='utf-8'), 'keep')

    def test_reorder_and_insert_follow_the_lists(self):
        self.export()
        group = self.source / 'groups' / 'first-group'
        (group / 'new.yaml').write_text('shortTitle: New\nbriefing: Added\n', encoding='utf-8')
        (group / 'group.yaml').write_text((group / 'group.yaml').read_text(encoding='utf-8').replace(
            '- lab-1-1-find-it\n', '- new\n- lab-1-1-find-it\n'), encoding='utf-8')
        package, _ = riocli.buildyaml(str(self.source))
        challenges = package['groups'][0]['challenges']
        self.assertEqual([c['shortTitle'] for c in challenges],
                         ['New', 'Lab 1.1 - Find It', 'Lab 1.1 - Find It', 'Pointer'])
        self.assertEqual(challenges[3]['pointsTo'], 'package_1_group_1_challenge_2')
        self.assertEqual(package['triggers'][0]['conditions'][0]['targets'], ['package_1_group_1_challenge_3'])

    def test_source_errors(self):
        group = self.source / 'groups' / 'first-group'
        cases = [
            ('unlisted challenge', lambda: (group / 'stray.yaml').write_text('a: 1\n'), 'does not list stray.yaml'),
            ('missing challenge', lambda: (group / 'pointer.yaml').unlink(), 'pointer.yaml'),
            ('unlisted group', lambda: (self.source / 'groups' / 'extra').mkdir(), 'directories extra'),
            ('bad reference', lambda: self.edit('package.yaml', '- ref:group:second-group', '- ref:group:nowhere'),
             'ref:group:nowhere'),
            ('duplicate', lambda: self.edit('groups/first-group/group.yaml', '- pointer\n', '- pointer\n- pointer\n'),
             'more than once'),
            ('line endings', lambda: self.edit('package.yaml', 'lineEndings: crlf', 'lineEndings: cr'), 'lf or crlf'),
            ('not a mapping', lambda: (group / 'pointer.yaml').write_text('- a\n'), 'expected a mapping'),
            ('bad yaml', lambda: (group / 'pointer.yaml').write_text('a: [\n'), 'Invalid YAML'),
            ('duplicate key', lambda: (group / 'pointer.yaml').write_text('answer: a\nanswer: b\n'),
             "duplicate key 'answer'"),
            ('nested duplicate key', lambda: (group / 'pointer.yaml').write_text('hints:\n- title: a\n  title: b\n'),
             "duplicate key 'title'"),
        ]
        for name, damage, message in cases:
            with self.subTest(name=name):
                for path in sorted(self.source.rglob('*'), reverse=True):
                    path.unlink() if path.is_file() else path.rmdir()
                self.export()
                damage()
                with self.assertRaisesRegex(riocli.RiocliError, message):
                    riocli.buildyaml(str(self.source))

    def edit(self, name, old, new):
        path = self.source / name
        text = path.read_text(encoding='utf-8')
        self.assertIn(old, text)
        path.write_text(text.replace(old, new, 1), encoding='utf-8')

    def test_publish_replaces_the_recorded_package(self):
        self.export()
        with patch.object(riocli, 'updatepackage', return_value='stored') as update:
            self.assertEqual(riocli.publishsource('token', str(self.source), str(self.schemafile), True), 'stored')
        self.assertEqual(update.call_args.args[1], 'uuid-1')
        self.assertEqual(update.call_args.args[3:], (str(self.schemafile), True))

    def test_publish_ignores_server_tokens(self):
        self.export()
        stored = copy.deepcopy(self.expected())
        stored['token'] = 'server'
        stored['groups'][0]['challenges'][0]['token'] = 'server'
        body = json.dumps({'package': {'status': 'ready', 'export': stored,
                                       'permissions': ['package.edit']}})
        stdout = io.StringIO()
        with patch.object(requests, 'request', return_value=response(body)) as request, \
                contextlib.redirect_stdout(stdout):
            self.assertIsNone(riocli.publishsource('token', str(self.source), str(self.schemafile)))
        self.assertIn('No differences found', stdout.getvalue())
        self.assertEqual([call.args[0] for call in request.call_args_list], ['GET'])

    def test_publish_reports_real_changes_beside_tokens(self):
        self.export()
        stored = copy.deepcopy(self.expected())
        stored['groups'][0]['challenges'][0]['token'] = 'server'
        stored['groups'][0]['challenges'][1]['briefing'] = 'Old text'
        body = json.dumps({'package': {'status': 'ready', 'export': stored,
                                       'permissions': ['package.edit']}})
        stdout = io.StringIO()
        with patch.object(requests, 'request', return_value=response(body)), contextlib.redirect_stdout(stdout):
            riocli.publishsource('token', str(self.source), str(self.schemafile), True)
        self.assertEqual(stdout.getvalue().splitlines()[0], 'Changed: groups.0.challenges.1.briefing')
        self.assertNotIn('token', stdout.getvalue())

    def test_publish_creates_and_records_a_new_package(self):
        riocli.exportyaml(copy.deepcopy(self.package), str(self.source))
        before = (self.source / 'package.yaml').read_text(encoding='utf-8')
        body = json.dumps({'package': {'id': 'new-uuid', 'name': 'Example', 'status': 'draft'}})
        with patch.object(requests, 'request', return_value=response(body)) as request, \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(riocli.publishsource('token', str(self.source), str(self.schemafile)), body)
        self.assertEqual(request.call_args.args[:2], ('POST', f'{riocli.apiurl}/package'))
        self.assertEqual(json.loads(request.call_args.kwargs['data']), self.expected())
        after = (self.source / 'package.yaml').read_text(encoding='utf-8')
        self.assertEqual(after, before.replace("packageId: ''", "packageId: 'new-uuid'"))
        self.assertEqual(riocli.buildyaml(str(self.source))[1]['packageId'], 'new-uuid')

    def test_publish_reports_id_when_recording_fails(self):
        riocli.exportyaml(copy.deepcopy(self.package), str(self.source))
        body = json.dumps({'package': {'id': 'new-uuid', 'name': 'Example', 'status': 'draft'}})
        with patch.object(requests, 'request', return_value=response(body)), \
                patch.object(pathlib.Path, 'write_text', side_effect=PermissionError('read only')):
            with self.assertRaises(riocli.RiocliError) as error:
                riocli.publishsource('token', str(self.source), str(self.schemafile))
        self.assertIn('Created package new-uuid', str(error.exception))
        self.assertIn('before publishing again', str(error.exception))
        self.assertIn('create another package', str(error.exception))

    def test_publish_reports_missing_id_line_once(self):
        riocli.exportyaml(copy.deepcopy(self.package), str(self.source))
        packagefile = self.source / 'package.yaml'
        packagefile.write_text(packagefile.read_text(encoding='utf-8').replace("  packageId: ''\n", ''),
                               encoding='utf-8')
        body = json.dumps({'package': {'id': 'new-uuid', 'name': 'Example', 'status': 'draft'}})
        with patch.object(requests, 'request', return_value=response(body)):
            with self.assertRaises(riocli.RiocliError) as error:
                riocli.publishsource('token', str(self.source), str(self.schemafile))
        self.assertEqual(str(error.exception).count('Created package new-uuid'), 1)

    def test_publish_dry_run_without_id_sends_nothing(self):
        riocli.exportyaml(copy.deepcopy(self.package), str(self.source))
        stdout = io.StringIO()
        with patch.object(requests, 'request', side_effect=AssertionError('Network used')), \
                contextlib.redirect_stdout(stdout):
            self.assertIsNone(riocli.publishsource('token', str(self.source), str(self.schemafile), True))
        self.assertIn('would create a new package', stdout.getvalue())

    def test_publish_validates_before_creating(self):
        riocli.exportyaml(copy.deepcopy(self.package), str(self.source))
        self.edit('package.yaml', 'name: Example', 'name: 7')
        with patch.object(requests, 'request', side_effect=AssertionError('Network used')):
            with self.assertRaisesRegex(riocli.RiocliError, 'Package validation failed'):
                riocli.publishsource('token', str(self.source), str(self.schemafile))

    def test_publish_reports_missing_new_id(self):
        riocli.exportyaml(copy.deepcopy(self.package), str(self.source))
        with patch.object(requests, 'request', return_value=response('{"package": {}}')):
            with self.assertRaisesRegex(riocli.RiocliError, 'list-packages'):
                riocli.publishsource('token', str(self.source), str(self.schemafile))

    def test_local_commands_need_neither_credentials_nor_network(self):
        packagefile, built = self.root / 'package.json', self.root / 'built.json'
        packagefile.write_text(json.dumps(self.package), encoding='utf-8')
        commands = [['export-source', '--packagefile', str(packagefile), '--output-dir', str(self.source)],
                    ['build-source', '--source-dir', str(self.source), '--output-file', str(built),
                     '--schema-file', str(self.schemafile)]]
        for arguments in commands:
            with patch('sys.argv', ['riocli', '--config', 'missing', *arguments]), \
                    patch.object(riocli, 'readcredentials', side_effect=AssertionError('Credentials read')), \
                    patch.object(requests, 'request', side_effect=AssertionError('Network used')), \
                    contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(riocli._parse_process(), 0)
        self.assertEqual(json.loads(built.read_text(encoding='utf-8')), self.expected())

    def test_build_source_defaults_to_bundled_schema(self):
        fixture = pathlib.Path(__file__).parent / 'tests' / 'fixtures' / 'package.json'
        built = self.root / 'built.json'
        commands = [['export-source', '--format', 'yaml', '--packagefile', str(fixture), '--output-dir',
                     str(self.source)],
                    ['build-source', '--source-dir', str(self.source), '--output-file', str(built)]]
        for arguments in commands:
            with patch('sys.argv', ['riocli', *arguments]), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(riocli._parse_process(), 0)
        self.assertIn('stories', json.loads(built.read_text(encoding='utf-8')))

    def test_unknown_source_format_is_rejected(self):
        for command in ['export-source', 'build-source', 'publish-source']:
            with self.subTest(command=command):
                with patch('sys.argv', ['riocli', command, '--format', 'toml', '--source-dir', 'x',
                                        '--output-dir', 'x', '--packagefile', 'x']), \
                        contextlib.redirect_stderr(io.StringIO()) as stderr:
                    with self.assertRaises(SystemExit) as error:
                        riocli._parse_process()
                self.assertEqual(error.exception.code, 2)
                self.assertIn("invalid choice: 'toml'", stderr.getvalue())

    def test_export_source_from_service_records_package_id(self):
        body = json.dumps({'package': {'status': 'ready', 'export': self.package}})
        arguments = ['riocli', 'export-source', '--packageid', 'uuid-9', '--output-dir', str(self.source)]
        with patch('sys.argv', arguments), \
                patch.object(riocli, 'readcredentials', return_value='token'), \
                patch.object(requests, 'request', return_value=response(body)), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(riocli._parse_process(), 0)
        self.assertEqual(riocli.buildyaml(str(self.source))[1]['packageId'], 'uuid-9')

    def test_fixture_round_trip(self):
        fixture = json.loads((pathlib.Path(__file__).parent / 'tests' / 'fixtures' / 'package.json')
                             .read_text(encoding='utf-8'))
        riocli.exportyaml(copy.deepcopy(fixture), str(self.source))
        package, _ = riocli.buildyaml(str(self.source))
        built = [c for group in package['groups'] for c in group['challenges']]
        original = [c for group in fixture['groups'] for c in group['challenges']]
        for before, after in zip(original, built):
            before = {key: value for key, value in before.items() if key not in ('id', 'token', 'pointsTo')}
            after = {key: value for key, value in after.items() if key not in ('id', 'pointsTo')}
            self.assertEqual(before, after)
        self.assertEqual(package['stories'], fixture['stories'])
        self.assertEqual(built[-1]['pointsTo'], built[0]['id'])


if __name__ == '__main__':
    unittest.main()
