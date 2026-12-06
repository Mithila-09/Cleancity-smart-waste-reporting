'use strict';
/* Role portal frontend. Uses the same green/ivory design system as the
   original CleanCity demo and talks only to the Flask REST API. */

const ICON_PATHS = {
  home:'M3 11 12 3l9 8v10h-6v-7H9v7H3z',
  reports:'M5 3h14v18H5zM8 8h8M8 12h8M8 16h5',
  new:'M12 4v16M4 12h16',
  locations:'M20 10c0 6-8 12-8 12S4 16 4 10a8 8 0 1 1 16 0zM15 10a3 3 0 1 1-6 0 3 3 0 0 1 6 0',
  updates:'M6 9a6 6 0 0 1 12 0v7l2 3H4l2-3zM10 22h4',
  statistics:'M4 20V9h4v11m4 0V4h4v16m4 0V12h3v8',
  admin:'M12 3v3m0 12v3M3 12h3m12 0h3M5.6 5.6l2.1 2.1m8.6 8.6 2.1 2.1M5.6 18.4l2.1-2.1m8.6-8.6 2.1-2.1M17 12a5 5 0 1 1-10 0 5 5 0 0 1 10 0',
  volunteer:'M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM4 21c0-4 3.6-7 8-7s8 3 8 7',
  requests:'M7 4h10v16l-5-3-5 3zM9 9h6M9 13h4',
  assignments:'M4 7h16v13H4zM8 7V4h8v3M4 12h16',
  users:'M9 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM2 21c0-4 3-7 7-7s7 3 7 7m2-15v6m-3-3h6',
  waste:'M5 6h14M9 6V3h6v3M7 6l1 15h8l1-15M10 9v8m4-8v8',
  photo:'M3 7h4l2-3h6l2 3h4v14H3zM16 13a4 4 0 1 1-8 0 4 4 0 0 1 8 0'
};
function icon(name){return `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${ICON_PATHS[name]||ICON_PATHS.waste}"/></svg>`}
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fmt = d => d ? new Intl.DateTimeFormat('en-GB',{day:'numeric',month:'short',year:'numeric',timeZone:'Asia/Dhaka'}).format(new Date(d)) : '—';
const fmtTime = d => d ? new Intl.DateTimeFormat('en-GB',{day:'numeric',month:'short',hour:'2-digit',minute:'2-digit',timeZone:'Asia/Dhaka'}).format(new Date(d))+' BST' : '—';
const $ = (sel,root=document) => root.querySelector(sel);
const $$ = (sel,root=document) => [...root.querySelectorAll(sel)];

let META = {areas:[],days:[],categories:[],statuses:[],requestable_statuses:[],area_coords:{}};
let csrf = '';
let me = null;
let route = 'login';
let selectedId = null;
let toastTimer;
let data = {reports:[],opportunities:[],requests:[],assignments:[],volunteers:[],availability:[],adminRequests:[],adminAssignments:[],users:[],notifications:[],report:null,detail:null,dash:null};
let filters = {search:'',category:'',status:'',area:'',mine:false};
let opp = {area:'',day:'',search:'',category:'',status:''};
let adminFilters = {status:'',area:'',approval:'',assignment:''};
let regRole = 'citizen';
let draftPhoto = null;

const app = $('#portal-app');

// ---------------------------------------------------------------------------
// API + feedback
// ---------------------------------------------------------------------------
async function api(path, options={}){
  const method = (options.method || 'GET').toUpperCase();
  const headers = {Accept:'application/json'};
  let payload;
  if(options.body instanceof FormData){payload = options.body}
  else if(options.body !== undefined){headers['Content-Type']='application/json';payload=JSON.stringify(options.body)}
  if(!['GET','HEAD','OPTIONS'].includes(method)) headers['X-CSRF-Token'] = csrf;
  let response;
  try{
    response = await fetch('/api'+path,{method,headers,credentials:'same-origin',body:payload});
  }catch(e){throw new Error('Cannot reach the CleanCity server.')}
  let result = {};
  try{result = await response.json()}catch(e){}
  if(!response.ok || result.ok === false){
    if(response.status === 401 && me){me=null;await refreshNotifications();route='login'}
    throw new Error(result.error || 'Request failed.');
  }
  return result;
}
function toast(text){
  const el=$('#portal-toast');el.textContent=text;el.hidden=false;clearTimeout(toastTimer);
  toastTimer=setTimeout(()=>{el.hidden=true},4000);
}
function toastError(e){toast(e.message || 'Something went wrong.')}

function modal(title, bodyHtml, actions){
  $('#portal-modal-title').textContent=title;
  $('#portal-modal-body').innerHTML=bodyHtml;
  const box=$('#portal-modal-actions');box.innerHTML='';
  (actions||[{label:'Close',className:''}]).forEach(a=>{
    const b=document.createElement('button');b.textContent=a.label;if(a.className)b.className=a.className;
    b.onclick=async()=>{try{const keep=await a.onClick();if(!keep)$('#portal-modal').close()}catch(e){toastError(e)}};
    box.appendChild(b);
  });
  $('#portal-modal').showModal();
}
function closeModal(){$('#portal-modal').close()}
function confirmModal(title,message,onYes,yesLabel='Confirm',extraHtml=''){
  modal(title,`<p>${message}</p>${extraHtml}`,[
    {label:'Cancel'},
    {label:yesLabel,className:'primary',onClick:onYes}
  ]);
}
function statusBadge(s){
  const map={'Submitted':'submitted','Under Review':'review','Awaiting Volunteer Assignment':'awaiting','Assigned':'scheduled','In Progress':'progress','Resolved':'resolved','pending':'pending','approved':'approved','rejected':'rejected','cancelled':'cancelled','completed':'completed','verified':'verified','scheduled':'scheduled','active':'active'};
  return `<span class="badge ${map[s]||''}">${esc(s||'—')}</span>`;
}
function heading(k,t,p,extra=''){return `<div class="heading"><div><div class="eyebrow">${esc(k)}</div><h1>${t}</h1><p>${esc(p)}</p></div>${extra}</div>`}
function empty(text){return `<div class="empty"><h3>Nothing here yet.</h3><p>${esc(text)}</p></div>`}
function tagList(values){return values&&values.length?`<div class="tag-list">${values.map(v=>`<span>${esc(v)}</span>`).join('')}</div>`:'<span class="subtle">Not specified</span>'}

