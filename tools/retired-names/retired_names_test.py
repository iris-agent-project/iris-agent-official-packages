"""The rename map's schema, its rule and its break-its, in temporary Git repositories.

prepare-the-rebrand's Verify lines: 1.1 (a break-it entry without a state
fails the schema check), 1.2 (the system-in-code entries and exceptions),
2.1's break-its (a done name planted in code, in a path, on a screen and
in an archived change, in every repository's layout; AskedByMyAgent, units.SystemDir and
SystemCallFilter), 2.2 (a sync into a scratch folder writes the files and
the FROM line; a glossary row the map lacks fails, naming it) and 4.1 (each
general private-details kind is counted, and fails with the switch on,
naming the path and line but never the matched text). rename-to-my-agent's
1.3: a break-it for each exception of its start line.
"""
from __future__ import annotations

import contextlib
import copy
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import retired_names as rn  # noqa: E402

REAL = rn.load(rn.MAP)
GLOSSARY = HERE.parents[1] / "docs" / "glossary.md"


def entry(data: dict, old: str, new: str | None = None) -> dict:
    found = [e for e in data["entries"] if e["old"] == old and (new is None or e["new"] == new)]
    assert len(found) == 1, (old, new, found)
    return found[0]


def done(data: dict, *keys) -> dict:
    """A copy of the map with these entries, (old, new) or old, flipped to done."""
    data = copy.deepcopy(data)
    for key in keys:
        old, new = key if isinstance(key, tuple) else (key, None)
        entry(data, old, new)["state"] = "done"
    return data


class Repository:
    """A temporary Git repository with core's layout in the map."""

    def __init__(self, test: unittest.TestCase):
        self.directory = tempfile.TemporaryDirectory(prefix="retired names ")
        test.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.git("init", "-q")

    def git(self, *arguments: str) -> str:
        return subprocess.run(["git", "-C", str(self.root), *arguments], check=True, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, text=True,
                              env=dict(os.environ, GIT_AUTHOR_NAME="Test", GIT_AUTHOR_EMAIL="test@example.com",
                                       GIT_COMMITTER_NAME="Test", GIT_COMMITTER_EMAIL="test@example.com")).stdout

    def write(self, name: str, text: str) -> None:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def check(self, data: dict, *arguments: str) -> tuple[int, str]:
        path = self.root.parent / (self.root.name + "-map.json")
        path.write_text(json.dumps(data), encoding="utf-8")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = rn.main(["check", "--root", str(self.root), "--map", str(path), *arguments])
        path.unlink()
        return code, out.getvalue()


