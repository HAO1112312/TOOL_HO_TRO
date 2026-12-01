"""Ready count and final start gates, without windows or a real Native process."""
import copy
import time
import unittest
from unittest.mock import Mock

import odx_backend as backend
from odx_sync import HostSettingsServer
if __package__:
    from . import test_gui as fixture
else:
    import test_gui as fixture


class RoomCountGuiTests(unittest.TestCase):
    def setUp(self):
        fixture.GuiTests.setUp(self)
        self.gui.watch_start = Mock()
        self.gui.room_code = 'ABC123'
        self.gui.config['target_players'] = 1
        self.gui.ent_target_players = fixture.Widget(1)
        tracker = backend.RoomTracker('ABC123')
        tracker.last_success_at = time.monotonic()
        tracker.latest_data = dict(host='host', current_session=None, members=[
            dict(player_id=player, name=player, ready=True, state='idle')
            for player in ('host', 'p1', 'p2', 'p3')])
        self.gui.tracker = tracker

    def require_sync(self):
        self.gui._sync_required = True
        self.server = HostSettingsServer('ABC123', 'host', bind_host='127.0.0.1', port=0)
        self.gui._sync_server = self.server
        self.gui._sync_key = ('HOST', 'ABC123', 'host', '')
        return self.server

    def acknowledge(self, players=('p1', 'p2', 'p3')):
        revision = self.server.publish(self.gui.host_settings_snapshot())
        for player in players:
            self.assertEqual(self.server._acknowledge(revision, player, self.server.instance_id), 200)
        return revision

    def arm(self):
        self.require_sync()
        self.gui.host_trigger_start()
        self.assertEqual(self.gui._pending_sync_start_task, self.gui.active_task_id)
        revision = self.acknowledge()
        self.gui.host_trigger_start()
        self.assertTrue(self.gui.is_counting_down)
        self.assertEqual(len(fixture.DeferredThread.created), 1)
        return revision

    def test_minimum_one_all_four_ready_starts_once_and_keeps_all_audit_players(self):
        self.assertEqual(self.gui.room_expected_players(), 4)
        self.gui.host_trigger_start()
        self.assertTrue(self.gui.is_counting_down)
        self.assertEqual(self.gui.expected_players(), 1)
        self.assertEqual(set(self.gui._round_audit_players), {'p1', 'p2', 'p3'})
        fixture.DeferredThread.created[0].run()
        self.backend.send_toggle_hotkey.assert_called_once_with(123)

    def test_host_roster_status_shows_four_of_four_when_configured_minimum_is_one(self):
        tracker = self.gui.tracker
        tracker.start = Mock()
        self.backend.RoomTracker = Mock(return_value=tracker)
        self.gui.slot_labels = [fixture.Widget() for _ in range(4)]
        self.gui.report_room_errors = Mock(return_value=[])
        self.gui.start_host_room_tracking('ABC123')
        callback = self.backend.RoomTracker.call_args.kwargs['on_change_callback']
        callback('ABC123', 'host', tracker.latest_data['members'])
        self.assertIn('ĐỦ 4/4', self.gui.lbl_host_status.options['text'])

    def test_minimum_one_still_blocks_and_names_the_extra_unready_player(self):
        self.gui.tracker.latest_data['members'][3]['ready'] = False
        self.gui.host_trigger_start()
        self.assertFalse(fixture.DeferredThread.created)
        self.assertIn('p3', self.gui.log.call_args.args[0])
        self.assertIn('3/4', self.gui.overlay.show_roster_hud.call_args.args[0])

    def test_minimum_four_with_only_three_ready_reports_missing_machine(self):
        self.gui.ent_target_players.value = 4
        self.gui.tracker.latest_data['members'].pop()
        self.gui.host_trigger_start()
        self.assertFalse(fixture.DeferredThread.created)
        self.assertIn('3/4', self.gui.log.call_args.args[0])
        self.assertIn('thiếu 1 máy', self.gui.log.call_args.args[0])

    def test_duplicate_player_ids_cannot_satisfy_roster_or_ack_requirements(self):
        self.gui.tracker.latest_data['members'][3]['player_id'] = 'p2'
        self.gui.host_trigger_start()
        self.assertFalse(fixture.DeferredThread.created)
        self.assertIn('trùng Player ID', self.gui.log.call_args.args[0])

    def test_initial_room_without_a_successful_status_poll_stays_blocked(self):
        self.gui.tracker.last_success_at = None
        self.gui.host_trigger_start()
        self.assertFalse(fixture.DeferredThread.created)
        self.backend.send_toggle_hotkey.assert_not_called()

    def test_round_count_keeps_all_start_participants_after_a_player_leaves(self):
        self.gui.host_trigger_start()
        self.gui.tracker.latest_data['members'].pop()
        self.assertEqual(self.gui.round_participant_count(), 4)
        self.assertEqual(set(self.gui._round_audit_players), {'p1', 'p2', 'p3'})

    def test_minimum_one_requires_fresh_ack_from_all_three_actual_players(self):
        self.require_sync()
        self.gui.host_trigger_start()
        self.acknowledge(('p1', 'p2'))
        self.gui.host_trigger_start()
        self.assertFalse(fixture.DeferredThread.created)
        self.assertIn('p3', self.gui.log.call_args.args[0])
        self.acknowledge(('p3',))
        self.gui.host_trigger_start()
        fixture.DeferredThread.created[0].run()
        self.backend.send_toggle_hotkey.assert_called_once_with(123)

    def test_roster_swap_during_task_injection_cannot_start_an_unacknowledged_player(self):
        self.arm()
        def swap(**_):
            data = copy.deepcopy(self.gui.tracker.latest_data)
            data['members'][3].update(player_id='p4', name='new player')
            self.gui.tracker.latest_data = data
        self.backend.set_task_box.return_value.join.side_effect = swap
        fixture.DeferredThread.created[0].run()
        self.backend.send_toggle_hotkey.assert_not_called()
        self.assertFalse(self.gui.is_counting_down)
        self.assertFalse(self.gui.capture_state_unknown)
        self.assertIn('Thành viên phòng đã thay đổi', self.gui.log.call_args.args[0])
        self.gui.watch_start.assert_not_called()

    def test_roster_arrival_or_departure_during_prepare_aborts_before_native_f10(self):
        for addition in (False, True):
            with self.subTest(addition=addition):
                self.setUp()
                self.gui.host_trigger_start()
                def change(**_):
                    members = self.gui.tracker.latest_data['members']
                    if addition:
                        members.append(dict(player_id='p4', name='p4', ready=True, state='idle'))
                    else:
                        members.pop()
                self.backend.set_task_box.return_value.join.side_effect = change
                fixture.DeferredThread.created[0].run()
                self.backend.send_toggle_hotkey.assert_not_called()
                self.assertFalse(self.gui.capture_state_unknown)

    def test_ack_expiring_after_initial_acceptance_still_blocks_final_f10(self):
        revision = self.arm()
        self.server._applied['p3'] = (revision, time.monotonic() - 11)
        fixture.DeferredThread.created[0].run()
        self.backend.send_toggle_hotkey.assert_not_called()
        self.assertIn('p3', self.gui.log.call_args.args[0])
        self.assertFalse(self.gui.capture_state_unknown)

    def test_changed_revision_after_initial_acceptance_blocks_final_f10(self):
        self.arm()
        settings = self.server.snapshot()['settings']
        settings['target_duration'] += 1
        self.server.publish(settings)
        fixture.DeferredThread.created[0].run()
        self.backend.send_toggle_hotkey.assert_not_called()
        self.assertFalse(self.gui.capture_state_unknown)

    def test_roster_change_while_reading_final_acks_cannot_use_old_ready_snapshot(self):
        self.arm()
        original = self.server.applied_players
        def replaced_roster(*args, **kwargs):
            data = copy.deepcopy(self.gui.tracker.latest_data)
            data['members'][3].update(player_id='p4', name='new player')
            self.gui.tracker.latest_data = data
            return original(*args, **kwargs)
        self.server.applied_players = replaced_roster
        fixture.DeferredThread.created[0].run()
        self.backend.send_toggle_hotkey.assert_not_called()
        self.assertFalse(self.gui.capture_state_unknown)

    def test_busy_member_with_old_ready_bit_cannot_start(self):
        self.arm()
        self.gui.tracker.latest_data['members'][3]['state'] = 'saving'
        fixture.DeferredThread.created[0].run()
        self.backend.send_toggle_hotkey.assert_not_called()
        self.assertFalse(self.gui.capture_state_unknown)

    def test_busy_state_arriving_during_final_ack_check_is_still_blocked(self):
        self.arm()
        original = self.server.applied_players
        def member_busy(*args, **kwargs):
            self.gui.tracker.latest_data['members'][3]['state'] = 'starting'
            return original(*args, **kwargs)
        self.server.applied_players = member_busy
        fixture.DeferredThread.created[0].run()
        self.backend.send_toggle_hotkey.assert_not_called()
        self.assertFalse(self.gui.capture_state_unknown)

    def test_preparing_does_not_publish_status_revision_that_erases_accepted_acks(self):
        revision = self.arm()
        accepted = self.server.snapshot()['settings']
        self.gui.sync_settings_tick()
        self.assertEqual(self.server.snapshot()['revision'], revision)
        self.assertEqual(self.server.snapshot()['settings'], accepted)
        self.assertEqual(self.server.applied_players(revision), {'p1', 'p2', 'p3'})
        fixture.DeferredThread.created[0].run()
        self.backend.send_toggle_hotkey.assert_called_once_with(123)
        self.gui.sync_settings_tick()
        self.assertEqual(self.server.snapshot()['settings']['phase'], 'countdown')
        self.assertGreater(self.server.snapshot()['revision'], revision)


if __name__ == '__main__':
    unittest.main()