// ---------------------------------------------------------------------------
// Navigation and loading
// ---------------------------------------------------------------------------
const NAV = {
  guest:[['login','Sign in','home'],['register','Register','new']],
  admin:[['home','Overview','home'],['reports','Reports','reports'],['volunteers','Volunteers','users'],['availability','Availability','statistics'],['assignments','Cleanup teams','assignments'],['requests','Volunteer Requests','requests'],['notifications','Notifications','updates'],['users','Manage users','admin'],['data','Data & export','statistics']],
  citizen:[['home','Overview','home'],['reports','My reports','reports'],['new','Report waste','new'],['notifications','Notifications','updates']],
  volunteer:[['home','Overview','home'],['opportunities','Find Cleanup Opportunities','locations'],['my-requests','My Requests','requests'],['my-assignments','My Assignments','assignments'],['notifications','Notifications','updates']]
};
const LABELS = {
  login:'Sign in',register:'Register',home:'Overview',reports:'Reports',new:'Report waste',
  detail:'Report details',opportunities:'Find Cleanup Opportunities','my-requests':'My Requests',
  'my-assignments':'My Assignments',volunteers:'Volunteers',availability:'Volunteer Availability',
  assignments:'Cleanup Assignments',requests:'Volunteer Requests',notifications:'Notifications',
  users:'Manage users',data:'Data & export','volunteer-profile':'Volunteer profile'
};
function navItems(){return NAV[me?me.role:'guest']||NAV.guest}
function renderChrome(){
  const items=navItems();
  $('#portal-nav').innerHTML=items.map(([id,label,ico])=>`<button data-nav="${id}" class="${route===id?'active':''}" ${route===id?'aria-current="page"':''}>${icon(ico)}${label}</button>`).join('');
  $$('[data-nav]').forEach(b=>b.onclick=()=>go(b.dataset.nav));
  $('#portal-crumb').textContent=LABELS[route]||'Overview';
  $('#portal-nav-label').textContent=(me?me.role:'guest').toUpperCase()+' WORKSPACE';
  $('#portal-avatar').textContent=me?me.initials:'CC';
  $('#portal-name').textContent=me?me.display_name:'Guest';
  $('#portal-role').textContent=me?`${me.role==='citizen'?'Citizen':me.role==='volunteer'?'Volunteer · '+(me.volunteer_status||'pending'):'Administrator'} · Chattogram`:'Not signed in';
  $('#portal-auth-action').textContent=me?'Sign out':'Sign in';
  $('#portal-updates').hidden=!me;
}
async function go(to,options={}){
  route=to;
  if(options.id!==undefined)selectedId=Number(options.id);
  if(options.resetFilters){filters={search:'',category:'',status:'',area:'',mine:false};opp={area:'',day:'',search:'',category:'',status:''}}
  try{await loadRoute()}catch(e){toastError(e)}
  renderChrome();render();
  window.scrollTo(0,0);
}
async function refreshNotifications(){
  if(!me){data.notifications=[];return}
  const r=await api('/notifications');data.notifications=r.notifications;
  $('#portal-update-count').textContent=r.unread?'· '+r.unread:'';
}
async function query(path,params){
  const q=new URLSearchParams();Object.entries(params||{}).forEach(([k,v])=>{if(v!==''&&v!==false&&v!==null&&v!==undefined)q.set(k,v)});
  return api(path+(q.toString()?'?'+q.toString():''));
}
async function loadRoute(){
  if(!me && !['login','register'].includes(route)){route='login';return}
  if(me && ['login','register'].includes(route)){route='home'}
  switch(route){
    case 'home':
      if(me.role==='admin'){data.dash=(await api('/admin/stats')).stats;data.reports=(await query('/reports',{search:'',category:'',status:'',area:''})).reports}
      else if(me.role==='volunteer'){
        data.dash={available:0,pending:0,assigned:0,completed:0,upcoming:0};
        const [opps,reqs,assigns]=await Promise.all([api('/volunteer/opportunities'),api('/volunteer/requests'),api('/volunteer/assignments')]);
        data.opportunities=opps.reports;data.requests=reqs.requests;data.assignments=assigns.assignments;
        data.dash.available=opps.total_available;
        data.dash.pending=data.requests.filter(r=>r.status==='pending').length;
        data.dash.assigned=data.assignments.filter(a=>['scheduled','active'].includes(a.status)).length;
        data.dash.completed=data.assignments.filter(a=>['completed','verified'].includes(a.status)).length;
        data.dash.upcoming=data.assignments.filter(a=>a.status==='scheduled').length;
      }else{
        data.reports=(await query('/reports',{search:'',category:'',status:'',area:'',mine:true})).reports;
      }
      break;
    case 'reports':
      data.reports=(await query('/reports',filters)).reports;break;
    case 'detail':
      data.detail=me.role==='volunteer'
        ?(await api('/volunteer/opportunities/'+selectedId)).report
        :(await api('/reports/'+selectedId)).report;
      break;
    case 'opportunities':
      data.opportunities=(await query('/volunteer/opportunities',opp)).reports;break;
    case 'my-requests':
      data.requests=(await api('/volunteer/requests')).requests;break;
    case 'my-assignments':
      data.assignments=(await api('/volunteer/assignments')).assignments;break;
    case 'volunteers':
      data.volunteers=(await api('/admin/volunteers')).volunteers;break;
    case 'availability':
      data.availability=(await query('/admin/availability',adminFilters)).volunteers;break;
    case 'requests':
      data.adminRequests=(await query('/admin/requests',{status:adminFilters.status,area:adminFilters.area})).requests;break;
    case 'assignments':
      data.adminAssignments=(await query('/admin/assignments',{status:adminFilters.status})).assignments;break;
    case 'users':
      data.users=(await api('/admin/users')).users;break;
    case 'notifications':
      await refreshNotifications();break;
    case 'data':
      data.reports=(await query('/reports',{search:'',category:'',status:'',area:''})).reports;break;
  }
}

// ---------------------------------------------------------------------------
// Render dispatcher
// ---------------------------------------------------------------------------
function render(){
  const pages={login:authPage,register:authPage,home:homePage,reports:reportsPage,new:newReportPage,
    detail:detailPage,opportunities:opportunitiesPage,'my-requests':myRequestsPage,'my-assignments':myAssignmentsPage,
    volunteers:volunteersPage,availability:availabilityPage,requests:adminRequestsPage,
    assignments:adminAssignmentsPage,users:usersPage,notifications:notificationsPage,data:dataPage};
  app.innerHTML=`<div class="page">${(pages[route]||homePage)()}</div>`;
  bindPage();
}

// ---------------------------------------------------------------------------
// Authentication pages
// ---------------------------------------------------------------------------
function authPage(){
  const register=route==='register';
  const tabs=`<div class="tabs"><button data-auth="login" class="${!register?'active':''}">Sign in</button><button data-auth="register" class="${register?'active':''}">Create account</button></div>`;
  if(!register){
    return `${heading('ROLE-BASED ACCESS','Welcome back.','Sign in to the workspace for your role.')}${tabs}
    <div class="grid-2"><section class="panel"><div class="panel-head"><h2>Sign in</h2><span class="badge">SECURE SESSION</span></div>
    <form id="login-form" class="panel-body"><label class="field">Email address *<input id="login-email" type="email" autocomplete="username" required placeholder="you@example.com"></label>
    <label class="field">Password *<input id="login-password" type="password" autocomplete="current-password" required placeholder="Your password"></label>
    <div id="login-error" class="form-error" role="alert"></div><div class="action-row"><button class="primary" type="submit">Sign in →</button>
    <button type="button" data-auth="register">Create an account</button></div></form></section>
    <aside class="stack"><section class="panel"><div class="panel-head"><h2>Three workspaces. One city.</h2></div><div class="panel-body">
    ${[['Citizen','Submit and track waste reports.'],['Volunteer','Discover cleanups and request assignments.'],['Admin','Review people, requests and cleanup teams.']].map(([t,p])=>`<div class="guide-step"><div class="step-num">${icon(t==='Citizen'?'reports':t==='Volunteer'?'volunteer':'admin')}</div><div><strong>${t}</strong><p>${p}</p></div></div>`).join('')}
    </div></section><section class="panel"><div class="panel-body"><span class="eyebrow">ACCOUNT ACCESS</span>
    <p class="small" style="margin-top:10px">Use the account details supplied by your coordinator. Demo credentials are intentionally hidden on this screen.</p></div></section></aside></div>`;
  }
  const areas=META.areas.map(a=>`<label><input type="checkbox" name="areas" value="${esc(a)}">${esc(a)}</label>`).join('');
  const days=META.days.map(d=>`<label><input type="checkbox" name="days" value="${esc(d)}">${esc(d)}</label>`).join('');
  return `${heading('JOIN CLEANCITY','Choose how you want to help.','Registration is separated for citizens and volunteers.')}${tabs}
  <section class="panel"><div class="panel-head"><h2>Create your account</h2><span class="badge">ROLE SELECTION</span></div>
  <form id="register-form" class="panel-body">
  <div class="role-switch"><button type="button" data-reg-role="citizen" class="${regRole==='citizen'?'active':''}">${icon('reports')}Citizen / user<small>Report waste and follow progress</small></button>
  <button type="button" data-reg-role="volunteer" class="${regRole==='volunteer'?'active':''}">${icon('volunteer')}Volunteer<small>Request cleanup assignments</small></button></div>
  <div class="form-row"><label class="field">Full name *<input id="reg-name" maxlength="120" required autocomplete="name"></label><label class="field">Phone number *<input id="reg-phone" maxlength="40" required autocomplete="tel"></label></div>
  <label class="field">Email address *<input id="reg-email" type="email" maxlength="160" required autocomplete="email"></label>
  <label class="field">Password *<input id="reg-password" type="password" minlength="8" required autocomplete="new-password"><small>At least 8 characters with letters and numbers.</small></label>
  <div data-role-block="volunteer" ${regRole==='volunteer'?'':'hidden'}>
    <div class="form-section"><h3>Volunteer details</h3><label class="field">About you <span class="muted">(optional)</span><textarea id="reg-bio" maxlength="1500" placeholder="Experience, transport, or anything useful for the coordinator…"></textarea></label>
    <strong class="small">Preferred working areas * <span class="muted">(select one or more)</span></strong><div class="check-grid">${areas}</div>
    <strong class="small">Available days * <span class="muted">(select one or more)</span></strong><div class="check-grid">${days}</div></div></div>
  <div data-role-block="citizen" ${regRole==='citizen'?'':'hidden'}><div class="form-section"><p class="small">Citizens can submit reports, search the directory, and receive status notifications. Administrative and volunteer tools are never shown to citizens.</p></div></div>
  <div id="register-error" class="form-error" role="alert"></div>
  <div class="action-row"><button class="primary" type="submit">Create account →</button><button type="button" data-auth="login">I already have an account</button></div>
  </form></section>`;
}

