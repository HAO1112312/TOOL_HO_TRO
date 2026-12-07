"""Room size is a configured minimum; joined peers are never ignored."""
import io
import time
import unittest
from unittest.mock import patch

import odx_backend as backend


class RoomCountTests(unittest.TestCase):
    def members(self, players=3):
        return [dict(player_id='host', name='Host', ready=False)] + [
            dict(player_id=f'p{i}', name=f'Player {i}', ready=True)
            for i in range(1, players + 1)]

    def tracker(self, members, minimum):
        tracker = backend.RoomTracker('ABC123', expected_players=minimum)
        tracker.latest_data = dict(host='host', members=members)
        tracker.last_success_at = time.monotonic()
        return tracker

    def test_solo_setting_with_three_joined_ready_players_shows_four_of_four(self):
        members = self.members()
        tracker = self.tracker(members, 1)
        self.assertTrue(tracker.is_all_ready(1))
        self.assertEqual(backend.effective_room_size(members, 1), 4)
        hud = backend.format_hud_roster('ABC123', 'host', members, 1)
        table = backend.format_member_table('ABC123', 'host', members, 1)
        self.assertIn('[4/4 READY]', hud)
        self.assertNotIn('4/1', hud + table)
        self.assertIn('(4/4 SAN SANG)', table)
        self.assertIn('DU 4 NGUOI SAN SANG 100%', table)
        for index in range(1, 4):
            self.assertIn(f'Player {index}', table)

    def test_extra_joined_unready_player_cannot_be_ignored_by_solo_minimum(self):
        members = self.members()
        members[-1]['ready'] = False
        self.assertFalse(self.tracker(members, 1).is_all_ready(1))
        self.assertIn('[3/4 READY]', backend.format_hud_roster('ABC123', 'host', members, 1))
        table = backend.format_member_table('ABC123', 'host', members, 1)
        self.assertIn('DANG CHO: 3/4', table)
        self.assertNotIn('SAN SANG 100%', table)

    def test_larger_configured_minimum_still_waits_for_missing_members(self):
        members = self.members(players=2)
        self.assertFalse(self.tracker(members, 4).is_all_ready(4))
        self.assertIn('[3/4 READY]', backend.format_hud_roster('ABC123', 'host', members, 4))
        self.assertIn('Dang cho nguoi choi thu 4', backend.format_member_table('ABC123', 'host', members, 4))

    def test_joined_peer_problem_does_not_block_or_show_error_alerts(self):
        members = self.members()
        members[-1]['problem'] = 'audio missing'
        self.assertTrue(self.tracker(members, 1).is_all_ready(1))
        table = backend.format_member_table('ABC123', 'host', members, 1)
        self.assertNotIn('LOI:', table)
        self.assertIn('SAN SANG 100%', table)
        hud = backend.format_hud_roster('ABC123', 'host', members, 1)
        self.assertNotIn('(!)', hud)
        self.assertNotIn('ODX BÁO LỖI', hud)

    def test_stale_status_still_cannot_authorize_a_ready_room(self):
        tracker = self.tracker(self.members(), 1)
        tracker.last_success_at = time.monotonic() - 11
        self.assertFalse(tracker.is_all_ready(1))

    def test_busy_ready_bit_is_waiting_not_an_error_for_host_or_player(self):
        for state in ('starting', 'recording', 'saving', 'stopping', 'processing'):
            for index in (0, 3):
                with self.subTest(state=state, index=index):
                    members = self.members()
                    members[index].update(ready=True, state=state)
                    member = members[index]
                    self.assertEqual(backend.member_problem(member), '')
                    self.assertFalse(backend.member_is_ready(member, 'host', index))
                    self.assertFalse(self.tracker(members, 1).is_all_ready(1))
                    hud = backend.format_hud_roster('ABC123', 'host', members, 1)
                    self.assertIn('[3/4 READY]', hud)
                    self.assertNotIn('(!)', hud)
                    self.assertIn(member['name'] + ('[H]' if index == 0 else '') + '(..)', hud)
                    table = backend.format_member_table('ABC123', 'host', members, 1)
                    self.assertNotIn('SAN SANG 100%', table)
                    self.assertNotIn('LOI:', table)

    def test_busy_state_check_is_case_insensitive_and_recovers_when_idle(self):
        members = self.members()
        members[-1]['state'] = ' SAVING '
        tracker = self.tracker(members, 1)
        self.assertFalse(tracker.is_all_ready(1))
        members[-1]['state'] = 'idle'
        self.assertTrue(tracker.is_all_ready(1))

    def test_host_fallback_and_armed_ready_semantics_are_preserved(self):
        self.assertTrue(backend.member_is_ready(dict(player_id='h', ready=False), None, 0))
        self.assertFalse(backend.member_is_ready(dict(player_id='p', ready=False), None, 1))
        self.assertTrue(backend.member_is_ready(dict(player_id='p', ready=True, state='armed'), 'h', 1))

    def test_solo_test_remains_ready_when_minimum_is_one(self):
        members = self.members(players=0)
        self.assertTrue(self.tracker(members, 1).is_all_ready(1))
        self.assertIn('[1/1 READY]', backend.format_hud_roster('ABC123', 'host', members, 1))

    def test_incremental_console_uses_actual_joined_count_after_players_join(self):
        tracker = backend.RoomTracker('ABC123', expected_players=1)
        tracker.is_running = True
        responses = iter([dict(host='host', members=self.members(players=0)),
                          dict(host='host', members=self.members())])

        def fetch(_):
            try:
                return next(responses)
            except StopIteration:
                tracker.is_running = False
                return None

        output = io.StringIO()
        with patch.object(backend, 'fetch_room_status', side_effect=fetch), \
             patch.object(backend.time, 'sleep'), patch.object(backend.sys, 'stdout', output):
            tracker._run_loop(1.2)
        self.assertIn('(4/4 SAN SANG)', output.getvalue())
        self.assertNotIn('4/1', output.getvalue())


if __name__ == '__main__':
    unittest.main()