class TheMapsSchema(unittest.TestCase):
    def test_the_map_passes_its_schema(self):
        self.assertEqual([], rn.schema_problems(REAL))
        self.assertEqual([], rn.private_schema_problems(rn.load(rn.PRIVATE)))

    def test_every_entry_is_planned_but_those_the_rename_has_done(self):
        done_now = {(e["old"], e["new"]) for e in REAL["entries"] if e["state"] == "done"}
        # By the map's position. Rename-to-my-agent groups 4 and 5 (23, 29, 50,
        # 59), task 6.6 (31 entries), task 9.1 and task 10.5: every entry but
        # the held Steward (49) and the move's six.
        self.assertEqual({
            ('Iris', 'My Agent'),  # 1
            ('Your Iris', 'the system'),  # 2
            ('this Iris', 'the system'),  # 3
            ('knowledge vault', 'knowledge base'),  # 4
            ('vault', 'knowledge base'),  # 5
            ('On its own', 'Always allowed'),  # 6
            ('Asks you first', 'Asks you each time'),  # 7
            ('Use for this task', 'Allow once'),  # 8
            ('Keep for future tasks', 'Always allow'),  # 9
            ('Ask me first', 'Asks you each time'),  # 10
            ('principal', 'who owns this'),  # 11
            ('Connect [agent]', 'Add a model key'),  # 12
            ('sign-in', 'your sign-in at [site]'),  # 13
            ('holds', 'has'),  # 14
            ('add-on', 'extension'),  # 15
            ('kind', 'type'),  # 16
            ('work kind', 'work type'),  # 17
            ('part', 'component'),  # 18
            ('add-on broker', 'egress proxy'),  # 19
            ('start gate', 'start permit'),  # 20
            ('proof lease', 'admission lease'),  # 21
            ('ProofTicket', 'admission lease'),  # 22
            ('Lease', 'admission lease'),  # 23
            ('stage', 'probe mode'),  # 24
            ('listener', 'web server'),  # 25
            ('lay-down', 'provision'),  # 26
            ('work line', 'work event'),  # 27
            ('view', 'sandbox'),  # 28
            ('carrier', 'mcp-bridge'),  # 29
            ('declaration', 'manifest'),  # 30
            ('persona', 'theme'),  # 31
            ('skin', 'theme'),  # 32
            ('persona', 'Look'),  # 33
            ('skin', 'Look'),  # 34
            ('verdict', 'result'),  # 35
            ('fingerprint', 'digest'),  # 36
            ('app key', 'application credentials'),  # 37
            ('Iris Agent MCP', 'Agent MCP'),  # 38
            ('agent-mcp', 'Agent MCP'),  # 39
            ('the gateway', 'Agent MCP'),  # 40
            ("the add-on's connection to the system", 'the extension API'),  # 41
            ('addon-credentials', 'extension credentials component'),  # 42
            ('person', 'user'),  # 43
            ('Soul', 'Personality'),  # 44
            ('Not connected yet', 'Needs a model key'),  # 45
            ('memory', "the machine's memory"),  # 46
            ("Iris's own agent", 'not shown for now'),  # 47
            ("the instance's agent", 'not shown for now'),  # 48
            ('the iris command', 'my-agent'),  # 50
            ('iris', 'a name of its own for each'),  # 51
            ('requires: provider', 'requires: credential-store'),  # 52
            ('needed', 'required'),  # 53
            ('moment', 'scope'),  # 54
            ('BrowserFront', 'browser controller'),  # 55
            ('held', 'paused'),  # 56
            ('catalogue of permissions', 'permission list'),  # 57
            ('lines', 'entries'),  # 58
            ('capacity', 'room'),  # 59
            ('store.Change', 'grant change'),  # 60
            ('Lease', 'placement'),  # 61
            ('gate', 'milestone'),  # 62
            ('ticket', 'act'),  # 63
            ('built-in', 'built-in only for what the release ships'),  # 64
            ('MyAgent', 'system'),  # 65
            ('system', 'unit or service manager'),  # 66
            ('system', 'device'),  # 67
        }, done_now)
        self.assertEqual({"planned", "done"}, {e["state"] for e in REAL["entries"]})

    def test_an_entry_without_a_state_fails(self):
        broken = copy.deepcopy(REAL)
        del broken["entries"][0]["state"]
        self.assertIn("entry 1 (Iris): no state", rn.schema_problems(broken))

    def test_each_kind_of_broken_entry_fails(self):
        cases = {
            "unknown key 'status'": {"status": "done"},
            "state is planned or done": {"state": "retired"},
            "layers are screens, developer, internal or all": {"layers": ["docs"]},
            "all stands alone": {"layers": ["all", "screens"]},
            "forms is a list of distinct written forms": {"forms": ["Iris", "Iris"]},
        }
        for want, change in cases.items():
            with self.subTest(want=want):
                broken = copy.deepcopy(REAL)
                broken["entries"][0].update(change)
                self.assertTrue(any(want in p for p in rn.schema_problems(broken)), rn.schema_problems(broken))
        broken = copy.deepcopy(REAL)
        broken["entries"].append({"old": "iris-package.json", "new": "x", "layers": ["all"], "state": "planned"})
        self.assertTrue(any("can't generate forms, so it lists them" in p for p in rn.schema_problems(broken)))
        broken = copy.deepcopy(REAL)
        broken["entries"].append(copy.deepcopy(broken["entries"][0]))
        self.assertTrue(any("same old name, new name and layers" in p for p in rn.schema_problems(broken)))
        broken = copy.deepcopy(REAL)
        broken["exceptions"].append({"phrase": "iris flowers"})
        self.assertTrue(any("phrase with a note" in p for p in rn.schema_problems(broken)))

    def test_the_check_refuses_a_broken_map(self):
        repo = Repository(self)
        broken = copy.deepcopy(REAL)
        del broken["entries"][0]["state"]
        code, out = repo.check(broken)
        self.assertEqual(1, code)
        self.assertIn("no state", out)


class TheFormsRule(unittest.TestCase):
    """forms-cases.json: the cases the Go copy checker passes too."""

    cases = json.loads((HERE / "forms-cases.json").read_text(encoding="utf-8"))

    def test_generated_forms(self):
        for case in self.cases["generated"]:
            with self.subTest(name=case["name"]):
                self.assertEqual(case["forms"], rn.generated_forms(case["name"]))

    def test_matches(self):
        for case in self.cases["matches"]:
            with self.subTest(form=case["form"]):
                got = [case["text"][s:e] for s, e in rn.find_form(case["text"], case["form"])]
                self.assertEqual(case["matches"], got)