// ---------------------------------------------------------------------------
// Dashboard pages
// ---------------------------------------------------------------------------
function statCards(cards){
  return `<div class="stats">${cards.map(([n,t,s,ico])=>`<div class="stat"><div class="stat-top"><span>${esc(t)}</span><span class="symbol" aria-hidden="true">${ico}</span></div><strong>${String(n).padStart(2,'0')}</strong><small>${esc(s)}</small></div>`).join('')}</div>`;
}
function homePage(){
  if(!me)return authPage();
  if(me.role==='admin'){
    const d=data.dash||{};
    return `${heading('ADMIN WORKSPACE','Keep the cleanup moving.','Review reports, volunteers, requests and cleanup teams.',`<button class="primary" data-go="requests">Review volunteer requests →</button>`)}
    <section class="role-hero"><div class="hero-copy"><span class="eyebrow">CITY COORDINATION</span><h2>Every request has<br>a right volunteer.</h2><p>Match area, availability and workload before confirming a cleanup team. Final verification stays with the administrator.</p>
    <button data-go="volunteers">Review volunteers <span style="margin-left:18px">→</span></button></div>
    <div class="hero-side"><div class="big">${d.pending_requests??0}</div><p>volunteer requests<br>awaiting a decision</p><small>${d.pending_volunteers??0} volunteer registrations pending</small></div></section>
    ${statCards([[d.reports??0,'Total reports','All records','▤'],[d.open_reports??0,'Open reports','Not yet resolved','○'],[d.volunteers??0,'Volunteers','Registered helpers','♟'],[d.active_assignments??0,'Active assignments','Scheduled or underway','↗']])}
    <div class="grid-2"><section class="panel"><div class="panel-head"><h2>Latest reports</h2><button class="quiet" data-go="reports">View all →</button></div>
    ${data.reports.slice(0,5).map(reportRow).join('')||empty('No reports yet.')}</section>
    <aside class="stack"><section class="panel"><div class="panel-head"><h2>Quick actions</h2></div><div class="panel-body"><div class="inline-actions">
    <button data-go="volunteers">Volunteer management</button><button data-go="availability">Availability table</button><button data-go="assignments">Cleanup teams</button><button data-go="data">Export / import</button>
    </div></div></section><section class="panel"><div class="panel-body"><span class="eyebrow">WORKFLOW</span><p class="small" style="margin-top:10px">Submitted → Under Review → Awaiting Volunteer Assignment → Assigned → In Progress → Resolved</p></div></section></aside></div>`;
  }
  if(me.role==='volunteer'){
    const d=data.dash||{};
    const upcoming=data.assignments.filter(a=>a.status==='scheduled').slice(0,4);
    return `${heading('VOLUNTEER WORKSPACE','Find work that fits your week.','Browse citizen reports, request eligible cleanups and follow your assignments.',`<button class="primary" data-go="opportunities">Find Cleanup Opportunities →</button>`)}
    <section class="role-hero"><div class="hero-copy"><span class="eyebrow">CHATTOGRAM / COMMUNITY</span><h2>Your time can<br>change a street.</h2><p>Choose your area and day, open a report and send a request. An administrator makes the final assignment.</p>
    <button data-go="opportunities">Browse reports <span style="margin-left:18px">→</span></button></div>
    <div class="hero-side"><div class="big">${d.available??0}</div><p>eligible reports<br>match your availability</p><small>${d.pending??0} pending · ${d.assigned??0} assigned</small></div></section>
    ${statCards([[d.available??0,'Available reports','Eligible to request','▤'],[d.pending??0,'My pending requests','Awaiting admin','◷'],[d.assigned??0,'Approved assignments','Scheduled or active','↗'],[d.completed??0,'Completed activities','Submitted or verified','✓']])}
    <div class="grid-2"><section class="panel"><div class="panel-head"><h2>Upcoming assignments</h2><button class="quiet" data-go="my-assignments">View all →</button></div>
    ${upcoming.map(assignmentCard).join('')||empty('No upcoming assignments. Request an eligible report to get started.')}</section>
    <aside class="stack"><section class="panel"><div class="panel-head"><h2>My availability</h2></div><div class="panel-body">${tagList(me.areas)}${tagList(me.days)}<p class="small" style="margin:10px 0 0">Update availability by registering a new volunteer profile, or contact the administrator.</p></div></section>
    <section class="panel"><div class="panel-body"><span class="eyebrow">REQUEST STATUS</span><p class="small" style="margin-top:10px">Pending → Approved or Rejected. Approved requests become assignments; you never confirm your own assignment.</p></div></section></aside></div>`;
  }
  const mine=data.reports||[];
  return `${heading('COMMUNITY OVERVIEW','Small reports. Real possibilities.','Track your submissions and see how the city is moving forward.',`<button class="primary" data-go="new">＋ Report waste</button>`)}
  <section class="role-hero"><div class="hero-copy"><span class="eyebrow">YOUR NEIGHBORHOOD. OUR SHARED RESPONSIBILITY.</span><h2>Cleaner streets begin<br>with one small action.</h2><p>See waste where it shouldn’t be? Share a location and a photo, then follow every status update.</p>
  <button data-go="new">Make a report <span style="margin-left:18px">→</span></button></div>
  <div class="hero-side"><div class="big">${mine.length}</div><p>of your reports<br>in this workspace</p><small>PERSONAL REPORT HISTORY</small></div></section>
  ${statCards([[mine.length,'My reports','Submitted by you','▤'],[mine.filter(r=>r.status!=='Resolved').length,'Open','Awaiting or in progress','○'],[mine.filter(r=>r.assignments&&r.assignments.length).length,'With a team','Cleanup team assigned','♟'],[mine.filter(r=>r.status==='Resolved').length,'Resolved','Verified complete','✓']])}
  <div class="grid-2"><section class="panel"><div class="panel-head"><h2>My recent reports</h2><button class="quiet" data-go="reports">View all →</button></div>${mine.slice(0,5).map(reportRow).join('')||empty('You have not submitted a report yet.')}</section>
  <aside class="stack"><section class="panel"><div class="panel-head"><h2>Find a report</h2></div><div class="panel-body"><p class="small">Search by title, category, area or report ID in the directory.</p><button data-go="reports">Open report directory →</button></div></section>
  <section class="panel"><div class="panel-body"><span class="eyebrow">STATUS FLOW</span><p class="small" style="margin-top:10px">Submitted → Under Review → Awaiting Volunteer Assignment → Assigned → In Progress → Resolved</p></div></section></aside></div>`;
}

