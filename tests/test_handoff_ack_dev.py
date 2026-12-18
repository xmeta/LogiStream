from dataclasses import replace
import unittest

from reproduction.handoff_ack_dev import Event, Key, Result, replay


NEW = Key("fixture/repo", 1, "b" * 40, "1" * 40, "review", "a" * 64, "reader")
OLD = replace(NEW, head="0" * 40)
ACK = Event("READ_ACK", NEW, "reader", 20)
START = Event("START_EVIDENCE", NEW, "reader", 21)


class HandoffAckTests(unittest.TestCase):
    def test_missing_and_old_ack_stay_in_one_waiting_slot(self):
        poll = Event("POLL", NEW, "coordinator", 30)
        for events in ((poll, poll), (replace(ACK, key=OLD), poll, poll)):
            with self.subTest(events=events):
                self.assertEqual(replay(NEW, events), Result(1, False, 0))

    def test_ack_enables_but_only_start_evidence_counts(self):
        self.assertEqual(replay(NEW, (ACK,)), Result(0, True, 0))
        self.assertEqual(replay(NEW, (ACK, START, ACK, START)), Result(0, False, 1))
        self.assertEqual(replay(NEW, (START, ACK, START)), Result(0, True, 0))

    def test_wrong_packet_or_reader_cannot_enable_start(self):
        for ack in (replace(ACK, key=replace(NEW, packet_sha="c" * 64)),
                    replace(ACK, actor="other")):
            self.assertEqual(replay(NEW, (ack, START)), Result(1, False, 0))
