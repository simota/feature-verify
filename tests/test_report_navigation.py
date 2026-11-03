"""Exercise report navigation with the production script and a small, offline DOM."""
import json
import shutil
import subprocess
import unittest

import test_pipeline as fixtures  # adds the production scripts to sys.path

import render


DOM = r'''
const assert=require("assert"),vm=require("vm"),fs=require("fs");
const script=JSON.parse(fs.readFileSync(0,"utf8"));
const windowEvents={},documentEvents={};
function listen(events,name,fn){(events[name]||(events[name]=[])).push(fn);}
function event(type,target,extra={}){return Object.assign({type,target,button:0,
  ctrlKey:false,metaKey:false,shiftKey:false,altKey:false,defaultPrevented:false,
  preventDefault(){this.defaultPrevented=true;},stopPropagation(){}},extra);}
function fireWindow(type){(windowEvents[type]||[]).forEach(fn=>fn(event(type,window)));}
function descendants(node){return node.children.flatMap(child=>[child,...descendants(child)]);}
function simple(node,selector){
  if(selector.includes(":target")){
    if("#"+node.id!==location.hash)return false;
    selector=selector.replace(":target","");
  }
  const not=selector.match(/:not\(([^)]+)\)/);
  if(not){if(simple(node,not[1]))return false;selector=selector.replace(not[0],"");}
  const attributes=[...selector.matchAll(/\[([^\]]+)\]/g)];
  for(const match of attributes){
    const parts=match[1].match(/^([^\s=^]+)(?:(\^?=)["']?([^"']*)["']?)?$/);
    if(!parts)throw Error("Unsupported attribute selector: "+match[0]);
    const actual=node.getAttribute(parts[1]);
    if(actual===null)return false;
    if(parts[2]==="="&&actual!==parts[3])return false;
    if(parts[2]==="^="&&!actual.startsWith(parts[3]))return false;
    selector=selector.replace(match[0],"");
  }
  const id=selector.match(/#([\w-]+)/);if(id&&node.id!==id[1])return false;
  for(const c of selector.matchAll(/\.([\w-]+)/g))if(!node.classList.contains(c[1]))return false;
  const tag=selector.match(/^[\w-]+/);return !tag||node.tagName===tag[0].toUpperCase();
}
function matches(node,selector){return selector.split(",").some(part=>{
  const words=part.trim().split(/\s+(?![^\[]*\])/);let current=node;
  if(!simple(current,words.pop()))return false;
  while(words.length){const wanted=words.pop();current=current.parentElement;
    while(current&&!simple(current,wanted))current=current.parentElement;
    if(!current)return false;
  }return true;
});}
class Element{
  constructor(tag,attrs={}){
    this.tagName=tag.toUpperCase();this.attributes={...attrs};this.children=[];
    this.parentElement=null;this.value="";this.checked=false;this.open=false;this._text="";
    this.events={};this.style={setProperty(){}};
    this.classList={
      contains:name=>(this.attributes.class||"").split(/\s+/).includes(name),
      add:(...names)=>{this.attributes.class=[...new Set((this.attributes.class||"").split(/\s+/).filter(Boolean).concat(names))].join(" ");},
      remove:(...names)=>{this.attributes.class=(this.attributes.class||"").split(/\s+/).filter(n=>!names.includes(n)).join(" ");},
      toggle:(name,on)=>{if(on===undefined)on=!this.classList.contains(name);
        if(on)this.classList.add(name);else this.classList.remove(name);return on;}
    };
  }
  get id(){return this.attributes.id||"";}
  set id(value){this.attributes.id=value;}
  get className(){return this.attributes.class||"";}
  set className(value){this.attributes.class=value;}
  get textContent(){return this._text+this.children.map(c=>c.textContent).join("");}
  set textContent(value){this._text=String(value);this.children=[];}
  get firstChild(){return this.children[0]||null;}
  get offsetParent(){return this.classList.contains("is-filtered")?null:document.body;}
  get inert(){return this.hasAttribute("inert");}
  set inert(value){if(value)this.setAttribute("inert","");else this.removeAttribute("inert");}
  getAttribute(name){return Object.prototype.hasOwnProperty.call(this.attributes,name)?String(this.attributes[name]):null;}
  hasAttribute(name){return Object.prototype.hasOwnProperty.call(this.attributes,name);}
  setAttribute(name,value){this.attributes[name]=String(value);}
  removeAttribute(name){delete this.attributes[name];}
  appendChild(child){if(child.parentElement)child.parentElement.children=child.parentElement.children.filter(c=>c!==child);
    this.children.push(child);child.parentElement=this;return child;}
  contains(node){return node===this||descendants(this).includes(node);}
  matches(selector){return matches(this,selector);}
  closest(selector){let node=this;while(node){if(matches(node,selector))return node;node=node.parentElement;}return null;}
  querySelectorAll(selector){return descendants(this).filter(node=>matches(node,selector));}
  querySelector(selector){return this.querySelectorAll(selector)[0]||null;}
  addEventListener(name,fn){listen(this.events,name,fn);}
  removeEventListener(name,fn){this.events[name]=(this.events[name]||[]).filter(f=>f!==fn);}
  focus(){document.activeElement=this;}
  scrollIntoView(){this.scrolled=true;}
  getBoundingClientRect(){return {top:100,bottom:400};}
}
const root=new Element("html"),body=root.appendChild(new Element("body"));
const document={documentElement:root,body,activeElement:body,
  querySelectorAll(selector){return root.querySelectorAll(selector);},
  querySelector(selector){return root.querySelector(selector);},
  getElementById(id){return descendants(root).find(node=>node.id===id)||null;},
  createElement(tag){return new Element(tag);},
  addEventListener(name,fn){listen(documentEvents,name,fn);}};
const location={hash:"",href:"file:///report/dashboard.html",replace(value){this.hash=value;}};
const window={innerHeight:800,scrollY:0,location,scrollTo(){},
  addEventListener(name,fn){listen(windowEvents,name,fn);}};
function historyURL(url){if(url){const value=String(url);location.href=value;
  location.hash=value.includes("#")?"#"+value.split("#").slice(1).join("#"):"";}}
const history={replaceState(_state,_title,url){historyURL(url);},
  pushState(_state,_title,url){historyURL(url);}};
function element(tag,attrs={},parent=body){return parent.appendChild(new Element(tag,attrs));}
const skip=element("a",{href:"#report-main",class:"skip-link"});
const top=element("header",{class:"top"}),shell=element("div",{class:"shell"});
const topButton=element("button",{class:"to-top","data-act":"top"});
const nav=element("nav",{},shell),main=element("main",{id:"report-main"},shell);
const search=element("input",{"data-search":"criteria"},main);
const allButton=element("button",{"data-vf":"all"},main);
const issuesButton=element("button",{"data-vf":"issues"},main);
const resetButton=element("button",{"data-act":"reset-criteria"},main);
const count=element("p",{"data-count":"criteria","data-label":"{shown}/{total}"},main);
const empty=element("p",{"data-empty":"criteria","data-label":"No matches"},main);
const table=element("table",{},main),tbody=element("tbody",{},table);
const rows=[],cards=[],navLinks=[];
for(const [id,verdict,text] of [["AC-001","Verified","cart total"],
    ["AC-002","Failed","coupon rejected"],["AC-003","Unverified","shipping estimate"]]){
  rows.push(element("tr",{"data-cid":id,"data-verdict":verdict,"data-text":id.toLowerCase()+" "+text},tbody));
  cards.push(element("section",{id,class:"crit"},main));
  navLinks.push(element("a",{href:"#"+id,class:"cl"},nav));
}
const attention=element("a",{href:"#AC-002"},main);
const outer=element("details",{},cards[1]),inner=element("details",{},outer);
const deep=element("pre",{id:"ART-001"},inner);
const deepLink=element("a",{href:"#ART-001"},main);
const evidenceKind=element("select",{"data-ef":"kind"},main);
const evidenceSearch=element("input",{"data-ef":"q"},main);
const uncited=element("input",{"data-ef":"uncited"},main);
const broken=element("input",{"data-ef":"broken"},main);
const evidenceCount=element("p",{"data-count":"evidence","data-label":"{shown}/{total}"},main);
const evidenceEmpty=element("p",{"data-empty":"evidence","data-label":"No evidence matches"},main);
const resetEvidence=element("button",{"data-act":"reset-evidence"},main);
const evidenceTable=element("table",{},main),evidenceBody=element("tbody",{},evidenceTable);
const evidenceRows=[];
for(const [id,kind,unused,changed,text] of [["ART-002","screenshot","1","0","alpha screenshot"],
    ["ART-003","log","0","1","beta log"],["ART-004","screenshot","0","0","gamma screenshot"]]){
  const row=element("tr",{id,"data-kind":kind,"data-uncited":unused,"data-broken":changed},evidenceBody);
  row.textContent=text;evidenceRows.push(row);
}
const artifactLink=element("a",{href:"#ART-002"},main);
const opener=element("a",{href:"#lb-ART-001"},main);
const firstBox=element("div",{id:"lb-ART-001",class:"lb",role:"dialog"});
const firstClose=element("a",{href:"#close"},firstBox);
const secondBox=element("div",{id:"lb-ART-002",class:"lb",role:"dialog"});
const secondClose=element("a",{href:"#close"},secondBox);
const diffWrapper=element("div",{class:"idiff"},main);
const diffOpener=element("a",{href:"#lb-diff-1"},diffWrapper);
const diffBox=element("div",{id:"lb-diff-1",class:"lb",role:"dialog"},diffWrapper);
const diffClose=element("a",{href:"#close"},diffBox);
function click(target,extra={}){const e=event("click",target,extra);
  (target.events.click||[]).forEach(fn=>fn(e));(documentEvents.click||[]).forEach(fn=>fn(e));return e;}
function keydown(key,extra={}){const e=event("keydown",document.activeElement,Object.assign({key},extra));
  (documentEvents.keydown||[]).forEach(fn=>fn(e));return e;}
function input(value){search.value=value;(search.events.input||[]).forEach(fn=>fn(event("input",search)));}
function change(field){(field.events.change||[]).forEach(fn=>fn(event("change",field)));}
function shown(){return rows.filter(row=>!row.classList.contains("is-filtered")).map(row=>row.getAttribute("data-cid"));}
function evidenceShown(){return evidenceRows.filter(row=>!row.classList.contains("is-filtered")).map(row=>row.id);}
function focusIs(expected,message="focus should move to the expected element"){
  assert(document.activeElement===expected,message+" (actual: "+document.activeElement.tagName+"#"+document.activeElement.id+")");}
function start(){vm.runInNewContext(script,{document,window,location,history,
  requestAnimationFrame(fn){fn();},setTimeout(fn){fn();return 1;},clearTimeout(){},console,navigator:{}});}
'''


