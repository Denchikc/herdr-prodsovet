import runpy
from pathlib import Path
import unittest


control = runpy.run_path(str(Path(__file__).parents[1] / "mods" / "prodsovet" / "browser-control.py"))
validate = control["run_request"].__globals__["automation_params"]


def node(node_id, role, name, parent=None):
    return {"nodeId": str(node_id), "backendDOMNodeId": node_id, "parentId": str(parent),
            "role": {"value": role}, "name": {"value": name}}


class BrowserControl(unittest.TestCase):
    def test_inspection_has_refs_and_omits_editable_values(self):
        nodes = [
            node(1, "heading", "Test page"),
            node(2, "textbox", "Name"),
            node(3, "StaticText", "sensitive", 2),
            node(4, "button", "Save"),
            node(5, "StaticText", "Save", 4),
            {**node(6, "button", "Hidden"), "ignored": True},
        ]
        nodes[1]["value"] = {"value": "sensitive"}
        rows = control["inspect_page"](lambda method: {"nodes": nodes}, 10)
        self.assertEqual(rows, [
            {"role": "heading", "text": "Test page"},
            {"role": "textbox", "text": "Name", "ref": "n2"},
            {"role": "button", "text": "Save", "ref": "n4"},
        ])

    def test_click_refuses_overlapping_target(self):
        events = []
        hit = 5
        descendant = False

        def cdp(method, params=None):
            validate(method, params or {})
            if method == "Input.dispatchMouseEvent":
                events.append(params)
            if method == "Accessibility.getPartialAXTree":
                return {"nodes": [node(4, "button", "Save"), node(5, "StaticText", "Save", 4)]
                        if params["fetchRelatives"] and descendant else [node(4, "button", "Save")]}
            return {
                "DOM.getContentQuads": {"quads": [[10, 20, 50, 20, 50, 40, 10, 40]]},
                "DOM.getNodeForLocation": {"backendNodeId": hit},
                "Page.getLayoutMetrics": {"cssVisualViewport": {"clientWidth": 100, "clientHeight": 80}},
            }.get(method, {})

        with self.assertRaisesRegex(ValueError, "no unobstructed"):
            control["click"](cdp, "n4")
        self.assertEqual(events, [])
        descendant = True
        control["click"](cdp, "n4")
        self.assertEqual([(e["type"], e["x"], e["y"]) for e in events],
                         [("mousePressed", 30, 30), ("mouseReleased", 30, 30)])

    def test_fill_targets_editable_and_never_returns_value(self):
        calls = []

        def cdp(method, params=None):
            validate(method, params or {})
            calls.append((method, params))
            return {"nodes": [node(2, "textbox", "Name")]}

        self.assertIsNone(control["fill"](cdp, "n2", "demo"))
        self.assertEqual(calls[-1], ("Input.insertText", {"text": "demo"}))
        with self.assertRaisesRegex(ValueError, "unavailable"):
            control["fill"](cdp, "n3", "demo")


if __name__ == "__main__":
    unittest.main()
