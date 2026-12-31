"""The WSJT-X listener: parsing, who sent what, and real UDP over the loopback interface."""

import socket
import struct
import time
import unittest

from tests import APP
from mpc import wsjtx
from mpc.wsjtx import (Decode, HeardStations, Status, WsprDecode, call_and_grid, encode_reply,
                       parse_datagram, sender)


def wait_for(done, seconds=3.0):
    """Run the event loop until done() is true or time is up."""
    deadline = time.time() + seconds
    while not done() and time.time() < deadline:
        APP.processEvents()
        time.sleep(0.005)
    return done()


# --- a minimal QDataStream writer, following NetworkMessage.hpp -------------
def utf8(s):
    if s is None:
        return struct.pack(">I", 0xFFFFFFFF)
    b = s.encode()
    return struct.pack(">I", len(b)) + b


def header(kind, client="WSJT-X", schema=3):
    return struct.pack(">III", wsjtx.MAGIC, schema, kind) + utf8(client)


def status(dial_hz, mode="FT8", client="WSJT-X", dx_call="", dx_grid="", tx=False):
    return (header(1, client) + struct.pack(">Q", dial_hz) + utf8(mode) + utf8(dx_call) + utf8("-10")
            + utf8("FT8") + bytes([tx]) + b"\x00\x00" + struct.pack(">ii", 1500, 1500) + utf8("N1JFU")
            + utf8("FN42") + utf8(dx_grid) + b"\x00" + utf8("") + b"\x00\x00")


def decode(message, snr=-12, mode="~", low=False, client="WSJT-X", new=True, off_air=False):
    return (header(2, client) + bytes([new]) + struct.pack(">Iid", 43_215_000, snr, 0.2)
            + struct.pack(">I", 1200) + utf8(mode) + utf8(message) + bytes([low, off_air]))


def wspr(call, grid, freq=14_097_050, snr=-22):
    return (header(10) + b"\x01" + struct.pack(">Iid", 1000, snr, 0.5) + struct.pack(">Qi", freq, 0)
            + utf8(call) + utf8(grid) + struct.pack(">i", 37) + b"\x00")


class ParseTests(unittest.TestCase):
    def test_decode(self):
        m = parse_datagram(decode("CQ K1ABC FN42", snr=-7))
        self.assertEqual(m, Decode("WSJT-X", True, -7, "~", "CQ K1ABC FN42", False, False,
                                   43_215_000, 0.2, 1200))

    def test_status_and_wspr(self):
        self.assertEqual(parse_datagram(status(14_074_000)), Status("WSJT-X", 14_074_000, "FT8"))
        self.assertEqual(parse_datagram(wspr("G4XYZ", "IO91wm")),
                         WsprDecode("WSJT-X", True, -22, 14_097_050, "G4XYZ", "IO91wm", False))

    def test_junk_is_ignored(self):
        good = decode("CQ K1ABC FN42")
        for bad in (b"", b"hello world", good[:-20], struct.pack(">I", 12345) + good[4:],
                    header(5) + b"\x00" * 30):                # QSO Logged: not used
            self.assertIsNone(parse_datagram(bad))

    def test_null_strings(self):
        msg = header(2, None) + b"\x01" + struct.pack(">IidI", 0, 0, 0.0, 0) + utf8(None) + utf8("x")
        self.assertEqual(parse_datagram(msg + b"\x00\x00").client, "")


class MessageTextTests(unittest.TestCase):
    def test_grids(self):
        cases = {
            "CQ K1ABC FN42": ("K1ABC", "FN42", True),
            "CQ DX K1ABC FN42": ("K1ABC", "FN42", True),
            "CQ POTA VE3XYZ/P FN03": ("VE3XYZ/P", "FN03", True),
            "W9XYZ K1ABC FN42": ("K1ABC", "FN42", False),
            "W9XYZ K1ABC R FN42": ("K1ABC", "FN42", False),
            "<PJ4/K1ABC> W9XYZ EN52": ("W9XYZ", "EN52", False),
            "QRZ G4ABC IO91": ("G4ABC", "IO91", True),
            "cq k1abc fn42 a1": ("K1ABC", "FN42", True),
        }
        for text, want in cases.items():
            self.assertEqual(call_and_grid(text), want, text)

    def test_no_grid(self):
        for text in ("W9XYZ K1ABC -12", "W9XYZ K1ABC R-05", "W9XYZ K1ABC RR73", "W9XYZ K1ABC RRR",
                     "W9XYZ K1ABC 73", "TNX FOR QSO 73", "CQ <...> FN42", "", "CQ"):
            self.assertIsNone(call_and_grid(text), text)


