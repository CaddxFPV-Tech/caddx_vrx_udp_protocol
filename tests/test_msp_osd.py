import unittest

from msp_osd import (
    MspDisplayPortSubcommand,
    MspFrameReassembler,
    MspOsdFrameVersion,
    MspOsdIssueSeverity,
    MspOsdParser,
    MspParseError,
)


class MspFrameReassemblerTests(unittest.TestCase):
    def test_append_passes_through_single_complete_frame(self) -> None:
        reassembler = MspFrameReassembler()
        frame = bytes.fromhex("24 4D 3E 02 65 AA BB 00")

        emitted = reassembler.append(frame)

        self.assertEqual(frame, emitted)
        self.assertEqual(0, reassembler.buffered_byte_count)

    def test_append_emits_multiple_complete_frames_in_one_datagram(self) -> None:
        reassembler = MspFrameReassembler()
        data = bytes.fromhex(
            "24 4D 3E 00 65 00 24 4D 3E 00 66 00"
        )

        emitted = reassembler.append(data)

        self.assertEqual(data, emitted)
        self.assertEqual(0, reassembler.buffered_byte_count)

    def test_append_preserves_csharp_inter_frame_garbage_behavior(self) -> None:
        reassembler = MspFrameReassembler()
        data = bytes.fromhex(
            "24 4D 3E 00 65 00 FF 24 4D 3E 00 66 00"
        )

        emitted = reassembler.append(data)

        self.assertEqual(data, emitted)
        self.assertEqual(0, reassembler.buffered_byte_count)
    def test_append_reassembles_frame_split_across_datagrams(self) -> None:
        reassembler = MspFrameReassembler()

        first = reassembler.append(bytes.fromhex("24 4D 3E 02 65"))
        self.assertEqual(b"", first)
        self.assertEqual(5, reassembler.buffered_byte_count)

        second = reassembler.append(bytes.fromhex("AA BB 00"))
        self.assertEqual(
            bytes.fromhex("24 4D 3E 02 65 AA BB 00"),
            second,
        )
        self.assertEqual(0, reassembler.buffered_byte_count)

    def test_append_reassembles_v2_frame_with_little_endian_length(self) -> None:
        reassembler = MspFrameReassembler()

        self.assertEqual(
            b"",
            reassembler.append(bytes.fromhex("24 58 3E 00 B6 00 01 00")),
        )
        emitted = reassembler.append(bytes.fromhex("77 00"))

        self.assertEqual(
            bytes.fromhex("24 58 3E 00 B6 00 01 00 77 00"),
            emitted,
        )
        self.assertEqual(0, reassembler.buffered_byte_count)

    def test_append_discards_leading_garbage_before_frame(self) -> None:
        reassembler = MspFrameReassembler()

        emitted = reassembler.append(
            bytes.fromhex("00 FF 11 24 4D 3E 00 65 00")
        )

        self.assertEqual(bytes.fromhex("24 4D 3E 00 65 00"), emitted)
        self.assertEqual(0, reassembler.buffered_byte_count)

    def test_append_resyncs_after_invalid_marker(self) -> None:
        reassembler = MspFrameReassembler()

        emitted = reassembler.append(
            bytes.fromhex("24 00 24 4D 3E 00 65 00")
        )

        self.assertEqual(bytes.fromhex("24 4D 3E 00 65 00"), emitted)
        self.assertEqual(0, reassembler.buffered_byte_count)

    def test_append_retains_partial_header_at_tail(self) -> None:
        reassembler = MspFrameReassembler()

        emitted = reassembler.append(
            bytes.fromhex("24 4D 3E 00 65 00 24")
        )

        self.assertEqual(bytes.fromhex("24 4D 3E 00 65 00"), emitted)
        self.assertEqual(1, reassembler.buffered_byte_count)

    def test_append_drops_buffer_when_exceeding_max_without_complete_frame(
        self,
    ) -> None:
        reassembler = MspFrameReassembler(max_buffer_bytes=16)

        reassembler.append(bytes.fromhex("24 4D 3E FF 65"))
        emitted = reassembler.append(bytes([0x77]) * 20)

        self.assertEqual(b"", emitted)
        self.assertEqual(0, reassembler.buffered_byte_count)

    def test_append_ignores_none_and_empty_input(self) -> None:
        reassembler = MspFrameReassembler()

        self.assertEqual(b"", reassembler.append(None))
        self.assertEqual(b"", reassembler.append(b""))
        self.assertEqual(0, reassembler.buffered_byte_count)

    def test_reset_discards_partial_frame(self) -> None:
        reassembler = MspFrameReassembler()
        reassembler.append(bytes.fromhex("24 4D 3E 02 65"))

        reassembler.reset()

        self.assertEqual(0, reassembler.buffered_byte_count)
        self.assertEqual(b"", reassembler.append(bytes.fromhex("AA BB 00")))

    def test_constructor_rejects_non_positive_max_buffer(self) -> None:
        with self.assertRaises(ValueError):
            MspFrameReassembler(0)