@unittest.skipUnless(GLOSSARY.is_file(), "the glossary is core's: core's copy runs these")
class TheMapAndTheGlossary(unittest.TestCase):
    """One rule, two readers: the map and the glossary's decided renames table agree."""

    text = GLOSSARY.read_text(encoding="utf-8") if GLOSSARY.is_file() else ""

    def test_the_map_and_the_glossary_agree(self):
        self.assertEqual([], rn.glossary_problems(REAL, self.text))

    def row_after_the_header(self, row: str) -> str:
        marker = "| Current word | Decided word | Layer | Notes |\n|---|---|---|---|\n"
        self.assertIn(marker, self.text)
        return self.text.replace(marker, marker + row + "\n")

    def test_a_row_the_map_lacks_fails_naming_it(self):
        text = self.row_after_the_header("| teleporter | transporter | All | |")
        self.assertIn("the glossary's decided renames row 'teleporter' has no entry in the map",
                      rn.glossary_problems(REAL, text))

    def test_the_check_fails_on_the_row(self):
        repo = Repository(self)
        glossary = repo.root / "glossary.md"
        glossary.write_text(self.row_after_the_header("| teleporter | transporter | All | |"), encoding="utf-8")
        code, out = repo.check(REAL, "--glossary", str(glossary))
        self.assertEqual(1, code)
        self.assertIn("'teleporter' has no entry in the map", out)

    def test_each_kind_of_disagreement_fails(self):
        changed = copy.deepcopy(REAL)
        entry(changed, "listener")["layers"] = ["all"]
        self.assertTrue(any("'listener' is retired from ['internal']" in p
                            for p in rn.glossary_problems(changed, self.text)))
        changed = copy.deepcopy(REAL)
        entry(changed, "listener")["new"] = "web front"
        self.assertTrue(any("doesn't decide its entry's new name 'web front'" in p
                            for p in rn.glossary_problems(changed, self.text)))
        changed = copy.deepcopy(REAL)
        entry(changed, "listener")["row"] = "listeners"
        problems = rn.glossary_problems(changed, self.text)
        self.assertIn("the map's row 'listeners' is no row of the glossary's decided renames", problems)
        self.assertIn("the glossary's decided renames row 'listener' has no entry in the map", problems)


