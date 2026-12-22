// JS приложения обращается к настоящему FastAPI через ASGI. DOM и FormData заменены
// минимальными объектами теста. Проверка реального Chromium находится в browser.py.
const {spawn}=require("node:child_process"), fs=require("node:fs"), vm=require("node:vm");
const assert=require("node:assert/strict"),readline=require("node:readline");
const py=spawn(process.argv[2]||"python",["-B","-m","tests.bridge"],{
  stdio:["pipe","pipe","inherit"],env:{...process.env,PYTHONIOENCODING:"utf-8"}});
const lines=readline.createInterface({input:py.stdout})[Symbol.asyncIterator]();
const nodes=new Map();
function node(key){
  if(!nodes.has(key))nodes.set(key,{innerHTML:"",dataset:{},focus(){},showModal(){this.open=true;},
    close(){this.open=false;},querySelector:node,setAttribute(){},removeAttribute(){},addEventListener(){}});
  return nodes.get(key);
}
let calls=0;
async function request(path,arg){
  py.stdin.write(JSON.stringify({path,...arg})+"\n");
  const {value}=await lines.next();
  if(!value)throw Error("Остановился процесс ASGI");
  calls++;
  return value;
}
const pause=ms=>new Promise(r=>setTimeout(r,ms));
(async()=>{
  const {value}=await lines.next();
  if(!value)throw Error("Не удалось создать временную базу");
  const context=vm.createContext({document:{querySelector:node,querySelectorAll:()=>[],addEventListener(){}},
      pause,request,URLSearchParams,assert,console,setTimeout:()=>0,clearTimeout(){},creds:JSON.parse(value)});
  vm.runInContext(`async function fetch(path,arg){
    const [status,data]=JSON.parse(await request(path,arg));
    return {status,ok:status<300,json:async()=>data};
  }
  class FormData {constructor(form){return Object.entries(form.fields)}}`,context);
  vm.runInContext(fs.readFileSync("library/static/app.js","utf8"),context);
  await vm.runInContext(`(async()=>{
    async function until(fn){
      for(let i=0;i<500;i++){if(fn())return;await pause(10)}
      throw Error("Нет ожидаемого состояния "+(tab||"вход")+" "+$(".err").textContent);
    }
    async function send(selector,fields){
      const f=$(selector);f.fields=fields;
      await f.onsubmit({preventDefault(){}});
      assert.ok(!$(".err").textContent,$(".err").textContent);
    }
    async function login(name){
      await until(()=>$("form").onsubmit);
      await send("form",{login:name,password:creds[name],factor:creds.factor});
      await until(()=>user?.login===name&&data);
    }
    await login("reader");
    await click("hold","1");
    await send("#modal form",{});
    assert.equal(data.items[0].status,"hold");
    await click("nav","personal");await until(()=>data.holds?.length===1);
    assert.equal(data.holds[0].inv_no,"00125");
    await click("exit");
    await login("staff");await click("nav","loans");
    await until(()=>data.holds?.length===2);
    const hold=data.holds.find(h=>h.inv_no==="00125");
    await click("issueHeld",String(hold.id));await send("#modal form",{card_no:hold.card_no});
    const loan=data.loans.find(l=>l.inv_no==="00125");
    assert.ok(loan&&!loan.returned_at);
    await click("giveback",String(loan.id));await send("#modal form",{});
    assert.ok(data.loans.find(l=>l.id===loan.id).returned_at);
    await click("nav","reports");await until(()=>data.returned===1);
    await click("exit");
    await login("admin");await click("nav","audit");
    await until(()=>data.some(x=>x.action==="loan.return"));
    await click("nav","backups");await until(()=>!data.length);
    await click("backup");await send("#modal form",{});
    assert.equal(data[0].action,"backup.done");
    await click("exit");
  })()`,context);
  console.log("OK: JS → ASGI, три роли, запросов",calls);
})().catch(err=>{console.error(err.message);process.exitCode=1;}).finally(()=>py.stdin.end());
