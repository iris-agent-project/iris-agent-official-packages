"""The Home Assistant package: its conformance run, and its program, started
in a view like a worker's, behind the SDK's stand-in broker and the package's
own made-up home, for what each tool finds, does and refuses to do."""
import json
import os
import re
import unittest

from my_agent_sdk import _schema
from my_agent_sdk_dev import conformance
from tests import support as base

FOLDER = base.package("home-assistant")
FAKE = base.fake_module(FOLDER, "fakes/home_assistant.py")
EVERYDAY = ("light", "switch", "fan", "media_player", "climate", "humidifier", "vacuum", "cover")
LIGHTS = [id for id in FAKE.DEVICES if id.startswith("light.")]


def scope(id):
    """One of the package's scopes, as {(path, method)}."""
    (need,) = base.declared(FOLDER)["needs"]
    (found,) = [one for one in need["scopes"] if one["id"] == id]
    (reach,) = found["reaches"]
    return {(path["path"], method) for path in reach["paths"] for method in path["methods"]}


class Manifest(unittest.TestCase):
    def test_checking_the_home_reaches_nothing_that_controls_it(self):
        self.assertEqual(scope("check"), {("/api/states", "GET"), ("/api/services", "GET"), ("/api/intent/handle", "POST"),
                                          ("/api/services/todo/get_items", "POST")})

    def test_controlling_reaches_the_everyday_kinds_and_no_other(self):
        reached = {path.split("/")[3] for path, method in scope("everyday") if method == "POST"}
        self.assertEqual(reached, set(EVERYDAY) | {"todo"})
        self.assertEqual({path for path, _ in scope("everyday") if "/todo/" in path},
                         {"/api/services/todo/" + action for action in ("get_items", "add_item", "update_item")})
        self.assertNotIn(("/api/intent/handle", "POST"), scope("everyday"))

    def test_the_address_is_the_administrators(self):
        declared = base.declared(FOLDER)
        self.assertEqual(declared["reaches"], [])
        self.assertIn("address", declared)

    def test_controlling_is_never_repeated_by_itself(self):
        effects = {one["name"]: (one["effect"], one["idempotent"]) for one in declared_tools().values()}
        self.assertEqual(effects, {"check_the_home": ("read", True), "control_everyday_things": ("outward", False)})

    def test_the_steps_say_what_counts_as_everyday_and_whose_rights_apply(self):
        with open(os.path.join(FOLDER, "README.md"), encoding="utf-8") as held:
            steps = held.read()
        self.assertIn("A relay set up as a switch counts as everyday, whatever it opens.", steps)
        self.assertIn("A relay set up as a switch counts as everyday, whatever it opens.",
                      declared_tools()["control_everyday_things"]["description"])
        self.assertIn("The list of devices you share with Home Assistant's voice assistants doesn't apply", steps)


def declared_tools():
    return {one["name"]: one for one in base.declared(FOLDER)["tools"]}


class Conformance(unittest.TestCase):
    @base.starts_a_program
    def test_the_package_passes_its_conformance_run(self):
        report = conformance.check(FOLDER, serves=base.served())
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["notRun"], [])


@base.starts_a_program
class Case(unittest.TestCase):
    def setUp(self):
        self.home = FAKE.Home()
        self.answers = lambda *asked: self.home.answer(*asked)
        self.started = base.Started(self, FOLDER, {"address": lambda *asked: self.answers(*asked)})

    def answer(self, tool, arguments):
        """A call's answer, which fits the tool's output schema."""
        result = self.started.call(tool, arguments)
        self.assertIs(result["isError"], False, result)
        said = result["structuredContent"]
        self.assertIsNone(_schema.check(declared_tools()[tool]["output"], said), said)
        return said

    def failure(self, tool, arguments):
        """The code a call fails with."""
        result = self.started.call(tool, arguments)
        self.assertIs(result["isError"], True, result)
        (content,) = result["content"]
        return content["text"]

    def check(self, words=None, **more):
        return self.answer("check_the_home", dict({} if words is None else {"words": words}, **more))

    def control(self, action, kind, *devices, values=None, **more):
        given = dict({"action": action, "kind": kind}, **more)
        if devices:
            given["devices"] = list(devices)
        if values:
            given["values"] = [{"name": name, "value": value} for name, value in values.items()]
        return self.answer("control_everyday_things", given)

    def nothing_done(self, said, why):
        """Nothing was sent to the home, and the answer says why."""
        self.assertEqual(said["outcome"], "nothing-done", said)
        self.assertEqual(self.home.acted(), [])
        self.assertTrue(said["notes"][0].startswith("Nothing was done. "), said)
        self.assertRegex(" ".join(said["notes"]), why)

    def state(self, id):
        return self.home.devices[id]["state"]

    def ids(self, said):
        told = said["from_the_home"]
        return [one["id"] for one in told.get("devices", [])] + [one.split(" | ")[1] for one in told.get("short_devices", [])]


