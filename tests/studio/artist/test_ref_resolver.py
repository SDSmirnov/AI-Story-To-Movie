"""Shared reference resolver: base refs, location variants, composite insets."""
import copy
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock


from lib.studio.artist.render_utils import resolved_label
from lib.studio.refs.ref_errors import CompositeError, MissingRefAsset, VariationError
from lib.studio.refs.ref_resolver import resolve_panel_refs, resolve_scene_refs
from tests.support import add_ref, make_project, write_variant


class BaseResolutionTests(unittest.TestCase):
    def test_the_place_leads_base_refs_in_declared_order(self):
        with tempfile.TemporaryDirectory() as d:
            project = make_project(d, [("Zed", "Character", None), ("Anna", "Character", None),
                                       ("Hall-View-From-Entrance", "Room", None)])
            panel = {"references": ["Zed", "Anna", "Zed"],
                     "location_references": ["Hall-View-From-Entrance"]}
            resolved = resolve_panel_refs(panel, None, project, "render")
            self.assertEqual([r.name for r in resolved.refs],
                             ["Hall-View-From-Entrance", "Zed", "Anna"])
            self.assertTrue(all(r.kind == "base" for r in resolved.refs))
            self.assertEqual(resolved.refs[1].png_path, Path(project.character_images["Zed"]))

    def test_resolver_does_not_mutate_panel_or_scene(self):
        with tempfile.TemporaryDirectory() as d:
            project = make_project(d, [("Stadium-View-Primary", "Outdoor", None)])
            write_variant(project.ref_dir, "Stadium-View-Primary",
                          Path(project.character_images["Stadium-View-Primary"]), "winter+crowd")
            panel = {"panel_index": 1, "location_references": ["Stadium-View-Primary"],
                     "location_variations": [{"place": "Stadium", "variation": "winter+crowd"}]}
            scene = {"scene_id": 1, "panels": [panel]}
            before_panel, before_scene = copy.deepcopy(panel), copy.deepcopy(scene)
            resolve_panel_refs(panel, scene, project, "render")
            self.assertEqual(panel, before_panel)
            self.assertEqual(scene, before_scene)


class ZoomResolutionTests(unittest.TestCase):
    """Unforgiven-v3 S1P1: a 14° lens on a fire 60 m off got the wide plate, the boulder beside its station with it."""

    def shown(self, hfov, look_x=0.5, zoom=True, **panel):
        with tempfile.TemporaryDirectory() as d:
            view = "Canyon-View-Primary"
            project = make_project(d, [(view, "Outdoor", None)] + [(f"{view}-Zoom-2x", "Outdoor", None)] * zoom)
            project.character_info[view]["anchor_points"] = {"room_m": [40, 100], "station": [0.5, 0.05], "objects": [], "zones": []}
            panel |= {"location_references": [view], "camera_hfov": hfov, "camera_x": 0.5, "camera_y": 0.05,
                      "camera_look_x": look_x, "camera_look_y": 0.9}
            ref = resolve_panel_refs(panel, None, project, "render").refs[0]
            self.assertEqual(ref.name, view)
            return "zoom" in Path(ref.png_path).name.lower()

    def test_a_long_lens_gets_the_zoom_and_a_wide_one_the_plate(self):
        self.assertTrue(self.shown(14))
        self.assertFalse(self.shown(65))

    def test_a_long_lens_aimed_past_the_zooms_frame_keeps_the_plate(self):
        self.assertFalse(self.shown(14, look_x=1.4))

    def test_without_a_zoom_the_plate_stays(self):
        self.assertFalse(self.shown(14, zoom=False))


class VehicleByBareNameTests(unittest.TestCase):
    """Dopusk S8: 'Suzuki-Motorcycle' had only its Exterior card, so the bike he hides behind reached no render."""
    def names(self, location, **panel):
        with tempfile.TemporaryDirectory() as d:
            project = make_project(d, [("Bike-Exterior", "Vehicle", None), ("Bike-Interior-To-Entrance", "Vehicle", None),
                                       ("Shore-View-Primary", "Outdoor", None), ("Max", "Character", None)])
            panel = {"references": ["Max", "Bike"], "location_references": [location], **panel}
            return [r.name for r in resolve_panel_refs(panel, None, project).refs]

    def test_it_is_seen_from_outside(self):
        self.assertEqual(self.names("Shore-View-Primary"), ["Shore-View-Primary", "Max", "Bike-Exterior"])
        self.assertEqual(self.names("Shore-View-Primary", references=["Bike", "Bike-Exterior"]),
                         ["Shore-View-Primary", "Bike-Exterior"])

    def test_in_focus_it_goes_before_people(self):
        focus = {"focus_priority": {"primary_target": "Bike"}}
        self.assertEqual(self.names("Shore-View-Primary", drama_requirements=focus),
                         ["Shore-View-Primary", "Bike-Exterior", "Max"])

    def test_not_in_a_panel_shot_inside_it(self):
        self.assertEqual(self.names("Bike-Interior-To-Entrance"), ["Bike-Interior-To-Entrance", "Max"])


class ExtraViewResolutionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.project = make_project(tmp.name, [("Canyon-View-Opposite", "Outdoor", None), ("Canyon-View-Primary", "Outdoor", None)])
        self.panel = {"panel_index": 1, "location_references": ["Canyon-View-Opposite"],
                      "extra_location": {"ref": "Canyon-View-Primary", "shows": ["rocks"]}}

    def test_it_follows_the_panels_own_view_and_says_what_it_is_for(self):
        for purpose in ("render", "qa", "edit"):
            refs = resolve_panel_refs(self.panel, None, self.project, purpose).refs
            self.assertEqual([(r.name, r.kind) for r in refs], [("Canyon-View-Opposite", "base"), ("Canyon-View-Primary", "extra")])
        self.assertIn("attached only for rocks", resolved_label(refs[1], ""))

    def test_a_picture_already_there_as_an_inset_stays_the_inset(self):
        screen = self.panel | {"composite": {"kind": "screen", "mode": "screen", "inner_ref": "Canyon-View-Primary"}}
        self.assertEqual([r.kind for r in resolve_panel_refs(screen, None, self.project).refs], ["base", "inset"])

    def test_a_varied_place_and_a_scene_grid_go_without(self):
        write_variant(self.project.ref_dir, "Canyon-View-Opposite", Path(self.project.character_images["Canyon-View-Opposite"]), "winter")
        varied = self.panel | {"location_variations": {"Canyon-View-Opposite": "winter"}}
        self.assertEqual([r.kind for r in resolve_panel_refs(varied, None, self.project).refs], ["variation"])
        grid = resolve_scene_refs({"scene_id": 1, "panels": [self.panel]}, self.project)
        self.assertEqual([r.name for r in grid], ["Canyon-View-Opposite"])


class VariationResolutionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.project = make_project(self.tmp.name, [("Stadium-View-Primary", "Outdoor", None)])
        self.base_png = Path(self.project.character_images["Stadium-View-Primary"])
        self.panel = {"panel_index": 1, "location_references": ["Stadium-View-Primary"],
                      "location_variations": {"Stadium-View-Primary": "winter+morning+crowd"}}

    def test_variant_resolves_same_for_render_qa_edit_with_base_name(self):
        variant_png, _ = write_variant(self.project.ref_dir, "Stadium-View-Primary", self.base_png,
                                       "winter+morning+crowd", b"WINTER-VARIANT")
        for purpose in ("render", "qa", "edit"):
            with self.subTest(purpose=purpose):
                refs = resolve_panel_refs(self.panel, None, self.project, purpose).refs
                self.assertEqual(len(refs), 1)
                ref = refs[0]
                self.assertEqual(ref.name, "Stadium-View-Primary")
                self.assertEqual(ref.kind, "variation")
                self.assertEqual(ref.variation, "winter+morning+crowd")
                self.assertEqual(ref.variation_axes,
                                 {"season": "winter", "time": "morning", "density": "crowd"})
                self.assertEqual(ref.png_path, variant_png)

    def test_place_entry_resolves_to_location_ref_variant(self):
        variant_png, _ = write_variant(self.project.ref_dir, "Stadium-View-Primary", self.base_png,
                                       "spring+night+empty")
        panel = {"panel_index": 1, "location_references": ["Stadium-View-Primary"],
                 "location_variations": [{"place": "Stadium", "variation": "spring+night+empty"}]}
        ref = resolve_panel_refs(panel, None, self.project, "render").refs[0]
        self.assertEqual(ref.kind, "variation")
        self.assertEqual(ref.png_path, variant_png)

    def test_missing_variant_fails_with_actionable_diagnostic(self):
        with self.assertRaises(MissingRefAsset) as cm:
            resolve_panel_refs(self.panel, None, self.project, "render")
        msg = str(cm.exception)
        self.assertIn("render-variations", msg)
        self.assertIn("winter+morning+crowd", msg)

    def test_stale_variant_when_base_hash_changes(self):
        write_variant(self.project.ref_dir, "Stadium-View-Primary", self.base_png,
                      "winter+morning+crowd")
        self.base_png.write_bytes(b"NEW-BASE-RENDER")
        with self.assertRaises(MissingRefAsset) as cm:
            resolve_panel_refs(self.panel, None, self.project, "render")
        self.assertIn("stale", str(cm.exception).lower())

    def test_invalid_variation_token_fails_and_lists_allowed(self):
        panel = {"panel_index": 1, "location_references": ["Stadium-View-Primary"],
                 "location_variations": {"Stadium-View-Primary": "winter+banana"}}
        with self.assertRaises(VariationError) as cm:
            resolve_panel_refs(panel, None, self.project, "render")
        msg = str(cm.exception)
        self.assertIn("banana", msg)
        self.assertIn("winter", msg)
        self.assertIn("crowd", msg)

    def test_explicit_fallback_env_uses_base_and_marks_it(self):
        with mock.patch.dict(os.environ, {"AI_VARIANT_FALLBACK": "1"}):
            ref = resolve_panel_refs(self.panel, None, self.project, "render").refs[0]
        self.assertEqual(ref.kind, "base")
        self.assertEqual(ref.png_path, self.base_png)
        self.assertEqual(ref.info.get("variation_fallback"), "winter+morning+crowd")

    def test_scene_grid_uses_variant_when_every_panel_agrees(self):
        variant_png, _ = write_variant(self.project.ref_dir, "Stadium-View-Primary", self.base_png,
                                       "winter+morning+crowd")
        panel = dict(self.panel)
        scene = {"scene_id": 1, "panels": [panel, dict(panel, panel_index=2)]}
        refs = resolve_scene_refs(scene, self.project, "render")
        self.assertEqual([r.png_path for r in refs], [variant_png])

    def test_scene_grid_rejects_base_and_variant_for_same_ref(self):
        write_variant(self.project.ref_dir, "Stadium-View-Primary", self.base_png,
                      "winter+morning+crowd")
        base_panel = {"panel_index": 1, "location_references": ["Stadium-View-Primary"]}
        variant_panel = dict(self.panel, panel_index=2)
        scene = {"scene_id": 1, "panels": [base_panel, variant_panel]}
        with self.assertRaises(VariationError) as cm:
            resolve_scene_refs(scene, self.project, "render")
        self.assertIn("Stadium-View-Primary", str(cm.exception))


class CompositeResolutionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.project = make_project(self.tmp.name, [
            ("Office-View-From-Entrance", "Room", None),
            ("CCTV-Feed", "Room", None),
        ])
        self.panel = {
            "panel_index": 1,
            "location_references": ["Office-View-From-Entrance"],
            "references": ["Max"],
            "composite": {"kind": "screen", "mode": "screen", "inner_ref": "CCTV-Feed",
                          "device_anchor": "desk-monitor"},
        }
        add_ref(self.tmp.name, "Max", "Character")
        self.project.character_info["Max"] = json.loads(
            (self.project.ref_dir / "max.json").read_text(encoding="utf-8"))
        self.project.character_images["Max"] = str(self.project.ref_dir / "max.png")

    def test_composite_adds_inset_after_base_refs_and_keeps_outer_primary(self):
        refs = resolve_panel_refs(self.panel, None, self.project, "render").refs
        self.assertEqual([r.name for r in refs], ["Office-View-From-Entrance", "Max", "CCTV-Feed"])
        self.assertEqual(refs[1].kind, "base")
        self.assertEqual(refs[2].kind, "inset")
        self.assertEqual(refs[2].png_path, Path(self.project.character_images["CCTV-Feed"]))
        self.assertEqual(self.panel["location_references"][0], "Office-View-From-Entrance")

    def test_missing_inner_asset_fails(self):
        panel = dict(self.panel, composite={"kind": "screen", "mode": "screen",
                                            "inner_ref": "Missing-Feed"})
        with self.assertRaises(MissingRefAsset) as cm:
            resolve_panel_refs(panel, None, self.project, "render")
        self.assertIn("Missing-Feed", str(cm.exception))

    def test_invalid_composite_metadata_is_rejected(self):
        bad = [
            {"kind": "portal", "mode": "screen", "inner_ref": "CCTV-Feed"},
            {"kind": "screen", "mode": "sideways", "inner_ref": "CCTV-Feed"},
            {"kind": "window", "mode": "inside_out", "inner_ref": "Office-View-From-Entrance"},
            {"kind": "window", "mode": "inside_out", "inner_ref": "CCTV-Feed", "nested": True},
            {"kind": "window", "mode": "inside_out"},
        ]
        for comp in bad:
            with self.subTest(comp=comp):
                panel = dict(self.panel, composite=comp)
                with self.assertRaises(CompositeError):
                    resolve_panel_refs(panel, None, self.project, "render")