class RetiredNamesBreakIts(unittest.TestCase):
    def setUp(self):
        self.repo = Repository(self)
        self.repo.write("README.md", "A repository.\n")

    def test_a_planned_entry_counts_and_does_not_fail(self):
        # A held entry stays planned: Iris was the example until it was done.
        self.repo.write("server/declared.go", 'const name = "Steward"\n')
        code, out = self.repo.check(REAL, "--counts")
        self.assertEqual(0, code, out)
        self.assertIn("planned 'Steward' -> 'not shown for now' [internal]: 1 enforced", out)

    def test_a_done_name_in_code_fails_naming_the_file_the_line_and_the_replacement(self):
        self.repo.write("server/declared.go", 'package declared\n\nconst name = "iris-package.json"\n')
        code, out = self.repo.check(done(REAL, "Iris"))
        self.assertEqual(1, code)
        self.assertIn("server/declared.go:3: 'Iris' is retired from developer, internal, screens; say 'My Agent'", out)

    def test_a_done_name_in_a_files_path_fails_naming_the_path(self):
        self.repo.write("server/add-ons/list.go", "package list\n")
        code, out = self.repo.check(done(REAL, "add-on"))
        self.assertEqual(1, code)
        self.assertIn("server/add-ons/list.go (its path): 'add-on' is retired", out)

    def test_a_done_name_in_a_screens_file_fails_when_its_entry_covers_every_layer(self):
        self.repo.write("server/webapp/src/words/index.json", "<p>An add-on is ready.</p>\n")
        code, out = self.repo.check(done(REAL, "add-on"))
        self.assertEqual(1, code)
        self.assertIn("server/webapp/src/words/index.json:1:", out)

    def test_a_screens_entry_is_counted_here_and_left_to_the_copy_checker(self):
        # "Your Iris" was the example until Iris, an entry for every layer, was done.
        self.repo.write("server/webapp/src/words/index.json", "<p>Asks you first.</p>\n")
        code, out = self.repo.check(done(REAL, "Asks you first"), "--counts")
        self.assertEqual(0, code, out)
        self.assertIn("done    'Asks you first' -> 'Asks you each time' [screens]: 0 enforced, 1 in screen paths", out)

    def test_a_done_name_fails_in_every_repositorys_live_code_and_its_guard_copy_passes(self):
        for repository, layout in REAL["repositories"].items():
            with self.subTest(repository=repository):
                repo = Repository(self)
                repo.write("live/declared.go", 'const name = "iris-package.json"\n')
                for pattern in layout["guard"]:
                    repo.write(pattern.replace("**", "map.json"), "An iris.\n")
                code, out = repo.check(done(REAL, "Iris"), "--repository", repository)
                self.assertEqual(1, code, out)
                self.assertIn("live/declared.go:1: 'Iris' is retired", out)
                self.assertNotIn("retired-names/map.json:", out)

    def test_history_keeps_its_words(self):
        for name in ("openspec/changes/archive/2026-12-01-old/design.md", "server/vendor/x/add-on.go",
                     "tools/retired-names/map.json", "docs/glossary.md"):
            self.repo.write(name, "An add-on.\n")
        code, out = self.repo.check(done(REAL, "add-on"))
        self.assertEqual(0, code, out)

    def test_an_active_change_is_live(self):
        self.repo.write("openspec/changes/next/design.md", "An add-on.\n")
        code, out = self.repo.check(done(REAL, "add-on"))
        self.assertEqual(1, code)
        self.assertIn("openspec/changes/next/design.md:1:", out)

    def test_a_developer_entry_reads_only_developer_paths(self):
        self.repo.write("guide/install.md", "Its declaration names it.\n")
        self.repo.write("server/internal/x.go", "// its declaration\n")
        code, out = self.repo.check(done(REAL, "declaration"))
        self.assertEqual(1, code)
        self.assertIn("guide/install.md:1:", out)
        self.assertNotIn("server/internal/x.go", out)

    def test_an_exact_phrase_exception_passes_and_the_name_beside_it_fails(self):
        self.repo.write("server/sdk/conformance.json", '{"query": "iris flowers"}\n{"query": "iris"}\n')
        code, out = self.repo.check(done(REAL, "Iris"))
        self.assertEqual(1, code)
        self.assertIn("server/sdk/conformance.json:2:", out)
        self.assertNotIn("conformance.json:1:", out)

    def test_the_brand_as_an_identifier_fails_naming_system(self):
        self.repo.write("server/internal/requests/asked.go", "package requests\n\nfunc AskedByMyAgent() {}\n")
        code, out = self.repo.check(done(REAL, "MyAgent"))
        self.assertEqual(1, code)
        self.assertIn("server/internal/requests/asked.go:3: 'MyAgent' is retired from developer, internal; say 'system'", out)

    def test_the_brands_namespace_forms_pass(self):
        self.repo.write("server/install.sh", "install /usr/local/sbin/my-agent\nMY_AGENT_HOME=/var/lib/my-agent\n")
        code, out = self.repo.check(done(REAL, "MyAgent"))
        self.assertEqual(0, code, out)

    def test_system_for_the_service_manager_in_an_owned_name_fails(self):
        self.repo.write("server/cmd/admin/link.go", "package main\n\nvar dir = units.SystemDir\n")
        code, out = self.repo.check(done(REAL, ("system", "unit or service manager")))
        self.assertEqual(1, code)
        self.assertIn("server/cmd/admin/link.go:3: 'system' is retired", out)

    def test_systemds_own_name_passes(self):
        self.repo.write("server/units/agent.service", "[Service]\nSystemCallFilter=@system-service\n")
        code, out = self.repo.check(done(REAL, ("system", "unit or service manager"), ("system", "device")))
        self.assertEqual(0, code, out)

    def test_an_exception_holds_back_a_form_that_would_match(self):
        broad = done(REAL)
        broad["entries"].append({"old": "System", "new": "unit", "layers": ["internal"], "forms": ["System"],
                                 "state": "done"})
        self.repo.write("server/units/agent.service", "SystemCallFilter=@system-service\n")
        self.repo.write("server/units/owned.go", "var SystemFoo = 1\n")
        code, out = self.repo.check(broad)
        self.assertEqual(1, code)
        self.assertIn("server/units/owned.go:1:", out)
        self.assertNotIn("agent.service", out)