@unittest.skipUnless(shutil.which("node"), "node not installed; report HTML is tested without it")
class ReportNavigation(unittest.TestCase):
    def run_script(self, assertions, before=""):
        result = subprocess.run([shutil.which("node"), "-e", DOM + before + "\nstart();\n" + assertions],
                                input=json.dumps(render.SCRIPT), text=True,
                                capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_search_reports_count_and_reset_restores_rows_cards_and_navigation(self):
        self.run_script(r'''
assert.strictEqual(count.textContent,"3/3");
input("  COUPON  ");
assert.deepStrictEqual(shown(),["AC-002"]);
assert.strictEqual(count.textContent,"1/3");
assert(cards[0].classList.contains("is-filtered"));
assert(navLinks[0].classList.contains("is-filtered"));
input("does not exist");
assert.deepStrictEqual(shown(),[]);
assert.strictEqual(count.textContent,"0/3");
assert.strictEqual(empty.textContent,"No matches");
click(resetButton);
assert.strictEqual(search.value,"");
assert.deepStrictEqual(shown(),["AC-001","AC-002","AC-003"]);
assert.strictEqual(count.textContent,"3/3");
assert.strictEqual(empty.textContent,"");
assert(cards.every(card=>!card.classList.contains("is-filtered")));
assert(navLinks.every(link=>!link.classList.contains("is-filtered")));
assert.strictEqual(allButton.getAttribute("aria-pressed"),"true");
''')

    def test_verdict_and_search_combine_and_reset_clears_both(self):
        self.run_script(r'''
click(issuesButton);
assert.deepStrictEqual(shown(),["AC-002","AC-003"]);
assert.strictEqual(count.textContent,"2/3");
input("shipping");
assert.deepStrictEqual(shown(),["AC-003"]);
assert.strictEqual(count.textContent,"1/3");
click(resetButton);
assert.deepStrictEqual(shown(),["AC-001","AC-002","AC-003"]);
assert.strictEqual(issuesButton.getAttribute("aria-pressed"),"false");
''')

    def test_attention_link_reveals_a_filtered_criterion_and_focuses_it(self):
        self.run_script(r'''
input("cart");
assert(cards[1].classList.contains("is-filtered"));
click(attention);
assert(!cards[1].classList.contains("is-filtered"));
assert.strictEqual(search.value,"");
focusIs(cards[1]);
assert.strictEqual(count.textContent,"3/3");
''')

    def test_hashchange_reveals_hidden_criterion_and_nested_evidence(self):
        self.run_script(r'''
input("cart");
location.hash="#ART-001";fireWindow("hashchange");
assert(!cards[1].classList.contains("is-filtered"));
assert(outer.open&&inner.open,"deep links must open every ancestor disclosure");
focusIs(deep);
assert.strictEqual(count.textContent,"3/3");
''')

    def test_initial_deep_link_opens_disclosures(self):
        self.run_script(r'''
assert(outer.open&&inner.open);
focusIs(deep);
''', before='location.hash="#ART-001";')

    def test_unknown_or_malformed_fragment_does_not_break_filters(self):
        self.run_script(r'''
for(const hash of ["#missing","#%E0%A4%A",""]){location.hash=hash;fireWindow("hashchange");}
input("coupon");
assert.deepStrictEqual(shown(),["AC-002"]);
click(resetButton);assert.strictEqual(count.textContent,"3/3");
''')

    def test_modified_click_preserves_the_readers_filter_and_focus(self):
        self.run_script(r'''
input("cart");const focus=document.activeElement;
const e=click(attention,{ctrlKey:true});
assert(!e.defaultPrevented,"modified links retain the browser's native navigation");
assert(cards[1].classList.contains("is-filtered"));
assert.strictEqual(search.value,"cart");
focusIs(focus);
''')

    def test_evidence_filters_report_count_and_reset_without_changing_criteria(self):
        self.run_script(r'''
assert.strictEqual(evidenceCount.textContent,"3/3");
input("coupon");
evidenceKind.value="screenshot";change(evidenceKind);
assert.deepStrictEqual(evidenceShown(),["ART-002","ART-004"]);
assert.strictEqual(evidenceCount.textContent,"2/3");
uncited.checked=true;change(uncited);
assert.deepStrictEqual(evidenceShown(),["ART-002"]);
assert.strictEqual(evidenceCount.textContent,"1/3");
broken.checked=true;change(broken);
assert.deepStrictEqual(evidenceShown(),[]);
assert.strictEqual(evidenceCount.textContent,"0/3");
assert.strictEqual(evidenceEmpty.textContent,"No evidence matches");
evidenceSearch.value="gamma";change(evidenceSearch);
click(resetEvidence);
assert.strictEqual(evidenceKind.value,"");assert.strictEqual(evidenceSearch.value,"");
assert(!uncited.checked&&!broken.checked);
assert.deepStrictEqual(evidenceShown(),["ART-002","ART-003","ART-004"]);
assert.strictEqual(evidenceCount.textContent,"3/3");assert.strictEqual(evidenceEmpty.textContent,"");
focusIs(evidenceSearch);
assert.deepStrictEqual(shown(),["AC-002"],"resetting evidence must preserve the independent criteria filter");
''')

    def test_evidence_anchor_reveals_a_filtered_row_without_changing_criteria(self):
        self.run_script(r'''
input("cart");evidenceKind.value="log";change(evidenceKind);
assert(evidenceRows[0].classList.contains("is-filtered"));
click(artifactLink);
assert(!evidenceRows[0].classList.contains("is-filtered"));
assert.strictEqual(evidenceKind.value,"");
assert.strictEqual(evidenceCount.textContent,"3/3");
focusIs(evidenceRows[0]);
assert.deepStrictEqual(shown(),["AC-001"]);
''')

    def test_lightbox_escape_restores_opener_and_original_background_inert_state(self):
        self.run_script(r'''
top.inert=true;opener.focus();
click(opener);fireWindow("hashchange");
focusIs(firstClose);
assert(root.classList.contains("modal-open"));
assert(top.inert&&shell.inert&&skip.inert&&topButton.inert);
const e=keydown("Escape");fireWindow("hashchange");
assert(e.defaultPrevented);
focusIs(opener);
assert(!root.classList.contains("modal-open"));
assert(top.inert,"the report must preserve pre-existing inert state");
assert(!shell.inert&&!skip.inert&&!topButton.inert);
''')

    def test_lightbox_history_navigation_focuses_the_current_target(self):
        self.run_script(r'''
opener.focus();click(opener);fireWindow("hashchange");
location.hash="#AC-001";fireWindow("hashchange");
focusIs(cards[0],"a normal hash target takes precedence over the opener");
assert(!shell.inert);assert(!root.classList.contains("modal-open"));
location.hash="#lb-ART-001";fireWindow("hashchange");
focusIs(firstClose);
assert(shell.inert);assert(root.classList.contains("modal-open"));
location.hash="#close";fireWindow("hashchange");
assert(!shell.inert);assert(!root.classList.contains("modal-open"));
''')

    def test_lightbox_image_switch_keeps_focus_trapped_and_restores_on_close(self):
        self.run_script(r'''
opener.focus();click(opener);fireWindow("hashchange");
focusIs(firstClose);
assert(keydown("Tab").defaultPrevented);focusIs(firstClose);
assert(keydown("ArrowRight").defaultPrevented);fireWindow("hashchange");
assert.strictEqual(location.hash,"#lb-ART-002");
focusIs(secondClose);assert(shell.inert);
assert(keydown("Tab",{shiftKey:true}).defaultPrevented);focusIs(secondClose);
click(secondClose);fireWindow("hashchange");
focusIs(opener);assert(!shell.inert);
''')

    def test_direct_lightbox_link_returns_focus_to_main_when_closed(self):
        self.run_script(r'''
focusIs(firstClose);
assert(shell.inert);
click(firstClose);fireWindow("hashchange");
focusIs(main,"a direct image URL has no opener to restore");
assert(!shell.inert);assert(!root.classList.contains("modal-open"));
''', before='location.hash="#lb-ART-001";')

    def test_nested_difference_lightbox_stays_interactive_while_background_is_inert(self):
        self.run_script(r'''
diffOpener.focus();click(diffOpener);fireWindow("hashchange");
assert(shell.inert,"the report behind the image should be inert");
assert(!diffBox.closest("[inert]"),"a nested difference image must not be made inert with its background");
focusIs(diffClose);
assert(keydown("Tab").defaultPrevented);focusIs(diffClose);
keydown("Escape");fireWindow("hashchange");
focusIs(diffOpener);assert(!shell.inert);
''')


if __name__ == "__main__":
    unittest.main()
