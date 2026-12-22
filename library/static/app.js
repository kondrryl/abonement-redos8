"use strict";
const $=s=>document.querySelector(s), root=$("#app"), modal=$("#modal");
const html=v=>String(v??"").replace(/[&<>"']/g,ch=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[ch]));
const day=s=>s?s.slice(0,10).split("-").reverse().join("."):"—";
const time=s=>s?new Date(s).toLocaleString("ru-RU",{timeZone:"Europe/Moscow",dateStyle:"short",timeStyle:"short"}):"—";
const role={reader:"Читатель",librarian:"Библиотекарь",admin:"Администратор"};
const titles={catalog:"Каталог",personal:"Мои книги",loans:"Выдача и возврат",readers:"Читатели",reports:"Отчёты",accounts:"Пользователи",audit:"Журнал событий",backups:"Резервные копии"};
const tabs={reader:["catalog","personal"],librarian:["catalog","loans","readers","reports"],admin:["accounts","audit","backups"]};
const icons={
 catalog:"M3 4h4v16H3z M9 4h4v16H9z M15 5l4-1 3 15-4 1z",
 personal:"M12 6Q8 3 2 4v15q5-1 10 2 5-3 10-2V4q-6-1-10 2v15",
 loans:"M3 7h17l-5-5m6 15H4l5 5",
 readers:"M15 21v-2a6 6 0 0 0-12 0v2M13 7a4 4 0 1 1-8 0 4 4 0 0 1 8 0M17 4q6 4 0 7m0 3q5 1 4 7",
 reports:"M3 3v18h18M8 16v-6m5 6V4m5 12V8",
 audit:"M5 3h14v18H5z M9 8h6 M9 12h6 M9 16h4",
 backups:"M3 6a9 3 0 1 0 18 0 9 3 0 1 0-18 0v12a9 3 0 0 0 18 0V6M3 12a9 3 0 0 0 18 0",
 exit:"M10 3H4v18h6m-1-9h12m-5-5 5 5-5 5",
 password:"M5 10h14v11H5z M8 10V7a4 4 0 0 1 8 0v3 M12 14v3",
 search:"M17 10a7 7 0 1 1-14 0 7 7 0 0 1 14 0m-2 5 6 6"
};
const icon=k=>`<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="${icons[k]||icons.readers}"/></svg>`;
const brand='<div class="brand"><img alt="" src="/static/book.svg">Абонемент</div>';
const tag=(cls,label)=>`<span class="tag ${cls}">${html(label)}</span>`;
const btn=(a,t,id="",c="quiet")=>`<button type="button" class="${c}" data-action="${a}" data-id="${html(id)}">${t}</button>`;
const field=(key,label,type="text",val="",props="required maxlength=50")=>`<label>${label}<input name="${key}" type="${type}" value="${html(val)}" ${props}></label>`;
const note=t=>`<p>${html(t)}</p>`;
const error='<p class="err" role="alert"></p>';
const loginField=()=>field("login","Логин","text","","required pattern='[a-zA-Z0-9][a-zA-Z0-9._\\-]{2,49}' autocomplete='username' maxlength=50 title='3–50 символов. Латиница, цифры, точка, дефис или подчёркивание'");
const passwordField=(key,label,newPass=false)=>field(key,label,"password","",`required maxlength=256 minlength=${newPass?15:1} autocomplete=${newPass?"new-password":"current-password"}`);
let user, demo=false, tab, data, page=1, query="", from="", until="", timer, revision=0;
const staff=()=>user.role==="librarian";

function toast(msg){
  clearTimeout(timer);
  $("#toast").textContent=msg; $("#toast").hidden=false;
  timer=setTimeout(()=>$("#toast").hidden=true,4800);
}
async function api(url,method="GET",body){
  const headers={};
  if(method!=="GET"&&user) headers["X-CSRF-Token"]=user.csrf;
  if(body)headers["Content-Type"]="application/json";
  const res=await fetch(url,{headers,method,body:body?JSON.stringify(body):undefined,credentials:"same-origin",cache:"no-store"});
  const out=await res.json().catch(()=>({}));
  if(res.status===401&&user){signIn();toast("Сеанс истёк. Войдите заново.")}
  if(!res.ok)throw new Error(out.detail||(res.status===429?"Слишком много попыток. Попробуйте позже.":"Сервис недоступен. Код "+res.status));
  return out;
}
function bind(form,handle){
  form.onsubmit=async e=>{
    e.preventDefault();
    const submit=form.querySelector('button[type="submit"]');
    if(submit.disabled)return;
    const err=form.querySelector(".err");err.textContent="";
    submit.disabled=true;
    try{await handle(Object.fromEntries(new FormData(form)))}
    catch(e){err.textContent=e.message}
    finally{submit.disabled=false}
  };
}
function signIn(){
  ++revision;user=data=null;modal.close();modal.innerHTML="";
  root.innerHTML=`<div class="entry"><section class="poster">${brand}<img src="/static/reading.svg" alt="">
    <div><h2>Университетская<br>библиотека</h2><p>Электронный каталог и читательский билет</p></div></section>
    <div class="login"><div class="eyebrow">${demo?"Учебный стенд":"Личный кабинет"}</div><h1>Вход в систему</h1>
    <p>Введите данные учётной записи библиотеки.</p><form>${loginField()}${passwordField("password","Пароль")}
    ${demo?field("factor","Код администратора · только для этой роли","password","","maxlength=128 autocomplete=off"):""}
    ${error}<button type="submit" class="primary">Войти</button></form>
    <small>${demo?"Локальные данные для входа хранятся в state/demo-credentials.json.":"Для восстановления доступа обратитесь к администратору библиотеки."}</small></div></div>`;
  bind($("form"),async d=>{user=await api("/sessions","POST",d);start()});
}
function start(){
  const pages=tabs[user.role];
  root.innerHTML=`<div class="shell"><aside>${brand}<div class="eyebrow">${role[user.role]}</div>
    <nav>${pages.map(k=>btn("nav",icon(k)+titles[k],k,"")).join("")}</nav>
    <div class="user"><div>${html(user.card?.full_name||user.login)}
    <small>${user.card?"Билет "+html(user.card.card_no)+" до "+day(user.card.valid_to):role[user.role]}</small></div>
    ${btn("password",icon("password")+"Пароль","","")}${btn("exit",icon("exit")+"Выйти","","")}</div></aside>
    <main><div class="meta"><span class="eyebrow">Университетская библиотека</span>
    <span>${new Date().toLocaleDateString("ru-RU",{dateStyle:"long",timeZone:"Europe/Moscow"})}</span></div>
    <section id="content"></section></main></div>`;
  if(user.must_change){
    $("#content").innerHTML=heading("Смените временный пароль","Задайте собственную парольную фразу для доступа к библиотеке.",btn("password","Сменить пароль","","primary"));
    password();
  }else go(pages[0]);
}
function go(k){if(user.must_change)return password();tab=k;query=from=until="";page=1;refresh()}
async function refresh(){
  const n=++revision;
  document.querySelectorAll("nav button").forEach(b=>b.classList.toggle("on",b.dataset.id===tab));
  const params=new URLSearchParams();
  if(tab==="catalog")params.set("page",page);
  if(query)params.set("q",query);
  if(from)params.set("start",from);
  if(until)params.set("end",until);
  const c=$("#content");c.setAttribute("aria-busy","true");
  try{
    const out=await api((tab==="personal"?"/me/loans":"/"+tab)+"?"+params);
    if(n!==revision)return;
    data=out;
    c.innerHTML=({catalog,loans:records,personal:records,readers,reports,accounts,audit,backups})[tab]();
    if($("#filter"))bind($("#filter"),async d=>{query=d.q?.trim()||"";page=1;from=d.start||"";until=d.end||"";await refresh()});
  }catch(e){if(n===revision)c.innerHTML=heading(titles[tab],e.message,btn("reset","Сбросить и обновить"))}
  finally{c.removeAttribute("aria-busy")}
}
const heading=(title,desc,buttons="")=>`<div class="heading"><div><h1>${html(title)}</h1>${desc?note(desc):""}</div>${buttons}</div>`;
const stats=items=>'<div class="stats">'+items.map(([t,v])=>`<div class="stat">${t}<span class="num">${v}</span></div>`).join("")+"</div>";
const search=t=>`<form id="filter" class="toolbar"><div class="query">${icon("search")}<input type="search" name="q" aria-label="Поиск" maxlength="100" placeholder="${t}" value="${html(query)}"></div>
  <button type="submit" class="quiet">Найти</button>${query?btn("reset","Сбросить"):""}${error}</form>`;
function table(cols,rows,empty="Записей нет"){
  return '<div class="panel">'+(rows.length?`<table><thead><tr>${cols.map(c=>"<th>"+c+"</th>").join("")}</tr></thead><tbody>${rows.map(row=>"<tr>"+row.map((v,i)=>`<td data-label="${cols[i]}">${v}</td>`).join("")+"</tr>").join("")}</tbody></table>`:`<p class="empty">${empty}</p>`)+"</div>";
}
const actions=(...a)=>'<div class="actions">'+a.join("")+"</div>";
const title=x=>`<div><b>${html(x.title)}</b><small>№ ${html(x.inv_no)}</small></div>`;
const person=x=>`<div>${html(x.full_name)}<small>${html(x.card_no)}</small></div>`;
function catalog(){
  const {total,loans,holds,items,more}=data;
  return heading("Каталог книг","",staff()?btn("new","＋ Добавить книгу","","primary"):"")+
    stats([["В фонде",total],["Свободно",total-loans-holds],["На руках",loans],["В брони",holds]])+
    search("Название, автор, ISBN или инвентарный номер")+
    table(["Издание","Инв. №","Полка","Состояние",""],items.map(x=>[
      `<div class="book"><span aria-hidden="true" class="cover c${x.edition_id%6}">${html(x.title[0])}</span>
      <div><b>${html(x.title)}</b><small>${html(x.authors)}${x.year?" · "+x.year:""}${x.isbn?" · ISBN "+html(x.isbn):""}</small></div></div>`,
      html(x.inv_no),html(x.shelf),tag(x.status,{free:"Свободен",hold:"В брони",loan:"На руках",retired:"Списан"}[x.status]),
      actions(staff()&&["free","hold"].includes(x.status)?btn("issue","Выдать",x.id,"primary"):"",
      x.status==="free"?btn("hold",staff()?"Бронь":"Забронировать",x.id,"sub"):"",
      staff()?btn("details","Ещё",x.id):"")
    ]),"Книг по запросу нет")+
    `<div class="paging">${page>1?btn("prev","← Назад"):""}<small>Страница ${page}</small>${more?btn("next","Далее →"):""}</div>`;
}
function records(){
  const extra=x=>staff()?[person(x)]:[];
  const cols=staff()?["Книга","Читатель"]:["Книга"];
  const active=data.loans.filter(x=>!x.returned_at),closed=data.loans.filter(x=>x.returned_at);
  return heading(titles[tab],staff()?"Выдайте экземпляр из каталога или выберите действующую бронь.":"Бронь действует 24 часа. Срок выдачи составляет 14 дней.",btn("nav","В каталог","catalog","primary"))+
    (staff()?search("Книга, читатель, номер билета или экземпляра"):"")+
    '<h2 class="section">На руках</h2>'+table([...cols,"Выдано","Вернуть до",""],active.map(x=>[title(x),...extra(x),time(x.issued_at),day(x.due_on),
      actions(x.due_on<data.today?tag("late","Просрочено"):"",staff()?btn("giveback","Принять",x.id,"primary"):"")]),"Открытых выдач нет")+
    '<h2 class="section">Бронирования</h2>'+table([...cols,"Действует до",""],data.holds.map(x=>[title(x),...extra(x),time(x.expires_at),
      actions(staff()?btn("issueHeld","Выдать",x.id,"primary"):"",btn("cancel","Отменить",x.id))]),"Активных броней нет")+
    '<h2 class="section">История возвратов</h2>'+table([...cols,"Выдано","Возвращено"],closed.map(x=>[title(x),...extra(x),time(x.issued_at),time(x.returned_at)]))+
    (staff()?"<small>До 300 записей в выборке. Время московское.</small>":"");
}
function readers(){
  return heading("Читатели","",btn("newReader","＋ Оформить билет","","primary"))+search("Имя, номер билета или логин")+
    table(["Читатель","Логин","Билет до","Книг на руках",""],data.map(x=>[person(x),html(x.login),day(x.valid_to),x.books,
      actions(x.enabled?"":tag("late","Заблокирован"),btn("renew","Изменить срок",x.id))]));
}
function reports(){
  const {start,end,issued,returned,active,late}=data;
  return heading("Отчёты","Движение фонда за период и долги на конец последнего дня.",btn("print","Печать сводки"))+
    `<form id="filter" class="toolbar dates">${field("start","С","date",start)}${field("end","По","date",end)}
    <button class="primary" type="submit">Сформировать</button>${error}</form>
    <p id="print-title">Университетская библиотека · ${day(start)} — ${day(end)}</p>`+
    stats([["Выдано",issued],["Возвращено",returned],["На руках",active],["Просрочено",late.length]])+
    '<div class="private"><h2>Задолженности</h2>'+table(["Читатель","Книга","Срок возврата","Дней просрочки"],late.map(x=>[person(x),title(x),day(x.due_on),tag("late",x.days)]),"Просроченных выдач нет")+"</div>";
}
function accounts(){
  return heading("Пользователи","",btn("newStaff","＋ Добавить сотрудника","","primary"))+search("Логин")+
    table(["Логин","Роль","Доступ",""],data.map(x=>[`<div>${html(x.login)}<small>№ ${x.id}</small></div>`,role[x.role],x.enabled?tag(x.must_change?"hold":"free",x.must_change?"Смена пароля":"Разрешён"):tag("late","Заблокирован"),
      x.id===user.id?"Моя запись":actions(btn("rights","Управление",x.id))]));
}
function audit(){
  return heading("Журнал событий","До 200 последних событий. Время московское.",btn("reload","Обновить"))+search("Действие, объект, результат или код запроса")+
    table(["Время","Субъект","Операция","Объект","Итог","Код запроса"],data.map(x=>[
      time(x.at),x.actor_id||"—",html(x.action),`<code>${html(x.target)}</code>`,tag(["ok","done"].includes(x.outcome)?"free":"late",x.outcome),`<code>${html(x.request_id)}</code>`]));
}
function backups(){
  return heading("Резервные копии",demo?"Локальные снимки хранятся в state/backups.":"Задания выполняются на сервере базы данных. Обновите список через минуту.",actions(btn("reload","Обновить"),btn("backup","Создать копию","","primary")))+
    table(["Время","Задание","Событие"],data.map(x=>[time(x.at),x.action==="backup.request"?"job:"+x.id:html(x.target),
      x.action==="backup.request"?tag("hold","Запрошено"):x.action==="backup.done"?tag("free","Выполнено"):tag("late","Ошибка")]));
}
function dialog(title,content,submit,handle){
  modal.innerHTML=`<div class="row"><h2 id="modal-title">${html(title)}</h2>${btn("close","×","","")}</div>
    <form>${content}${error}<div class="dialog-buttons">${btn("close",submit?"Назад":"Закрыть")}
    ${submit?`<button type="submit" class="primary">${submit}</button>`:""}</div></form>`;
  if(handle)bind($("#modal form"),handle);
  if(!modal.open)modal.showModal();
  modal.querySelector("input, select, [type=submit]")?.focus();
}
function password(){
  dialog("Смена пароля",note("Минимум 15 символов, без логина. После смены пароля войдите заново.")+passwordField("current","Текущий пароль")+passwordField("new","Новый пароль",true)+passwordField("repeat","Повторите пароль",true),"Сохранить",async d=>{
    if(d.repeat!==d.new)throw Error("Пароли не совпадают.");
    await api("/password","POST",{current:d.current,new:d.new});signIn();toast("Пароль изменён.");
  });
}
function operation(title,desc,label,path,method="POST",build=d=>d){
  dialog(title,desc,label,async d=>{
    const body=build(d);
    const out=await api(path,method,body&&Object.keys(body).length?body:undefined);
    modal.close();modal.innerHTML="";
    if(out.temporary)dialog("Данные для входа",note("Логин — "+out.login)+note("Передайте временный пароль лично. Он показан один раз.")+`<code class="key">${html(out.temporary)}</code>`);
    else toast(out.due_on?"Книга выдана до "+day(out.due_on):out.expires_at?"Бронь до "+time(out.expires_at):out.job?"Задание № "+out.job+" принято.":"Готово");
    await refresh();
  });
}
const bookFields=x=>field("title","Название","text",x.title,"required maxlength=180")+field("authors","Автор","text",x.authors,"required maxlength=180")+field("year","Год издания","number",x.year,"min=1 max=9999")+field("isbn","ISBN","text",x.isbn,"maxlength=50");
const copyFields=()=>field("inv_no","Инвентарный номер")+field("shelf","Полка");
const editionData=d=>({...d,year:d.year?Number(d.year):null,isbn:d.isbn||null});
const ticket=()=>field("ticket","Номер заявки","text","","required minlength=2 maxlength=32");
const roles='<label>Роль<select name="role"><option value="librarian">Библиотекарь</option><option value="admin">Администратор</option></select></label>';
const find=(rows,id)=>rows?.find(x=>x.id===id);
const info=x=>note(x.title+" · № "+x.inv_no);
async function click(a,id){
  if(a==="close"){modal.close();modal.innerHTML="";return}
  if(!user)return;
  if(a==="exit"){await api("/sessions/current","DELETE");signIn();return}
  if(a==="password")return password();
  if(a==="nav")return go(id);
  if(a==="reset")return go(tab);
  if(a==="reload")return refresh();
  if(a==="print")return window.print();
  if(a==="prev"||a==="next"){page+=a==="prev"?-1:1;window.scrollTo(0,0);return refresh()}
  id=Number(id);
  const x=find(Array.isArray(data)?data:data.items,id);
  const h=find(data.holds instanceof Array?data.holds:null,id);
  switch(a){
    case "new":return operation("Новая книга",bookFields({})+copyFields(),"Добавить","/copies","POST",editionData);
    case "details":return dialog("Карточка экземпляра",info(x)+btn("edit","Изменить издание",id)+btn("another","Добавить экземпляр",id)+(x.status==="free"?btn("retire","Списать экземпляр",id,"danger"):""));
    case "another":return operation("Ещё один экземпляр",note(x.title)+copyFields(),"Добавить","/copies","POST",d=>({...d,edition_id:x.edition_id}));
    case "edit":return operation("Сведения об издании",note("Обновятся все экземпляры издания.")+bookFields(x),"Сохранить","/editions/"+x.edition_id,"PATCH",editionData);
    case "retire":return operation("Списание",info(x)+field("act_no","Номер акта списания"),"Списать","/copies/"+id+"/retire");
    case "hold":case "issue":case "issueHeld":{
      const b=a==="issueHeld"?h:x;
      const isHold=a==="hold";
      return operation(isHold?"Бронь на 24 часа":"Выдача на 14 дней",info(b)+(staff()?field("card_no","Читательский билет","text",b.card_no):note("Билет "+user.card.card_no)),
        isHold?"Забронировать":"Выдать",isHold?"/holds":"/loans","POST",d=>({...d,copy_id:b.copy_id||id}));
    }
    case "giveback":return operation("Возврат книги",info(find(data.loans,id)),"Подтвердить возврат","/loans/"+id+"/return");
    case "cancel":return operation("Отмена брони",info(h),"Снять бронь","/holds/"+id,"DELETE");
    case "newReader":return operation("Читательский билет",field("full_name","Фамилия и имя","text","","required maxlength=180")+loginField()+field("card_no","Номер билета")+field("valid_to","Действует до","date"),"Оформить","/readers");
    case "renew":return operation("Срок билета",person(x)+field("valid_to","Действует до","date",x.valid_to),"Сохранить","/readers/"+id,"PATCH");
    case "newStaff":return operation("Новый сотрудник",loginField()+roles+ticket(),"Добавить","/accounts");
    case "rights":return operation("Доступ · "+x.login,note("Изменения завершат все сеансы пользователя.")+
      `<label>Действие<select name="choice"><option value="enable">${x.enabled?"Заблокировать":"Разблокировать"}</option>
       <option value="reset">Выдать временный пароль</option>${x.role==="reader"?"":`<option value="role">Назначить роль «${role[x.role==="admin"?"librarian":"admin"]}»</option>`}</select></label>`+ticket(),
      "Применить","/accounts/"+id,"PATCH",d=>({ticket:d.ticket,...(d.choice==="enable"?{enabled:!x.enabled}:d.choice==="reset"?{reset:true}:{role:x.role==="admin"?"librarian":"admin"})}));
    case "backup":return operation("Создание копии",note("Переносимая копия будет создана без действующих сеансов."),"Создать","/backups");
  }
}
document.addEventListener("click",e=>{
  const b=e.target.closest("[data-action]");
  if(b)click(b.dataset.action,b.dataset.id).catch(e=>toast(e.message));
});
modal.addEventListener("cancel",()=>{modal.innerHTML=""});
(async()=>{
  try{demo=(await api("/health")).demo}
  catch(e){root.innerHTML='<p class="loading">Сервис недоступен. Обновите страницу позднее.</p>';return}
  try{user=await api("/me");start()}catch{signIn()}
})();