class TheRenamesStartLine(unittest.TestCase):
    """rename-to-my-agent's task 1.3: the exceptions the rename starts with, each beside a name that fails."""

    def setUp(self):
        self.repo = Repository(self)

    def test_the_organizations_and_repositories_names_pass_until_the_move(self):
        names = ["iris-agent-project", "iris-agent-core", "iris-agent-official-packages",
                 "iris-agent-package-catalogue", "iris-agent-cloud", "iris-agent-website"]
        self.repo.write("server/links.go", "".join(f"// github.com/{n}\n" for n in names) + "// iris\n")
        code, out = self.repo.check(done(REAL, "Iris"))
        self.assertEqual(1, code, out)
        self.assertIn("server/links.go:7:", out)
        for line in range(1, 7):
            self.assertNotIn(f"server/links.go:{line}:", out)

    def test_the_renames_own_change_is_an_exception_and_another_change_is_live(self):
        self.repo.write("openspec/changes/rename-to-my-agent/design.md", "Iris becomes My Agent.\n")
        self.repo.write("openspec/changes/next/design.md", "Iris keeps the key.\n")
        code, out = self.repo.check(done(REAL, "Iris"))
        self.assertEqual(1, code, out)
        self.assertIn("openspec/changes/next/design.md:1:", out)
        self.assertNotIn("rename-to-my-agent", out)

    def test_canvas_39_and_the_two_kept_handoff_files_keep_their_words(self):
        for name in ("design/canvas/project/A-Key.dc.html", "design_handoff_iris/Hermes Prototype.dc.html",
                     "design_handoff_iris/support.js"):
            self.repo.write(name, "<p>Your Iris holds the key.</p>\n")
        self.repo.write("design_handoff_iris/other.js", "// Iris\n")
        code, out = self.repo.check(done(REAL, "Iris"))
        self.assertEqual(1, code, out)
        self.assertIn("design_handoff_iris/other.js", out)
        for name in ("design/canvas/", "Hermes Prototype", "support.js"):
            self.assertNotIn(name, out)

    def test_the_rename_inventory_keeps_its_fixtures_words_and_another_tool_does_not(self):
        self.repo.write("tools/rename_inventory_test.py", "iris, listener, kind = report[\"entries\"]\n")
        self.repo.write("tools/rename_inventory.py", "FORMS = (\"Iris\", \"add-on\")\n")
        self.repo.write("tools/other.py", "iris = 1\n")
        code, out = self.repo.check(done(REAL, "Iris", "listener"))
        self.assertEqual(1, code, out)
        self.assertIn("tools/other.py:1:", out)
        self.assertNotIn("rename_inventory", out)

    def test_the_spikes_before_the_rename_keep_their_words_and_a_new_one_follows_the_rules(self):
        for name in ("spikes/02-carrier/run.sh", "spikes/08-tool-part/part.py", "spikes/15-add-on-worker/stage.py"):
            self.repo.write(name, "# an add-on for Iris\n")
        self.repo.write("spikes/40-next/run.sh", "# an add-on\n")
        code, out = self.repo.check(done(REAL, "add-on", "Iris"))
        self.assertEqual(1, code, out)
        self.assertIn("spikes/40-next/run.sh:1:", out)
        for name in ("02-carrier", "08-tool-part", "15-add-on-worker"):
            self.assertNotIn(name, out)

    def test_iriss_own_agent_fails_now_that_its_hold_has_ended(self):
        # rename-to-my-agent task 10.5: the redesign is built, so its phrase
        # is no exception, and Iris in it fails as Iris anywhere does.
        self.repo.write("server/webapp/src/words/account.ts", "const own = \"Iris's own agent\";\nconst who = \"Iris\";\n")
        code, out = self.repo.check(done(REAL, "Iris"))
        self.assertEqual(1, code, out)
        self.assertIn("server/webapp/src/words/account.ts:1:", out)
        self.assertIn("server/webapp/src/words/account.ts:2:", out)

    def test_the_redesign_ended_two_holds_and_steward_stays_held(self):
        for old in ("Iris's own agent", "the instance's agent"):
            with self.subTest(old=old):
                self.assertEqual("done", entry(REAL, old)["state"])
        held = entry(REAL, "Steward")
        self.assertEqual("planned", held["state"])
        self.assertIn("Held", held.get("note", ""))
        self.assertIn("revisit", held["note"])



