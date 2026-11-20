import unittest
from fastapi.testclient import TestClient
from termgrid import service


class ServiceSecurityTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(service.app, base_url='http://127.0.0.1:8791', client=('127.0.0.1', 12345))
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)
        self.origin = {'Origin': 'http://127.0.0.1:8791'}
        self.token = self.client.get('/api/bootstrap').json()['sessionToken']
        self.auth = self.origin | {'X-Termgrid-Token': self.token}

    def test_writes_need_origin_and_token(self):
        self.assertEqual(self.client.post('/api/ws-ticket', json={'purpose': 'presence'}).status_code, 403)
        self.assertEqual(self.client.post('/api/ws-ticket', headers=self.origin, json={'purpose': 'presence'}).status_code, 403)
        self.assertEqual(self.client.post('/api/ws-ticket', headers=self.auth, json={'purpose': 'presence'}).status_code, 200)
        self.assertEqual(self.client.get('/api/bootstrap', headers={'Host': 'evil:8791'}).status_code, 403)

    def test_presence_ticket_is_single_use(self):
        ticket = self.client.post('/api/ws-ticket', headers=self.auth, json={'purpose': 'presence'}).json()['ticket']
        with self.client.websocket_connect('ws://127.0.0.1:8791/ws/presence?ticket=' + ticket, headers=self.origin):
            self.assertTrue(service.PRESENCE.sockets)
        from starlette.websockets import WebSocketDisconnect
        with self.assertRaises(WebSocketDisconnect):
            with self.client.websocket_connect('ws://127.0.0.1:8791/ws/presence?ticket=' + ticket, headers=self.origin):
                pass