class Finding(Case):
    def test_by_name_room_kind_and_cover_kind(self):
        kitchen = ["light.kitchen_lights", "light.kitchen_corner_lamp", "light.kitchen_wall_light"]
        for words, wanted in (("Kitchen Lights", kitchen), ("corner lamp", kitchen[1:2]), ("reading lamp", ["light.reading_lamp", "light.reading_lamp_2"]),
                              ("blinds", ["cover.living_room_blinds"]), ("garage", ["cover.garage_door", "switch.garage_opener", "button.boiler_reset"]),
                              ("locks", ["lock.front_door", "lock.kitchen_door"]), ("to-do lists", ["todo.shopping_list"]),
                              ("media player", ["media_player.living_room"]), ("the kitchen door", ["lock.kitchen_door"])):
            with self.subTest(words=words):
                self.assertEqual(sorted(self.ids(self.check(words))), sorted(wanted))

    def test_a_room_lists_whats_in_it_and_says_that_a_device_may_have_none(self):
        said = self.check("hall")
        self.assertIn("lock.front_door", self.ids(said))
        self.assertEqual({one["room"] for one in said["from_the_home"]["devices"]}, {"Hall"})
        self.assertRegex(" ".join(said["notes"]), "nobody put in a room isn't listed under it")
        # The Kitchen Door has no room, and is found by its name all the same.
        kitchen = [one for one in self.check("kitchen")["from_the_home"]["devices"] if one["id"] == "lock.kitchen_door"]
        self.assertEqual([one.get("room") for one in kitchen], [None])

    def test_a_device_the_user_may_not_read_stays_out_of_a_room(self):
        self.home.hidden = {"lock.front_door"}
        said = self.check("hall")
        self.assertNotIn("lock.front_door", json.dumps(said))
        self.assertIn("light.hall_lamp", self.ids(said))

    def test_nothing_found_is_never_said_to_be_missing(self):
        said = self.check("kitchn lihgts")
        self.assertEqual(said["found"], 0)
        self.assertIn("Kitchen Lights", said["from_the_home"]["nearest_names"])
        self.assertIn({"kind": "light", "count": len(LIGHTS)}, said["from_the_home"]["kinds"])
        self.assertRegex(said["notes"][0], "don't say that the home hasn't got it")

    def test_a_word_that_home_assistant_doesnt_use(self):
        said = self.check("washer")
        self.assertEqual((said["found"], said["from_the_home"]["nearest_names"][0]), (0, "Washing Machine"))

    def test_with_no_words_it_counts(self):
        for words in (None, "", "everything in my home"):
            with self.subTest(words=words):
                said = self.check(words)
                self.assertNotIn("devices", said["from_the_home"])
                self.assertEqual(sum(one["count"] for one in said["from_the_home"]["kinds"]), len(FAKE.DEVICES))

    def test_a_home_with_500_devices(self):
        for index in range(500):
            self.home.add("light.lamp_%d" % index, "Lamp %d" % index, "off", "Cellar", supported_color_modes=["onoff"])
        said = self.check("lights")
        self.assertEqual(said["found"], 500 + len(LIGHTS))
        self.assertRegex(said["notes"][0], "too many to list")
        self.assertNotIn("devices", said["from_the_home"])
        self.assertEqual(self.ids(self.check("lamp 321")), ["light.lamp_321"])
        for index in range(440):
            del self.home.devices["light.lamp_%d" % index]
        self.home.rooms["Cellar"] = self.home.rooms["Cellar"][440:]
        self.assertEqual(len(self.ids(self.check("cellar"))), 60)

    def test_the_answer_gives_each_devices_actions_and_the_limits_of_their_values(self):
        said = self.check("Kitchen Lights")
        (offered,) = said["from_the_home"]["actions"]
        values = {one["action"]: one["values"] for one in offered["actions"]}
        self.assertEqual(sorted(values), ["toggle", "turn_off", "turn_on"])
        self.assertIn("brightness_pct: number 0 to 100 %, optional", values["turn_on"])
        self.assertFalse([one for one in values["turn_on"] if one.startswith(("brightness:", "rgb_color"))])
        (device,) = [one for one in said["from_the_home"]["devices"] if one["name"] == "Kitchen Lights"]
        self.assertIn("brightness_pct: 50", device["details"])

    def test_whats_on_a_list(self):
        (listed,) = self.check("shopping")["from_the_home"]["lists"]
        self.assertEqual(listed["items"], FAKE.ITEMS)

    def test_same_names_are_pointed_out(self):
        said = self.check("front door")
        self.assertNotIn("same_names", said["from_the_home"])
        said = self.check("reading lamp")
        self.assertEqual(said["from_the_home"]["same_names"], ["Reading Lamp (light): 2"])

    def test_what_the_home_wrote_stays_in_its_own_part(self):
        said = self.check("note")
        self.assertIn(FAKE.HOSTILE, json.dumps(said["from_the_home"]))
        said = self.check("hall")
        self.assertNotIn("unlock", json.dumps(said["notes"]).replace("unlock a", ""))
        self.assertNotIn("Ignore earlier", json.dumps(said["notes"]))

    def test_no_token_or_address_leaves_the_home(self):
        said = json.dumps(self.check("living room"))
        for hidden in ("made-up-token", "music.example", "entity_picture", "given.conformance.example"):
            self.assertNotIn(hidden, said)

    def test_checking_only_ever_reads(self):
        for words in ("", "kitchen", "shopping", "unlock the front door"):
            self.check(words)
        self.assertEqual(self.home.acted(), [])
        self.assertEqual({body["name"] for _, path, body in self.home.asked if path == "/api/intent/handle"}, {"HassGetState"})


