import os, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))
from parser import parse, key, gaps
P = ["Ullu", "PrimePlay", "MX Player", "Feel", "Bull", "Desi Flix", "Rangeen"]
CASES = [
 ("Gold.Digger.S01E03.1080p.WEB-DL.mp4", "golddigger", 1, None, 3, None),
 ("Kaali Raat Part 2 Ep 4 720p.mkv", "kaliraat", None, 2, 4, None),
 ("[Ullu] Dekhi_Andekhi_S1_Episode_05.mp4", "dekhiandekhi", 1, None, 5, "Ullu"),
 ("Pehredar 3 E02 PrimePlay.mp4", "pehredar", 3, None, 2, "PrimePlay"),
 ("PrimePlay/Pehredaar/Season 2/Episode 6.mp4", "pehredar", 2, None, 6, "PrimePlay"),
 ("Mastram/03.mp4", "mastram", None, None, 3, None),
 ("मस्तराम भाग २ एपिसोड ४.mp4", key("मस्तराम"), None, 2, 4, None),
 ("De Dana Dan 1x07.avi", "dedanadan", 1, None, 7, None),
 ("Biwi Ka Khat P02E04.mp4", "bivikakhat", None, 2, 4, None),
 ("Feelings Ep 2.mp4", "filings", None, None, 2, None),
 ("Rangeen Raat S01E02.mp4", "rangeenraat", 1, None, 2, None),
 ("[Rangeen] Tohfa E02.mp4", "tohfa", None, None, 2, "Rangeen"),
 ("Ullu Dunali 1x02.mp4", "dunali", 1, None, 2, "Ullu"),
 ("Aamras.mp4", "amras", None, None, None, None),
]
class T(unittest.TestCase):
    def test_names(self):
        for path, k, s, p, e, plat in CASES:
            with self.subTest(path):
                r = parse(path, P)
                self.assertEqual((key(r["title"]), r["season"], r["part"], r["episode"], r["platform"]), (key(k) if k.isascii() else k, s, p, e, plat))
    def test_spelling(self):
        for a, b in (("Kaali Raat", "Kali Rat"), ("Dunaali", "dunali"), ("Bidaai", "Bidai")):
            self.assertEqual(key(a), key(b))
    def test_gaps(self):
        self.assertEqual(gaps([(1, None, e) for e in (1, 2, 5)]), ["S01 E03", "S01 E04"])
        self.assertEqual(gaps([(1, 1, 1), (1, 1, 2), (1, 2, 3), (1, 2, 4)]), [])
        self.assertEqual(gaps([(1, 1, 1), (1, 1, 2), (1, 2, 1), (1, 2, 3)]), ["S01 Part 2 E02"])
        self.assertEqual(gaps([(1, None, 1), (1, None, 2)], {"1": 4}), ["S01 E03", "S01 E04"])
        self.assertEqual(gaps([(1, 1, 1), (1, 2, 1)], {"1": 4}), [])
unittest.main()