class HeardTests(unittest.TestCase):
    def test_status_labels_band_and_mode(self):
        h, bands = HeardStations(), {}
        h.handle(parse_datagram(status(7_074_000)), bands)
        spot = h.handle(parse_datagram(decode("CQ K1ABC FN42")), bands)
        self.assertEqual((spot.band, spot.mode, spot.cq), ("40m", "FT8", True))
        # without a status message the mode code is translated
        spot = HeardStations().handle(parse_datagram(decode("W1AW K2XYZ FN31", mode="+")), {})
        self.assertEqual((spot.band, spot.mode), ("", "FT4"))

    def test_low_confidence_is_skipped(self):
        self.assertIsNone(HeardStations().handle(parse_datagram(decode("CQ K1ABC FN42", low=True)), {}))

    def test_squares_group_calls_and_fade(self):
        h, now = HeardStations(fade_minutes=10), 1_000_000.0
        h.handle(parse_datagram(decode("CQ K1ABC FN42")), {}, now=now - 300)
        h.handle(parse_datagram(decode("W9XYZ K1DEF FN42")), {}, now=now - 60)
        h.handle(parse_datagram(wspr("G4XYZ", "IO91wm")), {}, now=now - 30)
        sq = h.squares(now)
        self.assertEqual(sorted(sq), ["FN42", "IO91"])
        self.assertEqual([s.call for s in sq["FN42"].spots], ["K1DEF", "K1ABC"])   # newest first
        self.assertTrue(sq["FN42"].cq)
        self.assertAlmostEqual(sq["FN42"].strength(now, h.fade_s), 0.9)
        self.assertFalse(h.expire(now))
        self.assertTrue(h.expire(now + 301))          # K1ABC is now 10 min + 1 s old
        self.assertEqual([s.call for s in h.squares(now + 301)["FN42"].spots], ["K1DEF"])

    def test_same_call_moves(self):
        h = HeardStations()
        h.handle(parse_datagram(decode("CQ K1ABC FN42")), {})
        h.handle(parse_datagram(decode("CQ K1ABC FN43")), {})
        self.assertEqual(list(h.squares()), ["FN43"])

    def test_bands(self):
        self.assertEqual(wsjtx.band_name(50_313_000), "6m")
        self.assertEqual(wsjtx.band_name(1_840_000), "160m")
        self.assertEqual(wsjtx.band_name(99_000_000), "")

    def test_multicast_check(self):
        self.assertTrue(wsjtx.is_multicast("239.255.0.1"))
        self.assertTrue(wsjtx.is_multicast("224.0.0.73"))
        for bad in ("127.0.0.1", "240.0.0.1", "239.255.0", "239.256.0.1", ""):
            self.assertFalse(wsjtx.is_multicast(bad), bad)


class ListenerTests(unittest.TestCase):
    def _free_port(self):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        s.close()
        return port

    def test_udp_round_trip(self):
        heard = HeardStations()
        lst = wsjtx.WsjtxListener(heard)
        port = self._free_port()
        self.assertTrue(lst.start(port), lst.state)
        got = []
        lst.spotted.connect(got.append)
        tx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        tx.sendto(status(14_074_000), ("127.0.0.1", port))
        tx.sendto(decode("CQ JA1ABC PM95"), ("127.0.0.1", port))
        tx.sendto(b"not wsjt-x", ("127.0.0.1", port))
        tx.close()
        wait_for(lambda: got)
        lst.stop()
        self.assertEqual([(s.call, s.grid, s.band) for s in got], [("JA1ABC", "PM95", "20m")])
        self.assertFalse(lst.listening)