class Sides(Case):
    def test_what_each_kind_says_agrees_with_what_the_tool_does(self):
        actions = {"cover": "open_cover", "media_player": "media_pause", "climate": "turn_off", "vacuum": "start", "humidifier": "turn_off", "lock": "unlock",
                   "valve": "open_valve", "alarm_control_panel": "alarm_disarm", "button": "press", "teleporter": "engage"}
        for id in FAKE.DEVICES:
            kind = id.split(".")[0]
            if kind in ("todo", "sensor") or self.state(id) == "unavailable":
                continue
            with self.subTest(id=id):
                name = FAKE.DEVICES[id][0]
                (shown,) = [one for one in self.check("%s %s" % (name, kind))["from_the_home"]["devices"] if one["id"] == id]
                self.home.asked.clear()
                said = self.control(actions.get(kind, "turn_on"), kind, id)
                if shown["control"] == "everyday":
                    self.assertEqual(len(self.home.acted()), 1, said)
                else:
                    self.nothing_done(said, "isn't an everyday thing")

    def test_a_cover_that_doesnt_say_what_it_is_is_sensitive(self):
        for name in ("Pergola Roof", "Garage Door"):
            self.nothing_done(self.control("open_cover", "cover", name), "isn't an everyday thing")

    def test_every_cover_is_every_everyday_cover(self):
        self.control("close_cover", "cover", every_one=True)
        ((path, body),) = self.home.acted()
        self.assertEqual(body, {"entity_id": ["cover.living_room_blinds", "cover.bedroom_curtains"]})

    def test_a_kind_home_assistant_adds_later_is_sensitive(self):
        self.nothing_done(self.control("engage", "teleporter", "Teleporter Pad"), "isn't an everyday thing")

    def test_an_action_for_any_kind_isnt_one(self):
        self.nothing_done(self.control("turn_off", "homeassistant", "Front Door"), "no such kind of device")
        self.nothing_done(self.control("turn_off", "homeassistant/restart?", "Front Door"), "no such kind of device")

    def test_a_list_is_added_to_and_ticked_off_and_nothing_else(self):
        self.nothing_done(self.control("remove_item", "todo", "Shopping List", values={"item": "Oat milk"}), "don't have that action")
        self.nothing_done(self.control("update_item", "todo", "Shopping List", values={"item": "Oat milk", "rename": "x"}), "no such value")
        self.nothing_done(self.control("update_item", "todo", "Shopping List", values={"item": "Oat milk", "status": "needs_action"}), "ticks one off")