if __name__ == "__main__":
    unittest.main()
class MspOsdParserFrameTests(unittest.TestCase):
    def test_try_parse_decodes_valid_v1_status_frame(self) -> None:
        parsed, result = MspOsdParser.try_parse(
            bytes.fromhex(
                "24 4D 3E 0B 65 02 02 00 00 83 00 00 00 08 00 02 E7"
            )
        )

        self.assertTrue(parsed)
        self.assertEqual([], result.issues)
        self.assertEqual(1, len(result.frames))
        frame = result.frames[0]
        self.assertEqual(MspOsdFrameVersion.V1, frame.version)
        self.assertEqual(">", frame.direction)
        self.assertEqual(101, frame.command)
        self.assertEqual(11, len(frame.payload))
        self.assertTrue(frame.checksum_ok)

    def test_try_parse_decodes_concatenated_v1_and_v2_frames(self) -> None:
        data = bytes.fromhex(
            "24 4D 3E 0B 65 FF 01 00 00 83 00 00 00 08 00 02 19 "
            "24 58 3E 00 B6 00 07 00 03 07 20 01 69 32 A4 1A"
        )

        parsed, result = MspOsdParser.try_parse(data)

        self.assertTrue(parsed)
        self.assertEqual([], result.issues)
        self.assertEqual(2, len(result.frames))
        frame = result.frames[1]
        self.assertEqual(MspOsdFrameVersion.V2, frame.version)
        self.assertEqual(182, frame.command)
        self.assertEqual(7, len(frame.payload))
        self.assertTrue(frame.checksum_ok)

    def test_try_parse_retains_bad_checksum_frame_and_reports_issue(self) -> None:
        parsed, result = MspOsdParser.try_parse(
            bytes.fromhex("24 4D 3E 00 65 FF")
        )

        self.assertTrue(parsed)
        self.assertEqual(1, len(result.frames))
        self.assertFalse(result.frames[0].checksum_ok)
        self.assertTrue(result.has_errors)
        self.assertEqual("InvalidChecksum", result.issues[0].category)
        self.assertEqual(MspOsdIssueSeverity.ERROR, result.issues[0].severity)

    def test_try_parse_reports_truncated_frame_without_throwing(self) -> None:
        parsed, result = MspOsdParser.try_parse(
            bytes.fromhex("24 58 3E 00 B6 00 05 00 35 81")
        )

        self.assertFalse(parsed)
        self.assertEqual([], result.frames)
        self.assertEqual("TruncatedFrame", result.issues[0].category)

    def test_try_parse_recovers_after_unexpected_prefix_byte(self) -> None:
        valid = bytes.fromhex("24 4D 3E 00 65 65")

        parsed, result = MspOsdParser.try_parse(b"\x00" + valid)

        self.assertTrue(parsed)
        self.assertEqual(1, len(result.frames))
        self.assertEqual("UnexpectedByte", result.issues[0].category)
        self.assertEqual(0, result.issues[0].offset)
        self.assertEqual(MspOsdIssueSeverity.WARNING, result.issues[0].severity)

    def test_parse_raises_msp_parse_error_with_offset_for_any_issue(self) -> None:
        with self.assertRaisesRegex(MspParseError, "offset 0"):
            MspOsdParser.parse(bytes.fromhex("24 4D 3E 00 65 FF"))

    def test_parser_rejects_none_input(self) -> None:
        with self.assertRaises(TypeError):
            MspOsdParser.try_parse(None)
        with self.assertRaises(TypeError):
            MspOsdParser.parse(None)

def _crc8_dvb_s2(data: bytes, offset: int, count: int) -> int:
    crc = 0
    for byte in data[offset : offset + count]:
        crc ^= byte
        for _ in range(8):
            if crc & 0x80:
                crc = ((crc << 1) ^ 0xD5) & 0xFF
            else:
                crc = (crc << 1) & 0xFF
    return crc


def _build_v2_frame(
    command: int,
    payload: bytes,
    *,
    flags: int = 0,
    direction: int = 0x3E,
) -> bytes:
    frame = bytearray(9 + len(payload))
    frame[0:3] = bytes((0x24, 0x58, direction))
    frame[3] = flags
    frame[4] = command & 0xFF
    frame[5] = (command >> 8) & 0xFF
    frame[6] = len(payload) & 0xFF
    frame[7] = (len(payload) >> 8) & 0xFF
    frame[8 : 8 + len(payload)] = payload
    frame[-1] = _crc8_dvb_s2(frame, 3, len(payload) + 5)
    return bytes(frame)


