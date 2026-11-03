"""Report presentation behaviour that does not need a browser or npm packages."""
import json
import shutil
import subprocess
import unittest

import test_pipeline as fixtures  # adds the production scripts to sys.path

import render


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