// ---------------------------------------------------------------------------
// Shared report list / form / detail
// ---------------------------------------------------------------------------
function reportRow(r){
  return `<div class="report-row"><div class="category-icon">${icon('waste')}</div><div class="report-info"><button data-report="${r.id}">${esc(r.title)}</button><small>${esc(r.area)} · ${esc(r.category)}</small></div><div class="row-right">${statusBadge(r.status)}<small>${r.display_id} · ${fmt(r.created_at)}</small></div></div>`;
}
function filterControls(mode){
  const f=mode==='reports'?filters:opp;
  const searchId=mode==='reports'?'report-search':'opp-search';
  return `<div class="filters">
    <label><span class="filter-label">Search reports</span><input id="${searchId}" placeholder="Search title, area, category, ID…" value="${esc(f.search)}"></label>
    <label><span class="filter-label">Category</span><select id="${mode}-category"><option value="">All categories</option>${META.categories.map(c=>`<option ${f.category===c?'selected':''}>${esc(c)}</option>`).join('')}</select></label>
    <label><span class="filter-label">Status</span><select id="${mode}-status"><option value="">All statuses</option>${META.statuses.map(s=>`<option ${f.status===s?'selected':''}>${esc(s)}</option>`).join('')}</select></label>
    <label><span class="filter-label">Area</span><select id="${mode}-area"><option value="">All areas</option>${META.areas.map(a=>`<option ${f.area===a?'selected':''}>${esc(a)}</option>`).join('')}</select></label>
  </div>`;
}
function reportTable(rows,adminMode){
  if(!rows.length)return empty('Try a different filter or submit a new report.');
  return `<div class="table-scroll"><table class="report-table"><thead><tr><th>REPORT</th><th>AREA</th><th>STATUS</th><th>${adminMode?'ASSIGNMENT':'SUBMITTED'}</th><th>ACTION</th></tr></thead><tbody>
  ${rows.map(r=>`<tr><td><strong>${esc(r.title)}</strong><small>${r.display_id} · ${esc(r.category)}</small></td><td>${esc(r.area)}</td><td>${statusBadge(r.status)}</td><td>${adminMode?esc(r.team||'Unassigned'):fmt(r.created_at)}</td><td><button data-report="${r.id}">${adminMode?'Manage':'View'} →</button></td></tr>`).join('')}
  </tbody></table></div>`;
}
function reportsPage(){
  const admin=me.role==='admin';
  return `${heading('REPORT DIRECTORY','Every report has a next step.',admin?'Review every report and manage its cleanup workflow.':'Browse all reports and follow the ones you submitted.',admin?'':`<button class="primary" data-go="new">＋ Report waste</button>`)}
  ${filterControls('reports')}
  <div class="section-head"><label class="check-label" style="margin:0"><input type="checkbox" id="report-mine" ${filters.mine?'checked':''}>Only my reports</label>
  <button class="quiet" data-action="clear-report-filters">Reset filters</button></div>
  <div class="report-count" id="report-count">${data.reports.length} reports match your filters</div>
  <section class="panel" id="report-results">${reportTable(data.reports,admin)}</section>`;
}
function newReportPage(){
  return `${heading('CITIZEN REPORTING','See something? Share it.','A clear location and a useful photo help tell the full story.')}
  <div class="form-grid"><section class="panel"><div class="panel-head"><h2>New waste report</h2><span class="badge">SAVED IN DATABASE</span></div>
  <form id="new-report-form" class="panel-body" enctype="multipart/form-data">
  <label class="field">Report title *<input id="report-title" maxlength="160" required placeholder="e.g. Overflowing bin beside the bus stop"></label>
  <div class="form-row"><label class="field">Waste category *<select id="report-category" required><option value="">Select a category</option>${META.categories.map(c=>`<option>${esc(c)}</option>`).join('')}</select></label>
  <label class="field">Area *<select id="report-area" required><option value="">Select an area</option>${META.areas.map(a=>`<option>${esc(a)}</option>`).join('')}</select></label></div>
  <label class="field">Street address or landmark *<input id="report-address" maxlength="240" required></label>
  <label class="field">What needs attention? *<textarea id="report-description" minlength="15" maxlength="2000" required></textarea><small>At least 15 characters. Avoid personal contact details.</small></label>
  <span class="small" style="font-weight:550">Waste photograph <span class="muted">(optional)</span></span>
  <div class="dropzone"><img id="photo-preview" alt="Preview" hidden><strong>Add a useful, respectful photo</strong><p>JPEG, PNG, or WebP · maximum 2 MB</p>
  <input id="report-photo" type="file" accept="image/jpeg,image/png,image/webp" aria-label="Upload waste photograph"></div>
  <div id="new-report-error" class="form-error" role="alert"></div>
  <div class="action-row"><button class="primary" type="submit">Submit report →</button><button type="button" data-go="reports">Cancel</button></div></form></section>
  <aside class="form-aside"><section class="panel"><div class="panel-head"><h2>A good report goes further.</h2></div><div class="panel-body">
  ${[['Be specific','Include a nearby landmark and describe the location clearly.'],['Show the issue','Photograph the waste, not the people around it.'],['Follow progress','Use the report ID to find updates and your notification history.']].map(([t,p],i)=>`<div class="guide-step"><div class="step-num">${i+1}</div><div><strong>${t}</strong><p>${p}</p></div></div>`).join('')}
  </div></section></aside></div>`;
}
function detailPage(){
  const r=data.detail;
  if(!r)return heading('REPORT DETAILS','Report not found.','Choose a report from the directory.');
  const volunteer=me.role==='volunteer';
  const admin=me.role==='admin';
  const idx=META.statuses.indexOf(r.status);
  const steps=META.statuses.map((s,i)=>`<div class="progress-item ${i<=idx?'done':''}">${esc(s)}</div>`).join('');
  const assignments=r.assignments||[];
  return `${heading('REPORT '+r.display_id,esc(r.title),`${esc(r.area)} · ${esc(r.category)}`,statusBadge(r.status))}
  <button class="quiet" data-go="${volunteer?'opportunities':'reports'}" style="padding-left:0;margin-bottom:18px">← Back to ${volunteer?'opportunities':'reports'}</button>
  <div class="detail-grid"><article class="panel"><div class="panel-head"><h2>Report details</h2><span class="badge">${r.mine?'MY REPORT':'COMMUNITY REPORT'}</span></div><div class="panel-body">
  ${r.photo_url?`<img class="detail-photo" src="${esc(r.photo_url)}" alt="Uploaded waste photograph">`:`<div class="image placeholder">${icon('photo')}<span>No photograph attached.</span></div>`}
  <dl class="details-dl"><div><dt>Public location</dt><dd>${esc(r.address)}</dd></div><div><dt>Submitted</dt><dd>${fmt(r.created_at)}</dd></div>
  <div><dt>Cleanup assignment</dt><dd>${esc(r.team||'Unassigned')}${r.assigned_day?' · '+esc(r.assigned_day):''}</dd></div>
  ${r.resolved_at?`<div><dt>Resolved</dt><dd>${fmt(r.resolved_at)}</dd></div>`:''}</dl>
  <h3>What was reported</h3><p class="small" style="white-space:pre-wrap;overflow-wrap:anywhere">${esc(r.description)}</p>
  <div class="progress-strip" aria-label="Current stage: ${esc(r.status)}">${steps}</div>
  ${r.resolution_note?`<div class="notice">Resolution note: ${esc(r.resolution_note)}</div>`:''}
  </div></article><aside class="stack">
  <section class="panel"><div class="panel-head"><h2>Progress history</h2></div><div class="panel-body limit-height">
  ${(r.history||[]).slice().reverse().map(h=>`<div class="history-item"><strong>${esc(h.to_status)}</strong><small>${fmtTime(h.created_at)} · ${esc(h.actor||'System')}</small><p>${esc(h.note)}</p></div>`).join('')||'<p class="small">No history recorded.</p>'}
  </div></section>
  ${assignments.length?`<section class="panel"><div class="panel-head"><h2>Cleanup team</h2><span class="badge">${assignments.length} member(s)</span></div><div class="panel-body">
  ${assignments.map(a=>`<div class="assignment-card"><h3>${esc(a.volunteer_name||'Volunteer')}</h3><div class="subtle">${esc(a.day)} · ${statusBadge(a.status)}</div>${a.instructions?`<p class="small" style="margin:8px 0 0">${esc(a.instructions)}</p>`:''}</div>`).join('')}
  </div></section>`:''}
  ${volunteer?volunteerDetailActions(r):''}
  ${admin?adminDetailActions(r):''}
  ${me.role==='citizen'&&r.mine?`<section class="panel"><div class="panel-head"><h2>Manage my report</h2><span class="badge">OWNER</span></div><div class="panel-body"><p class="small">You can remove your own report. Its history and cleanup requests are removed with it.</p><button class="danger" data-action="delete-report" data-id="${r.id}">Delete my report</button></div></section>`:''}
  </aside></div>`;
}
function volunteerDetailActions(r){
  const days=r.eligible_days||[];
  const pending=r.my_request;
  let content='';
  if(pending){
    content=`<div class="notice">Your request is <strong>${esc(pending.status)}</strong>${pending.day?' for '+esc(pending.day):''}. ${pending.reason?'<div class="reason">Reason: '+esc(pending.reason)+'</div>':''}</div>`;
  }else if(r.can_request&&days.length){
    content=`<p class="small">Select one of your available days to request this cleanup.</p><button class="primary" data-action="open-request" data-id="${r.id}">Request to Volunteer</button>`;
  }else{
    content=`<div class="notice">This report is not eligible for a new request. It may already be assigned or resolved, or you may have a conflicting assignment.</div>`;
  }
  if(r.my_assignment&&r.my_assignment.status==='scheduled'){
    content+=`<div class="form-section"><p class="small">You have a scheduled cleanup on ${esc(r.my_assignment.day)}.</p><button class="danger" data-action="withdraw-assignment" data-id="${r.my_assignment.id}">Withdraw from cleanup</button></div>`;
  }
  return `<section class="panel"><div class="panel-head"><h2>Volunteer request</h2><span class="badge">PENDING APPROVAL</span></div><div class="panel-body">${content}</div></section>`;
}
function adminDetailActions(r){
  const suggestions=r.suggestions||[];
  const days=[...new Set(suggestions.flatMap(s=>s.eligible_days||[]))];
  return `<section class="panel"><div class="panel-head"><h2>Smart team assignment</h2><span class="badge">ADMIN ONLY</span></div><div class="panel-body">
  <p class="small">Matching uses report area, preferred areas, available days, approval status and existing workload.</p>
  ${suggestions.length?`<div class="limit-height">${suggestions.map(s=>`<div class="match-card"><div><strong>${esc(s.profile.full_name)}</strong>
  <div class="subtle">${esc(s.profile.email)} · ${s.profile.workload} active assignment(s)</div>
  ${tagList(s.profile.areas)}${tagList(s.profile.days)}<div class="small">${s.reasons.map(esc).join(' · ')}</div></div>
  <label class="check-label"><input type="checkbox" class="suggestion-check" value="${s.profile.id}" ${s.available?'':'disabled'}> ${s.available?'Select':'Busy'}</label></div>`).join('')}</div>
  <div class="form-section"><label class="field">Cleanup day<select id="assign-day"><option value="">Choose a day</option>${days.map(d=>`<option>${esc(d)}</option>`).join('')}</select></label>
  <label class="field">Instructions <span class="muted">(optional)</span><textarea id="assign-instructions" maxlength="1000"></textarea></label>
  <div id="assign-error" class="form-error"></div><button class="primary" data-action="create-team" data-id="${r.id}">Assign team & save →</button></div>`
  :'<p class="small">No approved, active volunteers are available right now.</p>'}
  </div></section>
  ${r.status!=='Resolved'?`<section class="panel"><div class="panel-head"><h2>Update report status</h2></div><div class="panel-body"><label class="field">Next status<select id="next-status">${META.statuses.map(s=>`<option ${s===r.status?'selected':''}>${esc(s)}</option>`).join('')}</select></label>
  <label class="field">Note <textarea id="status-note" maxlength="1000"></textarea></label><div id="status-error" class="form-error"></div>
  <button data-action="update-status" data-id="${r.id}">Save status update</button></div></section>`:''}
  <section class="panel"><div class="panel-head"><h2>Cancel report</h2><span class="badge">ADMIN ONLY</span></div><div class="panel-body"><p class="small">Remove this report and all of its workflow records.</p><button class="danger" data-action="cancel-report" data-id="${r.id}">Cancel report</button></div></section>`;
}