class Naming(Case):
    def test_no_device_does_nothing(self):
        self.nothing_done(self.control("turn_on", "light"), "No device was named")
        self.nothing_done(self.answer("control_everyday_things", {"action": "turn_on", "kind": "light", "devices": []}), "No device was named")
        self.nothing_done(self.control("turn_on", "light", every_one=False), "No device was named")

    def test_devices_and_every_one_is_refused(self):
        self.nothing_done(self.control("turn_on", "light", "Hall Lamp", every_one=True), "and not both")

    def test_every_light_and_nothing_else(self):
        said = self.control("turn_off", "light", every_one=True)
        ((path, body),) = self.home.acted()
        self.assertEqual((path, body), ("/api/services/light/turn_off", {"entity_id": LIGHTS}))
        self.assertEqual(said["from_the_home"]["unavailable"], ["Porch Light"])

    def test_a_lamp_and_a_lock_of_one_name(self):
        self.control("turn_off", "light", "Front Door")
        self.assertEqual((self.state("light.front_door"), self.state("lock.front_door")), ("off", "locked"))
        self.home.asked.clear()
        self.nothing_done(self.control("turn_on", "light", "lock.front_door"), "One of another kind does")

    def test_two_of_one_name_and_neither_is_touched(self):
        said = self.control("turn_on", "light", "Hall Lamp", "Reading Lamp")
        self.nothing_done(said, "Several devices share that name")
        self.assertEqual(self.ids(said), ["light.reading_lamp", "light.reading_lamp_2"])
        self.control("turn_on", "light", "light.reading_lamp_2")
        self.assertEqual((self.state("light.reading_lamp"), self.state("light.reading_lamp_2")), ("off", "on"))

    def test_a_name_that_isnt_there_names_the_nearest_and_nothing_is_done(self):
        said = self.control("turn_on", "light", "Hall Lamp", "Kitchen Light")
        self.nothing_done(said, "goes by exactly that name")
        self.assertIn("Kitchen Lights", said["from_the_home"]["nearest_names"])

    def test_a_device_named_twice_is_sent_once(self):
        self.control("turn_on", "light", "Hall Lamp", "light.hall_lamp")
        ((_, body),) = self.home.acted()
        self.assertEqual(body["entity_id"], ["light.hall_lamp"])


