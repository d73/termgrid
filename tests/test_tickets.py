import unittest

from termgrid.tickets import Tickets


class TicketTests(unittest.TestCase):
    def test_scope_and_single_use(self):
        tickets = Tickets()
        value = tickets.issue("pane:one")
        self.assertFalse(tickets.consume(value, "pane:two"))
        self.assertFalse(tickets.consume(value, "pane:one"))
        value = tickets.issue("presence")
        self.assertTrue(tickets.consume(value, "presence"))
        self.assertFalse(tickets.consume(value, "presence"))

    def test_expiration_at_boundary(self):
        now = [100]
        tickets = Tickets(ttl=30, clock=lambda: now[0])
        value = tickets.issue("presence")
        now[0] = 130
        self.assertFalse(tickets.consume(value, "presence"))
