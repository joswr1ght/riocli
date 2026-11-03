# /// script
# requires-python = ">=3.9"
# dependencies = [
#     "requests",
# ]
# ///

import contextlib
import copy
import io
import json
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
        self.package = {
            'name': 'Example package',
            'extra': {'keep': True},
            'groups': [{'name': 'Example group', 'challenges': [{
                'id': 7,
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
        challenges.append({'id': 8, 'shortTitle': 'Alias', 'longTitle': 'Alias', 'pointsTo': 7})
        challenges.append({'id': 9, 'shortTitle': 'Empty', 'longTitle': 'Empty'})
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
                    ['delete-debriefs', '-p', 'example']]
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

    def test_help(self):
        for arguments in [['help'], ['--help'], ['-c', 'unused', 'help'], ['list-permissions', 'help'],
                          ['get-package', 'help'], ['get-user-identity', '--help']]:
            with self.subTest(arguments=arguments):
                status, stdout, stderr = self.runcommand(arguments)
                self.assertEqual(status, 0)
                self.assertIn('DESCRIPTION', stdout)
                self.assertNotIn('TODO', stdout)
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


if __name__ == '__main__':
    unittest.main()