class TheGoIdentifiersEnd(unittest.TestCase):
    """rename-to-my-agent's group 2: the run-together forms, and the names Go and the browser own beside the system's."""

    def setUp(self):
        self.repo = Repository(self)

    def test_each_run_together_form_fails_when_its_entry_is_done(self):
        for old, written in (("Iris", "irislayout"), ("Iris", "Irisside"), ("add-on", "addonaddress"),
                             ("listener", "listenerclient"), ("view", "viewbuild")):
            with self.subTest(written=written):
                repo = Repository(self)
                repo.write("server/internal/x.go", f"package x\n\nvar {written} = 1\n")
                code, out = repo.check(done(REAL, old))
                self.assertEqual(1, code, out)
                self.assertIn("server/internal/x.go:3:", out)

    def test_gos_and_the_browsers_listeners_pass_and_the_systems_fails(self):
        self.repo.write("server/internal/x.go", "package x\n\nvar l net.Listener\nvar u *net.UnixListener\n"
                        "var t *net.TCPListener\nvar f = net.FileListener\nvar s tls.Listener\n"
                        "const js = `addEventListener(); removeEventListener()`\nvar w components.Listener\n"
                        "var c = h.Listener.Close\nvar k = handed{Listener: l}\nconst o = `listener \"tcp\" {}`\n")
        code, out = self.repo.check(done(REAL, "listener"))
        self.assertEqual(1, code, out)
        self.assertIn("server/internal/x.go:9:", out)
        for line in [*range(3, 9), 10, 11, 12]:
            self.assertNotIn(f"server/internal/x.go:{line}:", out)

    def test_the_admission_leases_old_name_fails_now_that_group_2_has_done_it(self):
        self.repo.write("server/internal/x.go", "package x\n\nvar l assurance.AdmissionLease\nvar o assurance.Lease\n")
        code, out = self.repo.check(REAL)
        self.assertEqual(1, code, out)
        self.assertIn("server/internal/x.go:4: 'Lease' is retired from internal; say 'admission lease'", out)
        self.assertNotIn("server/internal/x.go:3:", out)

    def test_the_machines_room_under_its_old_name_fails_and_capacitys_other_senses_pass(self):
        self.repo.write("server/internal/x.go", "package x\n\nvar seats = queue.Capacity\nvar r = ProvisioningCapacity\n")
        self.repo.write("server/internal/provisioning_capacity_test.go", "package x\n")
        code, out = self.repo.check(REAL)
        self.assertEqual(1, code, out)
        self.assertIn("server/internal/x.go:4: 'capacity' is retired from internal; say 'room'", out)
        self.assertIn("provisioning_capacity_test.go (its path)", out)
        self.assertNotIn("server/internal/x.go:3:", out)

    def test_the_command_and_the_bridge_under_their_old_paths_fail_and_their_other_senses_pass(self):
        self.repo.write("server/cmd/iris/main.go", "package main\n")
        self.repo.write("guide/install.md", "Run /usr/sbin/iris status.\nThe bridge is /opt/my-agent/current/bin/carrier.\n"
                        "A package is the carrier of its program.\nThe command is /usr/sbin/my-agent.\n")
        code, out = self.repo.check(REAL)
        self.assertEqual(1, code, out)
        self.assertIn("server/cmd/iris/main.go (its path)", out)
        self.assertIn("guide/install.md:1: 'the iris command' is retired", out)
        self.assertIn("guide/install.md:2: 'carrier' is retired", out)
        self.assertNotIn("guide/install.md:3:", out)
        self.assertNotIn("guide/install.md:4:", out)

    def test_the_rebrands_planning_change_keeps_its_words_and_another_change_does_not(self):
        self.repo.write("openspec/changes/prepare-the-rebrand/inventory.md", "| sbin/iris | 4 |\n| cmd/carrier | 2 |\n")
        self.repo.write("openspec/changes/prepare-the-rebrand/design.md", "the command, such as /usr/local/sbin/iris\n")
        self.repo.write("openspec/changes/another-change/design.md", "run /usr/local/sbin/iris\n")
        code, out = self.repo.check(REAL)
        self.assertEqual(1, code, out)
        self.assertIn("openspec/changes/another-change/design.md:1:", out)
        self.assertNotIn("prepare-the-rebrand", out)

    def test_the_kept_names_pass_and_the_retired_beside_them_fail(self):
        self.repo.write("server/internal/x.go", "package x\n\nvar a = s.KeyProofTicket\nvar b = keyProofTicket\n"
                        "const c = \"key_proof_ticket\"\nvar d = store.ChangeOwnAccount\nvar e = store.ChangeSettings\n"
                        "var f = store.ChangeInstall\nvar g = store.ChangeTurnOn\nvar h ProofTicket\nvar i store.Change\n")
        code, out = self.repo.check(done(REAL, "ProofTicket", "store.Change"))
        self.assertEqual(1, code, out)
        self.assertIn("server/internal/x.go:10:", out)
        self.assertIn("server/internal/x.go:11:", out)
        for line in range(3, 10):
            self.assertNotIn(f"server/internal/x.go:{line}:", out)

