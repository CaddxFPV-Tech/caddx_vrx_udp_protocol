import unittest
from contextlib import redirect_stdout
from io import StringIO
from unittest.mock import patch

from udp_vrx_max_client import (
    OSD_PROBE_BYTES,
    DeviceConnectionProfile,
    DualUdpVrxSession,
    UdpChannel,
    PassthroughMode,
    ProtocolError,
    assemble_packet,
    build_command_payload,
    build_set_mode_packet,
    calculate_checksum,
    create_argument_parser,
    decode_payload,
    keyboard_input_to_action,
    main,
    parse_packet,
    resolve_connection_profile,
)


class PacketTests(unittest.TestCase):
    def test_up_key_packet_uses_documented_summary_framing(self):
        payload = bytes.fromhex("40 00 00 00")
        packet = assemble_packet(0x22, payload)

        self.assertEqual(
            packet,
            bytes.fromhex("FE EF 22 00 04 40 00 00 00 00 40 0D 0A"),
        )
        self.assertEqual(calculate_checksum(payload), bytes.fromhex("00 40"))

    def test_parse_packet_returns_command_and_payload(self):
        packet = bytes.fromhex(
            "FE EF A2 00 08 51 01 0C 01 00 00 00 00 00 5F 0D 0A"
        )

        command, payload = parse_packet(packet)

        self.assertEqual(command, 0xA2)
        self.assertEqual(payload, bytes.fromhex("51 01 0C 01 00 00 00 00"))

    def test_parse_packet_rejects_bad_checksum(self):
        packet = bytes.fromhex("FE EF 22 00 04 40 00 00 00 00 41 0D 0A")

        with self.assertRaisesRegex(ProtocolError, "checksum"):
            parse_packet(packet)

    def test_parse_packet_rejects_inconsistent_length(self):
        packet = bytes.fromhex("FE EF 22 00 05 40 00 00 00 00 40 0D 0A")

        with self.assertRaisesRegex(ProtocolError, "length"):
            parse_packet(packet)

    def test_decode_frequency_payload(self):
        decoded = decode_payload(bytes.fromhex("51 02 10 01 00 00 00 00"))

        self.assertEqual(
            decoded,
            {
                "type": "frequency",
                "band": "C",
                "channel": 16,
                "hopping": True,
            },
        )

    def test_decode_power_payload(self):
        decoded = decode_payload(bytes.fromhex("53 05 01 02 00 00 00 00"))

        self.assertEqual(decoded["type"], "power")
        self.assertEqual(decoded["power_index"], 5)
        self.assertEqual(decoded["settable_indices"], [0, 9])

    def test_decode_unknown_payload_returns_raw_fields(self):
        decoded = decode_payload(bytes.fromhex("02 01 00 00 00"))

        self.assertEqual(
            {
                "type": "unknown",
                "command_type": 0x02,
                "data": bytes.fromhex("01 00 00 00"),
            },
            decoded,
        )


class CommandBuilderTests(unittest.TestCase):
    def setUp(self):
        self.parser = create_argument_parser()

    def test_builds_upgrade_key_command(self):
        args = self.parser.parse_args(["key", "upgrade"])

        self.assertEqual(
            build_command_payload(args),
            (0x22, bytes.fromhex("40 05 01 00")),
        )

    def test_builds_frequency_read_command(self):
        args = self.parser.parse_args(["get-frequency"])

        self.assertEqual(
            build_command_payload(args),
            (0xA2, bytes.fromhex("51 00 00 00 00 00 00 00")),
        )

    def test_builds_osd_mode_command(self):
        args = self.parser.parse_args(["set-mode", "osd"])

        self.assertEqual(
            build_command_payload(args),
            (0x23, bytes.fromhex("02 05 00 00 00")),
        )

    def test_builds_hopping_frequency_command(self):
        args = self.parser.parse_args(
            ["set-frequency", "--band", "B", "--channel", "12", "--hop"]
        )

        self.assertEqual(
            build_command_payload(args),
            (0x22, bytes.fromhex("50 01 0C 01 00 00 00 00")),
        )

    def test_rejects_out_of_range_channel(self):
        with self.assertRaises(SystemExit):
            self.parser.parse_args(
                ["set-frequency", "--band", "A", "--channel", "17"]
            )

    def test_parses_keyboard_operation(self):
        args = self.parser.parse_args(["keyboard"])

        self.assertEqual(args.operation, "keyboard")

    def test_maps_console_keys_to_vrx_keys(self):
        self.assertEqual(keyboard_input_to_action("w"), "up")
        self.assertEqual(keyboard_input_to_action("\r"), "confirm")
        self.assertEqual(keyboard_input_to_action("H", extended=True), "up")
        self.assertEqual(keyboard_input_to_action("q"), "quit")


