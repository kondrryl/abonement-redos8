// Проверка построения страниц и форм без запуска браузера и без сторонних пакетов.
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const nodes=new Map();
function node(q){
  if(!nodes.has(q))nodes.set(q,{innerHTML:"",dataset:{},querySelector:node,focus(){},showModal(){this.open=true},close(){this.open=false},setAttribute(){},removeAttribute(){},addEventListener(){}});
  return nodes.get(q);
}
const context=vm.createContext({document:{querySelector:node,querySelectorAll:()=>[],addEventListener(){}},
  fetch:()=>new Promise(()=>{}),URLSearchParams,setTimeout,clearTimeout,console,assert});
const code=fs.readFileSync("library/static/app.js","utf8");
vm.runInContext(code,context);
vm.runInContext(`(async()=>{
  const text='<img src=x onerror=alert(1)>';
  const b={id:1,books:0,inv_no:text,edition_id:1,authors:text,shelf:text,title:text,status:"free",full_name:text,card_no:text,expires_at:"2026-11-10T00:00:00Z",due_on:"2026-10-10",login:text,role:"reader",target:text,action:text};
  function valid(t){assert.ok(t.length>50);assert.equal(t.includes(text),false);assert.equal(t.includes("undefined"),false,tab)}
  demo=true;signIn();valid(root.innerHTML);
  const old=refresh;refresh=async()=>{};
  for(const name of ["librarian","admin","reader"]){
    user={id:2,role:name,login:text,card:name==="reader"?b:null};start();valid(root.innerHTML);
    for(const k of tabs[name]){
      tab=k;data=({catalog:{items:[b],total:1,loans:0,holds:0},personal:{loans:[b],holds:[b]},loans:{loans:[b],holds:[b]},reports:{start:"2026-11-10",end:"2026-11-10",issued:1,returned:0,active:1,late:[{...b,days:2}]}})[k]||[b];
      const result=({catalog,loans:records,personal:records,readers,reports,accounts,audit,backups})[k]();
      valid(result);
      const acts=({catalog:staff()?["new","details","another","edit","retire","issue","hold"]:["hold"],accounts:["newStaff","rights"],readers:["newReader","renew"],backups:["backup"],loans:["giveback","issueHeld","cancel"],personal:["cancel"]})[k]||[];
      for(const act of acts){
        modal.innerHTML="";await click(act,"1");valid(modal.innerHTML);modal.close();
      }
    }
    password();valid(modal.innerHTML);modal.close();
  }
  console.log("OK: 3 роли, 9 представлений, формы и экранирование HTML");
})()`,context).catch(e=>{console.error(e);process.exitCode=1});
