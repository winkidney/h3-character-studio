import json
from pathlib import Path
import unittest

from rift_frame.studio import references, workspace_ops as ops

REPO = Path(__file__).resolve().parents[1]
FIXTURE = json.loads((REPO / "tests/fixtures/workspace-cases.json").read_text(encoding="utf-8"))


def branches(project, draft):
    return ops.branch_sources(project, draft["action_nodes"])


def picks(project, draft):
    return ops.export_picks(project, draft["action_nodes"], draft["canvas_draft"])


def raw_choices(project, draft):
    found = {id: ops.raw_choice(id, rows, draft["canvas_draft"]["inputs"]) for id, rows in branches(project, draft).items()}
    return {id: [source["id"] if source else None, pinned] for id, (source, pinned) in found.items()}


def new_action(row):
    project = {"masters": dict.fromkeys(row["ready"], "image")}
    node = ops.new_action(project, row["defaults"], row["kind"], template=row.get("template"), source=row.get("source"),
                          preferred=row["preferred"], id=row["id"])
    return {**node, "name": row["name"]}  # the desktop app passes its translated name in


RUN = {
    "canvasDraft": ops.canvas_draft,
    "exportPicks": lambda p, d: [{**row, "render": row["render"]["id"]} for row in picks(p, d)],
    "branchSources": lambda p, d: {id: [row["id"] for row in rows] for id, rows in branches(p, d).items()},
    "rawChoice": raw_choices,
    "exportFreshness": lambda p, d: {row["group"]: ops.export_freshness(p, d["action_nodes"], d["canvas_draft"], row)
                                     for row in picks(p, d)},
    "exportSizes": lambda p, d, ids: ops.export_sizes(d["canvas_draft"], [r for r in p["renders"] if r["id"] in ids]),
    "pinRender": lambda p, d, group, id: ops.pin_render(d["canvas_draft"], p, d["action_nodes"], group, id),
    "newAction": new_action,
    "addAction": lambda d, node, source: ops.add_action(d, node, copied_from=source),
    "dropAction": ops.drop_action,
    "actionFromRecipe": lambda recipe, id: ops.action_from_recipe(recipe, id=id),
    "withMotionSource": ops.with_motion_source,
    "ownReferences": ops.own_references,
    "followProject": ops.follow_project,
    "firstFrame": lambda p, node: references.first_frame({row["id"]: row for row in p["images"]}, p, node, p["figure_sizes"]),
}


class WorkspaceRules(unittest.TestCase):
    maxDiff = None

    def test_the_command_line_and_the_desktop_app_edit_a_draft_alike(self):
        for case in FIXTURE["cases"]:
            args = [FIXTURE[value["$ref"]] if isinstance(value, dict) and "$ref" in value else value for value in case["args"]]
            with self.subTest(case["name"]):
                self.assertEqual(RUN[case["fn"]](*args), case["expect"])

    def test_names_match_the_desktop_app(self):
        for locale, names in ops.NAMES.items():
            texts = json.loads((REPO / f"desktop/locales/{locale}.json").read_text(encoding="utf-8"))
            keys = {"copy": "action.copyName", "video": "motionRef.cardName"}
            self.assertEqual(names, {kind: texts[keys.get(kind, "motion." + kind)] for kind in names})

    def test_frames_sort_by_number(self):
        self.assertEqual(sorted(["f10.png", "f2.png", "F1.png", "a.png"], key=ops.natural_key),
                         ["a.png", "F1.png", "f2.png", "f10.png"])

    def test_the_suggested_edge_clears_the_worst_pixel(self):
        self.assertEqual(ops.suggested_edge({"fit_error": .0671}, .2), "0.07")
        self.assertIsNone(ops.suggested_edge({"fit_error": .2}, .2))
        self.assertIsNone(ops.suggested_edge(None, .2))


if __name__ == "__main__":
    unittest.main()