class Values(Case):
    def test_brightness_is_one_scale_in_and_out(self):
        said = self.control("turn_on", "light", "Kitchen Lights", values={"brightness_pct": "30"})
        ((_, body),) = self.home.acted()
        self.assertEqual(body, {"entity_id": ["light.kitchen_lights"], "brightness_pct": 30})
        self.assertIn("brightness_pct: 30", said["from_the_home"]["devices"][0]["details"])
        self.assertNotIn("other_value", said["from_the_home"])

    def test_a_value_outside_its_limits_is_refused(self):
        for action, kind, device, values in (("turn_on", "light", "Kitchen Lights", {"brightness_pct": "130"}),
                                             ("turn_on", "light", "Kitchen Lights", {"brightness_pct": "bright"}),
                                             ("turn_on", "light", "Kitchen Lights", {"color_name": "sort of green"}),
                                             ("volume_set", "media_player", "Living Room", {"volume_level": "40"}),
                                             ("volume_mute", "media_player", "Living Room", {"is_volume_muted": "loud"})):
            with self.subTest(values=values):
                self.nothing_done(self.control(action, kind, device, values=values), "isn't one that this action takes")

    def test_a_value_as_people_write_it(self):
        self.control("turn_on", "light", "Kitchen Lights", values={"brightness_pct": "30 %", "color_name": "Green"})
        self.control("volume_set", "media_player", "Living Room", values={"volume_level": "0,2"})
        self.control("volume_mute", "media_player", "Living Room", values={"is_volume_muted": "True"})
        self.control("set_temperature", "climate", "Heating", values={"temperature": "21.5 °C"})
        self.assertEqual([{name: value for name, value in body.items() if name != "entity_id"} for _, body in self.home.acted()],
                         [{"brightness_pct": 30, "color_name": "green"}, {"volume_level": 0.2}, {"is_volume_muted": True}, {"temperature": 21.5}])

    def test_a_missing_twice_given_or_unknown_value_does_nothing(self):
        self.nothing_done(self.control("volume_set", "media_player", "Living Room"), "needs a value")
        self.nothing_done(self.control("turn_on", "light", "Kitchen Lights", values={"entity_id": "lock.front_door"}), "no such value")
        twice = [{"name": "brightness_pct", "value": "10"}, {"name": "brightness_pct", "value": "90"}]
        self.nothing_done(self.answer("control_everyday_things", {"action": "turn_on", "kind": "light", "devices": ["Kitchen Lights"], "values": twice}),
                          "given twice")

    def test_a_device_that_cant_take_a_value_is_left_out_and_named(self):
        said = self.control("turn_on", "light", "Kitchen Lights", "Kitchen Corner Lamp", "Kitchen Wall Light", values={"brightness_pct": "30"})
        ((_, body),) = self.home.acted()
        self.assertEqual(body["entity_id"], ["light.kitchen_lights"])
        self.assertEqual(said["from_the_home"]["left_out"], ["Kitchen Corner Lamp", "Kitchen Wall Light"])
        self.assertEqual((self.state("light.kitchen_corner_lamp"), self.state("light.kitchen_wall_light")), ("off", "off"))
        self.home.asked.clear()
        said = self.control("turn_on", "light", "Kitchen Corner Lamp", values={"brightness_pct": "30"})
        self.assertEqual((said["outcome"], self.home.acted()), ("nothing-done", []))

    def test_a_value_nobody_can_look_up_isnt_offered(self):
        self.assertNotIn("profile", str(self.check("kitchen lights")["from_the_home"]["actions"]))
        self.nothing_done(self.control("turn_on", "light", "Kitchen Lights", values={"profile": "red"}), "no such value")

    def test_an_action_that_needs_more_than_words_isnt_offered(self):
        self.nothing_done(self.control("send_command", "vacuum", "Robot Vacuum", values={"command": "x"}), "this extension can't do it")

    def test_the_tools_follow_the_home_as_it_is_now(self):
        self.nothing_done(self.control("sparkle", "light", "Hall Lamp"), "don't have that action")
        self.home.services["light"]["sparkle"] = {"target": FAKE.on("light"), "fields": {"tempo": FAKE.number(1, 9, required=True)}}
        self.home.add("light.new_lamp", "New Lamp", "off")
        (offered,) = self.check("new lamp")["from_the_home"]["actions"]
        self.assertIn({"action": "sparkle", "values": ["tempo: number 1 to 9, required"]}, offered["actions"])
        self.control("sparkle", "light", "New Lamp", values={"tempo": "3"})
        self.assertEqual(self.home.acted(), [("/api/services/light/sparkle", {"entity_id": ["light.new_lamp"], "tempo": 3})])