class PrivateDetails(unittest.TestCase):
    planted = {
        "home-folder": ("notes/paths.md", "Built in " + "/Us" + "ers/someone/code/x.\n"),
        "email": ("notes/mail.md", "Write to someone" + "@" + "home-mail.net.\n"),
        "address": ("notes/net.md", "It answers on " + "93.184" + ".216.34 now.\n"),
    }
    allowed = ("CI runs in /home/runner/work. Mail ada@example.com or git@github.com. "
               "Hosts 192.0.2.1, 10.0.0.1, 127.0.0.1 and 2001:db8::1. Version 1.27.2.\n")

    def setUp(self):
        self.repo = Repository(self)
        self.repo.write("README.md", self.allowed)

    def test_each_kind_is_counted_without_failing(self):
        for kind, (name, text) in self.planted.items():
            self.repo.write(name, text)
        code, out = self.repo.check(REAL)
        self.assertEqual(0, code, out)
        self.assertIn("Private details (counted, not enforced): home-folder 1 in 1 files, "
                      "email 1 in 1 files, address 1 in 1 files.", out)

    def test_with_the_switch_on_each_kind_fails_naming_the_path_and_line_not_the_text(self):
        for kind, (name, text) in self.planted.items():
            with self.subTest(kind=kind):
                repo = Repository(self)
                repo.write("README.md", self.allowed)
                repo.write(name, "First line.\n" + text)
                code, out = repo.check(REAL, "--enforce-private-details")
                self.assertEqual(1, code, out)
                what = next(k["what"] for k in rn.load(rn.PRIVATE)["kinds"] if k["kind"] == kind)
                self.assertIn(f"{name}:2: {what}", out)
                for secret in ("someone", "home-mail", "93.184.216.34"):
                    self.assertNotIn(secret, out)

    def test_allowed_values_pass_with_the_switch_on(self):
        code, out = self.repo.check(REAL, "--enforce-private-details")
        self.assertEqual(0, code, out)

    def test_the_known_false_positives_pass_with_the_switch_on(self):
        for kind, text in (("a unit's name", "Wants=getty@tty1.service and web-x@main.socket, in default.wants.\n"),
                           ("a file's name", "Keys sit in agent@host.key and site@host.pem.\n"),
                           ("GitHub's no-reply address", "Committed by noreply@github.com.\n"),
                           ("an IPv4 network's base", "The block 8.8.8.0 is announced.\n"),
                           ("multicast", "mDNS asks 224.0.0.251 and ff02::fb.\n"),
                           ("an IPv6 fragment", "Hex such as dead::beef or a::b in a colour table.\n"),
                           ("a folder named home", "tee /root/home/outside.out; ls /opt/x/home/.local ${dir}/home/x\n")):
            with self.subTest(kind=kind):
                repo = Repository(self)
                repo.write("README.md", text)
                code, out = repo.check(REAL, "--enforce-private-details")
                self.assertEqual(0, code, out)

    def test_real_ones_beside_the_false_positives_still_fail(self):
        for kind, text in (("home-folder", "cd /home/someone && tee /root/home/outside.out\n"),
                           ("a Mac home folder in a file link", "See file:///" + "Us" + "ers/someone/x.\n"),
                           ("a Linux home folder in a file link", "See file:///home/someone/x.\n"),
                           ("email", "Built by someone@laptop.local, beside getty@tty1.service.\n"),
                           ("address", "It answers on 2a00:1450:4001::1 and 93.184.216.34, beside 8.8.8.0.\n"),
                           ("a NAT64 address of a public one", "It answers on 64:ff9b::5db8:d822.\n"),
                           ("an email beside a URL", "See https://models.example.com/v1 or write to someone@provider.io.\n"),
                           ("an allowed edge in another file", "It answers on 172.32.0.1.\n"),
                           ("a person's own calendar", "Share it with team@group.calendar.google.com.\n")):
            with self.subTest(kind=kind):
                repo = Repository(self)
                repo.write("notes.md", text)
                code, out = repo.check(REAL, "--enforce-private-details")
                self.assertEqual(1, code, out)
                self.assertIn("notes.md:1:", out)

    def test_the_resolvers_nat64_userinfo_openssh_and_the_holiday_calendar_pass_with_the_switch_on(self):
        for kind, text in (("the public resolvers", "Ask 1.1.1.1, 8.8.4.4, 9.9.9.9 or 2606:4700:4700:0:0:0:0:1111.\n"),
                           ("a NAT64 address of an allowed one", "Reach 64:ff9b::1.1.1.1 or 64:ff9b::c000:201.\n"),
                           ("a URL's userinfo", "Offer https://user@provider.io/v1 or https://user:pass@provider.io/v1.\n"),
                           ("OpenSSH's algorithm names", "KexAlgorithms sntrup761x25519-sha512@openssh.com\n"),
                           ("Google's public holiday calendar", "HOLIDAYS = \"en.usa#holiday@group.v.calendar.google.com\"\n"),
                           ("its address in a URL", "GET /calendar/v3/calendars/en.usa%23holiday@group.v.calendar.google.com/events\n")):
            with self.subTest(kind=kind):
                repo = Repository(self)
                repo.write("README.md", text)
                code, out = repo.check(REAL, "--enforce-private-details")
                self.assertEqual(0, code, out)

    def test_an_allowed_edge_passes_in_its_file_alone(self):
        self.repo.write("server/internal/announce/announce_test.go", "var public = \"172.32.0.1\"\n")
        self.repo.write("server/internal/announce/other_test.go", "var public = \"172.32.0.1\"\n")
        code, out = self.repo.check(REAL, "--enforce-private-details")
        self.assertEqual(1, code, out)
        self.assertIn("server/internal/announce/other_test.go:1:", out)
        self.assertNotIn("announce_test.go", out)

    def test_an_allowed_at_without_its_reason_or_with_a_value_the_pattern_misses_is_refused(self):
        data = rn.load(rn.PRIVATE)
        kinds = {k["kind"]: k for k in data["kinds"]}
        kinds["address"]["allowed_at"] = [{"path": "x.go", "value": "172.32.0.1"}]
        self.assertTrue(any("allowed_at" in p for p in rn.private_schema_problems(data)))
        kinds["address"]["allowed_at"] = [{"path": "x.go", "value": "not an address", "why": "w"}]
        self.assertTrue(any("isn't one the pattern finds" in p for p in rn.private_schema_problems(data)))

    def test_the_vendored_android_skill_is_a_third_partys(self):
        self.repo.write(".claude/skills/android-permissions-security/SKILL.md", "Use this@Outer.\nmail x@kotlin-label.io\n")
        self.repo.write(".claude/skills/our-skill/SKILL.md", "mail x@kotlin-label.io\n")
        code, out = self.repo.check(REAL, "--enforce-private-details")
        self.assertEqual(1, code, out)
        self.assertIn(".claude/skills/our-skill/SKILL.md:1:", out)
        self.assertNotIn("android-permissions-security", out)

    def test_history_is_read_for_private_details(self):
        self.repo.write("spikes/01-x/notes.md", self.planted["email"][1])
        code, out = self.repo.check(REAL, "--enforce-private-details")
        self.assertEqual(1, code)
        self.assertIn("spikes/01-x/notes.md:1:", out)


