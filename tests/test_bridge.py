import asyncio
import unittest
from termgrid.bridge import PaneBridge, read_frame, write_frame


class FakePane:
    def __init__(self):
        self.received = []

    def inject(self, text):
        self.received.append(text)


class BridgeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.pane = FakePane()
        self.bridge = PaneBridge(self.pane)
        info = await self.bridge.start()
        self.port = int(info['TERMGRID_BRIDGE_PORT'])

    async def asyncTearDown(self):
        await self.bridge.close()

    async def test_authentication_and_deduplicated_retry(self):
        reader, writer = await asyncio.open_connection('127.0.0.1', self.port)
        await write_frame(writer, {'type': 'hello', 'token': 'wrong'})
        self.assertEqual(await reader.read(), b'')
        writer.close()
        await writer.wait_closed()
        reader, writer = await asyncio.open_connection('127.0.0.1', self.port)
        await write_frame(writer, {'type': 'hello', 'token': self.bridge.token})
        self.assertEqual(await read_frame(reader), {'type': 'ready'})
        message = {'type': 'inject', 'id': 'a' * 32, 'text': 'test prompt'}
        for _ in range(2):
            await write_frame(writer, message)
            self.assertEqual(await read_frame(reader), {'type': 'accepted', 'id': 'a' * 32})
        self.assertEqual(self.pane.received, ['test prompt'])
        writer.close()
        await writer.wait_closed()