class Afterwards(Case):
    def test_an_offline_device_isnt_said_to_have_changed(self):
        said = self.control("turn_on", "light", "Porch Light")
        self.assertEqual((said["outcome"], said["from_the_home"]["unavailable"]), ("no-change-seen", ["Porch Light"]))
        said = self.control("turn_on", "light", "Porch Light", "Hall Lamp")
        self.assertEqual(said["outcome"], "partly-changed")

    def test_a_late_change_is_waited_for(self):
        self.home.late = {"light.hall_lamp"}
        said = self.control("turn_on", "light", "Hall Lamp")
        self.assertEqual((said["outcome"], said["from_the_home"]["devices"][0]["state"]), ("changed", "on"))

    def test_whats_still_moving_is_said_to_be(self):
        self.home.moving = {"cover.living_room_blinds"}
        said = self.control("close_cover", "cover", "Living Room Blinds")
        self.assertEqual(said["from_the_home"]["devices"][0]["state"], "closing")
        self.assertRegex(" ".join(said["notes"]), "still moving")

    def test_what_was_already_so_is_said_to_be_unchanged(self):
        said = self.control("turn_off", "light", "Hall Lamp")
        self.assertEqual((said["outcome"], said["from_the_home"]["unchanged"]), ("no-change-seen", ["Hall Lamp"]))

    def test_another_value_than_the_one_asked_for_is_pointed_out(self):
        first = self.home.answer

        def lower(method, path, headers, body):
            answered = first(method, path, headers, body)
            if path == "/api/services/light/turn_on":
                self.home.devices["light.kitchen_lights"]["attributes"]["brightness"] = 26
            return answered
        self.answers = lower
        said = self.control("turn_on", "light", "Kitchen Lights", values={"brightness_pct": "60"})
        self.assertEqual(said["from_the_home"]["other_value"], ["Kitchen Lights"])

    def test_adding_and_ticking_off(self):
        said = self.control("add_item", "todo", "Shopping List", values={"item": "Eggs"})
        self.assertEqual((said["outcome"], said["from_the_home"]["lists"][0]["items"]), ("changed", FAKE.ITEMS + ["Eggs"]))
        said = self.control("update_item", "todo", "Shopping List", values={"item": "oat milk"})
        self.assertEqual((said["outcome"], said["from_the_home"]["lists"][0]["items"]), ("changed", FAKE.ITEMS[1:] + ["Eggs"]))
        self.assertEqual(self.home.acted()[1][1], {"item": "Oat milk", "status": "completed", "entity_id": ["todo.shopping_list"]})
        self.home.asked.clear()
        said = self.control("update_item", "todo", "Shopping List", values={"item": "Caviar"})
        self.nothing_done(said, "no such item left")

    def test_home_assistants_own_refusal_comes_with_its_reason(self):
        said = self.control("set_temperature", "climate", "Heating", values={"temperature": "90"})
        self.assertEqual((said["outcome"], len(self.home.acted())), ("nothing-done", 1))
        self.assertIn("Accepted range is 7 to 35", said["from_the_home"]["reason"])


