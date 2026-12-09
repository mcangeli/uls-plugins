import unittest
import tempfile
from pathlib import Path
from disney_wait_times import discover_catalog, PARKS, load_cache, save_cache, BASE_CATALOG
from disney_wait_times import DisneyWaitTimesScreen, parse_live

class DisneyWaitTests(unittest.TestCase):
    def test_filters_and_sorts(self):
        payload = {"liveData": [
            {"entityType":"ATTRACTION","status":"OPERATING","name":"B","queue":{"STANDBY":{"waitTime":40}}},
            {"entityType":"ATTRACTION","status":"OPERATING","name":"A","queue":{"STANDBY":{"waitTime":10}}},
            {"entityType":"ATTRACTION","status":"DOWN","name":"C","queue":{"STANDBY":{"waitTime":2}}},
            {"entityType":"ATTRACTION","status":"OPERATING","name":"D","queue":{"PAID_RETURN_TIME":{"waitTime":3}}}
        ]}
        self.assertEqual(parse_live(payload), [("A",10),("B",40)])
        self.assertEqual(parse_live(payload,20), [("A",10)])

    def test_discovery_and_legacy_selection(self):
        extra = "0d8ea921-37b1-4a9a-b8ef-5b45afea847b"
        catalog = discover_catalog({"destinations":[{"name":"Alton Towers Resort","parks":[{"id":extra,"name":"Alton Towers"}]}]})
        self.assertIn(extra,catalog)
        self.assertEqual(catalog["Magic Kingdom"]["id"],PARKS["Magic Kingdom"])
        screen = DisneyWaitTimesScreen()
        screen.configure({"park":"EPCOT"})
        self.assertEqual(screen.selected,["EPCOT"])
        screen.configure({"park":"EPCOT,"+extra+",EPCOT"})
        self.assertEqual(screen.selected,["EPCOT",extra])

    def test_background_failure_isolation_and_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            now=[100]
            calls=[]
            def fetch(identifier):
                calls.append(identifier)
                if identifier == PARKS["EPCOT"] or now[0]>100:
                    raise OSError("offline")
                return {"liveData":[{"entityType":"ATTRACTION","status":"OPERATING","name":"TEST RIDE","queue":{"STANDBY":{"waitTime":20}}}]}
            screen=DisneyWaitTimesScreen(clock=lambda:now[0],fetch=fetch,discover=lambda:{"destinations":[]})
            screen.configure({"park":"Magic Kingdom,EPCOT"})
            path=Path(tmp)/"cache.json"
            screen.configure_runtime({"cache_path":str(path),"appearance":"one"})
            screen.refresh()
            self.assertEqual(len(calls),2)
            snapshot=load_cache(path)
            self.assertEqual(snapshot["parks"]["Magic Kingdom"]["rows"],[["TEST RIDE",20]])
            self.assertTrue(snapshot["parks"]["EPCOT"]["error"])
            now[0]+=301
            screen.refresh()
            self.assertEqual(load_cache(path)["parks"]["Magic Kingdom"]["rows"],[["TEST RIDE",20]])
            screen.render()
            self.assertEqual(len(calls),4)

    def test_fair_rotation_across_fresh_workers_and_static_wait_pixels(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"cache.json"
            save_cache(path,{"catalog":BASE_CATALOG,"parks":{
                "Magic Kingdom":{"fetched":100,"rows":[["SEVEN DWARFS MINE TRAIN",45],["SECOND RIDE",50]]},
                "EPCOT":{"fetched":100,"rows":[["TEST RIDE",20]]}}})
            def frame(turn,elapsed):
                screen=DisneyWaitTimesScreen(clock=lambda:100,fetch=lambda _:self.fail("render fetched"))
                screen.configure({"park":"Magic Kingdom,EPCOT"})
                screen.configure_runtime({"cache_path":str(path),"appearance":turn,"elapsed":elapsed})
                return screen.render()
            first=frame("one",0)
            later=frame("one",5)
            self.assertEqual((first.width,first.height),(64,32))
            self.assertNotEqual(first.pixels[:9],later.pixels[:9])
            self.assertEqual(first.pixels[24:],later.pixels[24:])
            self.assertNotEqual(first.pixels[12:19],later.pixels[12:19])
            frame("two",0)
            self.assertEqual(load_cache(path.with_suffix(".rotation.json"))["index"],1)
            frame("three",0)
            self.assertEqual(load_cache(path.with_suffix(".rotation.json"))["ride"],["SECOND RIDE",50])

    def test_park_header_full_name_and_short_name_static(self):
        from disney_wait_times import GOLD, marquee
        from universal_led.display import Framebuffer
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"cache.json"
            for park, full in [("Hollywood Studios", "HOLLYWOOD STUDIOS"), ("EPCOT", "EPCOT")]:
                save_cache(path, {"catalog": BASE_CATALOG, "parks": {
                    park: {"fetched":100,"rows":[["TEST RIDE",20]]}}})
                screen = DisneyWaitTimesScreen(clock=lambda:100)
                screen.configure({"park":park})
                screen.configure_runtime({"cache_path":str(path),"appearance":"test","elapsed":0})
                first = screen.render()
                screen.elapsed = 11.7
                last = screen.render()
                expected = Framebuffer(64,32)
                marquee(expected, full, 1, 11.7, 12, GOLD)
                self.assertEqual(last.pixels[:9],expected.pixels[:9])
                self.assertEqual(first.pixels[24:],last.pixels[24:])
                if park == "EPCOT":
                    self.assertEqual(first.pixels[:9],last.pixels[:9])
                else:
                    self.assertNotEqual(first.pixels[:9],last.pixels[:9])

if __name__=="__main__":
    unittest.main()