class Sync(unittest.TestCase):
    def source(self) -> Repository:
        repo = Repository(self)
        for name in ("map.json", "private-details.json", "retired_names.py", "check", "sync"):
            repo.write("retired-names/" + name, (HERE / name).read_text(encoding="utf-8"))
        repo.git("add", "-A")
        repo.git("commit", "-q", "-m", "the guard")
        return repo

    def test_a_run_into_a_scratch_folder_writes_the_files_and_the_from_line(self):
        source = self.source()
        commit = source.git("rev-parse", "HEAD").strip()
        with tempfile.TemporaryDirectory(prefix="retired names copy ") as scratch:
            target = Path(scratch) / "tools" / "retired-names"
            target.mkdir(parents=True)
            (target / "stale.py").write_text("old\n")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = rn.main(["sync", str(source.root / "retired-names"), "--to", str(target)])
            self.assertEqual(0, code)
            line = f"FROM iris-agent-project/.github {commit} retired-names"
            self.assertEqual(line + "\n", (target / "FROM").read_text())
            self.assertIn(line, out.getvalue())
            self.assertEqual((HERE / "map.json").read_bytes(), (target / "map.json").read_bytes())
            self.assertEqual((HERE / "retired_names.py").read_bytes(), (target / "retired_names.py").read_bytes())
            self.assertFalse((target / "stale.py").exists())

    def test_a_source_with_changes_not_committed_is_refused(self):
        source = self.source()
        source.write("retired-names/map.json", "{}\n")
        with tempfile.TemporaryDirectory(prefix="retired names copy ") as scratch:
            errors = io.StringIO()
            with contextlib.redirect_stderr(errors):
                code = rn.main(["sync", str(source.root / "retired-names"), "--to", scratch])
            self.assertEqual(1, code)
            self.assertIn("changes not committed", errors.getvalue())
            self.assertFalse((Path(scratch) / "FROM").exists())


if __name__ == "__main__":
    unittest.main()