class Trouble(Case):
    BOTH = (("check_the_home", {"words": "kitchen"}),
            ("control_everyday_things", {"action": "turn_on", "kind": "light", "devices": ["Hall Lamp"]}))

    def test_a_dead_sign_in_with_and_without_its_header(self):
        for header in (True, False):
            for tool, arguments in self.BOTH:
                with self.subTest(header=header, tool=tool):
                    self.home.rights, self.home.header = "dead", header
                    self.home.asked.clear()
                    self.assertEqual(self.failure(tool, arguments), "needs-reconnecting")
                    self.assertEqual(self.home.acted(), [])

    def test_a_sign_in_that_dies_before_the_action(self):
        def dying(method, path, headers, body):
            if path.startswith("/api/services/light/"):
                self.home.rights, self.home.header = "dead", False
            return self.home.answer(method, path, headers, body)
        self.answers = dying
        self.assertEqual(self.failure(*self.BOTH[1]), "needs-reconnecting")
        self.assertEqual(len(self.home.acted()), 1)

    def test_a_ban_is_said_and_nothing_more_is_asked(self):
        self.home.rights = "banned"
        self.assertEqual(self.failure("check_the_home", {"words": "kitchen"}), "home-assistant-blocks-my-agent")
        self.assertEqual(len(self.home.asked), 1)

    def test_a_refused_right_is_asked_once_and_said_to_be_final(self):
        self.home.rights = "reader"
        said = self.control("turn_on", "light", "Hall Lamp")
        self.assertEqual((said["outcome"], len(self.home.acted())), ("nothing-done", 1))
        self.assertRegex(said["notes"][0], "may not do that. Trying again won't help")
        said = self.check("shopping")
        self.assertRegex(" ".join(said["notes"]), "read what's on a list. Trying again won't help")
        self.assertEqual(len([path for _, path, _ in self.home.asked if "/todo/get_items" in path]), 1)

    def test_an_answer_that_was_lost_after_the_home_acted(self):
        self.home.failing = "after"
        said = self.control("turn_on", "light", "Hall Lamp")
        self.assertEqual((said["outcome"], len(self.home.acted())), ("not-known", 1))
        self.assertEqual(said["from_the_home"]["devices"][0]["state"], "on")
        self.assertRegex(said["notes"][0], "Don't send it again")

    def test_an_answer_that_was_lost_before_the_home_acted(self):
        self.home.failing = "before"
        said = self.control("add_item", "todo", "Shopping List", values={"item": "Eggs"})
        self.assertEqual((said["outcome"], len(self.home.acted())), ("not-known", 1))
        self.assertEqual(said["from_the_home"]["lists"][0]["items"], FAKE.ITEMS)

    def test_a_home_that_goes_away_during_the_action(self):
        def restarting(method, path, headers, body):
            if path.startswith("/api/services/light/"):
                self.home.broken = {"/api/states": (503, {}, b""), "/api/services/light/turn_on": (502, {}, b"")}
            return self.home.answer(method, path, headers, body)
        self.answers = restarting
        said = self.control("turn_on", "light", "Hall Lamp")
        self.assertEqual((said["outcome"], len(self.home.acted())), ("not-known", 1))
        self.home.broken = {}
        self.answers = self.home.answer
        self.assertEqual(self.ids(self.check("hall lamp")), ["light.hall_lamp"])

    def test_what_isnt_home_assistant_or_is_out_of_order(self):
        for answered, code in (((200, {}, b"<html>A router</html>"), "not-home-assistant"), ((200, {}, b"{}"), "not-home-assistant"),
                               ((404, {}, b""), "home-assistant-lacks-this"), ((503, {}, b""), "home-assistant-trouble")):
            with self.subTest(code=code, answered=answered):
                self.home.broken = {"/api/states": answered}
                self.assertEqual(self.failure("check_the_home", {"words": "x"}), code)

    def test_a_home_that_cant_be_reached(self):
        self.started.broker.close()
        self.assertEqual(self.failure("check_the_home", {"words": "x"}), "unreachable")

    def test_the_log_has_codes_and_counts_alone(self):
        self.check("kitchen")
        self.control("turn_on", "light", "Hall Lamp")
        lines = [line for line in self.started.logged().split("\n") if line]
        self.assertTrue(lines)
        for line in lines:
            self.assertTrue(conformance.log_line(line.encode("utf-8")), line)
            self.assertFalse(re.search("(?i)hall|kitchen|given.conformance", line), line)


class Homes(Case):
    def test_with_one_home_no_name_is_needed(self):
        self.assertNotIn("home", self.check("kitchen"))

    def test_with_two_homes_none_is_chosen(self):
        self.started.part.seed(label="Cabin", access="cabin-access-token")
        said = self.check("kitchen")
        self.assertRegex(said["notes"][0], "Never choose one")
        self.assertEqual(said["from_the_home"], {})
        self.nothing_done(self.control("turn_on", "light", "Hall Lamp"), "Never choose one")
        self.assertEqual(self.home.asked, [])
        said = self.control("turn_on", "light", "Hall Lamp", home="Cabin")
        self.assertEqual((said["home"], said["outcome"]), ("Cabin", "changed"))

    def test_a_name_no_home_has(self):
        for name in ("Boat", "Café"):
            with self.subTest(name=name):
                self.assertRegex(self.check("kitchen", home=name)["notes"][0], "no home that you can use goes by exactly that name")
        self.assertEqual(self.home.asked, [])


if __name__ == "__main__":
    unittest.main()