// ---------------------------------------------------------------------------
// Volunteer opportunity pages
// ---------------------------------------------------------------------------
function opportunitiesPage(){
  const areaFilter=`<label><span class="filter-label">Area selection</span><select id="opp-area"><option value="">All areas</option>${META.areas.map(a=>`<option ${opp.area===a?'selected':''}>${esc(a)}</option>`).join('')}</select></label>`;
  const dayFilter=`<label><span class="filter-label">Day selection</span><select id="opp-day"><option value="">All days</option>${META.days.map(d=>`<option ${opp.day===d?'selected':''}>${esc(d)}</option>`).join('')}</select></label>`;
  return `${heading('FIND CLEANUP OPPORTUNITIES','Discover reports near you.','Browse all available waste reports. Filters are optional.',`<button class="quiet" data-action="clear-opp-filters">Reset filters</button>`)}
  <div class="filters"><label><span class="filter-label">Search reports</span><input id="opp-search" placeholder="Title, category, area, report ID…" value="${esc(opp.search)}"></label>
  ${areaFilter}${dayFilter}
  <label><span class="filter-label">Waste category</span><select id="opp-category"><option value="">All categories</option>${META.categories.map(c=>`<option ${opp.category===c?'selected':''}>${esc(c)}</option>`).join('')}</select></label>
  <label><span class="filter-label">Report status</span><select id="opp-status"><option value="">Eligible statuses</option>${META.statuses.map(s=>`<option ${opp.status===s?'selected':''}>${esc(s)}</option>`).join('')}</select></label></div>
  <p class="filter-note">Reports are shown with a request option only when your availability, approval status and existing schedule allow it. Completed reports never accept new requests.</p>
  <div class="report-count" id="opp-count">${data.opportunities.length} report(s) shown</div>
  <section id="opp-results">${opportunityList(data.opportunities)}</section>`;
}
function opportunityList(rows){
  if(!rows.length)return empty('No reports match these filters. Try clearing them or browse all reports.');
  return rows.map(r=>`<div class="opportunity"><div><h3>${esc(r.title)}</h3><div class="meta">${r.display_id} · ${esc(r.area)} · ${esc(r.category)} · ${fmt(r.created_at)}</div>
  <div class="meta">${statusBadge(r.status)} ${r.can_request?`<span class="badge approved">MATCHES YOUR AVAILABILITY</span>`:'<span class="badge">NO REQUEST SLOT</span>'}</div>
  <div class="meta">Eligible days: ${(r.eligible_days||[]).join(', ')||'none'}</div></div>
  <div class="actions"><button data-report="${r.id}">View details →</button>
  ${r.can_request?`<button class="primary" data-action="open-request" data-id="${r.id}">Request to Volunteer</button>`:'<span class="locked">Request unavailable</span>'}</div></div>`).join('');
}
function myRequestsPage(){
  const rows=data.requests;
  return `${heading('MY REQUESTS','Every request has an answer.','Track pending approvals, decisions and your request history.')}
  <section class="panel">${rows.length?`<div class="table-scroll"><table><thead><tr><th>REPORT</th><th>AREA</th><th>REQUESTED DAY</th><th>REQUESTED</th><th>STATUS</th><th>ACTION</th></tr></thead><tbody>
  ${rows.map(r=>`<tr><td><strong>${esc(r.report_display_id)}</strong><small>${esc(r.report_title)}</small></td><td>${esc(r.report_area)}</td><td>${esc(r.day)}</td><td>${fmt(r.requested_at)}</td><td>${statusBadge(r.status)}${r.reason?`<div class="reason">${esc(r.reason)}</div>`:''}</td>
  <td><button data-report="${r.report_id}">View report →</button>${r.status==='pending'?`<button data-action="cancel-request" data-id="${r.id}">Cancel</button>`:''}</td></tr>`).join('')}
  </tbody></table></div>`:empty('You have not requested any cleanup yet.')}</section>
  <div class="notice" style="margin-top:20px">A rejected request does not block you. Browse other eligible reports and send a new request.</div>`;
}
function assignmentCard(a){
  return `<div class="assignment-card"><div class="row-between"><h3>${esc(a.report_display_id)} · ${esc(a.report_title)}</h3>${statusBadge(a.status)}</div>
  <div class="subtle">${esc(a.report_area)} · Cleanup day: ${esc(a.day)}</div>
  ${a.instructions?`<p class="small" style="margin:8px 0">Instructions: ${esc(a.instructions)}</p>`:''}
  <div class="inline-actions"><button data-report="${a.report_id}">Report details →</button>
  ${a.status==='scheduled'?`<button class="primary" data-action="start-assignment" data-id="${a.id}">Start cleanup</button>`:''}
  ${a.status==='active'?`<button class="primary" data-action="complete-assignment" data-id="${a.id}">Mark completed</button>`:''}
  ${a.status==='scheduled'?`<button class="danger" data-action="withdraw-assignment" data-id="${a.id}">Withdraw</button>`:''}</div></div>`;
}
function myAssignmentsPage(){
  const rows=data.assignments;
  const groups=[['Upcoming & active',rows.filter(a=>['scheduled','active'].includes(a.status))],['Submitted for verification / verified',rows.filter(a=>['completed','verified'].includes(a.status))],['Cancelled',rows.filter(a=>a.status==='cancelled')]];
  return `${heading('MY ASSIGNMENTS','Your approved cleanup work.','Only administrators verify completion and resolve reports.')}
  ${groups.map(([title,list])=>`<section class="panel" style="margin-bottom:20px"><div class="panel-head"><h2>${title}</h2><span class="badge">${list.length}</span></div><div class="panel-body">
  ${list.map(assignmentCard).join('')||empty('No assignments in this group.')}</div></section>`).join('')}`;
}

