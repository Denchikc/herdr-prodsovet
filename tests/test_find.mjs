import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';

const context=vm.createContext({console});
const deferred=()=>{let resolve,reject;const promise=new Promise((a,b)=>{resolve=a;reject=b;});return {promise,resolve,reject};};
const requests=[];
const exportsByModule={
  'gpui-kit':{View:class {},div(){},svg(){}},
  'gpui-base':{v_flex(){},h_flex(){},InputState:{},Input:{},ScrollHandle:{}},
  herdr:{spaces(){},panes(){},focused(){},exec(){const d=deferred();requests.push(d);return d.promise;},hc(){},run(){},theme(){},settings(){},props(){},closeOverlay(){},notify(){},shared(){}},
  './appearance.js':{appearance(){},fontSize(){},metric(){},radius(){},L:(en)=>en,style(){},labelFont(){}},
  './filesystem.js':{openFile(){},location(){},fileGlyph(){},fileKind(){},kindColor(){},join(){},parent(){},samePath(){},isWindowsPath(){},tilde(){},onWindows:()=>true,onMac(){},openExternal(){},pasteInto(){},shortcut(){}}
};
const mod=new vm.SourceTextModule(fs.readFileSync(new URL('../mods/find/main.js',import.meta.url),'utf8'),{context});
await mod.link(name=>{const values=exportsByModule[name];return new vm.SyntheticModule(Object.keys(values),function(){for(const [key,value] of Object.entries(values))this.setExport(key,value);},{context});});
await mod.evaluate();
const find=new mod.namespace.default(), pending=[];
const cx={notify(){},spawn(fn){pending.push(fn(cx));},timer:{after(_ms,fn){fn(cx);}}};
find.root='old';find.on=null;find.loadFiles(cx);
find.root='new';find.loadFiles(cx);
requests[1].resolve({code:0,stdout:'new.txt\n',stderr:''});await pending[1];
requests[0].reject(Error('old folder failed'));await pending[0];
assert.deepEqual(Array.from(find.files),['new.txt']);assert.equal(find.error,null);
find.mode='text';find.seq=0;find.query='old';find.search(cx);
find.query='new';find.search(cx);
requests[3].resolve({stdout:'new.txt\0'+'1:new result\n'});await pending[3];
requests[2].reject(Error('old query failed'));await pending[2];
assert.equal(find.error,null);assert.equal(find.hits[0].text,'new result');
console.log('find: stale folder and query errors ignored');