class TxTargetTests(unittest.TestCase):
    def test_status_carries_tx_enabled(self):
        self.assertTrue(parse_datagram(status(14_074_000, tx=True)).tx_enabled)
        self.assertFalse(parse_datagram(status(14_074_000)).tx_enabled)

    def test_tx_target_follows_tx_enable_and_grid(self):
        lst = wsjtx.WsjtxListener(HeardStations())
        got = []
        lst.txChanged.connect(lambda *a: got.append(a))
        lst.feed(status(14_074_000, dx_call="K1ABC", dx_grid="FN31"))             # selected, Tx off
        lst.feed(status(14_074_000, dx_call="K1ABC", dx_grid="FN31pr", tx=True))  # calling him
        lst.feed(status(14_074_000, dx_call="K1ABC", dx_grid="FN31pr", tx=True))  # repeat: nothing
        lst.feed(status(14_074_000, dx_call="JA1XYZ", tx=True))                   # no grid yet
        lst.feed(status(14_074_000, dx_call="JA1XYZ", dx_grid="PM95", tx=True))
        lst.feed(status(7_074_000, dx_call="G4ABC", dx_grid="IO91", tx=True, client="JTDX"))
        lst.feed(status(7_074_000, dx_call="G4ABC", dx_grid="IO91", client="JTDX"))  # JTDX stops
        lst.feed(status(14_074_000, dx_call="JA1XYZ", dx_grid="PM95"))            # Tx off
        self.assertEqual(got, [("K1ABC", "FN31"), ("", ""), ("JA1XYZ", "PM95"), ("G4ABC", "IO91"),
                               ("JA1XYZ", "PM95"), ("", "")])

    def test_stop_clears_tx_target(self):
        lst = wsjtx.WsjtxListener(HeardStations())
        lst.feed(status(14_074_000, dx_call="K1ABC", dx_grid="FN31", tx=True))
        self.assertEqual(lst.tx_target, ("K1ABC", "FN31"))
        lst.stop()
        self.assertEqual(lst.tx_target, ("", ""))


class DxSelectionTests(unittest.TestCase):
    def test_status_carries_dx_call_and_grid(self):
        m = parse_datagram(status(14_074_000, dx_call="k1abc", dx_grid="FN31"))
        self.assertEqual((m.dx_call, m.dx_grid), ("K1ABC", "FN31"))

    def test_short_status_has_no_dx(self):
        short = header(1) + struct.pack(">Q", 14_074_000) + utf8("FT8")
        m = parse_datagram(short)
        self.assertEqual((m.mode, m.dx_call, m.dx_grid), ("FT8", "", ""))

    def test_listener_signals_changes_only(self):
        lst = wsjtx.WsjtxListener(HeardStations())
        got = []
        lst.dxSelected.connect(lambda *a: got.append(a))
        lst.feed(status(14_074_000, dx_call="K1ABC", dx_grid="FN31"))
        lst.feed(status(14_074_000, dx_call="K1ABC", dx_grid="FN31"))      # repeat: nothing
        lst.feed(status(14_074_000, dx_call="JA1XYZ", dx_grid=""))
        lst.feed(status(14_074_000, dx_call="JA1XYZ", dx_grid="PM95"))     # Lookup found the grid
        lst.feed(status(14_074_000, dx_call="G4ABC", dx_grid="IO91", client="JTDX"))
        lst.feed(status(14_074_000))                                       # cleared after the QSO
        self.assertEqual(got, [("WSJT-X", "K1ABC", "FN31"), ("WSJT-X", "JA1XYZ", ""),
                               ("WSJT-X", "JA1XYZ", "PM95"), ("JTDX", "G4ABC", "IO91"),
                               ("WSJT-X", "", "")])
        self.assertEqual(lst.current_dx, None)