class MspDisplayPortParserTests(unittest.TestCase):
    def test_try_parse_decodes_write_string_with_variable_characters(
        self,
    ) -> None:
        data = _build_v2_frame(
            0xB6,
            bytes.fromhex("03 07 20 02 69 32 A4"),
        )

        _, result = MspOsdParser.try_parse(data)

        self.assertEqual([], result.issues)
        self.assertEqual(1, len(result.display_port_commands))
        command = result.display_port_commands[0]
        self.assertEqual(MspDisplayPortSubcommand.WRITE_STRING, command.subcommand)
        self.assertEqual(0x07, command.row)
        self.assertEqual(0x20, command.column)
        self.assertEqual(0x02, command.attribute)
        self.assertEqual(bytes.fromhex("69 32 A4"), command.characters)

    def test_try_parse_decodes_options_command(self) -> None:
        data = _build_v2_frame(0xB6, bytes.fromhex("05 01 03"))

        _, result = MspOsdParser.try_parse(data)

        self.assertEqual(1, len(result.display_port_commands))
        command = result.display_port_commands[0]
        self.assertEqual(MspDisplayPortSubcommand.OPTIONS, command.subcommand)
        self.assertEqual(1, command.font)
        self.assertEqual(3, command.mode)

    def test_try_parse_decodes_no_argument_subcommands(self) -> None:
        for value, expected in (
            (0, MspDisplayPortSubcommand.HEARTBEAT),
            (1, MspDisplayPortSubcommand.RELEASE),
            (2, MspDisplayPortSubcommand.CLEAR_SCREEN),
            (4, MspDisplayPortSubcommand.DRAW_SCREEN),
            (6, MspDisplayPortSubcommand.SYS),
        ):
            with self.subTest(subcommand=value):
                _, result = MspOsdParser.try_parse(
                    _build_v2_frame(0xB6, bytes((value,)))
                )
                self.assertEqual([], result.issues)
                self.assertEqual(1, len(result.display_port_commands))
                self.assertEqual(
                    expected,
                    result.display_port_commands[0].subcommand,
                )

    def test_try_parse_reports_empty_display_port_payload(self) -> None:
        _, result = MspOsdParser.try_parse(_build_v2_frame(0xB6, b""))

        self.assertEqual([], result.display_port_commands)
        self.assertEqual("DisplayPortTooShort", result.issues[0].category)
        self.assertEqual(8, result.issues[0].offset)

    def test_try_parse_reports_short_write_string(self) -> None:
        data = _build_v2_frame(0xB6, bytes.fromhex("03 07 20"))

        _, result = MspOsdParser.try_parse(data)

        self.assertEqual([], result.display_port_commands)
        self.assertEqual("DisplayPortTooShort", result.issues[0].category)

    def test_try_parse_reports_short_options(self) -> None:
        data = _build_v2_frame(0xB6, bytes.fromhex("05 01"))

        _, result = MspOsdParser.try_parse(data)

        self.assertEqual([], result.display_port_commands)
        self.assertEqual("DisplayPortTooShort", result.issues[0].category)

    def test_try_parse_warns_for_unsupported_display_port_subcommand(
        self,
    ) -> None:
        data = _build_v2_frame(0xB6, bytes.fromhex("07"))

        _, result = MspOsdParser.try_parse(data)

        self.assertEqual([], result.display_port_commands)
        self.assertEqual(
            "UnsupportedDisplayPortSubcommand",
            result.issues[0].category,
        )
        self.assertEqual(MspOsdIssueSeverity.WARNING, result.issues[0].severity)

    def test_try_parse_decodes_full_frame_as_writes_and_draw(self) -> None:
        data = _build_v2_frame(
            0xB6,
            bytes(
                (
                    0x35,
                    0xFB,
                    0x00,
                    0x05,
                    0x08,
                    0x20,
                    0x01,
                    0x21,
                    0x06,
                    0x0A,
                    0x20,
                    0x02,
                    0x31,
                    0x32,
                )
            ),
        )

        _, result = MspOsdParser.try_parse(data)

        self.assertEqual([], result.issues)
        self.assertEqual(3, len(result.display_port_commands))
        first, second, draw = result.display_port_commands
        self.assertEqual(MspDisplayPortSubcommand.WRITE_STRING, first.subcommand)
        self.assertEqual(8, first.row)
        self.assertEqual(32, first.column)
        self.assertEqual(1, first.attribute)
        self.assertEqual(b"!", first.characters)
        self.assertEqual(b"12", second.characters)
        self.assertEqual(MspDisplayPortSubcommand.DRAW_SCREEN, draw.subcommand)

    def test_try_parse_accepts_full_frame_prefix_without_segments(self) -> None:
        _, result = MspOsdParser.try_parse(
            _build_v2_frame(0xB6, bytes.fromhex("35 FB 00"))
        )

        self.assertEqual([], result.issues)
        self.assertEqual(1, len(result.display_port_commands))
        self.assertEqual(
            MspDisplayPortSubcommand.DRAW_SCREEN,
            result.display_port_commands[0].subcommand,
        )

    def test_try_parse_reports_short_full_frame_prefix(self) -> None:
        _, result = MspOsdParser.try_parse(
            _build_v2_frame(0xB6, bytes.fromhex("35 FB"))
        )

        self.assertEqual([], result.display_port_commands)
        self.assertEqual("DisplayPortTooShort", result.issues[0].category)

    def test_try_parse_reports_invalid_full_frame_segment_length(self) -> None:
        _, result = MspOsdParser.try_parse(
            _build_v2_frame(
                0xB6,
                bytes.fromhex("35 FB 00 03 08 20"),
            )
        )

        self.assertEqual([], result.display_port_commands)
        self.assertEqual(
            "InvalidDisplayPortSegmentLength",
            result.issues[0].category,
        )
        self.assertEqual(11, result.issues[0].offset)

    def test_try_parse_reports_truncated_full_frame_segment(self) -> None:
        _, result = MspOsdParser.try_parse(
            _build_v2_frame(
                0xB6,
                bytes.fromhex("35 FB 00 06 08 20 01"),
            )
        )

        self.assertEqual([], result.display_port_commands)
        self.assertEqual(
            "TruncatedDisplayPortSegment",
            result.issues[0].category,
        )

    def test_bad_checksum_display_port_frame_is_not_decoded(self) -> None:
        data = bytearray(_build_v2_frame(0xB6, bytes.fromhex("04")))
        data[-1] ^= 0xFF

        _, result = MspOsdParser.try_parse(data)

        self.assertEqual([], result.display_port_commands)
        self.assertEqual("InvalidChecksum", result.issues[0].category)

    def test_non_display_port_frame_is_not_decoded(self) -> None:
        _, result = MspOsdParser.try_parse(
            _build_v2_frame(0x65, bytes.fromhex("04"))
        )

        self.assertEqual([], result.issues)
        self.assertEqual([], result.display_port_commands)