class MainTests(unittest.TestCase):
    def test_osd_operation_uses_resolved_profile_and_mode_switch_option(self):
        with patch("udp_vrx_max_client.DualUdpVrxSession") as session_type:
            result = main(["--profile", "usb-c", "osd", "--no-mode-switch"])

        self.assertEqual(0, result)
        session_type.assert_called_once_with("192.168.3.102", 9001, 9200)
        session_type.return_value.run.assert_called_once_with(
            send_mode_switch=False
        )

    def test_no_arguments_prints_help_without_system_exit(self):
        output = StringIO()

        with redirect_stdout(output):
            result = main([])

        self.assertEqual(result, 0)
        self.assertIn("usage:", output.getvalue())
        self.assertIn("status", output.getvalue())


class FakeSocket:
    def __init__(self):
        self.sent = []
        self.connected_to = None
        self.bound_to = None
        self.incoming = []
        self.closed = False

    def bind(self, address):
        self.bound_to = address

    def connect(self, address):
        self.connected_to = address

    def send(self, packet):
        self.sent.append(packet)
        return len(packet)

    def sendto(self, packet, address):
        self.sent.append((packet, address))

    def recvfrom(self, _max_size):
        return self.incoming.pop(0)

    def close(self):
        self.closed = True


class UdpClientTests(unittest.TestCase):
    def test_send_uses_configured_destination(self):
        from udp_vrx_max_client import UdpVrxClient

        fake_socket = FakeSocket()
        client = UdpVrxClient("192.0.2.5", 4567, sock=fake_socket)
        packet = bytes.fromhex("FE EF 22 00 00 00 00 0D 0A")

        client.send(packet)
        client.close()

        self.assertEqual(fake_socket.sent, [(packet, ("192.0.2.5", 4567))])
        self.assertTrue(fake_socket.closed)
class UdpChannelTests(unittest.TestCase):
    def test_channel_binds_connects_sends_receives_and_closes(self):
        fake_socket = FakeSocket()
        fake_socket.incoming.append((b"reply", ("192.0.2.5", 9200)))
        channel = UdpChannel(
            "192.0.2.5",
            9200,
            label="OSD",
            sock=fake_socket,
        )

        channel.start()
        channel.send(b"probe")
        received = channel.receive()
        channel.close()

        self.assertEqual(("", 0), fake_socket.bound_to)
        self.assertEqual(("192.0.2.5", 9200), fake_socket.connected_to)
        self.assertEqual([b"probe"], fake_socket.sent)
        self.assertEqual((b"reply", ("192.0.2.5", 9200)), received)
        self.assertTrue(fake_socket.closed)
        self.assertFalse(channel.is_running)


class ModeAndProfileTests(unittest.TestCase):
    def test_builds_documented_osd_mode_switch_packet(self):
        self.assertEqual(
            build_set_mode_packet(PassthroughMode.OSD),
            bytes.fromhex(
                "FE EF 23 00 05 02 05 00 00 00 00 07 0D 0A"
            ),
        )

    def test_builds_documented_crsf_mode_switch_packet(self):
        self.assertEqual(
            build_set_mode_packet(PassthroughMode.CRSF),
            bytes.fromhex(
                "FE EF 23 00 05 02 02 00 00 00 00 04 0D 0A"
            ),
        )

    def test_resolves_usb_c_profile_and_explicit_overrides(self):
        parser = create_argument_parser()
        args = parser.parse_args(
            [
                "--profile",
                "usb-c",
                "--host",
                "192.0.2.20",
                "--ctrl-port",
                "10001",
                "--osd-port",
                "10002",
                "osd",
            ]
        )

        profile = resolve_connection_profile(args)

        self.assertEqual(
            profile,
            DeviceConnectionProfile(
                name="usb-c",
                host="192.0.2.20",
                ctrl_port=10001,
                osd_port=10002,
            ),
        )

    def test_legacy_port_option_overrides_control_port(self):
        parser = create_argument_parser()
        args = parser.parse_args(["--port", "4567", "status"])

        profile = resolve_connection_profile(args)

        self.assertEqual(4567, profile.ctrl_port)
        self.assertEqual(9200, profile.osd_port)


class FakeChannel:
    def __init__(self, name, events, incoming=None):
        self.name = name
        self.events = events
        self.incoming = list(incoming or [])
        self.started = False
        self.closed = False
        self.socket = object()

    def start(self):
        self.started = True
        self.events.append(("start", self.name))

    def send(self, data):
        self.events.append(("send", self.name, data))

    def receive(self):
        if not self.incoming:
            raise AssertionError("receive was not expected")
        return self.incoming.pop(0)

    def close(self):
        self.closed = True
        self.events.append(("close", self.name))


