import unittest

from backend.tickets import MAX_TICKETS, Tickets


class TicketTests(unittest.TestCase):
    def test_scope_and_single_use(self):
        tickets = Tickets()
        value = tickets.issue("pane:one")
        self.assertFalse(tickets.consume(value, "pane:two"))
        self.assertFalse(tickets.consume(value, "pane:one"))
        value = tickets.issue("presence")
        self.assertTrue(tickets.consume(value, "presence"))
        self.assertFalse(tickets.consume(value, "presence"))

    def test_capacity_evicts_oldest_outstanding_ticket(self):
        tickets = Tickets(clock=lambda: 1)
        oldest = tickets.issue("presence")
        for _ in range(MAX_TICKETS):
            latest = tickets.issue("presence")
        self.assertFalse(tickets.consume(oldest, "presence"))
        self.assertTrue(tickets.consume(latest, "presence"))

    def test_expiration_at_boundary(self):
        now = [100]
        tickets = Tickets(ttl=30, clock=lambda: now[0])
        value = tickets.issue("presence")
        now[0] = 130
        self.assertFalse(tickets.consume(value, "presence"))