// ---------------------------------------------------------------------------
// Admin pages
// ---------------------------------------------------------------------------
function volunteersPage(){
  const rows=data.volunteers;
  return `${heading('VOLUNTEER MANAGEMENT','Know who is ready to help.','Review registrations, availability, account state and assignment history.')}
  <section class="panel">${rows.length?`<div class="table-scroll"><table><thead><tr><th>VOLUNTEER</th><th>AREAS</th><th>DAYS</th><th>APPROVAL</th><th>ACCOUNT</th><th>ASSIGNMENT</th><th>ACTION</th></tr></thead><tbody>
  ${rows.map(v=>`<tr><td><strong>${esc(v.full_name)}</strong><small>${esc(v.email)} · ${esc(v.phone)}</small></td><td>${esc((v.areas||[]).join(', '))}</td><td>${esc((v.days||[]).join(', '))}</td><td>${statusBadge(v.approval_status)}</td>
  <td>${v.active?'<span class="badge approved">Active</span>':'<span class="badge rejected">Inactive</span>'}</td><td>${statusBadge(v.assignment_status==='Available'?'approved':v.assignment_status==='Assigned'?'scheduled':'completed')}<small>${esc(v.assignment_status)} · ${v.workload} workload</small></td>
  <td><div class="inline-actions"><button data-action="volunteer-profile" data-id="${v.id}">Profile</button>
  ${v.approval_status==='pending'?`<button class="primary" data-action="review-volunteer" data-id="${v.id}" data-decision="approve">Approve</button><button data-action="review-volunteer" data-id="${v.id}" data-decision="reject">Reject</button>`:''}
  <button data-action="toggle-volunteer" data-id="${v.id}" data-active="${v.active?0:1}">${v.active?'Deactivate':'Activate'}</button></div></td></tr>`).join('')}
  </tbody></table></div>`:empty('No volunteer registrations yet.')}</section>`;
}
function availabilityPage(){
  const f=adminFilters;
  return `${heading('VOLUNTEER AVAILABILITY','The right person, the right day.','Filter by area, available day, approval and current assignment status.')}
  <div class="filters"><label><span class="filter-label">Area</span><select id="av-area"><option value="">All areas</option>${META.areas.map(a=>`<option ${f.area===a?'selected':''}>${esc(a)}</option>`).join('')}</select></label>
  <label><span class="filter-label">Available day</span><select id="av-day"><option value="">All days</option>${META.days.map(d=>`<option ${f.day===d?'selected':''}>${esc(d)}</option>`).join('')}</select></label>
  <label><span class="filter-label">Approval status</span><select id="av-approval"><option value="">All</option><option ${f.approval==='approved'?'selected':''}>approved</option><option ${f.approval==='pending'?'selected':''}>pending</option><option ${f.approval==='rejected'?'selected':''}>rejected</option></select></label>
  <label><span class="filter-label">Assignment status</span><select id="av-assignment"><option value="">All</option><option value="available" ${f.assignment==='available'?'selected':''}>Available</option><option value="assigned" ${f.assignment==='assigned'?'selected':''}>Assigned</option></select></label></div>
  <div class="report-count" id="availability-count">${data.availability.length} volunteer(s)</div>
  <section class="panel" id="availability-results">${availabilityTable(data.availability)}</section>`;
}
function availabilityTable(rows){
  if(!rows.length)return empty('No volunteers match these filters.');
  return `<div class="table-scroll"><table><thead><tr><th>VOLUNTEER</th><th>CONTACT</th><th>PREFERRED AREA</th><th>AVAILABLE DAYS</th><th>APPROVAL</th><th>ASSIGNMENT</th></tr></thead><tbody>
  ${rows.map(v=>`<tr><td><strong>${esc(v.full_name)}</strong></td><td>${esc(v.email)}<small>${esc(v.phone)}</small></td><td>${esc((v.areas||[]).join(', '))}</td><td>${esc((v.days||[]).join(', '))}</td><td>${statusBadge(v.approval_status)}</td><td>${esc(v.assignment_status)}<small>${v.workload} active</small></td></tr>`).join('')}
  </tbody></table></div>`;
}
function adminRequestsPage(){
  const rows=data.adminRequests;
  return `${heading('VOLUNTEER REQUESTS','Decide who joins each cleanup.','Requests are created by approved volunteers and need your approval.')}
  <div class="filters"><label><span class="filter-label">Request status</span><select id="ar-status"><option value="">All statuses</option>${['pending','approved','rejected','cancelled','completed'].map(s=>`<option ${adminFilters.status===s?'selected':''}>${s}</option>`).join('')}</select></label>
  <label><span class="filter-label">Report area</span><select id="ar-area"><option value="">All areas</option>${META.areas.map(a=>`<option ${adminFilters.area===a?'selected':''}>${esc(a)}</option>`).join('')}</select></label></div>
  <section class="panel" style="margin-top:18px">${rows.length?`<div class="table-scroll"><table><thead><tr><th>VOLUNTEER</th><th>REPORT</th><th>AREA</th><th>DAY</th><th>REQUESTED</th><th>STATUS</th><th>ACTION</th></tr></thead><tbody>
  ${rows.map(r=>`<tr><td><strong>${esc(r.volunteer_name)}</strong><small>${esc(r.volunteer_email)}</small><small>${statusBadge(r.approval_status)}</small></td>
  <td><strong>${esc(r.report_display_id)}</strong><small>${esc(r.report_title)}</small></td><td>${esc(r.report_area)}</td><td>${esc(r.day)}</td><td>${fmt(r.requested_at)}</td><td>${statusBadge(r.status)}${r.reason?`<div class="reason">${esc(r.reason)}</div>`:''}</td>
  <td><div class="inline-actions"><button data-report="${r.report_id}">View report</button>
  ${r.status==='pending'?`<button class="primary" data-action="approve-request" data-id="${r.id}" data-day="${esc(r.day)}">Approve</button><button data-action="reject-request" data-id="${r.id}">Reject</button>`:''}</div></td></tr>`).join('')}
  </tbody></table></div>`:empty('No volunteer requests match these filters.')}</section>
  <div class="notice" style="margin-top:20px">Approving a request creates an assignment transactionally. Conflicting approved assignments on the same day are blocked by the server.</div>`;
}
function adminAssignmentsPage(){
  const rows=data.adminAssignments;
  return `${heading('CLEANUP TEAMS','Monitor every assignment.','Verify submitted completions, cancel assignments and review history.')}
  <div class="filters"><label><span class="filter-label">Assignment status</span><select id="as-status"><option value="">All statuses</option>${['scheduled','active','completed','verified','cancelled'].map(s=>`<option ${adminFilters.status===s?'selected':''}>${s}</option>`).join('')}</select></label></div>
  <section class="panel" style="margin-top:18px">${rows.length?`<div class="table-scroll"><table><thead><tr><th>VOLUNTEER</th><th>REPORT</th><th>DAY</th><th>TEAM</th><th>STATUS</th><th>ACTION</th></tr></thead><tbody>
  ${rows.map(a=>`<tr><td><strong>${esc(a.volunteer_name)}</strong><small>${esc(a.volunteer_email||'')}</small></td><td><strong>${esc(a.report_display_id)}</strong><small>${esc(a.report_title)}</small></td><td>${esc(a.day)}</td><td>${esc(a.team_name||'—')}</td><td>${statusBadge(a.status)}<small>${fmt(a.assigned_at)}</small></td>
  <td><div class="inline-actions"><button data-report="${a.report_id}">Report</button>
  ${['scheduled','active'].includes(a.status)?`<button data-action="cancel-assignment" data-id="${a.id}">Cancel</button>`:''}
  ${a.status==='completed'?`<button class="primary" data-action="verify-assignment" data-id="${a.id}">Verify completion</button>`:''}</div></td></tr>`).join('')}
  </tbody></table></div>`:empty('No assignments yet.')}</section>`;
}
function usersPage(){
  return `${heading('MANAGE USERS','Accounts across all roles.','Activate or deactivate citizen and volunteer accounts.')}
  <section class="panel">${data.users.length?`<div class="table-scroll"><table><thead><tr><th>NAME</th><th>EMAIL</th><th>ROLE</th><th>PHONE</th><th>STATUS</th><th>ACTION</th></tr></thead><tbody>
  ${data.users.map(u=>`<tr><td><strong>${esc(u.display_name)}</strong></td><td>${esc(u.email)}</td><td>${esc(u.role)}</td><td>${esc(u.phone)}</td><td>${u.is_active?'<span class="badge approved">Active</span>':'<span class="badge rejected">Inactive</span>'}</td>
  <td><button data-action="toggle-user" data-id="${u.id}" data-active="${u.is_active?0:1}" ${u.id===me.id?'disabled title="Your own account"':''}>${u.is_active?'Deactivate':'Activate'}</button></td></tr>`).join('')}
  </tbody></table></div>`:empty('No users yet.')}</section>`;
}
function notificationsPage(){
  const rows=data.notifications;
  return `${heading('NOTIFICATIONS','Stay close to the progress.','Role-based updates from reports, registrations and assignments.',`<button data-action="read-all">Mark all as read</button>`)}
  <div class="notice">In-app notifications only. No email or push messages are sent.</div>
  <section class="panel" style="margin-top:20px">${rows.length?rows.map(n=>`<div class="notification"><div class="avatar">${n.is_read?'✓':'●'}</div><div><strong class="small">${esc(n.title)}</strong>
  <p>${esc(n.message)}</p><small>${fmtTime(n.created_at)} · ${n.is_read?'Read':'Unread'}</small>
  ${n.report_id?`<div style="margin-top:10px"><button data-report="${n.report_id}">View report →</button></div>`:''}</div></div>`).join(''):empty('You are all caught up.')}</section>`;
}
function dataPage(){
  return `${heading('DATA & EXPORT','Keep your records portable.','Export the report directory or import an original localStorage export.')}
  <div class="grid-2"><section class="panel"><div class="panel-head"><h2>Export reports</h2><span class="badge">CSV</span></div><div class="panel-body">
  <p class="small">Download report IDs, locations, categories, statuses and timestamps. Photographs are not included.</p>
  <button data-action="export">Download report CSV ↓</button></div></section>
  <section class="panel"><div class="panel-head"><h2>Import original demo data</h2><span class="badge">BACKWARD COMPATIBLE</span></div><div class="panel-body">
  <p class="small">Import the JSON value stored under <code>cleancity-frontend-v1</code> from the original browser demo. Existing report IDs are preserved and not duplicated.</p>
  <input id="legacy-file" type="file" accept="application/json,.json" aria-label="Legacy JSON export">
  <div id="import-result" class="form-error"></div><div class="action-row"><button class="primary" data-action="import-legacy">Import JSON →</button></div></div></section></div>
  <div class="notice" style="margin-top:20px">The original demo at <a href="/">/</a> keeps its own localStorage records. Importing makes them available in the role portal database.</div>`;
}

