import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import vm from 'node:vm';
import {spawnSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';
const root=fileURLToPath(new URL('..',import.meta.url));
const temp=fs.mkdtempSync(path.join(os.tmpdir(),'herdr-projects-'));
const plain=x=>JSON.parse(JSON.stringify(x));
const state=new Map([['layout','PA-Advanced'],['ui.lang','ru']]);
const storage=new Map(), calls=[], pending=[];
let sp=[], ps=[], ts=[], ag=[], pr={role:'projects'}, width=341, order=[], machineList=[{name:null,layout:'ready'}], agentHosts=[], picker=async()=>null;
let execFixture=null;
let layoutFixture=null;
let focusNow=()=>({space:'main',agent:'a1'});
function element(type='div') {
 const node={type,_children:[],events:{},attrs:{}};
 const proxy=new Proxy(node,{get(target,key){
   if(key in target)return target[key];
   if(key==='then')return undefined;
   return (...args)=>{
     if(key==='when'){if(args[0])args[1](proxy);}
     else if(key==='child')node._children.push(args[0]);
     else if(key==='children')node._children.push(...args[0]);
     else if(String(key).startsWith('on_')){
       node.events[key]=args.at(-1);
       if(key==='on_mouse_down')node.events[key+'_'+args[0]]=args.at(-1);
     }
     else node.attrs[key]=args.length===1?args[0]:args;
     return proxy;
   };
 }});return proxy;
}
const theme=()=>new Proxy({}, {get:()=> '#777777'});
const host={
 spaces:()=>sp,panes:()=>ps,terminals:()=>ts,agents:()=>ag.map(a=>({...a})),props:()=>pr,
 machines:()=>machineList,focused:()=>focusNow(),
 shared:k=>state.get(k),setShared:(k,v)=>state.set(k,v),home:()=>'/home/test',appHome:()=>root,
 settings:()=>({dark:true}),window:()=>({active:true,platform:process.platform==='win32'?'windows':'macos'}),theme,
 layout:()=>layoutFixture??({id:'sidebar',size:{px:width}}),setAgentOrder:x=>order=x,
 run:(name,args)=>calls.push({name,args}),notify:n=>calls.push({notify:n}),playSound:x=>calls.push({sound:x}),openOverlay:p=>calls.push({overlay:p}),closeOverlay:id=>calls.push({close:id}),
 knownAgents:async({on})=>{agentHosts.push(on);return [{key:'codex',name:'Codex',run:['codex'],installed:true}];},pickFolder:()=>picker(),keys:()=>[],
 exec:async(cmd,args,opts)=>{
   if(execFixture)return execFixture(cmd,args,opts);
   if(cmd==='test')return {code:0,stdout:'',stderr:''};
   if(['py','python','python3'].includes(cmd)){const r=spawnSync(cmd,args,{encoding:'utf8'});return {code:r.status??1,stdout:r.stdout??'',stderr:r.stderr??String(r.error??'')};}
   if(opts?.cwd?.startsWith(temp)) {const r=spawnSync(cmd,args,{cwd:opts.cwd,encoding:'utf8'});return {code:r.status??1,stdout:r.stdout??'',stderr:r.stderr??String(r.error??'')};}
   return {code:1,stdout:'',stderr:'unavailable'};
 }
};
const hostReads={};
for(const name of ['spaces','panes','terminals','focused','window']) { const original=host[name]; host[name]=(...args)=>{hostReads[name]=(hostReads[name]??0)+1;return original(...args);}; }
const ctx=vm.createContext({console,Date,JSON,Object,String,Number,Set,Map,Error,Boolean,Math,localStorage:{getItem:k=>storage.get(k)??null,setItem:(k,v)=>storage.set(k,v),removeItem:k=>storage.delete(k)}});
const cache=new Map();
function synth(name,exports){const m=new vm.SyntheticModule(Object.keys(exports),function(){for(const[k,v]of Object.entries(exports))this.setExport(k,v)},{context:ctx,identifier:name});cache.set(name,m);}
synth('herdr',host);
synth('gpui-kit',{View:class {},div:()=>element(),svg:p=>element('svg').path(p),image:p=>element('image').path(p)});
synth('gpui-base',{v_flex:()=>element('v'),h_flex:()=>element('h'),Button:{new:id=>element('button').id(id)},Scrollbar:{vertical:()=>element('scrollbar')},ScrollHandle:{new:()=>({scroll_to_item(){}})},InputState:{new:({value})=>({text:value,events:{},value(){return this.text;},set_value(v){this.text=v;},on(name,fn){this.events[name]=fn;},focus(){}})},Input:{new:()=>element('input')}});
function source(name){if(!cache.has(name))cache.set(name,new vm.SourceTextModule(fs.readFileSync(name,'utf8'),{context:ctx,identifier:name}));return cache.get(name);}
async function load(name){const m=source(name);if(m.status==='unlinked')await m.link((s,ref)=>source(s.startsWith('.')?path.resolve(path.dirname(ref.identifier),s):s));return m;}
const model=await load(path.join(root,'mods/prodsovet/project-model.js'));await model.evaluate();
const {inspectCheckout,projectGroups,pathKey}=model.namespace;
const mod=await load(path.join(root,'mods/prodsovet/agents.js'));await mod.evaluate();
const menu=await load(path.join(root,'mods/prodsovet/file-new-menu.js'));await menu.evaluate();
const tabsModule=await load(path.join(root,'mods/prodsovet/file-tabs.js'));await tabsModule.evaluate();
const openerModule=await load(path.join(root,'mods/prodsovet/open-project.js'));await openerModule.evaluate();
const subMenuModule=await load(path.join(root,'mods/prodsovet/sub-menu.js'));await subMenuModule.evaluate();
const tabMenuModule=await load(path.join(root,'mods/prodsovet/file-tab-menu.js'));await tabMenuModule.evaluate();
const contextModule=await load(path.join(root,'mods/prodsovet/project-context.js'));await contextModule.evaluate();
const cx={notify(){},stop_propagation(){},timer:{every(){},after(){}},focus_handle:()=>({focus(){}}),spawn(fn){const p=fn(cx);pending.push(p);return p;}};
async function flush(){while(pending.length)await Promise.all(pending.splice(0));}
const nodes=n=>typeof n==='object'&&n?[n,...n._children.flatMap(nodes)]:[];
const byId=(tree,id)=>nodes(tree).find(n=>n.attrs.id===id);
const text=n=>typeof n==='string'||typeof n==='number'?String(n):n?._children?.map(text).join(' ')??'';
const git=(cwd,...args)=>{const r=spawnSync('git',args,{cwd,encoding:'utf8'});assert.equal(r.status,0,r.stderr);return r.stdout.trim();};
let n=0;
async function test(name,fn){await fn();console.log(`ok ${++n} - ${name}`);}
try {
 const repo=path.join(temp,'project'),wt=path.join(temp,'feature');fs.mkdirSync(repo);
 git(repo,'init','-q');git(repo,'-c','user.name=Test','-c','user.email=test@example.test','commit','--allow-empty','-qm','initial');
 git(repo,'worktree','add','-qb','feature/dashboard',wt);
 const main=await inspectCheckout(host.exec,repo,null),linked=await inspectCheckout(host.exec,wt,null);
 await test('real Git links checkout to its main repository, not its folder name',()=>{
   assert.equal(main.repo,linked.repo);assert.equal(main.linked,false);assert.equal(linked.linked,true);assert.equal(linked.branch,'feature/dashboard');
 });
 await test('unavailable checkout keeps its last verified identity',async()=>{
   const fail=async()=>{throw Error('offline');};const result=await inspectCheckout(fail,wt,null,linked);
   assert.equal(result.repo,main.repo);assert.equal(result.unavailable,true);
 });
 const entry=(id,cwd,meta,machine=null)=>({space:{id,machine,tabs:[]},cwd,meta,label:id,members:[]});
 await test('Windows drive and UNC aliases share project and checkout identities',async()=>{
   for(const [first,second] of [['C:/Work/Project','c:\\work\\project'],['//Server/Share/Project','\\\\server\\share\\project']]) {
     const inspect=async(folder,common)=>inspectCheckout(async(_cmd,args)=>({code:0,stdout:args.includes('--show-toplevel')?folder:args.includes('--git-common-dir')?common:'main'}),folder,null);
     const a=await inspect(first,second+'/.git'),b=await inspect(second,first+'/.git');
     assert.equal(a.linked,false);assert.equal(b.linked,false);
     const groups=projectGroups([entry('a',first,a),entry('b',second,b)]);
     assert.equal(groups.length,1);assert.equal(groups[0].checkouts.length,1);assert.equal(groups[0].checkouts[0].spaces.length,2);
     assert.equal(pathKey(null,first+'/'),pathKey(null,second));
     assert.notEqual(pathKey(null,first),pathKey('server',second));
   }
   assert.notEqual(pathKey(null,'/Work/Project'),pathKey(null,'/work/project'));
 });
 await test('opening a Windows path alias reuses its existing Space and tabs',async()=>{
   const savedSpaces=sp,savedState=new Map(state),savedProps=pr;
   const existing='C:\\Work\\Project',typed='c:/work/project';
   sp=[{id:'win',active:true,folder:existing,machine:null,tabs:[{id:'win-tab',active:true}]},
       {id:'alias',folder:typed,machine:null,tabs:[{id:'alias-tab'}]}];
   state.set('files.workspace-roots',{win:existing,alias:typed});
   execFixture=(cmd,args,opts)=>{
     if(['py','python','python3'].includes(cmd)) {
       if(args.includes('-c')) {const r=spawnSync(cmd,args,{encoding:'utf8'});return {code:r.status??1,stdout:r.stdout??'',stderr:r.stderr??''};}
       return {code:0,stdout:JSON.stringify({path:typed})};
     }
     if(cmd==='pwd')return {code:0,stdout:typed};
     if(cmd==='git')return {code:0,stdout:args.includes('--show-toplevel')?opts.cwd:args.includes('--git-common-dir')?opts.cwd+'/.git':'main'};
     throw Error('Unexpected command: '+cmd);
   };
   try {
     assert.deepEqual(plain(contextModule.namespace.checkoutContext().tabs.map(t=>t.id)),['win-tab','alias-tab']);
     pr={role:'open-project'};const dialog=new openerModule.namespace.default();dialog.init({},cx);await flush();
     dialog.path=typed;calls.length=0;dialog.submit(cx);await flush();
     assert.ok(!dialog.error,dialog.error);assert.ok(!calls.some(c=>c.name==='space.new'));
     assert.equal(calls.find(c=>c.name==='space.select')?.args.id,'win');
   } finally {execFixture=null;sp=savedSpaces;pr=savedProps;state.clear();for(const [k,v] of savedState)state.set(k,v);calls.length=0;}
 });
 await test('worktree stays in its repository group after the main space closes',()=>{
   const groups=projectGroups([entry('wt',wt,linked)]);assert.equal(groups[0].name,'project');assert.equal(groups[0].checkouts[0].meta.linked,true);
 });
 await test('same paths on another machine and equal repo names do not merge',()=>{
   const groups=projectGroups([entry('main',repo,main),entry('wt',wt,linked),entry('remote',repo,main,'server'),entry('clone','/other/project',{...main,repo:'/other/project/.git',main:'/other/project',root:'/other/project'})]);assert.equal(groups.length,3);
 });
 await test('duplicate spaces share one checkout and pins stay inside it',()=>{
   const a=entry('main',repo,main),b=entry('second',repo,main),c=entry('wt',wt,linked);
   a.members=[{address:'a'}];b.members=[{address:'b',pinned:true}];c.members=[{address:'c',pinned:true}];
   const g=projectGroups([c,a,b])[0];assert.equal(g.checkouts.length,2);assert.deepEqual(plain(g.checkouts[0].members.map(a=>a.address)),['b','a']);
 });
 sp=[{id:'main',name:'~',machine:null,folder:'/home/test',active:true,tabs:[{id:'shell',name:'1'},{id:'agent',name:'2'},{id:'doc',name:'notes.md'}]},
     {id:'wt',name:'feature',machine:null,folder:wt,tabs:[{id:'feature',name:'1'},{id:'child',name:'2'}]}];
 ps=[{pane:'p0',tab:'shell',terminal:'shell',cwd:'/home/test',program:{shell:true,name:'zsh',key:'zsh'}},
     {pane:'p1',tab:'agent',terminal:'a1',cwd:repo,program:{agent:true,name:'Codex',key:'codex'},title:'Task'},
     {pane:'p2',tab:'feature',terminal:'a2',cwd:wt,program:{agent:true,name:'Codex',key:'codex'}},
     {pane:'p3',tab:'child',terminal:'a3',cwd:wt,program:{agent:true,name:'Claude',key:'claude-code'}},
     {pane:'pd',tab:'doc',mod:'file-tab'}];
 ts=ps.filter(p=>p.terminal).map(p=>({address:p.terminal,state:'live',program:p.program,parent:p.terminal==='a3'?'a2':null}));
 ag=ps.filter(p=>p.program?.agent).map(p=>({...p,address:p.terminal,space:p.tab==='agent'?'main':'wt',space_name:'~',status:p.terminal==='a3'?'blocked':'idle',pinned:false}));
 state.set('files.workspace-roots',{main:repo,wt});state.set('projects.checkouts.v1',{[pathKey(null,repo)]:main,[pathKey(null,wt)]:linked});
 const owner=new mod.namespace.Agents();owner.init({},cx);await flush();
 let tree=owner.render(cx);await flush();
 const pid=`project-${pathKey(null,main.repo)}`,cid=`checkout-${pathKey(null,linked.root)}`;
 await test('unified view groups with stable roots even when first terminal is at home',()=>{
   assert.ok(byId(tree,pid));assert.ok(byId(tree,cid));assert.ok(!text(tree).includes('МАСТЕРСКАЯ'));assert.ok(text(tree).includes('ПРОЕКТЫ'));
   assert.ok(!byId(tree,'ag-shell'));assert.ok(!byId(tree,'project-tab-doc'));assert.ok(byId(tree,'ag-a1'));
 });
 await test('saved histories are local, load independently and resume exact IDs from their own folders',async()=>{
   const saved=[sp,ps,ts,ag], savedState=new Map(state), queries=[], preflights=[];
   const codex='01971234-abcd-7890-1234-abcde1234567', older='01971234-abcd-7890-1234-abcde1294568';
   const agy='7e9fec49-4370-4047-91b3-98518f80b5ab', desktopOnly='2e4ffc09-d523-46e5-8500-27d270c4bf8f';
   const mainHistory=`codex-history-${pathKey(null,repo)}`, worktreeHistory=`agy-history-${pathKey(null,wt)}`;
   const recorded='\\\\?\\D:\\Папка проекта\\docs', cwd='D:\\Папка проекта\\docs';
   let failHistory=false, failFolder=false, liveMap={}, deleted=[];
   sp=[...sp,{id:'remote-history',machine:'archive',folder:repo,tabs:[{id:'remote-history-tab'}]}];
   ps=[...ps,{pane:'remote-history-pane',tab:'remote-history-tab',terminal:'archive/codex',program:{key:'codex'},title:codex,cwd}];
   ts=[...ts,{address:'archive/codex',state:'live',program:{key:'codex'},argv:['codex','resume',codex]}];
   execFixture=(cmd,args,opts)=>{
     if(cmd==='test') return {code:0,stdout:''};
     if(cmd==='git') return {code:1,stdout:'',stderr:'unavailable'};
     if(args.includes('import sys; print(sys.version_info[0])')) return {code:0,stdout:'3'};
     if(args.includes('pass')) { preflights.push(opts.cwd); return {code:failFolder?1:0,stdout:''}; }
     if(args.some(x=>x.endsWith('project_live_history.py'))) return {code:0,stdout:JSON.stringify(liveMap)};
     if(args.some(x=>x.endsWith('project-history-delete.py'))) { deleted.push(args.slice(-3)); return {code:0,stdout:'{}'}; }
     const helper=args.find(x=>x.endsWith('-history.py'));
     if(helper){
       queries.push({helper:path.basename(helper),folder:args.at(-1),machine:opts?.on});
       if(failHistory) return {code:1,stdout:''};
       return {code:0,stdout:JSON.stringify(helper.endsWith('codex-history.py')
         ? [{id:codex,title:'Последний диалог',cwd:recorded},{id:older,title:'Старый диалог',cwd:recorded},{id:'--last',title:'Invalid',cwd:recorded}]
         : [{id:agy,title:'Сохранённый Antigravity',cwd:wt},{id:desktopOnly,title:'Desktop',cwd:wt,resumable:false}])};
     }
     throw Error(`Unexpected command ${cmd}`);
   };
   try {
     const historyOwner=new mod.namespace.Agents();historyOwner.init({},cx);await flush();
     const render=()=>historyOwner.render(cx);
     let sidebar=render();
     assert.ok(byId(sidebar,mainHistory));assert.ok(byId(sidebar,worktreeHistory));
     assert.ok(!byId(sidebar,`codex-history-${pathKey('archive',repo)}`));
     assert.ok(!byId(sidebar,`agy-history-${pathKey('archive',repo)}`));
     assert.deepEqual(queries,[]);
     byId(sidebar,mainHistory).events.on_key_down({key:'enter'},cx);
     byId(sidebar,worktreeHistory).events.on_click({},cx);
     await flush();sidebar=render();
     assert.deepEqual(queries,[{helper:'codex-history.py',folder:repo,machine:undefined},{helper:'agy-history.py',folder:wt,machine:undefined}]);
     assert.ok(text(byId(sidebar,`${mainHistory}-section`)).indexOf('Последний диалог') < text(byId(sidebar,`${mainHistory}-section`)).indexOf('Старый диалог'));
     assert.ok(!byId(sidebar,`${mainHistory}---last`));
     const desktopRow=byId(sidebar,`${worktreeHistory}-${desktopOnly}`);
     assert.match(desktopRow.attrs.tooltip,/Откройте этот диалог в Antigravity Desktop/);
     assert.equal(desktopRow.events.on_click,undefined);
     calls.length=0;
     const row=byId(sidebar,`${mainHistory}-${codex}`);
     row.events.on_click({},cx);row.events.on_click({},cx);await flush();
     assert.equal(calls.filter(c=>c.name==='tab.new').length,1);
     assert.deepEqual(plain(calls.at(-1)),{name:'tab.new',args:{space:'main',folder:cwd,name:'Codex',argv:['codex','resume',codex]}});
     assert.deepEqual(preflights,[cwd]);
     calls.length=0;
     byId(sidebar,`${worktreeHistory}-${agy}`).events.on_click({},cx);await flush();
     assert.deepEqual(plain(calls.at(-1)),{name:'tab.new',args:{space:'wt',folder:wt,name:'Antigravity',argv:['agy','--conversation',agy]}});
     ps=[...ps,{pane:'agy-live-pane',tab:'feature',terminal:'agy-live',program:{key:'agy'},title:'Сохранённый Antigravity',cwd:wt}];
     ts=[...ts,{address:'agy-live',state:'live',program:{key:'agy'},argv:['C:\\Tools\\agy.exe','--conversation',agy]}];
     calls.length=0;
     byId(sidebar,`${worktreeHistory}-${agy}`).events.on_click({},cx);
     assert.deepEqual(plain(calls),[{name:'pane.focus',args:{pane:'agy-live-pane'}}]);
     calls.length=0;
     ps=ps.map(p=>p.pane==='p1'?{...p,title:`Thread ID: ${older.slice(0,34)}… | Старый диалог`,cwd:recorded}:p);
     byId(sidebar,`${mainHistory}-${older}`).events.on_click({},cx);await flush();
     assert.deepEqual(plain(calls),[{name:'pane.focus',args:{pane:'p1'}}]);
     calls.length=0;
     ps=ps.map(p=>p.pane==='p1'?{...p,title:`Thread ID: ${older.slice(0,30)}… | Старый диалог`,cwd:recorded}:p);
     failFolder=true;
     byId(sidebar,`${mainHistory}-${older}`).events.on_click({},cx);await flush();
     assert.ok(!calls.some(c=>c.name==='pane.focus'||c.name==='tab.new'));
     assert.ok(calls.some(c=>c.notify?.level==='error'));
     // Live identity wins even when the title is unrelated, and protects deletion.
     ps=ps.map(p=>p.pane==='p1'?{...p,title:'Another title',cwd:recorded}:p);
     liveMap={a1:older};
     historyOwner.projects.history.refreshLive(cx);await flush();sidebar=render();
     assert.equal(byId(sidebar,`${mainHistory}-${older}`).attrs.bg,'#777777');
     assert.ok(!byId(sidebar,`${mainHistory}-${older}-delete`));
     calls.length=0;byId(sidebar,`${mainHistory}-${older}`).events.on_click({},cx);
     assert.equal(calls.at(-1).args.pane,'p1');
     liveMap={a1:null};historyOwner.projects.history.refreshLive(cx);await flush();sidebar=render();
     assert.ok(!byId(sidebar,`${mainHistory}-${older}-delete`));
     failFolder=false;calls.length=0;
     byId(sidebar,`${mainHistory}-${older}`).events.on_click({},cx);await flush();
     assert.ok(!calls.some(c=>c.name==='tab.new'));
     liveMap={};historyOwner.projects.history.refreshLive(cx);await flush();sidebar=render();
     byId(sidebar,`${mainHistory}-${older}-delete`).events.on_click({},cx);sidebar=render();
     assert.match(text(sidebar),/необратимо/);
     byId(sidebar,`${mainHistory}-${older}-cancel`).events.on_click({},cx);assert.equal(deleted.length,0);
     sidebar=render();byId(sidebar,`${mainHistory}-${older}-delete`).events.on_click({},cx);sidebar=render();
     liveMap={a1:older};byId(sidebar,`${mainHistory}-${older}-confirm`).events.on_click({},cx);await flush();
     assert.equal(deleted.length,0);
     liveMap={};historyOwner.projects.history.refreshLive(cx);await flush();sidebar=render();byId(sidebar,`${mainHistory}-${older}-delete`).events.on_click({},cx);sidebar=render();
     byId(sidebar,`${mainHistory}-${older}-confirm`).events.on_click({},cx);await flush();
     assert.deepEqual(plain(deleted),[['codex',repo,older]]);
     failHistory=true;
     byId(sidebar,`${mainHistory}-refresh`).events.on_click({},cx);
     byId(sidebar,`${mainHistory}-refresh`).events.on_click({},cx);
     await flush();sidebar=render();
     assert.equal(queries.length,4);
     assert.ok(byId(sidebar,`${mainHistory}-${codex}`));
     assert.match(text(byId(sidebar,`${mainHistory}-status`)),/Не удалось загрузить/);
   } finally {
     execFixture=null;[sp,ps,ts,ag]=saved;state.clear();for(const [k,v] of savedState)state.set(k,v);calls.length=0;tree=owner.render(cx);
   }
 });
 await test('large conversation histories render bounded pages without losing access to older rows',async()=>{
   const module=await load(path.join(root,'mods/prodsovet/project-history.js'));
   const history=new module.namespace.ProjectHistory();
   const key=pathKey(null,repo), id=`codex-history-${key}`, agent={command:'codex',kind:'codex',name:'Codex',resume:['resume']};
   const rows=Array.from({length:95},(_,i)=>({id:`00000000-0000-0000-0000-${String(i).padStart(12,'0')}`,title:`Conversation ${i}`,cwd:repo,resumable:true}));
   history.sections.set(id,{root:repo,agent,open:true,rows,checked:Date.now()});history.identities={};
   const render=()=>history.section({key,root:repo},agent,theme());
   for(const k of Object.keys(hostReads)) delete hostReads[k];
   let ui=render();
   assert.equal(hostReads.spaces,1);assert.equal(hostReads.panes,1);assert.equal(hostReads.terminals,1);
   assert.equal(hostReads.focused,1);assert.equal(hostReads.window,1);
   assert.ok(byId(ui,`${id}-${rows[0].id}`));assert.ok(!byId(ui,`${id}-${rows[30].id}`));
   byId(ui,`${id}-next`).events.on_click({},cx);ui=render();
   assert.ok(!byId(ui,`${id}-${rows[0].id}`));assert.ok(byId(ui,`${id}-${rows[30].id}`));
   byId(ui,`${id}-next`).events.on_click({},cx);ui=render();
   byId(ui,`${id}-next`).events.on_click({},cx);ui=render();
   assert.ok(byId(ui,`${id}-${rows[94].id}`));assert.ok(!byId(ui,`${id}-next`));
   byId(ui,`${id}-previous`).events.on_click({},cx);ui=render();assert.ok(byId(ui,`${id}-${rows[60].id}`));
 });
 await test('adopted sub-agent appears exactly once beneath its parent and navigation includes it',()=>{
   assert.equal(nodes(tree).filter(n=>n.attrs.id==='sub-a3').length,1);assert.equal(nodes(tree).filter(n=>n.attrs.id==='ag-a3').length,0);
   assert.deepEqual(plain(order),['a1','a2','a3']);
 });
 await test('an idle or finished sub-agent has no status marker beside its name',()=>{
   const child=ag.find(a=>a.address==='a3'),saved=child.status;
   try {
     for(const status of ['idle','done']){
       child.status=status;
       const row=byId(owner.render(cx),'sub-a3');
       assert.equal(text(row._children.at(-1)),'Claude');
     }
     child.status='blocked';
     assert.match(text(byId(owner.render(cx),'sub-a3')),/Ждёт тебя/);
   } finally {child.status=saved;tree=owner.render(cx);}
 });
 await test('a Google worker keeps the same green spinner in the tree, a detached tab and a split tab',()=>{
   const saved=[sp,ps,ts,ag];
   const spinner=row=>nodes(row).find(n=>n.attrs.spin===900);
   const check=row=>{
     const icon=spinner(row);
     assert.equal(icon?.attrs.path,'mods/workspace-chrome/spinner.svg');
     assert.equal(icon.attrs.text_color,'#82d49b');
   };
   try {
     sp=plain(sp);ps=plain(ps);ts=plain(ts);ag=plain(ag);
     sp[0].active=false;sp[1].active=true;
     sp[1].tabs.forEach(tab=>tab.status='working');
     ts.find(t=>t.address==='a2').program={key:'agy',agent:true};
     ts.push({address:'worker',state:'live',parent:'a2',program:{key:'shell'}});
     ts.find(t=>t.address==='a3').parent='worker';
     const child=ag.find(a=>a.address==='a3');child.status='working';
     const pane=ps.find(p=>p.terminal==='a3');pane.status='working';
     check(byId(owner.render(cx),'sub-a3'));
     const tabs=new tabsModule.namespace.default();tabs.init();
     check(byId(tabs.render(),'tab-child'));
     // A Codex pane is first in the split, but only the Google worker is busy.
     ps.unshift({...ps.find(p=>p.terminal==='a1'),tab:'child',status:'idle'});
     check(byId(tabs.render(),'tab-child'));
     ts.find(t=>t.address==='a3').parent=null;
     const plainSpinner=spinner(byId(tabs.render(),'tab-child'));
     assert.equal(plainSpinner.attrs.path,'mods/workspace-chrome/spinner.svg');
     assert.notEqual(plainSpinner.attrs.text_color,'#82d49b');
   } finally {
     [sp,ps,ts,ag]=saved;tree=owner.render(cx);
   }
 });
 await test('a bare core terminal id in title falls back to the program name instead of showing t119',()=>{
   const saved=[sp,ps,ts,ag];
   try {
     sp=plain(sp);ps=plain(ps);ts=plain(ts);ag=plain(ag);
     const agy={agent:true,name:'Antigravity',key:'antigravity'};
     sp[1].tabs=[{id:'feature',name:'1',named:false},{id:'extra',name:'2',named:false}];
     ps=ps.filter(p=>p.tab!=='feature'&&p.tab!=='child');
     ps.push({pane:'p2',tab:'feature',terminal:'t119',cwd:wt,program:agy,title:'t119'});
     ts=ts.filter(t=>t.address!=='a2'&&t.address!=='a3');
     ts.push({address:'t119',state:'live',program:agy,parent:null});
     ag=ag.filter(a=>a.address!=='a2'&&a.address!=='a3');
     ag.push({address:'t119',pane:'p2',tab:'feature',space:'wt',space_name:'feature',status:'idle',program:agy,title:'t119',pinned:false});
     let row=byId(owner.render(cx),'ag-t119');
     assert.ok(text(row).includes('Antigravity'));assert.ok(!text(row).includes('t119'));
     // Two unnamed tabs in one space show program + number, never bare digits or terminal ids.
     ps.push({pane:'p4',tab:'extra',terminal:'t120',cwd:wt,program:agy,title:'t120'});
     ts.push({address:'t120',state:'live',program:agy,parent:null});
     ag.push({address:'t120',pane:'p4',tab:'extra',space:'wt',space_name:'feature',status:'idle',program:agy,title:'t120',pinned:false});
     const r1=byId(owner.render(cx),'ag-t119'),r2=byId(owner.render(cx),'ag-t120');
     assert.ok(text(r1).includes('Antigravity 1'));assert.ok(text(r2).includes('Antigravity 2'));
     // Once the agent sets a real OSC title, the card shows it.
     ps.find(p=>p.terminal==='t119').title='Фикс заголовков';
     ag.find(a=>a.address==='t119').title='Фикс заголовков';
     assert.ok(text(byId(owner.render(cx),'ag-t119')).includes('Фикс заголовков'));
   } finally {
     [sp,ps,ts,ag]=saved;tree=owner.render(cx);
   }
 });
 await test('new Antigravity sessions pick up their own assigned title in both the sidebar and tab',()=>{
   const saved=[sp,ps,ts,ag];
   const key='prodsovet.antigravityTitles';
   try {
     sp=plain(sp);ps=plain(ps);ts=plain(ts);ag=plain(ag);
     const terminal=ts.find(t=>t.address==='a1'), pane=ps.find(p=>p.terminal==='a1'), agent=ag.find(a=>a.address==='a1');
     const tab=sp[0].tabs.find(t=>t.id===pane.tab);
     terminal.foreground={pid:123};
     terminal.program=pane.program=agent.program={agent:true,key:'antigravity',name:'Antigravity'};
     pane.title=agent.title='Antigravity';
     const tabs=new tabsModule.namespace.default();tabs.init();
     const check=name=>{
       assert.ok(text(byId(owner.render(cx),'ag-a1')).includes(name));
       assert.ok(text(byId(tabs.render(),'tab-agent')).includes(name));
     };
     check('Antigravity');
     state.set(key,{123:'Обновить ссылку',456:'Другой диалог'});
     check('Обновить ссылку');
     tab.named=true;tab.name='Мой диалог';check('Мой диалог');
     tab.named=false;tab.name='2';
     terminal.foreground.pid=789;check('Antigravity');
     pane.title=agent.title='Заголовок из терминала';check('Заголовок из терминала');
   } finally {
     state.delete(key);[sp,ps,ts,ag]=saved;tree=owner.render(cx);
   }
 });
 await test('a finished Antigravity flask drains once, holds its last frame and resets next turn',()=>{
   const agent=ag.find(a=>a.address==='a1');
   const {program,status}=agent;
   let now=Date.now();
   const frame=()=>{
     const row=byId(owner.render(cx),'ag-a1');
     const sprite=nodes(row).find(n=>n.attrs.path?.endsWith('antigravity-done.png'));
     return Math.abs(sprite.attrs.left)/44;
   };
   try {
     ctx.Date=class extends Date { static now(){return now;} };
     agent.program={...program,key:'agy'};
     agent.status='done';
     assert.equal(frame(),0);
     now+=500;assert.equal(frame(),5);
     now+=1100;assert.equal(frame(),15);
     now+=4800;assert.equal(frame(),15);
     agent.status='working';owner.render(cx);
     agent.status='done';assert.equal(frame(),0);
   } finally {
     ctx.Date=Date;Object.assign(agent,{program,status});tree=owner.render(cx);
   }
 });
 await test('a sub-agent row offers detach, send back and a guarded stop',()=>{
   calls.length=0;byId(tree,'sub-a3').events.on_mouse_down({},cx);
   assert.equal(calls[0].overlay.props.role,'sub-menu');assert.equal(calls[0].overlay.props.terminal,'a3');
   byId(tree,'sub-a3').events.on_hover(true,cx);tree=owner.render(cx);
   assert.ok(!byId(tree,'sub-park-a3'));assert.ok(!byId(tree,'sub-detach-a3'));
   calls.length=0;byId(tree,'sub-a3').events.on_click();assert.deepEqual(plain(calls),[{name:'pane.focus',args:{terminal:'a3'}}]);
   calls.length=0;byId(tree,'sub-more-a3').events.on_click({},cx);
   pr={...calls[0].overlay.props,overlay:'o1'};
   const keptMenu=new subMenuModule.namespace.default();keptMenu.init({},cx);
   assert.ok(!byId(keptMenu.render(),'sub-menu-show'));
   calls.length=0;byId(keptMenu.render(),'sub-menu-park').events.on_click({},cx);
   assert.deepEqual(plain(calls),[{close:'o1'},{name:'terminal.park',args:{terminal:'a3'}}]);
   pr={role:'projects'};
   const savedPanes=ps,savedAgents=ag;ps=ps.filter(p=>p.terminal!=='a3');ag=ag.filter(a=>a.address!=='a3');
   tree=owner.render(cx);assert.ok(!byId(tree,'sub-detach-a3'));calls.length=0;
   byId(tree,'sub-a3').events.on_click();assert.deepEqual(plain(calls),[{name:'terminal.peek',args:{terminal:'a3'}}]);calls.length=0;
   byId(tree,'sub-more-a3').events.on_click({},cx);
   pr={...calls[0].overlay.props,overlay:'o1'};
   const more=new subMenuModule.namespace.default();more.init({},cx);
   assert.ok(!byId(more.render(),'sub-menu-peek'));
   for(const place of ['tab','right','down']){
     calls.length=0;byId(more.render(),'sub-menu-'+place).events.on_click({},cx);
     assert.deepEqual(plain(calls),[{close:'o1'},{name:'pane.focus',args:{pane:'p2'}},{name:'terminal.keep',args:{terminal:'a3',place}}]);
   }
   ps=savedPanes;ag=savedAgents;
   pr={role:'sub-menu',terminal:'a3',overlay:'o1'};const m=new subMenuModule.namespace.default();m.init({},cx);
   calls.length=0;byId(m.render(),'sub-menu-kill').events.on_click({},cx);assert.equal(calls.length,0);assert.ok(m.arming);
   byId(m.render(),'sub-menu-kill').events.on_click({},cx);assert.deepEqual(plain(calls),[{close:'o1'},{name:'terminal.kill',args:{terminal:'a3'}}]);
   pr={role:'projects'};byId(tree,'sub-a3')?.events.on_hover(false,cx);owner.hoveredSub=null;tree=owner.render(cx);
 });
 await test('a finished turn with background shells is done and announced once, then idle once seen',async()=>{
   const agency=await load(path.join(root,'mods/prodsovet/agency.js'));const {watchBackground}=agency.namespace;
   const a1=ag.find(a=>a.address==='a1'),t1=ts.find(t=>t.address==='a1'),was=a1.status;
   // A real turn keeps working.
   a1.status='working';t1.turn=3;t1.report={app:'claude-code',state:'working',msg:'Running npm test'};
   calls.length=0;watchBackground();owner.render(cx);assert.equal(owner.listed.get('a1'),'working');assert.equal(calls.length,0);
   // The turn ends with shells left while the person looks elsewhere (focused agent is a1 in this harness, so blur it).
   const saved=focusNow;focusNow=()=>({space:'main',agent:'a2',terminal:'a2'});
   t1.report={app:'claude-code',state:'working',msg:'2 shells still running'};
   watchBackground();watchBackground();owner.render(cx);assert.equal(owner.listed.get('a1'),'done');
   assert.equal(calls.filter(c=>c.notify).length,1);assert.equal(calls.filter(c=>c.sound==='done').length,1);
   assert.deepEqual(plain(calls.find(c=>c.notify).notify.action),{name:'agent.focus',args:{terminal:'a1'}});
   // Looking at it settles it; a message count change in the same turn stays quiet.
   focusNow=()=>({space:'main',agent:'a1',terminal:'a1'});watchBackground();owner.render(cx);assert.equal(owner.listed.get('a1'),'idle');
   t1.report.msg='1 shell still running';calls.length=0;watchBackground();assert.equal(calls.length,0);
   focusNow=saved;a1.status=was;delete t1.report;delete t1.turn;state.delete('prodsovet.backgroundTurns.v1');tree=owner.render(cx);
 });
 await test('checkout fold is persistent and keeps project and other sessions visible',()=>{
   byId(tree,`${cid}-fold`).events.on_click({},cx);tree=owner.render(cx);
   assert.ok(!byId(tree,'ag-a2'));assert.ok(byId(tree,'ag-a1'));assert.ok(state.get('projects.folded.v1').includes(cid));
   byId(tree,`${cid}-fold`).events.on_click({},cx);tree=owner.render(cx);
 });
 await test('session and project clicks address the correct existing pane and space',()=>{
   calls.length=0;byId(tree,'ag-a2').events.on_click();byId(tree,pid).events.on_click();
   assert.deepEqual(plain(calls),[{name:'pane.focus',args:{pane:'p2'}},{name:'space.select',args:{id:'main'}}]);
 });
 await test('plus targets the clicked checkout without changing active space',async()=>{
   calls.length=0;byId(tree,`${cid}-add`).events.on_click({},cx);assert.equal(calls[0].overlay.props.space,'wt');
   pr=calls[0].overlay.props;const m=new menu.namespace.default();m.init({},cx);await flush();const mt=m.render();
   byId(mt,'worktree').events.on_click();assert.equal(calls.at(-1).overlay.props.folder,wt);
   calls.length=0;byId(mt,'codex').events.on_click();assert.equal(calls.at(-1).args.space,'wt');assert.equal(calls.at(-1).args.folder,wt);pr={role:'projects'};
 });
 await test('cross-checkout adopted child remains under its own worktree',()=>{
   ts.find(t=>t.address==='a2').parent='a1';tree=owner.render(cx);assert.ok(byId(tree,'ag-a2'));assert.ok(!byId(tree,'sub-a2'));ts.find(t=>t.address==='a2').parent=null;
 });
 await test('a detached worker in another space can return from its card or tab menu',()=>{
   const worker=ts.find(t=>t.address==='a2');worker.parent='a1';
   try {
     calls.length=0;byId(owner.render(cx),'ag-a2').events.on_mouse_down_right({},cx);
     pr={...calls[0].overlay.props,overlay:'menu'};
     const menu=new subMenuModule.namespace.default();menu.init({},cx);
     const park=byId(menu.render(),'sub-menu-park');assert.match(text(park),/Codex a1/);
     calls.length=0;park.events.on_click({},cx);
     assert.deepEqual(plain(calls),[{close:'menu'},{name:'terminal.park',args:{terminal:'a2'}}]);
     pr={role:'tab-menu',target:{id:'feature',space:'wt'},overlay:'menu'};
     const tabMenu=new tabMenuModule.namespace.default();tabMenu.init({},cx);
     calls.length=0;byId(tabMenu.render(),'item-park-a2').events.on_click({},cx);
     assert.deepEqual(plain(calls),[{close:'menu'},{name:'terminal.park',args:{terminal:'a2'}}]);
     worker.parent='missing';assert.ok(!byId(tabMenu.render(),'item-park-a2'));
   } finally {worker.parent=null;pr={role:'projects'};tree=owner.render(cx);}
 });
 await test('pinning an adopted sub-agent never duplicates it in the project tree',()=>{
   ag.find(a=>a.address==='a3').pinned=true;tree=owner.render(cx);
   assert.equal(nodes(tree).filter(n=>n.attrs.id==='sub-a3').length,1);assert.ok(!byId(tree,'ag-a3'));
   ag.find(a=>a.address==='a3').pinned=false;
 });
 await test('newly opened worktree is discovered and persisted without a layout reload',async()=>{
   const second=path.join(temp,'another');git(repo,'worktree','add','-qb','second',second);
   sp.push({id:'new',name:'second',machine:null,folder:second,tabs:[]});
   owner.render(cx);await flush();tree=owner.render(cx);
   const metadata=state.get('projects.checkouts.v1')[pathKey(null,second)];
   assert.equal(metadata.repo,main.repo);assert.ok(byId(tree,`checkout-${pathKey(null,metadata.root)}`));
   sp.pop();
 });
 await test('legacy missing managed checkout is grouped once and retains provenance',()=>{
   const missing='/home/test/.herdr/worktrees/project/old';
   sp.push({id:'old',name:'old',machine:null,folder:missing,tabs:[]});
   owner.projects.cache[pathKey(null,missing)]={cwd:missing,on:null,unavailable:true};
   owner.projects.checked.set(pathKey(null,missing),Date.now());
   tree=owner.render(cx);assert.ok(byId(tree,`checkout-${pathKey(null,missing)}`));
   assert.ok(text(tree).includes('Папка недоступна'));
   assert.equal(state.get('projects.checkouts.v1')[pathKey(null,missing)].inferred,true);
   sp.pop();
 });
 await test('narrow sidebar retains navigation for projects without agents',()=>{
   width=76;tree=owner.render(cx);assert.ok(byId(tree,pid));assert.ok(!byId(tree,'ag-shell'));width=341;
 });
 await test('one global project action opens a chooser, machine headers have no duplicate plus',()=>{
   tree=owner.render(cx);calls.length=0;
   byId(tree,'project-new').events.on_click({},cx);
   assert.equal(calls.at(-1).overlay.props.role,'open-project');
   assert.equal(nodes(tree).filter(n=>String(n.attrs.id).startsWith('projects-machine-add-')).length,0);
 });
 await test('project session menu cannot create an unrelated blank project',async()=>{
   pr={role:'new-menu',space:'main'};const m=new menu.namespace.default();m.init({},cx);await flush();
   const mt=m.render();assert.ok(!byId(mt,'space'));assert.ok(byId(mt,'terminal'));assert.ok(text(mt).includes(repo));pr={role:'projects'};
 });
 await test('duplicate native Spaces expose all checkout tabs, with exactly one active tab',()=>{
   sp[0].tabs.find(t=>t.id==='agent').active=true;
   sp.push({id:'duplicate',name:'project',folder:repo,machine:null,tabs:[{id:'extra-shell',name:'1',active:true}]});
   const context=contextModule.namespace.checkoutContext();
   assert.deepEqual(plain(context.tabs.map(t=>t.id)),['shell','agent','doc','extra-shell']);
   assert.equal(context.tabs.filter(t=>t.active).length,1);assert.ok(!context.tabs.some(t=>t.id==='feature'));
   const tabs=new tabsModule.namespace.default();tabs.init();const bar=tabs.render();
   assert.ok(byId(bar,'tab-extra-shell'));assert.ok(byId(bar,'tab-shell'));assert.ok(byId(bar,'tab-doc'));
   calls.length=0;byId(bar,'tab-extra-shell').events.on_mouse_up();
   assert.deepEqual(plain(calls),[{name:'space.select',args:{id:'duplicate'}},{name:'tab.select',args:{id:'extra-shell'}}]);
   calls.length=0;contextModule.namespace.nextProjectTab(1);assert.equal(calls.at(-1).args.id,'doc');
   sp[0].active=false;sp.at(-1).active=true;calls.length=0;contextModule.namespace.nextProjectTab(1);
   assert.deepEqual(plain(calls),[{name:'space.select',args:{id:'main'}},{name:'tab.select',args:{id:'shell'}}]);
   sp[0].active=true;sp.pop();
 });
 await test('project chooser uses a movable Herdr window and keeps its controls independent of dragging',async()=>{
   calls.length=0;contextModule.namespace.openProjectDialog();
   const spec=calls.at(-1).overlay;
   assert.equal(spec.kind,'window');assert.equal(spec.key,'open-project');
   pr={role:'open-project',overlay:'chooser'};const dialog=new openerModule.namespace.default();dialog.init({},cx);await flush();
   dialog.path=repo;dialog.choice='codex';const ui=dialog.render();
   let stopped=0;const eventCx={...cx,stop_propagation(){stopped++;}};
   byId(ui,'open-project-body').events.on_mouse_down({},eventCx);
   byId(ui,'project-esc').events.on_mouse_down({},eventCx);
   assert.equal(stopped,2);assert.equal(dialog.path,repo);assert.equal(dialog.choice,'codex');
   calls.length=0;ui.events.on_key_down({key:'escape'},eventCx);
   assert.deepEqual(plain(calls),[{close:'chooser'}]);assert.equal(stopped,3);
   pr={role:'projects'};
 });
 await test('opening an already open project switches to it without creating a Space or terminal',async()=>{
   pr={role:'open-project'};const dialog=new openerModule.namespace.default();dialog.init({},cx);await flush();
   dialog.path=repo;calls.length=0;dialog.submit(cx);await flush();
   assert.equal(calls.filter(c=>c.name==='space.new').length,0);assert.equal(calls.find(c=>c.name==='space.select').args.id,'main');
   dialog.render();pr={role:'projects'};
 });
 await test('new project starts the chosen agent directly with explicit folder and machine',async()=>{
   const newFolder=path.join(temp,'new project');fs.mkdirSync(newFolder);
   pr={role:'open-project'};const dialog=new openerModule.namespace.default();dialog.init({},cx);await flush();
   dialog.path=newFolder;dialog.choice='codex';calls.length=0;dialog.submit(cx);await flush();
   const create=calls.find(c=>c.name==='space.new');assert.ok(create);assert.equal(create.args.machine,'');
   assert.equal(create.args.folder,fs.realpathSync(newFolder));assert.deepEqual(plain(create.args.argv),['codex']);
   assert.equal(create.args.tab,'Codex');pr={role:'projects'};
 });
 await test('terminal is the default, the home folder is prefilled, and Finder confirmation opens immediately',async()=>{
   const folder=path.join(temp,'finder-default');fs.mkdirSync(folder);
   pr={role:'open-project'};const dialog=new openerModule.namespace.default();dialog.init({},cx);
   assert.equal(dialog.choice,'terminal');await flush();assert.equal(dialog.choice,'terminal');
   assert.equal(dialog.path,'/home/test');assert.equal(dialog.input.value(),'/home/test');
   const ui=dialog.render();assert.ok(byId(ui,'project-open'));
   const ids=nodes(ui).map(n=>n.attrs.id);assert.ok(ids.indexOf('project-agent-terminal')<ids.indexOf('project-browse'));
   picker=async()=>folder;calls.length=0;dialog.chooseFolder(cx);await flush();
   const create=calls.find(c=>c.name==='space.new');assert.ok(create);assert.equal(create.args.argv,undefined);
   assert.equal(create.args.folder,fs.realpathSync(folder));picker=async()=>null;pr={role:'projects'};
 });
 await test('Finder uses the chosen agent without a second open click',async()=>{
   const folder=path.join(temp,'finder-agent');fs.mkdirSync(folder);
   pr={role:'open-project'};const dialog=new openerModule.namespace.default();dialog.init({},cx);await flush();
   byId(dialog.render(),'project-agent-codex').events.on_click({},cx);
   picker=async()=>folder;calls.length=0;byId(dialog.render(),'project-browse').events.on_click({},cx);await flush();
   assert.deepEqual(plain(calls.find(c=>c.name==='space.new').args.argv),['codex']);picker=async()=>null;pr={role:'projects'};
 });
 await test('canceling Finder neither opens nor closes the project chooser',async()=>{
   pr={role:'open-project'};const dialog=new openerModule.namespace.default();dialog.init({},cx);await flush();
   picker=async()=>null;calls.length=0;dialog.chooseFolder(cx);await flush();
   assert.equal(calls.length,0);assert.equal(dialog.picking,false);pr={role:'projects'};
 });
 await test('a pending Finder selection cannot launch after closing the dialog or open twice',async()=>{
   pr={role:'open-project'};const dialog=new openerModule.namespace.default();dialog.init({},cx);await flush();
   let resolve,count=0;picker=()=>{count++;return new Promise(r=>resolve=r);};calls.length=0;
   dialog.chooseFolder(cx);dialog.chooseFolder(cx);assert.equal(count,1);dialog.close();resolve(repo);await flush();
   assert.equal(calls.length,0);picker=async()=>null;pr={role:'projects'};
 });
 await test('default terminal launch does not wait for agent discovery',async()=>{
   const folder=path.join(temp,'finder-before-discovery');fs.mkdirSync(folder);
   pr={role:'open-project'};const dialog=new openerModule.namespace.default();dialog.init({},cx);await flush();
   dialog.loading=true;picker=async()=>folder;calls.length=0;dialog.chooseFolder(cx);await flush();
   assert.ok(calls.find(c=>c.name==='space.new'));picker=async()=>null;pr={role:'projects'};
 });
 await test('terminal-only first session is explicit and never inherits agent argv',async()=>{
   const folder=path.join(temp,'terminal-project');fs.mkdirSync(folder);
   pr={role:'open-project'};const dialog=new openerModule.namespace.default();dialog.init({},cx);await flush();
   dialog.path=folder;dialog.choice='terminal';calls.length=0;dialog.submit(cx);await flush();
   const create=calls.find(c=>c.name==='space.new');assert.ok(create);assert.equal(create.args.argv,undefined);assert.equal(create.args.tab,'Терминал');pr={role:'projects'};
 });
 await test('blank or invalid project paths never inherit the focused folder',async()=>{
   pr={role:'open-project'};const dialog=new openerModule.namespace.default();dialog.init({},cx);await flush();calls.length=0;
   dialog.path='';dialog.submit(cx);await flush();assert.ok(dialog.error);assert.ok(!calls.some(c=>c.name==='space.new'));
   dialog.path=path.join(temp,'missing');dialog.submit(cx);await flush();assert.ok(dialog.error);assert.ok(!calls.some(c=>c.name==='space.new'));pr={role:'projects'};
 });
 await test('remote selection loads remote agents, prefills the remote home and hides local folder chooser',async()=>{
   pr={role:'open-project'};machineList.push({name:'server',layout:'ready'});
   const dialog=new openerModule.namespace.default();dialog.init({},cx);await flush();dialog.path='/local/folder';
   execFixture=async(cmd,args,opts)=>cmd==='pwd'&&opts?.on==='server'&&!opts.cwd?{code:0,stdout:'/home/remote\n',stderr:''}:{code:1,stdout:'',stderr:'unavailable'};
   dialog.choice='codex';dialog.machine('server',cx);await flush();execFixture=null;assert.equal(dialog.choice,'terminal');assert.equal(dialog.path,'/home/remote');assert.equal(agentHosts.at(-1),'server');
   const remote=dialog.render();assert.ok(!byId(remote,'project-browse'));assert.ok(byId(remote,'project-open'));machineList.pop();pr={role:'projects'};
 });
 await test('PA-Advanced cards offer no pinning and old pins do not reorder a checkout',()=>{
   ag.find(a=>a.address==='a2').pinned=true;tree=owner.render(cx);
   byId(tree,'ag-a1').events.on_hover(true,cx);tree=owner.render(cx);
   assert.equal(nodes(tree).filter(n=>String(n.attrs.id).startsWith('pin-')).length,0);
   assert.ok(!nodes(tree).some(n=>n.type==='svg'&&/pin(-off)?\.svg$/.test(String(n.attrs.path))));
   assert.deepEqual(plain(order),['a1','a2','a3']);ag.find(a=>a.address==='a2').pinned=false;owner.hovered=null;
 });
 await test('Sessions tab lists every agent flat, says its project and keeps navigation in that order',()=>{
   pr={role:'projects'};tree=owner.render(cx);calls.length=0;
   byId(tree,'projects-view-sessions').events.on_click({},cx);assert.equal(state.get('projects.view.v1'),'sessions');
   tree=owner.render(cx);
   assert.ok(!byId(tree,pid));assert.ok(!byId(tree,cid));assert.ok(byId(tree,'ag-a1'));assert.ok(byId(tree,'ag-a2'));
   assert.equal(nodes(tree).filter(n=>n.attrs.id==='sub-a3').length,1);assert.ok(!byId(tree,'ag-shell'));
   assert.ok(text(byId(tree,'ag-a1')).includes('project'));assert.ok(text(byId(tree,'ag-a2')).includes('feature/dashboard'));
   assert.deepEqual(plain(order),['a2','a3','a1']);
   calls.length=0;byId(tree,'ag-a2').events.on_click();assert.deepEqual(plain(calls),[{name:'pane.focus',args:{pane:'p2'}}]);
   assert.ok(byId(tree,'project-new'));
   byId(tree,'projects-view-projects').events.on_click({},cx);assert.equal(state.get('projects.view.v1'),'projects');tree=owner.render(cx);assert.ok(byId(tree,pid));
 });
 await test('dragging a session in Sessions sets a hand order, a click does not, and urgency order can return',()=>{
   state.set('projects.view.v1','sessions');tree=owner.render(cx);assert.deepEqual(plain(order),['a2','a3','a1']);
   const press=(id)=>byId(owner.render(cx),id).events.on_mouse_down();
   press('ag-a1');byId(owner.render(cx),'ag-a1').events.on_mouse_up({},cx);assert.equal(state.get('projects.sessionsManual.v1'),undefined);
   press('ag-a1');byId(owner.render(cx),'ag-a2').events.on_mouse_move({},cx);byId(owner.render(cx),'ag-a2').events.on_mouse_up({},cx);
   assert.equal(state.get('projects.sessionsManual.v1'),true);assert.deepEqual(plain(state.get('projects.sessionOrder.v1').slice(0,2)),['a1','a2']);
   tree=owner.render(cx);assert.deepEqual(plain(order),['a1','a2','a3']);
   assert.ok(!nodes(tree).some(n=>String(n.attrs.id).startsWith('sessions-sec-')));
   byId(tree,'sessions-sort-status').events.on_click({},cx);tree=owner.render(cx);assert.deepEqual(plain(order),['a2','a3','a1']);assert.equal(state.get('projects.sessionsManual.v1'),false);
   byId(tree,'sessions-sort-manual').events.on_click({},cx);tree=owner.render(cx);assert.deepEqual(plain(order),['a1','a2','a3']);
   byId(tree,'sessions-sort-status').events.on_click({},cx);tree=owner.render(cx);
   state.set('projects.view.v1','projects');state.delete('projects.sessionOrder.v1');state.delete('projects.sessionsManual.v1');tree=owner.render(cx);
 });
 await test('Sessions by status shows Workshop sections that fold their cards',()=>{
   state.set('projects.view.v1','sessions');tree=owner.render(cx);
   const secs=nodes(tree).filter(n=>String(n.attrs.id).startsWith('sessions-sec-')).map(n=>n.attrs.id);
   assert.ok(secs.length>=2);assert.equal(new Set(secs).size,secs.length);
   const last=secs.at(-1);assert.ok(text(byId(tree,last)).length>0);
   assert.ok(byId(tree,'ag-a1'));byId(tree,last).events.on_click({},cx);tree=owner.render(cx);
   assert.ok(!byId(tree,'ag-a1'));assert.ok(byId(tree,'ag-a2'));
   byId(tree,last).events.on_click({},cx);tree=owner.render(cx);assert.ok(byId(tree,'ag-a1'));
   state.set('projects.view.v1','projects');tree=owner.render(cx);
 });
 await test('in Projects a session cannot be dragged into another checkout',()=>{
   tree=owner.render(cx);byId(tree,'ag-a1').events.on_mouse_down();byId(owner.render(cx),'ag-a2').events.on_mouse_move({},cx);byId(owner.render(cx),'ag-a2').events.on_mouse_up({},cx);
   assert.equal(state.get('projects.sessionOrder.v1'),undefined);owner.render(cx);assert.deepEqual(plain(order),['a1','a2','a3']);
 });
 await test('dragging a project header reorders projects on its machine and persists',async()=>{
   const plainDir=path.join(temp,'plain');fs.mkdirSync(plainDir);sp.push({id:'plain',name:'plain',machine:null,folder:plainDir,tabs:[]});
   owner.render(cx);await flush();tree=owner.render(cx);
   const heads=()=>nodes(owner.render(cx)).map(n=>String(n.attrs.id)).filter(id=>/^project-\[/.test(id)&&!/-(fold|add)$/.test(id));
   const [first,second]=heads();assert.ok(first&&second);
   byId(owner.render(cx),second).events.on_mouse_down();byId(owner.render(cx),first).events.on_mouse_move({},cx);byId(owner.render(cx),first).events.on_mouse_up({},cx);
   assert.deepEqual(heads().slice(0,2),[second,first]);assert.ok(state.get('projects.order.v1').length>=2);
   sp.pop();state.delete('projects.order.v1');tree=owner.render(cx);
 });
 await test('a press released on a header button is not a drag: hovering another project later moves nothing',async()=>{
   const plainDir=path.join(temp,'plain2');fs.mkdirSync(plainDir);sp.push({id:'plain2',name:'plain2',machine:null,folder:plainDir,tabs:[]});
   owner.render(cx);await flush();tree=owner.render(cx);
   const heads=()=>nodes(owner.render(cx)).map(n=>String(n.attrs.id)).filter(id=>/^project-\[/.test(id)&&!/-(fold|add)$/.test(id));
   const [first,second]=heads();
   byId(owner.render(cx),second).events.on_mouse_down();byId(owner.render(cx),`${second}-fold`).events.on_click({},cx);
   byId(owner.render(cx),first).events.on_mouse_move({},cx);byId(owner.render(cx),first).events.on_mouse_up({},cx);
   assert.deepEqual(heads().slice(0,2),[first,second]);assert.equal(state.get('projects.order.v1'),undefined);
   byId(owner.render(cx),`${second}-fold`).events.on_click({},cx);sp.pop();tree=owner.render(cx);
 });
 await test('only the window-focused session is current; hovering it never changes its look; project rows have no fill',()=>{
   ag.find(a=>a.address==='a2').focused=true;tree=owner.render(cx);
   const a1=byId(tree,'ag-a1'),a2=byId(tree,'ag-a2');
   assert.equal(a1.attrs.bg,'#7777771a');assert.equal(a1.attrs.hover,undefined);
   assert.notEqual(a2.attrs.bg,'#7777771a');assert.equal(typeof a2.attrs.hover,'function');
   assert.notEqual(byId(tree,pid).attrs.bg,'#7777771a');
   // PROJECTS lights the project rail beside the card; SESSIONS keeps the bar on the card.
   const bar=n=>n._children.find(c=>c.attrs.absolute!==undefined&&c.attrs.w!==undefined);
   assert.equal(bar(a1).attrs.left,-5);
   state.set('projects.view.v1','sessions');tree=owner.render(cx);assert.equal(bar(byId(tree,'ag-a1')).attrs.left,0);
   state.set('projects.view.v1','projects');tree=owner.render(cx);ag.find(a=>a.address==='a2').focused=false;
 });
 await test('classic workshop retains its grouping and does not list shell-only sessions',async()=>{
   pr={role:'agents'};state.set('layout','PA-Light');const old=new mod.namespace.Agents();old.init({},cx);await flush();tree=old.render(cx);
   assert.equal(old.projects,undefined);assert.ok(text(tree).includes('МАСТЕРСКАЯ'));assert.ok(!byId(tree,'project-list'));assert.ok(!byId(tree,'ag-shell'));
 });
 await test('project scans cap concurrent checkouts at six and deduplicate overlapping refreshes',async()=>{
   const tree=new (await load(path.join(root,'mods/prodsovet/projects.js'))).namespace.ProjectTree();
   const entries=Array.from({length:14},(_,i)=>({space:{},cwd:'/project/'+i}));
   tree.entries=()=>entries;
   const starts=[], releases=[];
   execFixture=async (_cmd,args,opts)=>{
     if(args.includes('--show-toplevel')){
       starts.push(opts.cwd);
       await new Promise(resolve=>releases.push(resolve));
     }
     return {code:1,stdout:'',stderr:'not a git repository'};
   };
   try {
     tree.init(cx);tree.sync(cx);assert.equal(starts.length,6);
     while(starts.length<entries.length){
       releases.shift()();await new Promise(resolve=>setImmediate(resolve));tree.sync(cx);
       assert.ok(releases.length<=6);
     }
     releases.splice(0).forEach(resolve=>resolve());await flush();
     assert.equal(new Set(starts).size,14);assert.equal(starts.length,14);
   } finally {execFixture=null;}
 });
 await test('invalid saved values recover independently while valid panel preferences survive',async()=>{
   storage.set('panels','{"keep":"files"}');storage.set('changed','{');storage.set('pins','null');
   const agents=new mod.namespace.Agents();agents.init({},cx);await flush();
   assert.deepEqual(plain(agents.changed),{});assert.deepEqual(plain(agents.pendingPins),[]);
   const tabs=new tabsModule.namespace.default();tabs.init();assert.equal(tabs.panels.keep,'files');
   storage.set('panels','[]');tabs.init();assert.deepEqual(plain(tabs.panels),{});
 });
 await test('PA-Advanced Commands follows the visible terminal and copies exact code',async()=>{
   const previousFocus = focusNow, previousLayout = state.get('layout'), previousAgents = ag;
   const source = await load(path.join(root,'mods/prodsovet/commands.js'));
   await source.evaluate();
   const commands = new source.namespace.Commands();
   layoutFixture = JSON.parse(fs.readFileSync(path.join(root,'layouts/PA-Advanced.json'),'utf8'));
   const panel = layoutFixture.children.find(node => node.id === 'work').children.find(node => node.id === 'work-body')
     .children.find(node => node.id === 'panel');
   const [body] = panel.children;
   state.set('layout','PA-Advanced');
   const writes = [], reads = [], timers = [];
   const eventContext = { ...cx, write_to_clipboard: text => writes.push(text), timer: { after: (_delay, fn) => timers.push(fn) } };
   execFixture = async (_cmd,args) => {
     if (args.includes('-c')) return { code: 0, stdout: '3\n' };
     assert.match(args.at(-2), /\/command-cards\.py$/);
     return new Promise(resolve => reads.push({ address: args.at(-1), finish: cards => resolve({ code: 0, stdout: JSON.stringify(cards) }) }));
   };
   try {
     const tabs = new tabsModule.namespace.default();
     tabs.init();
     const toggle = byId(tabs.render(),'panel-commands');
     assert.equal(toggle.type,'button');
     toggle.events.on_click({},cx);
     assert.deepEqual(plain(calls.at(-2)),{ name:'layout.select',args:{ stack:'panel-body',child:'commands' } });
     assert.deepEqual(plain(calls.at(-1)),{ name:'layout.show',args:{ id:'panel' } });
     focusNow = () => ({ terminal: 't-cards' });
     commands.render(cx);
     assert.equal(reads.length,0);
     body.active = 'commands';
     commands.render(cx);
     await new Promise(resolve => setImmediate(resolve));
     assert.equal(reads[0].address,'t-cards');
     const code = '  Write-Output "Привет"  \r\n\tGet-Location\r\n';
     reads[0].finish([{language:'powershell',code}]);
     await flush();
     const copy = byId(commands.render(cx),'copy-command-0');
     assert.equal(copy.type,'button');
     assert.equal(copy.attrs.tab_index,0);
     assert.match(copy.attrs.accessibility_label,/Скопировать блок кода/);
     assert.deepEqual(writes,[]);
     copy.events.on_click({},eventContext);
     assert.deepEqual(writes,[code]);
     assert.match(text(commands.render(cx)),/Скопировано/);
     timers.shift()(cx);
     assert.doesNotMatch(text(commands.render(cx)),/Скопировано/);
     byId(commands.render(cx),'refresh-commands').events.on_click({},eventContext);
     await new Promise(resolve => setImmediate(resolve));
     assert.equal(reads[1].address,'t-cards');
     focusNow = () => ({ terminal: 't-other' });
     copy.events.on_click({},eventContext);
     assert.deepEqual(writes,[code]);
     assert.ok(!byId(commands.render(cx),'copy-command-0'));
     await new Promise(resolve => setImmediate(resolve));
     assert.equal(reads[2].address,'t-other');
     reads[2].finish([{language:'bash',code:'pwd'}]);
     reads[1].finish([{language:'powershell',code:'Get-Date'}]);
     await flush();
     assert.match(text(commands.render(cx)),/pwd/);
     assert.doesNotMatch(text(commands.render(cx)),/Get-Date/);
     ag = [{address:'t-other',status:'working'}];
     commands.render(cx);
     assert.equal(reads.length,3);
     ag[0].status = 'idle';
     commands.render(cx);
     await new Promise(resolve => setImmediate(resolve));
     assert.equal(reads[3].address,'t-other');
     reads[3].finish([{language:'bash',code:'ls'}]);
     await flush();
     assert.match(text(commands.render(cx)),/ls/);
     focusNow = () => ({ terminal: 'remote/t-cards' });
     assert.ok(!byId(commands.render(cx),'copy-command-0'));
     assert.equal(reads.length,4);
   } finally {
     execFixture = null; layoutFixture = null; focusNow = previousFocus; ag = previousAgents; state.set('layout',previousLayout);
   }
 });
 console.log(`${n} project tree tests passed`);
} finally {fs.rmSync(temp,{recursive:true,force:true});}