def _build_v1_frame(
    command: int,
    payload: bytes,
    *,
    direction: int = 0x3E,
) -> bytes:
    frame = bytearray(6 + len(payload))
    frame[0:3] = bytes((0x24, 0x4D, direction))
    frame[3] = len(payload)
    frame[4] = command
    frame[5 : 5 + len(payload)] = payload
    checksum = 0
    for byte in frame[3:-1]:
        checksum ^= byte
    frame[-1] = checksum
    return bytes(frame)


class MspOsdParserCompatibilityTests(unittest.TestCase):
    def test_try_parse_decodes_display_port_from_v1_frame(self) -> None:
        parsed, result = MspOsdParser.try_parse(
            _build_v1_frame(0xB6, bytes.fromhex("04"))
        )

        self.assertTrue(parsed)
        self.assertEqual([], result.issues)
        self.assertEqual(1, len(result.display_port_commands))
        self.assertEqual(
            MspDisplayPortSubcommand.DRAW_SCREEN,
            result.display_port_commands[0].subcommand,
        )

    def test_try_parse_reports_truncated_v1_frame(self) -> None:
        parsed, result = MspOsdParser.try_parse(
            bytes.fromhex("24 4D 3E 03 B6 04")
        )

        self.assertFalse(parsed)
        self.assertEqual("TruncatedFrame", result.issues[0].category)

    def test_try_parse_reports_incomplete_generic_header(self) -> None:
        parsed, result = MspOsdParser.try_parse(b"$")

        self.assertFalse(parsed)
        self.assertEqual("IncompleteHeader", result.issues[0].category)

    def test_try_parse_reports_unsupported_marker_and_recovers(self) -> None:
        valid = _build_v1_frame(0x65, b"")

        parsed, result = MspOsdParser.try_parse(b"$Z>" + valid)

        self.assertTrue(parsed)
        self.assertEqual(1, len(result.frames))
        self.assertEqual("UnsupportedMarker", result.issues[0].category)

    def test_parse_raises_for_warning_as_well_as_error(self) -> None:
        with self.assertRaises(MspParseError):
            MspOsdParser.parse(b"\x00" + _build_v1_frame(0x65, b""))


if __name__ == "__main__":
    unittest.main()