class BandTests(unittest.TestCase):
    def test_bands_from_several_copies(self):
        def hb(client):
            return header(0, client) + struct.pack(">I", 3) + utf8("2.7.0") + utf8("")
        lst = wsjtx.WsjtxListener(HeardStations())
        changes = []
        lst.bandsChanged.connect(lambda: changes.append(1))
        self.assertEqual(parse_datagram(hb("JTDX")), wsjtx.Heartbeat("JTDX"))
        lst.feed(hb("WSJT-X"))                               # no band known yet: nothing
        self.assertEqual(lst.active_bands(900), [])
        lst.feed(status(14_074_000, client="WSJT-X"))
        lst.feed(status(50_313_000, client="WSJT-X - 6m"))
        lst.feed(status(7_074_000, client="JTDX"))
        lst.feed(decode("CQ K1ABC FN42", client="JTDX"))
        self.assertEqual(lst.active_bands(900), ["40m", "20m", "6m"])
        self.assertEqual(len(changes), 3)
        # 20 minutes on, only the 6m copy is still sending heartbeats
        later = time.time() + 1200
        lst.band_seen["6m"] = later
        self.assertEqual(lst.active_bands(900, now=later), ["6m"])
        lst.feed(hb("WSJT-X"))                               # a heartbeat brings 20m back
        self.assertEqual(lst.active_bands(900), ["20m", "6m"])


class SaveHeardTests(unittest.TestCase):
    def test_round_trip_skips_faded(self):
        now = time.time()
        h = HeardStations(15)
        h.add(wsjtx.Spot("K1ABC", "FN31", -10, "FT8", "20m", True, now - 60))
        h.add(wsjtx.Spot("OLD1", "EM10", -15, "FT8", "20m", False, now - 3600))
        h2 = HeardStations(15)
        self.assertEqual(h2.from_list(h.to_list(), now=now), 1)
        self.assertEqual(list(h2.squares(now)), ["FN31"])
        self.assertEqual(h2.from_list("junk"), 0)
        self.assertEqual(h2.from_list([{"call": "X"}]), 0)


class SenderTests(unittest.TestCase):
    def test_senders(self):
        cases = {
            "CQ K1ABC FN42": ("K1ABC", True),
            "CQ POTA VE3XYZ/P FN03": ("VE3XYZ/P", True),
            "CQ 290 K1ABC FN42": ("K1ABC", True),
            "CQ PJ4/K1A": ("PJ4/K1A", True),
            "W9XYZ K1ABC -12": ("K1ABC", False),
            "W9XYZ K1ABC R-05": ("K1ABC", False),
            "W9XYZ K1ABC RR73": ("K1ABC", False),
            "W9XYZ 3DA0RU 73": ("3DA0RU", False),
            "W9XYZ TM100A 73": ("TM100A", False),
            "<...> K1ABC RRR": ("K1ABC", False),
            "W9XYZ <PJ4/K1ABC> -10": ("PJ4/K1ABC", False),
            "K1ABC W9XYZ R 579 WI": ("W9XYZ", False),
            "TU; W9XYZ K1ABC R 579 MA": ("K1ABC", False),
            "K1ABC RR73; W9XYZ <KH1/KH7Z> -08": ("KH1/KH7Z", False),
            "w9xyz k1abc -12 a1": ("K1ABC", False),
        }
        for text, want in cases.items():
            self.assertEqual(sender(text), want, text)

    def test_nobody(self):
        for text in ("", "CQ", "TNX FOR QSO 73", "TNX BOB 73 GL", "K1ABC 100W 3EL", "W9XYZ <...> -12",
                     "CQ <...> FN42", "K1ABC RR73; W9XYZ <...> -08", "K1ABC RR73;", "K1ABC FN42",
                     "123456789ABCDEF012"):
            self.assertIsNone(sender(text), text)