// ---------------------------------------------------------------------------
// Event binding
// ---------------------------------------------------------------------------
function bindPage(){
  $$('[data-go]').forEach(b=>b.onclick=()=>go(b.dataset.go,{resetFilters:true}));
  $$('[data-report]').forEach(b=>b.onclick=()=>go('detail',{id:b.dataset.report}));
  $$('[data-action]').forEach(b=>b.onclick=()=>handleAction(b.dataset.action,b));
  bindCommonFilters();
  if($('#login-form'))bindLogin();
  if($('#register-form'))bindRegister();
  if($('#new-report-form'))bindReportForm();
}
function bindCommonFilters(){
  const rsearch=$('#report-search');
  if(rsearch){rsearch.oninput=()=>{filters.search=rsearch.value;refreshReports()};
    [['report-category','category'],['report-status','status'],['report-area','area']].forEach(([id,k])=>{const el=$('#'+id);if(el)el.onchange=()=>{filters[k]=el.value;refreshReports()}});
    const m=$('#report-mine');if(m)m.onchange=()=>{filters.mine=m.checked;refreshReports()};
  }
  const osearch=$('#opp-search');
  if(osearch){osearch.oninput=()=>{opp.search=osearch.value;refreshOpportunities()};
    [['opp-area','area'],['opp-day','day'],['opp-category','category'],['opp-status','status']].forEach(([id,k])=>{const el=$('#'+id);if(el)el.onchange=()=>{opp[k]=el.value;refreshOpportunities()}});
  }
  [['av-area','area'],['av-day','day'],['av-approval','approval'],['av-assignment','assignment']].forEach(([id,k])=>{const el=$('#'+id);if(el)el.onchange=()=>{adminFilters[k]=el.value;go(route)}});
  [['ar-status','status'],['ar-area','area']].forEach(([id,k])=>{const el=$('#'+id);if(el)el.onchange=()=>{adminFilters[k]=el.value;go(route)}});
  const as=$('#as-status');if(as)as.onchange=()=>{adminFilters.status=as.value;go(route)};
}
async function refreshReports(){
  try{
    data.reports=(await query('/reports',filters)).reports;
    $('#report-results').innerHTML=reportTable(data.reports,me.role==='admin');
    $('#report-count').textContent=data.reports.length+' reports match your filters';
    $$('#report-results [data-report]').forEach(b=>b.onclick=()=>go('detail',{id:b.dataset.report}));
  }catch(e){toastError(e)}
}
async function refreshOpportunities(){
  try{
    data.opportunities=(await query('/volunteer/opportunities',opp)).reports;
    $('#opp-results').innerHTML=opportunityList(data.opportunities);
    $('#opp-count').textContent=data.opportunities.length+' report(s) shown';
    $$('#opp-results [data-report]').forEach(b=>b.onclick=()=>go('detail',{id:b.dataset.report}));
    $$('#opp-results [data-action]').forEach(b=>b.onclick=()=>handleAction(b.dataset.action,b));
  }catch(e){toastError(e)}
}
function bindLogin(){
  $$('[data-auth]').forEach(b=>b.onclick=()=>go(b.dataset.auth));
  $('#login-form').onsubmit=async e=>{
    e.preventDefault();const err=$('#login-error');err.textContent='';
    try{
      const r=await api('/auth/login',{method:'POST',body:{email:$('#login-email').value,password:$('#login-password').value}});
      me=r.user;await refreshNotifications();await go('home');toast('Welcome back, '+me.display_name+'.');
    }catch(ex){err.textContent=ex.message}
  };
}
function bindRegister(){
  $$('[data-auth]').forEach(b=>b.onclick=()=>go(b.dataset.auth));
  $$('[data-reg-role]').forEach(b=>b.onclick=()=>{
    regRole=b.dataset.regRole;
    $$('[data-reg-role]').forEach(x=>x.classList.toggle('active',x.dataset.regRole===regRole));
    $$('[data-role-block]').forEach(x=>x.hidden=x.dataset.roleBlock!==regRole);
  });
  $('#register-form').onsubmit=async e=>{
    e.preventDefault();const err=$('#register-error');err.textContent='';
    const payload={role:regRole,full_name:$('#reg-name').value,email:$('#reg-email').value,phone:$('#reg-phone').value,password:$('#reg-password').value,bio:$('#reg-bio')?$('#reg-bio').value:''};
    if(regRole==='volunteer'){
      payload.areas=$$('input[name="areas"]:checked').map(x=>x.value);
      payload.days=$$('input[name="days"]:checked').map(x=>x.value);
    }
    try{
      const r=await api('/auth/register',{method:'POST',body:payload});
      me=r.user;await refreshNotifications();await go('home');
      toast(regRole==='volunteer'?'Registration received. An administrator must approve your account.':'Account created. You can submit reports now.');
    }catch(ex){err.textContent=ex.message}
  };
}
function bindReportForm(){
  const input=$('#report-photo');
  input.onchange=()=>{
    draftPhoto=null;const preview=$('#photo-preview');preview.hidden=true;
    const f=input.files[0];if(!f)return;
    if(!['image/jpeg','image/png','image/webp'].includes(f.type)||f.size>2*1024*1024){$('#new-report-error').textContent='Choose a JPEG, PNG or WebP image no larger than 2 MB.';input.value='';return}
    const reader=new FileReader();reader.onload=()=>{const img=new Image();img.onload=()=>{draftPhoto=reader.result;preview.src=draftPhoto;preview.hidden=false};img.onerror=()=>{$('#new-report-error').textContent='This file could not be read as an image.';input.value=''};img.src=reader.result};reader.readAsDataURL(f);
  };
  $('#new-report-form').onsubmit=async e=>{
    e.preventDefault();const err=$('#new-report-error');err.textContent='';
    const form=new FormData();
    form.append('title',$('#report-title').value.trim());
    form.append('category',$('#report-category').value);
    form.append('area',$('#report-area').value);
    form.append('address',$('#report-address').value.trim());
    form.append('description',$('#report-description').value.trim());
    if(input.files[0])form.append('photo',input.files[0]);
    try{
      const r=await api('/reports',{method:'POST',body:form});
      toast(r.message);await refreshNotifications();draftPhoto=null;await go('detail',{id:r.report.id});
    }catch(ex){err.textContent=ex.message}
  };
}
async function handleAction(action,btn){
  const id=Number(btn.dataset.id||0);
  try{
    switch(action){
      case 'clear-report-filters':filters={search:'',category:'',status:'',area:'',mine:false};await go('reports');break;
      case 'clear-opp-filters':opp={area:'',day:'',search:'',category:'',status:''};await go('opportunities');break;
      case 'open-request':openRequestModal(id);break;
      case 'cancel-request':
        await api('/volunteer/requests/'+id,{method:'DELETE'});toast('Request cancelled.');await go('my-requests');break;
      case 'start-assignment':
        await api('/volunteer/assignments/'+id+'/start',{method:'POST',body:{}});toast('Cleanup started.');await go('my-assignments');break;
      case 'complete-assignment':
        confirmModal('Submit completion','Mark this cleanup as complete? An administrator must verify it before the report is resolved.',async()=>{
          await api('/volunteer/assignments/'+id+'/complete',{method:'POST',body:{}});toast('Completion submitted for verification.');await go('my-assignments');await refreshNotifications();
        },'Mark completed');break;
      case 'delete-report':
        confirmModal('Delete report','Delete this report permanently? Its history and cleanup requests will also be removed.',async()=>{
          await api('/reports/'+id,{method:'DELETE'});toast('Report deleted.');await go('reports');
        },'Delete');break;
      case 'cancel-report':
        confirmModal('Cancel report','Cancel and remove this report? Its workflow records will also be deleted.',async()=>{
          await api('/reports/'+id,{method:'DELETE'});toast('Report cancelled and removed.');await go('reports');
        },'Cancel report');break;
      case 'withdraw-assignment':
        confirmModal('Withdraw from cleanup','Withdraw from this scheduled cleanup? The administrator will be notified.',async()=>{
          await api('/volunteer/assignments/'+id+'/cancel',{method:'POST',body:{}});toast('Withdrawn from cleanup.');await go('my-assignments');await refreshNotifications();
        },'Withdraw');break;
      case 'review-volunteer':{
        const decision=btn.dataset.decision;
        if(decision==='approve'){
          confirmModal('Approve volunteer','Approve this volunteer registration?',async()=>{
            await api('/admin/volunteers/'+id+'/review',{method:'POST',body:{action:'approve'}});toast('Volunteer approved.');await go('volunteers');await refreshNotifications();
          },'Approve');
        }else{
          modal('Reject volunteer','<label class="field">Reason<textarea id="reject-reason" maxlength="500" required></textarea></label>',[
            {label:'Cancel'},{label:'Reject',className:'danger',onClick:async()=>{
              await api('/admin/volunteers/'+id+'/review',{method:'POST',body:{action:'reject',reason:$('#reject-reason').value}});
              toast('Volunteer rejected and notified.');await go('volunteers');
            }}
          ]);
        }break;
      }
      case 'toggle-volunteer':
        await api('/admin/volunteers/'+id+'/active',{method:'POST',body:{active:btn.dataset.active==='1'}});toast('Volunteer account updated.');await go('volunteers');break;
      case 'toggle-user':
        await api('/admin/users/'+id+'/active',{method:'POST',body:{active:btn.dataset.active==='1'}});toast('User status updated.');await go('users');break;
      case 'volunteer-profile':{
        const r=await api('/admin/volunteers/'+id);const v=r.volunteer;
        modal(v.full_name,`<div class="kv"><dt>Email</dt><dd>${esc(v.email)}</dd><dt>Phone</dt><dd>${esc(v.phone)}</dd><dt>Approval</dt><dd>${statusBadge(v.approval_status)}</dd><dt>Account</dt><dd>${v.active?'Active':'Inactive'}</dd><dt>About</dt><dd>${esc(v.bio||'—')}</dd></div>
        <div class="form-section"><h3>Preferred areas</h3>${tagList(v.areas)}<h3>Available days</h3>${tagList(v.days)}</div>
        <div class="form-section"><h3>Assignment history</h3>${v.assignments.length?v.assignments.map(a=>`<div class="assignment-card"><strong>${esc(a.report_display_id)} · ${esc(a.report_title)}</strong><div class="subtle">${esc(a.day)} · ${esc(a.status)}</div></div>`).join(''):'<p class="small">No assignments yet.</p>'}</div>`,[]);
        break;
      }
      case 'approve-request':{
        const day=btn.dataset.day;
        confirmModal('Approve request','Approve this cleanup request and create an assignment?',async()=>{
          await api('/admin/requests/'+id+'/review',{method:'POST',body:{action:'approve',day}});
          toast('Request approved and assignment created.');await go('requests');await refreshNotifications();
        },'Approve & assign');break;
      }
      case 'reject-request':
        modal('Reject request','<label class="field">Reason for rejection<textarea id="request-reason" maxlength="500" required></textarea></label>',[
          {label:'Cancel'},{label:'Reject request',className:'danger',onClick:async()=>{
            await api('/admin/requests/'+id+'/review',{method:'POST',body:{action:'reject',reason:$('#request-reason').value}});
            toast('Request rejected and volunteer notified.');await go('requests');
          }}
        ]);break;
      case 'cancel-assignment':
        confirmModal('Cancel assignment','Cancel this cleanup assignment? The volunteer will be notified.',async()=>{
          await api('/admin/assignments/'+id+'/cancel',{method:'POST',body:{}});toast('Assignment cancelled.');await go('assignments');
        },'Cancel assignment');break;
      case 'verify-assignment':
        modal('Verify cleanup completion','<label class="field">Verification note<textarea id="verify-note" minlength="10" maxlength="1000" required placeholder="What was verified?"></textarea></label>',[
          {label:'Cancel'},{label:'Verify & resolve',className:'primary',onClick:async()=>{
            await api('/admin/assignments/'+id+'/verify',{method:'POST',body:{note:$('#verify-note').value}});
            toast('Cleanup verified. Report resolved.');await go('assignments');await refreshNotifications();
          }}
        ]);break;
      case 'create-team':{
        const chosen=$$('.suggestion-check:checked').map(x=>Number(x.value));
        const day=$('#assign-day')?$('#assign-day').value:'';
        const instructions=$('#assign-instructions')?$('#assign-instructions').value:'';
        const err=$('#assign-error');if(err)err.textContent='';
        if(!chosen.length||!day){if(err)err.textContent='Select at least one available volunteer and a cleanup day.';return}
        try{
          await api('/admin/reports/'+id+'/assign',{method:'POST',body:{volunteer_ids:chosen,day,instructions}});
          toast('Cleanup team assigned.');await go('detail',{id});await refreshNotifications();
        }catch(ex){if(err)err.textContent=ex.message;else toastError(ex)}break;
      }
      case 'update-status':{
        const next=$('#next-status').value;const note=$('#status-note').value;
        const err=$('#status-error');if(err)err.textContent='';
        try{await api('/admin/reports/'+id+'/status',{method:'POST',body:{status:next,note}});toast('Report status updated.');await go('detail',{id});await refreshNotifications()}
        catch(ex){if(err)err.textContent=ex.message;else toastError(ex)}break;
      }
      case 'read-all':
        await api('/notifications/read',{method:'POST',body:{all:true}});await refreshNotifications();await go('notifications');break;
      case 'export':exportCsv();break;
      case 'import-legacy':importLegacy();break;
    }
  }catch(e){toastError(e)}
}
function openRequestModal(id){
  const report=data.opportunities.find(r=>r.id===id)||data.detail;
  const days=report&&report.eligible_days?report.eligible_days:[];
  if(!days.length){toast('No eligible day is available for this report.');return}
  modal('Request to Volunteer',`<p class="small">Report <strong>${esc(report.display_id)}</strong> · ${esc(report.title)}</p>
  <label class="field">Preferred cleanup day *<select id="request-day">${days.map(d=>`<option>${esc(d)}</option>`).join('')}</select><small>Only days matching your availability and current schedule are shown.</small></label>
  <label class="field">Message <span class="muted">(optional)</span><textarea id="request-message" maxlength="800"></textarea></label>
  <div class="notice">Your request status starts as Pending Approval. You never confirm your own assignment.</div>`,[
    {label:'Cancel'},
    {label:'Submit request',className:'primary',onClick:async()=>{
      await api('/volunteer/requests',{method:'POST',body:{report_id:id,day:$('#request-day').value,message:$('#request-message').value}});
      toast('Request sent to the administrator.');await go('my-requests');await refreshNotifications();
    }}
  ]);
}
function exportCsv(){
  const header=['ID','Title','Category','Area','Address','Status','Team','Created UTC','Resolved UTC'];
  const safe=v=>{let s=String(v??'');if(/^[=+\-@\t\r]/.test(s))s="'"+s;return '"'+s.replace(/"/g,'""')+'"'};
  const rows=data.reports.map(r=>[r.display_id,r.title,r.category,r.area,r.address,r.status,r.team,r.created_at,r.resolved_at]);
  const csv=[header,...rows].map(r=>r.map(safe).join(',')).join('\r\n');
  const url=URL.createObjectURL(new Blob([csv],{type:'text/csv;charset=utf-8'}));const a=document.createElement('a');a.href=url;a.download='cleancity-portal-reports.csv';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
}
async function importLegacy(){
  const file=$('#legacy-file').files[0];const out=$('#import-result');
  if(!file){out.textContent='Choose the JSON export first.';return}
  try{
    const text=await file.text();const payload=JSON.parse(text);
    const r=await api('/admin/import-legacy',{method:'POST',body:payload});
    out.style.color='var(--green)';out.textContent=r.message+(r.errors&&r.errors.length?' Warnings: '+r.errors.join(' '):'');
    await go('data');
  }catch(e){out.style.color='';out.textContent=e.message}
}

// ---------------------------------------------------------------------------
// Boot
// ---------------------------------------------------------------------------
async function boot(){
  $('#portal-modal-close').onclick=closeModal;
  $('#portal-modal').addEventListener('click',e=>{if(e.target===$('#portal-modal'))closeModal()});
  $('#portal-auth-action').onclick=async()=>{
    if(me){try{await api('/auth/logout',{method:'POST',body:{}})}catch(e){}
      me=null;data.notifications=[];await go('login');toast('Signed out.')}
    else await go('login');
  };
  $('#portal-updates').onclick=()=>go('notifications');
  try{
    const [m,s]=await Promise.all([api('/meta'),api('/session')]);
    META=m;csrf=s.csrf_token;me=s.user;
    await refreshNotifications();
    route=me?'home':'login';
    await loadRoute();renderChrome();render();
  }catch(e){toastError(e);renderChrome();render()}
}
boot();
