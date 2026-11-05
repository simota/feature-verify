"""Report presentation behaviour that does not need a browser or npm packages."""
import json
import re
import shutil
import subprocess
import unittest

import test_pipeline as fixtures  # adds the production scripts to sys.path

import render


class ThemeContrast(unittest.TestCase):
    """Small report text must stay readable on the backgrounds that carry it."""

    def themes(self):
        # Read the declarations embedded in the report, including dark-theme
        # aliases such as --ok-ink:var(--ok), rather than a second colour palette.
        themes = {}
        for theme, selector in (("light", ":root"), ("dark", ':root[data-theme="dark"]')):
            match = re.search(re.escape(selector) + r"\s*\{([^}]+)\}", render.CSS)
            self.assertIsNotNone(match, theme)
            themes[theme] = dict(re.findall(r"--([\w-]+)\s*:\s*([^;}]+)", match.group(1)))
        return themes

    def colour(self, declarations, name):
        value = declarations[name].strip()
        alias = re.fullmatch(r"var\(--([\w-]+)\)", value)
        if alias:
            return self.colour(declarations, alias.group(1))
        self.assertRegex(value, r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$", name)
        value = value[1:]
        if len(value) == 3:
            value = "".join(channel * 2 for channel in value)
        return [int(value[i:i + 2], 16) / 255 for i in (0, 2, 4)]

    @staticmethod
    def luminance(colour):
        linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
                  for c in colour]
        return sum(channel * weight for channel, weight in zip(linear, (0.2126, 0.7152, 0.0722)))

    def contrast(self, foreground, background):
        bright, dark = sorted((self.luminance(foreground), self.luminance(background)), reverse=True)
        return (bright + 0.05) / (dark + 0.05)

    @staticmethod
    def mix(foreground, background, share):
        return [f * share + b * (1 - share) for f, b in zip(foreground, background)]

    def tint_share(self, selector, colour):
        # Include the real tint strengths: a palette can pass on plain white or
        # black and still fail when a chip is placed inside a tinted matrix cell.
        blocks = [body for selectors, body in re.findall(r"([^{}]+)\{([^{}]*)\}", render.CSS)
                  if selector in [part.strip() for part in selectors.split(",")]]
        matches = [match for body in blocks for match in re.finditer(
            r"background\s*:\s*color-mix\(in srgb,\s*" + re.escape(colour)
            + r"\s+(\d+(?:\.\d+)?)%,\s*transparent\)", body)]
        self.assertEqual(len(matches), 1, selector)
        return float(matches[0].group(1)) / 100

    def test_body_and_secondary_text_meet_contrast_in_both_themes(self):
        for theme, declarations in self.themes().items():
            for foreground in ("fg", "muted"):
                for background in ("bg", "surface", "surface-2", "surface-3"):
                    with self.subTest(theme=theme, foreground=foreground, background=background):
                        self.assertGreaterEqual(self.contrast(self.colour(declarations, foreground),
                                                             self.colour(declarations, background)), 4.5)

    def test_links_and_current_navigation_meet_contrast_in_both_themes(self):
        for theme, declarations in self.themes().items():
            for background in ("bg", "surface", "surface-2", "accent-soft"):
                with self.subTest(theme=theme, background=background):
                    self.assertGreaterEqual(self.contrast(self.colour(declarations, "accent"),
                                                         self.colour(declarations, background)), 4.5)

    def test_verdict_chips_meet_contrast_on_matrix_cells_in_both_themes(self):
        chip_share = self.tint_share(".chip", "currentColor")
        cell_shares = {name: self.tint_share("td.lv-" + level, "var(--" + name + ")")
                       for name, level in (("ok", "ok"), ("weak", "weak"), ("failed", "failed"))}
        cell_shares["na"] = 0
        for theme, declarations in self.themes().items():
            for name, cell_share in cell_shares.items():
                with self.subTest(theme=theme, verdict=name):
                    ink = self.colour(declarations, name + "-ink")
                    cell = self.mix(self.colour(declarations, name),
                                    self.colour(declarations, "surface"), cell_share)
                    chip = self.mix(ink, cell, chip_share)
                    self.assertGreaterEqual(self.contrast(ink, chip), 4.5)

    def test_before_and_after_labels_meet_contrast_on_their_tint_in_both_themes(self):
        share = self.tint_share(".state", "currentColor")
        for theme, declarations in self.themes().items():
            for ink in ("muted", "cite-ink"):
                for background in ("surface", "surface-2"):
                    with self.subTest(theme=theme, ink=ink, background=background):
                        colour = self.colour(declarations, ink)
                        tint = self.mix(colour, self.colour(declarations, background), share)
                        self.assertGreaterEqual(self.contrast(colour, tint), 4.5)

    def test_checked_change_marks_toggle_meets_contrast_in_both_themes(self):
        share = self.tint_share(".m-marks:checked~.idiff-bar .toggle", "var(--change)")
        for theme, declarations in self.themes().items():
            for background in ("surface", "surface-2"):
                with self.subTest(theme=theme, background=background):
                    tint = self.mix(self.colour(declarations, "change"), self.colour(declarations, background), share)
                    self.assertGreaterEqual(self.contrast(self.colour(declarations, "change-ink"), tint), 4.5)

    def test_change_marker_colour_comes_from_the_theme_tokens(self):
        # One definition per theme: a literal elsewhere would escape the dark-theme value.
        outside = render.CSS.replace(render.LIGHT, "").replace(render.DARK, "")
        self.assertNotIn("#e6007e", outside.lower())
        self.assertNotIn("#c0006a", outside.lower())