class DecodedTests(unittest.TestCase):
    def setUp(self):
        self.lst = wsjtx.WsjtxListener(HeardStations())
        self.got = []
        self.lst.decoded.connect(self.got.append)

    def test_with_and_without_a_grid(self):
        self.lst.feed(status(50_313_000))
        self.lst.feed(decode("CQ K1ABC FN42", snr=3))
        self.lst.feed(decode("W9XYZ K1ABC -12"))
        self.assertEqual([(h.call, h.grid, h.band, h.mode, h.cq) for h in self.got],
                         [("K1ABC", "FN42", "6m", "FT8", True), ("K1ABC", "", "6m", "FT8", False)])
        self.assertEqual((self.got[0].snr, self.got[0].client), (3, "WSJT-X"))

    def test_each_copy_has_its_own_band(self):
        self.lst.feed(status(50_313_000, client="A"))
        self.lst.feed(status(14_074_000, client="B"))
        self.lst.feed(decode("CQ K1ABC FN42", client="A"))
        self.lst.feed(decode("CQ K1ABC FN42", client="B"))
        self.lst.feed(decode("CQ K1ABC FN42", client="C"))       # no Status from it yet
        self.assertEqual([h.band for h in self.got], ["6m", "20m", ""])

    def test_only_live_and_certain(self):
        for kw in ({"low": True}, {"new": False}, {"off_air": True}):
            self.lst.feed(decode("CQ K1ABC FN42", **kw))
        self.assertEqual(self.got, [])


class ReplyTests(unittest.TestCase):
    def test_bytes(self):
        """The decode's fields go back exactly, in the order NetworkMessage.hpp gives."""
        data = decode("CQ K1ABC FN42", snr=-7, low=True, client="WSJT-X - 6m")
        d = parse_datagram(data)
        self.assertEqual(encode_reply(d), header(4, "WSJT-X - 6m", schema=2)
                         + struct.pack(">IidI", 43_215_000, -7, 0.2, 1200) + utf8("~")
                         + utf8("CQ K1ABC FN42") + b"\x01" + b"\x00")

    def test_goes_to_the_copy_that_decoded_it(self):
        heard = []
        lst = wsjtx.WsjtxListener(HeardStations())
        lst.decoded.connect(heard.append)
        with (socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as a,
              socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as b):
            for s in (a, b):
                s.bind(("127.0.0.1", 0))
                s.settimeout(2)
            port = ListenerTests._free_port(self)
            self.assertTrue(lst.start(port), lst.state)
            a.sendto(decode("CQ K1ABC FN42", client="A"), ("127.0.0.1", port))
            b.sendto(decode("CQ JA1ABC PM95", client="B"), ("127.0.0.1", port))
            b.sendto(decode("W9XYZ G4ABC IO91", client="B"), ("127.0.0.1", port))
            self.assertTrue(wait_for(lambda: len(heard) == 3))
            by_call = {h.call: h.decode for h in heard}
            self.assertTrue(lst.reply(by_call["JA1ABC"]))
            self.assertEqual(b.recv(2000), encode_reply(by_call["JA1ABC"]))
            self.assertFalse(lst.reply(by_call["G4ABC"]))             # not calling CQ
            a.setblocking(False)
            with self.assertRaises(BlockingIOError):
                a.recv(2000)
            lst.stop()
            self.assertFalse(lst.reply(by_call["JA1ABC"]))

    def test_unknown_copy(self):
        lst = wsjtx.WsjtxListener(HeardStations())
        self.assertFalse(lst.reply(parse_datagram(decode("CQ K1ABC FN42"))))


class MulticastTests(unittest.TestCase):
    def test_heard_over_loopback(self):
        """WSJT-X sends multicast to the loopback interface unless told otherwise."""
        for group in ("224.0.0.1", "239.255.77.1"):
            with self.subTest(group), socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as tx:
                got = []
                lst = wsjtx.WsjtxListener(HeardStations())
                lst.decoded.connect(got.append)
                port = ListenerTests._free_port(self)
                self.assertTrue(lst.start(port, group), lst.state)
                tx.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton("127.0.0.1"))
                tx.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 0)
                tx.sendto(decode("CQ K1ABC FN42"), (group, port))
                self.assertTrue(wait_for(lambda: got))
                lst.stop()


if __name__ == "__main__":
    unittest.main()
