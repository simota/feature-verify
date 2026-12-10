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
function fireWindow(type){if(type==="hashchange")targetHash=location.hash;
  (windowEvents[type]||[]).forEach(fn=>fn(event(type,window)));}
function descendants(node){return node.children.flatMap(child=>[child,...descendants(child)]);}
function simple(node,selector){
  if(selector.includes(":target")){
    if("#"+node.id!==targetHash)return false;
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
  get tBodies(){return this.children.filter(child=>child.tagName==="TBODY");}
  get cells(){return this.children.filter(child=>child.tagName==="TD"||child.tagName==="TH");}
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
let targetHash="";
const location={_hash:"",href:"file:///report/dashboard.html",
  get hash(){return this._hash;},set hash(value){this._hash=value;targetHash=value;},
  replace(value){this.hash=value;}};
const window={innerHeight:800,scrollX:0,scrollY:0,location,scrollTo(x,y){this.scrollX=x;this.scrollY=y;},
  addEventListener(name,fn){listen(windowEvents,name,fn);}};
// History API URL writes do not perform native fragment navigation or change CSS :target.
function historyURL(url,navigate=false){if(url){const value=new URL(String(url),location.href);location.href=value.href;
  if(navigate)location.hash=value.hash;else location._hash=value.hash;}}
const historyEntries=[{url:location.href,state:null}];let historyIndex=0;
const history={get state(){return historyEntries[historyIndex].state;},
  replaceState(state,_title,url){historyURL(url);historyEntries[historyIndex]={url:location.href,state};},
  pushState(state,_title,url){historyEntries[historyIndex].url=location.href.split("#")[0]+location.hash;
    historyEntries.splice(historyIndex+1);historyURL(url);historyEntries.push({url:location.href,state});historyIndex++;},
  back(){if(historyIndex>0){historyIndex--;historyURL(historyEntries[historyIndex].url,true);}},
  forward(){if(historyIndex<historyEntries.length-1){historyIndex++;historyURL(historyEntries[historyIndex].url,true);}}};
const stored={};const sessionStorage={getItem(key){return stored[key]||null;},setItem(key,value){stored[key]=value;}};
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
function start(){targetHash=location.hash;vm.runInNewContext(script,{document,window,location,history,sessionStorage,
  requestAnimationFrame(fn){fn();},setTimeout(fn){fn();return 1;},clearTimeout(){},console,navigator:{}});}
'''

SORTABLE = r'''
// These are real sortable tables in the production script, including their
// tbody/cells APIs. The navigation-only fixture above deliberately has none.
const stamp=element("meta",{name:"feature-verify-source",content:"sha256:record-one"});
const memory=element("p",{"data-view-memory":""});memory.hidden=true;
table.classList.add("sortable");table.setAttribute("data-table","criteria");
const headings=element("thead",{},table),headingRow=element("tr",{},headings);
const idHeading=element("th",{},headingRow);idHeading.textContent="ID";
const verdictHeading=element("th",{},headingRow);verdictHeading.textContent="Verdict";
rows.forEach((row,index)=>{element("td",{},row).textContent=row.getAttribute("data-cid");
  element("td",{"data-sort":[3,0,2][index]},row).textContent=row.getAttribute("data-verdict");});
evidenceTable.classList.add("sortable");evidenceTable.setAttribute("data-table","evidence");
const evHeadingRow=element("tr",{},element("thead",{},evidenceTable));
const evId=element("th",{},evHeadingRow);evId.textContent="ID";
const evSize=element("th",{},evHeadingRow);evSize.textContent="Bytes";
evidenceRows.forEach((row,index)=>{element("td",{},row).textContent=row.id;
  element("td",{"data-sort":[10,2,2][index]},row).textContent=String([10,2,2][index])+" bytes";});
function picker(name){const select=element("select",{"data-sort-table":name});
  for(const value of ["","0:asc","0:desc","1:asc","1:desc"]){element("option",{value},select).textContent=value||"Recorded order";}
  return select;}
const criteriaSort=picker("criteria"),evidenceSort=picker("evidence");
for(const value of ["","log","screenshot"]){element("option",{value},evidenceKind).textContent=value;}
const storageKey="feature-verify-view:file:///report/dashboard.html:sha256:record-one";
function criterionOrder(){return tbody.children.map(row=>row.getAttribute("data-cid"));}
function evidenceOrder(){return evidenceBody.children.map(row=>row.id);}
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

    def test_image_controls_work_without_native_hashchange_after_history_api_updates(self):
        self.run_script(r'''
// pushState/replaceState change the URL but do not dispatch hashchange or update CSS :target.
opener.focus();click(opener);
assert.strictEqual(location.hash,"#lb-ART-001");assert.strictEqual(document.querySelector(".lb:target"),null);
focusIs(firstClose);assert(keydown("Tab").defaultPrevented);focusIs(firstClose);
assert(keydown("ArrowRight").defaultPrevented);
assert.strictEqual(location.hash,"#lb-ART-002");focusIs(secondClose);
assert(keydown("Tab",{shiftKey:true}).defaultPrevented);focusIs(secondClose);
assert(keydown("Escape").defaultPrevented);fireWindow("hashchange");
focusIs(opener);assert(!shell.inert);assert(!root.classList.contains("modal-open"));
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

    def test_sort_cycles_ascending_descending_and_recorded_order(self):
        self.run_script(r'''
const original=criterionOrder();
click(verdictHeading.querySelector("button"));
assert.deepStrictEqual(criterionOrder(),["AC-002","AC-003","AC-001"]);
assert.strictEqual(verdictHeading.getAttribute("aria-sort"),"ascending");
assert.strictEqual(criteriaSort.value,"1:asc");
click(verdictHeading.querySelector("button"));
assert.deepStrictEqual(criterionOrder(),["AC-001","AC-003","AC-002"]);
assert.strictEqual(criteriaSort.value,"1:desc");
click(verdictHeading.querySelector("button"));
assert.deepStrictEqual(criterionOrder(),original);
assert.strictEqual(verdictHeading.getAttribute("aria-sort"),null);
assert.strictEqual(criteriaSort.value,"");
''', before=SORTABLE)

    def test_native_sort_control_handles_numbers_and_equal_values_stably(self):
        self.run_script(r'''
evidenceSort.value="1:asc";change(evidenceSort);
assert.deepStrictEqual(evidenceOrder(),["ART-003","ART-004","ART-002"]);
assert.strictEqual(evSize.getAttribute("aria-sort"),"ascending");
evidenceSort.value="1:desc";change(evidenceSort);
assert.deepStrictEqual(evidenceOrder(),["ART-002","ART-003","ART-004"]);
evidenceSort.value="";change(evidenceSort);
assert.deepStrictEqual(evidenceOrder(),["ART-002","ART-003","ART-004"]);
''', before=SORTABLE)

    def test_sort_headers_keep_static_print_labels_outside_interactive_buttons(self):
        self.run_script(r'''
for(const [heading,label] of [[idHeading,"ID"],[verdictHeading,"Verdict"],[evId,"ID"],[evSize,"Bytes"]]){
  const text=heading.querySelector(".print-sort-label");
  assert(text,"every enhanced header needs text that a repeated print header can render");
  assert.strictEqual(text.textContent,label);assert(!text.closest("button"));
}
click(verdictHeading.querySelector("button"));
assert.deepStrictEqual(criterionOrder(),["AC-002","AC-003","AC-001"]);
assert.strictEqual(verdictHeading.querySelector(".print-sort-label").textContent,"Verdict");
''', before=SORTABLE)

    def test_reset_restores_recorded_order_without_changing_the_other_view(self):
        self.run_script(r'''
criteriaSort.value="1:asc";change(criteriaSort);input("coupon");
evidenceSort.value="0:desc";change(evidenceSort);evidenceKind.value="log";change(evidenceKind);
click(resetButton);
assert.deepStrictEqual(criterionOrder(),["AC-001","AC-002","AC-003"]);
assert.deepStrictEqual(shown(),["AC-001","AC-002","AC-003"]);
assert.strictEqual(evidenceKind.value,"log");assert.strictEqual(evidenceSort.value,"0:desc");
input("shipping");click(resetEvidence);
assert.deepStrictEqual(evidenceOrder(),["ART-002","ART-003","ART-004"]);
assert.deepStrictEqual(evidenceShown(),["ART-002","ART-003","ART-004"]);
assert.deepStrictEqual(shown(),["AC-003"]);
''', before=SORTABLE)

    def test_saved_view_restores_filters_order_and_their_visible_feedback(self):
        self.run_script(r'''
assert.strictEqual(search.value,"shipping");assert.deepStrictEqual(shown(),["AC-003"]);
assert.strictEqual(count.textContent,"1/3");assert.strictEqual(issuesButton.getAttribute("aria-pressed"),"true");
assert.deepStrictEqual(criterionOrder(),["AC-002","AC-003","AC-001"]);
assert.strictEqual(criteriaSort.value,"1:asc");assert.strictEqual(verdictHeading.getAttribute("aria-sort"),"ascending");
assert.strictEqual(evidenceKind.value,"screenshot");assert(uncited.checked);
assert.deepStrictEqual(evidenceShown(),["ART-002"]);assert.strictEqual(evidenceSort.value,"0:desc");
assert(!memory.hidden);
click(resetButton);const saved=JSON.parse(stored[storageKey]);
assert.strictEqual(saved.criteria.query,"");assert.strictEqual(saved.criteria.sort,"");
assert.strictEqual(saved.evidence.sort,"0:desc");
''', before=SORTABLE + r'''
stored[storageKey]=JSON.stringify({version:1,criteria:{query:"shipping",verdict:"issues",sort:"1:asc"},
 evidence:{query:"",kind:"screenshot",uncited:true,broken:false,sort:"0:desc"}});
''')

    def test_invalid_saved_types_values_and_sort_columns_fall_back_safely(self):
        self.run_script(r'''
assert.strictEqual(search.value,"");assert.strictEqual(evidenceSearch.value,"");
assert.strictEqual(criteriaSort.value,"");assert.strictEqual(evidenceSort.value,"");
assert.strictEqual(evidenceKind.value,"");assert(!uncited.checked&&!broken.checked);
assert.deepStrictEqual(shown(),["AC-001","AC-002","AC-003"]);
assert.deepStrictEqual(evidenceShown(),["ART-002","ART-003","ART-004"]);
input("coupon");assert.deepStrictEqual(shown(),["AC-002"]);
''', before=SORTABLE + r'''
stored[storageKey]=JSON.stringify({version:1,criteria:{query:{bad:true},verdict:"all<script>",sort:"10000:asc"},
 evidence:{query:[],kind:"<script>",uncited:"true",broken:1,sort:"1:drop-table"}});
''')

    def test_corrupt_unavailable_or_other_record_storage_never_blocks_controls(self):
        for setup in (
            'stored[storageKey]="not JSON";',
            'stored[storageKey]=JSON.stringify(["not an object"]);',
            'stored[storageKey+"-different-record"]=JSON.stringify({version:1,criteria:{query:"missing"}});',
            'stored[storageKey.replace("/report/","/other/")]=JSON.stringify({version:1,criteria:{query:"missing"}});',
            'sessionStorage.getItem=function(){throw Error("storage denied");};sessionStorage.setItem=function(){throw Error("storage denied");};',
        ):
            with self.subTest(setup=setup):
                self.run_script(r'''
assert.deepStrictEqual(shown(),["AC-001","AC-002","AC-003"]);
input("coupon");assert.deepStrictEqual(shown(),["AC-002"]);
evidenceSort.value="1:asc";change(evidenceSort);
assert.deepStrictEqual(evidenceOrder(),["ART-003","ART-004","ART-002"]);
''', before=SORTABLE + setup)

    def test_image_close_restores_original_fragment_scroll_and_focus(self):
        self.run_script(r'''
location.hash="#AC-002";window.scrollY=1290;window.scrollX=0;opener.focus();
click(opener);fireWindow("hashchange");
keydown("ArrowRight");fireWindow("hashchange");
assert.strictEqual(location.hash,"#lb-ART-002");
keydown("Escape");fireWindow("hashchange");
assert.strictEqual(location.hash,"#AC-002");assert.strictEqual(window.scrollY,1290);
focusIs(opener);assert(!shell.inert);
''')

    def test_browser_back_from_image_returns_to_the_opening_location(self):
        self.run_script(r'''
location.hash="#evidence";window.scrollY=2400;opener.focus();
click(opener);fireWindow("hashchange");history.back();fireWindow("hashchange");
assert.strictEqual(location.hash,"#evidence");assert.strictEqual(window.scrollY,2400);
focusIs(opener);assert(!shell.inert);
''')

    def test_browser_forward_to_an_image_keeps_its_original_return_location(self):
        self.run_script(r'''
location.hash="#AC-002";window.scrollX=20;window.scrollY=1290;opener.focus();
click(opener);fireWindow("hashchange");keydown("Escape");fireWindow("hashchange");
assert.strictEqual(location.hash,"#AC-002");focusIs(opener);
history.forward();fireWindow("hashchange");
assert.strictEqual(location.hash,"#lb-ART-001");focusIs(firstClose);assert(shell.inert);
keydown("ArrowRight");fireWindow("hashchange");focusIs(secondClose);
window.scrollX=0;window.scrollY=0;click(secondClose);fireWindow("hashchange");
assert.strictEqual(location.hash,"#AC-002");assert.strictEqual(window.scrollX,20);assert.strictEqual(window.scrollY,1290);
focusIs(opener);assert(!shell.inert);
history.forward();fireWindow("hashchange");focusIs(secondClose);
history.back();fireWindow("hashchange");
assert.strictEqual(location.hash,"#AC-002");focusIs(opener);assert(!shell.inert);
''')

    def test_reloaded_image_history_restores_the_same_report_opener(self):
        self.run_script(r'''
focusIs(firstClose);assert(shell.inert);
keydown("Escape");fireWindow("hashchange");
assert.strictEqual(location.hash,"#AC-002");assert.strictEqual(window.scrollY,1290);
focusIs(opener);assert(!shell.inert);
''', before=r'''
location.hash="#AC-002";
history.pushState({featureVerifyImage:1,source:"feature-verify-view:file:///report/dashboard.html:",
 hash:"#AC-002",x:0,y:1290,opener:document.querySelectorAll("a[href^='#lb-']").indexOf(opener)},"","#lb-ART-001");
''')

    def test_invalid_image_history_keeps_the_direct_link_close_fallback(self):
        for override in (
            'source:"a different record"',
            'hash:"https://example.invalid/"',
            'hash:"#lb-ART-002"',
            'hash:[]',
            'x:NaN',
            'y:"1290"',
            'opener:-1',
            'opener:100000',
        ):
            with self.subTest(override=override):
                self.run_script(r'''
focusIs(firstClose);click(firstClose);fireWindow("hashchange");
assert.strictEqual(location.hash,"#close");focusIs(main);assert(!shell.inert);
''', before=r'''
history.pushState(Object.assign({featureVerifyImage:1,source:"feature-verify-view:file:///report/dashboard.html:",
 hash:"#AC-002",x:0,y:1290,opener:document.querySelectorAll("a[href^='#lb-']").indexOf(opener)},
{''' + override + r'''}),"","#lb-ART-001");
''')

    def test_mobile_jump_reveals_and_focuses_any_criterion_even_when_filtered(self):
        self.run_script(r'''
input("cart");jumpSelect.focus();jumpSelect.value="AC-003";change(jumpSelect);
focusIs(jumpSelect,"choosing a destination must not interrupt native keyboard selection");
assert(cards[2].classList.contains("is-filtered"));click(jumpButton);
assert.strictEqual(location.hash,"#AC-003");focusIs(cards[2]);
assert.deepStrictEqual(shown(),["AC-001","AC-002","AC-003"]);
jumpSelect.value="missing";change(jumpSelect);assert(jumpButton.disabled);click(jumpButton);focusIs(cards[2]);
''', before='const jumpSelect=element("select",{"data-jump":""}),jumpButton=element("button",{"data-act":"jump"});')

    def test_selected_jump_waits_for_go_even_after_focus_moves_and_the_page_scrolls(self):
        self.run_script(r'''
jumpSelect.value="AC-003";change(jumpSelect);search.focus();fireWindow("scroll");
assert.strictEqual(jumpSelect.value,"AC-003","scroll tracking must preserve an explicit pending destination");
click(jumpButton);assert.strictEqual(location.hash,"#AC-003");focusIs(cards[2]);
jumpSelect.value="evidence";change(jumpSelect);search.focus();fireWindow("scroll");
assert.strictEqual(jumpSelect.value,"evidence","a second destination must also survive pending scroll callbacks");
click(jumpButton);assert.strictEqual(location.hash,"#evidence");focusIs(evidenceHeading);
search.focus();fireWindow("scroll");
assert.strictEqual(jumpSelect.value,"AC-001","after Go, automatic location tracking may resume");
''', before='''const jumpSelect=element("select",{"data-jump":""}),jumpButton=element("button",{"data-act":"jump"});
const evidenceHeading=element("h2",{id:"evidence"},main);''')


if __name__ == "__main__":
    unittest.main()