class DualUdpVrxSessionTests(unittest.TestCase):
    def make_session(self):
        events = []
        output = []
        control = FakeChannel("ctrl", events)
        osd = FakeChannel("osd", events)
        session = DualUdpVrxSession(
            "192.0.2.5",
            9001,
            9200,
            control_channel=control,
            osd_channel=osd,
            sleep_fn=lambda seconds: events.append(("sleep", seconds)),
            output=output.append,
        )
        return session, control, osd, events, output

    def test_start_uses_required_mode_delay_probe_order(self):
        session, _control, _osd, events, _output = self.make_session()

        session.start()

        self.assertEqual(
            events,
            [
                ("start", "ctrl"),
                ("start", "osd"),
                (
                    "send",
                    "ctrl",
                    bytes.fromhex(
                        "FE EF 23 00 05 02 05 00 00 00 00 07 0D 0A"
                    ),
                ),
                ("sleep", 0.5),
                ("send", "osd", bytes.fromhex("31 32 33 34")),
            ],
        )
        self.assertEqual(bytes.fromhex("31 32 33 34"), OSD_PROBE_BYTES)

    def test_start_can_skip_mode_switch_without_waiting(self):
        session, _control, _osd, events, _output = self.make_session()

        session.start(send_mode_switch=False)

        self.assertEqual(
            events,
            [
                ("start", "ctrl"),
                ("start", "osd"),
                ("send", "osd", bytes.fromhex("31 32 33 34")),
            ],
        )

    def test_osd_datagrams_are_reassembled_and_printed_as_msp(self):
        session, _control, _osd, _events, output = self.make_session()
        frame = bytes.fromhex(
            "24 58 3E 00 B6 00 07 00 03 07 20 01 69 32 A4 1A"
        )

        session.handle_osd_datagram(frame[:8], ("192.0.2.5", 9200))
        self.assertFalse(any("MSP v2" in line for line in output))

        session.handle_osd_datagram(frame[8:], ("192.0.2.5", 9200))

        self.assertTrue(any("MSP v2" in line for line in output))
        self.assertTrue(any("WRITE_STRING" in line for line in output))
        self.assertTrue(any("row=7" in line for line in output))
        self.assertTrue(any("characters=69 32 A4" in line for line in output))


    def test_start_failure_closes_both_channels(self):
        session, control, osd, events, _output = self.make_session()

        def fail_start():
            events.append(("start", "osd"))
            raise OSError("cannot start OSD")

        osd.start = fail_start

        with self.assertRaisesRegex(OSError, "cannot start OSD"):
            session.start()

        self.assertTrue(control.closed)
        self.assertTrue(osd.closed)
        self.assertEqual(
            [
                ("start", "ctrl"),
                ("start", "osd"),
                ("close", "ctrl"),
                ("close", "osd"),
            ],
            events,
        )

    def test_listener_routes_ctrl_and_osd_datagrams(self):
        events = []
        output = []
        control_frame = bytes.fromhex(
            "FE EF A2 00 08 51 01 0C 01 00 00 00 00 00 5F 0D 0A"
        )
        osd_frame = bytes.fromhex(
            "24 58 3E 00 B6 00 07 00 03 07 20 01 69 32 A4 1A"
        )
        control = FakeChannel(
            "ctrl", events, [(control_frame, ("192.0.2.5", 9001))]
        )
        osd = FakeChannel(
            "osd", events, [(osd_frame, ("192.0.2.5", 9200))]
        )
        selections = iter(
            [
                ([control.socket, osd.socket], [], []),
                KeyboardInterrupt(),
            ]
        )

        def fake_select(*_args):
            selected = next(selections)
            if isinstance(selected, BaseException):
                raise selected
            return selected

        session = DualUdpVrxSession(
            "192.0.2.5",
            control_channel=control,
            osd_channel=osd,
            select_fn=fake_select,
            output=output.append,
        )
        session.start(send_mode_switch=False)

        with self.assertRaises(KeyboardInterrupt):
            session.listen_forever()

        self.assertTrue(any("CTRL RX" in line for line in output))
        self.assertTrue(any("type: frequency" in line for line in output))
        self.assertTrue(any("OSD RX" in line for line in output))
        self.assertTrue(any("DISPLAYPORT WRITE_STRING" in line for line in output))

    def test_close_closes_both_channels_and_resets_reassembly(self):
        session, control, osd, _events, _output = self.make_session()
        session.handle_osd_datagram(
            bytes.fromhex("24 4D 3E 02 65"),
            ("192.0.2.5", 9200),
        )

        session.close()

        self.assertTrue(control.closed)
        self.assertTrue(osd.closed)
        self.assertEqual(0, session.osd_reassembler.buffered_byte_count)


if __name__ == "__main__":
    unittest.main()
