"""The country file: callsign to DXCC entity, choosing a file, and downloading one."""

import os
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

from tests import APP
from mpc import cty
from mpc.cty import DXCC_NUMBERS, CountryFile, CtyDat

CTY = """Fed. Rep. of Germany:     14:  28:  EU:   51.00:   -10.00:    -1.0:  DL:
    DA,DB,DC,DD,DE,DF,DG,DH,DI,DJ,DK,DL,DM,DN,DO,DP,DQ,DR,Y2,=DA0BHV/LGT;
United States:            05:  08:  NA:   37.60:    91.87:     5.0:  K:
    AA,AB,K,N,W,=KL4RL(4),AA0(4)[7];
Alaska:                   01:  01:  NA:   61.40:   148.87:     8.0:  KL:
    AL,KL,NL,WL,=W1AW/KL7<64.80/147.70>;
Guantanamo Bay:           08:  11:  NA:   20.00:    75.00:     5.0:  KG4:
    KG4;
Sicily:                   15:  28:  EU:   37.50:   -14.00:    -1.0:  *IT9:
    IT9;
Italy:                    15:  28:  EU:   42.82:   -12.58:    -1.0:  I:
    I;
Asiatic Turkey:           20:  39:  AS:   39.18:   -35.65:    -2.0:  TA:
    TA,=TA1XX{EU};
New Entity:               20:  39:  AS:   39.18:   -35.65:    -2.0:  Q0:
    Q0;
"""


def big_file(name="Filler") -> str:
    """CTY with enough entities to pass for a whole file."""
    return CTY + "".join(f"{name} {i}: 1: 1: EU: 1.0: 1.0: 0.0: Q{i:03}:\n    Q{i:03};\n" for i in range(300))


class CtyDatTests(unittest.TestCase):
    def setUp(self):
        self.db = CtyDat(CTY)

    def test_lookup(self):
        for call, name, dxcc in (
                ("DL1ABC", "Fed. Rep. of Germany", 230), ("dl/w1aw", "Fed. Rep. of Germany", 230),
                ("W1AW", "United States", 291), ("W1AW/4", "United States", 291),
                ("KL7ABC", "Alaska", 6),                       # the longest prefix wins over K
                ("KL4RL", "United States", 291),               # a =whole call wins over a prefix
                ("DA0BHV/LGT", "Fed. Rep. of Germany", 230)):
            c = self.db.lookup(call)
            self.assertEqual((c.name, c.dxcc), (name, dxcc), call)

    def test_position(self):
        c = self.db.lookup("DL1ABC")
        self.assertEqual((c.lat, c.lon), (51.0, 10.0))         # cty.dat's west-positive flipped
        c = self.db.lookup("W1AW/KL7")                         # with its own <lat/lon>
        self.assertEqual((c.name, c.lat, c.lon), ("Alaska", 64.8, -147.7))

    def test_nowhere(self):
        for call in ("W1AW/MM", "W1AW/AM", "9X1X", "", "/P"):
            self.assertIsNone(self.db.lookup(call), call)

    def test_guantanamo(self):
        for call, dxcc in (("KG4AA", 105), ("KG4A", 291), ("KG4ABC", 291), ("KG4ABC/P", 291),
                           ("KG4/W1AW", 105)):
            self.assertEqual(self.db.lookup(call).dxcc, dxcc, call)

    def test_waedc_entities_count_as_their_dxcc(self):
        self.assertEqual(self.db.lookup("IT9ABC").dxcc, self.db.lookup("I2ABC").dxcc)

    def test_continent(self):
        self.assertEqual(self.db.lookup("TA2XX").continent, "AS")
        self.assertEqual(self.db.lookup("TA1XX").continent, "EU")

    def test_an_entity_newer_than_the_table(self):
        self.assertEqual(self.db.lookup("Q0ABC").dxcc, 0)

    def test_numbers(self):
        self.assertEqual((len(DXCC_NUMBERS), len(set(DXCC_NUMBERS.values()))), (346, 340))

    def test_junk(self):
        self.assertEqual(CtyDat("<html>; a:b; c</html>").entities, 0)


class CountryFileTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = Path(tmp.name)
        # only files under here: not the ones this computer happens to have
        real = CountryFile.candidates
        for p in (mock.patch.object(CountryFile, "data_dir", lambda s: self.data),
                  mock.patch.object(CountryFile, "candidates", lambda s: [
                      p for p in real(s) if p.is_relative_to(self.data)])):
            p.start()
            self.addCleanup(p.stop)

    def put(self, folder, text, days_old=0.0):
        p = self.data / folder / "cty.dat"
        p.parent.mkdir(exist_ok=True)
        p.write_text(text)
        t = time.time() - days_old * 86400
        os.utime(p, (t, t))
        return p

    def serve(self, body: bytes, code=200):
        """A web server for one test; returns its URL and the User-Agents that asked."""
        agents = []

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                agents.append(self.headers["User-Agent"])
                self.send_response(code)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass
        server = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return f"http://127.0.0.1:{server.server_port}/cty.dat", agents

    def download(self, f, **kw):
        """Refresh and wait: ["updated"] or [the error]."""
        got = []
        f.updated.connect(lambda: got.append("updated"))
        f.failed.connect(got.append)
        self.assertTrue(f.refresh(**kw))
        self.assertFalse(f.refresh(force=True))                # one at a time
        deadline = time.time() + 5
        while not got and time.time() < deadline:
            APP.processEvents()
            time.sleep(0.005)
        return got

    def test_no_file(self):
        f = CountryFile("mp-test", "1.0")
        self.assertFalse(f.ready)
        self.assertIsNone(f.lookup("W1AW"))

    def test_newest_good_file_wins(self):
        self.put("WSJT-X", big_file(), days_old=90)
        other = self.put("mp-rotor-control", big_file(), days_old=2)
        self.put("mp-test", "<html>not found</html>", days_old=1)
        f = CountryFile("mp-test", "1.0")
        self.assertEqual(f.path, other)
        self.assertEqual(f.lookup("DL1ABC").dxcc, 230)
        self.assertFalse(f.refresh())                          # fresh enough: no download

    def test_download_when_old(self):
        self.put("WSJT-X", big_file(), days_old=90)
        f = CountryFile("mp-test", "1.0")
        f.url, agents = self.serve(big_file("Newer").encode())
        self.assertEqual(self.download(f), ["updated"])
        self.assertEqual(f.path, self.data / "mp-test" / "cty.dat")
        self.assertEqual(f.lookup("Q123A").name, "Newer 123")
        self.assertEqual(agents, ["mp-test/1.0"])

    def test_a_bad_download_keeps_the_old_file(self):
        old = self.put("WSJT-X", big_file(), days_old=90)
        for body, code, says in ((b"<html>busy</html>", 200, "something else"), (b"", 403, "download")):
            f = CountryFile("mp-test", "1.0")
            f.url, _ = self.serve(body, code)
            (message,) = self.download(f)
            self.assertIn(says, message)
            self.assertEqual(f.path, old)
            self.assertFalse((self.data / "mp-test").exists())

    def test_the_real_address_is_https(self):
        self.assertTrue(cty.CTY_URL.startswith("https://"))


if __name__ == "__main__":
    unittest.main()