@unittest.skipUnless(shutil.which("node"), "node not installed; report HTML is tested without it")
class PrintDetails(unittest.TestCase):
    """Printing includes collapsed evidence without changing the reader's view."""

    def run_script(self, assertions):
        # Execute the production script and dispatch real event names to small DOM
        # doubles. Test open state transitions, not the implementation's source text.
        harness = r'''
const assert=require("assert"),vm=require("vm"),fs=require("fs");
const script=JSON.parse(fs.readFileSync(0,"utf8")),windowEvents={},documentEvents={};
const details=[];
function listen(events,name,fn){(events[name]||(events[name]=[])).push(fn);}
function fire(name){(windowEvents[name]||[]).forEach(fn=>fn({type:name}));}
function detail(open,parent=null){const item={open,parentElement:parent};details.push(item);return item;}
function states(){return details.map(item=>item.open);}
const document={documentElement:{classList:{add(){}},removeAttribute(){},setAttribute(){}},
  querySelector(){return null;},
  querySelectorAll(selector){
    if(selector==="details")return details;
    if(selector==="details:not([open])")return details.filter(item=>!item.open);
    if(selector==="details[open]")return details.filter(item=>item.open);
    return [];
  },
  getElementById(){return null;},addEventListener(name,fn){listen(documentEvents,name,fn);}};
const window={innerHeight:800,addEventListener(name,fn){listen(windowEvents,name,fn);}};
vm.runInNewContext(script,{document,window,location:{href:""},
  requestAnimationFrame(fn){fn();},setTimeout,console});
'''
        result = subprocess.run([shutil.which("node"), "-e", harness + assertions],
                                input=json.dumps(render.SCRIPT), text=True,
                                capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_print_expands_all_nested_details_and_restores_the_readers_view(self):
        self.run_script(r'''
// querySelectorAll includes nested details, even inside a collapsed parent.
const parent=detail(false),nestedClosed=detail(false,parent),nestedOpen=detail(true,parent),open=detail(true);
const original=states();
fire("beforeprint");
assert.deepStrictEqual(states(),[true,true,true,true],"collapsed evidence must appear in print");
fire("afterprint");
assert.deepStrictEqual(states(),original,"printing must preserve the reader's expanded sections");
''')

    def test_repeated_print_events_preserve_the_original_snapshot(self):
        self.run_script(r'''
detail(false);detail(true);detail(false);
const original=states();
fire("beforeprint");fire("beforeprint");
assert.deepStrictEqual(states(),[true,true,true]);
fire("afterprint");
assert.deepStrictEqual(states(),original,"duplicate beforeprint must not overwrite the saved state");
fire("afterprint");
assert.deepStrictEqual(states(),original,"duplicate afterprint must be harmless");
// A later print uses the reader's new view, not the state from the first print.
details[0].open=true;details[1].open=false;
const next=states();
fire("beforeprint");
assert.deepStrictEqual(states(),[true,true,true]);
fire("afterprint");
assert.deepStrictEqual(states(),next);
''')

    def test_unpaired_afterprint_and_empty_reports_are_harmless(self):
        self.run_script(r'''
fire("afterprint");fire("beforeprint");fire("beforeprint");fire("afterprint");
detail(false);detail(true);
fire("afterprint");
assert.deepStrictEqual(states(),[false,true]);
fire("beforeprint");
assert.deepStrictEqual(states(),[true,true],"an empty earlier print must not block later expansion");
fire("afterprint");
assert.deepStrictEqual(states(),[false,true]);
''')

    def test_print_button_uses_the_same_expansion_and_restoration(self):
        self.run_script(r'''
detail(false);detail(true);
const original=states();let printed=false;
window.print=function(){
  fire("beforeprint");
  assert.deepStrictEqual(states(),[true,true],"the print button must include collapsed details");
  printed=true;fire("afterprint");
};
const button={getAttribute(name){return name==="data-act"?"print":null;},
  closest(selector){return selector==="[data-act]"?this:null;}};
documentEvents.click.forEach(fn=>fn({target:button,button:0}));
assert(printed,"the report print action must open the print dialog");
assert.deepStrictEqual(states(),original);
''')


if __name__ == "__main__":
    unittest.main()
