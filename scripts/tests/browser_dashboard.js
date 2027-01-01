/* Injected only into a temporary copy by the Python release validator. */
(async function dashboardBrowserGate(){
 const errors=[],tables=new Set(),styles=new Set();let cells=0,productSellers=0;
 const check=(ok,msg)=>{if(!ok&&!errors.includes(msg))errors.push(msg)};
 function inspectTables(label,selector="table"){
  for(const table of document.querySelectorAll(selector)){
   if(!table.querySelector('th,td'))continue;const name=table.id||table.className||label;tables.add(name);
   const tableStyle=getComputedStyle(table);
   for(const cell of table.querySelectorAll('th,td')){
    cells++;const s=getComputedStyle(cell),key=JSON.stringify([s.fontFamily,s.fontSize,s.lineHeight,s.textAlign,s.verticalAlign]);styles.add(key);
    check(s.textAlign==='center',name+' '+cell.tagName+' is not horizontally centered');
    check(s.verticalAlign==='middle',name+' '+cell.tagName+' is not vertically centered');
    check(s.fontSize==='11px',name+' '+cell.tagName+' font-size is '+s.fontSize+', expected 11px');
    check(s.fontFamily===tableStyle.fontFamily,name+' '+cell.tagName+' font family differs from table');
   }
   const heads=[...table.querySelectorAll('th')],body=[...table.querySelectorAll('td')];
   if(heads.length&&body.length){const h=getComputedStyle(heads[0]);for(const td of body){const s=getComputedStyle(td);check(s.fontFamily===h.fontFamily&&s.fontSize===h.fontSize&&s.lineHeight===h.lineHeight,name+' header/data typography or line-height differs')}}
  }
 }
 try{
  for(let i=0;i<200&&document.querySelector('#boot')&&!document.querySelector('#boot.error');i++)await new Promise(r=>setTimeout(r,50));
  check(!document.querySelector('#boot'),'loading overlay did not disappear');
  check(typeof DATA==='object'&&DATA&&Array.isArray(DATA.shops),'embedded data boot did not complete');
  if(document.querySelector('#boot'))throw Error('cannot inspect tables before successful boot');
  check(document.documentElement.lang==='en','HTML language is not English');
  if(typeof creators==='function'&&document.querySelector('#creatorSearch')&&document.querySelector('#creatorTable'))creators();inspectTables('initial');
  const header=[...document.querySelectorAll('#shopTable th')].map(x=>x.textContent.trim());
  for(const label of ['L7D DGMV','L7D WoW Growth','MTD DGMV','Monthly Growth'])check(header.includes(label),'Seller main table missing '+label);
  check(!header.includes('GMV')&&!header.includes('Historical Period Change'),'forbidden legacy Seller main-table header');
  const sel=document.querySelector('#risk'),expected=['All Sellers','L7D WoW Decline','L7D WoW Growth','Monthly Growth Decline','Monthly Growth Increase','No Current Sales'];
  check(sel&&expected.every(x=>[...sel.options].some(o=>o.textContent.trim()===x)),'Seller growth filter options incomplete');
  for(const id of ['mtdMin','mtdMax']){const el=document.getElementById(id);check(el&&el.type==='number',id+' is not a numeric input');check(el&&el.oninput,'numeric range does not update on input: '+id)}
  const periods=['sellerL7dCurrent','sellerL7dBaseline','sellerMtdCurrent','sellerMtdBaseline'];
  const sellerPeriods=document.querySelector('#sellerPeriods');
  check(sellerPeriods&&sellerPeriods.closest('.page')===document.querySelector('#shopTable').closest('.page'),'Seller date intervals must be inside Seller page');
  const localPeriods=sellerPeriods?sellerPeriods.textContent:'';
  for(const key of periods)check(typeof DATA.meta[key]==='string'&&localPeriods.includes(DATA.meta[key]),'actual Seller date interval is not visible in Seller region: '+key);
  if(typeof renderAM==='function')renderAM();
  const amPeriods=document.querySelector('#amPeriods');
  for(const key of ['amL7dCurrent','amL7dBaseline','amMtdCurrent','amMtdBaseline'])
   check(amPeriods && typeof DATA.meta[key]==='string' && amPeriods.textContent.includes(DATA.meta[key]),'actual AM date interval is not visible: '+key);
  const banner=[...document.querySelectorAll('div')].find(el=>el.children.length===0 && el.textContent.startsWith('Data ready through '));
  check(banner && banner.textContent.includes(DATA.meta.current) && banner.textContent.includes(DATA.meta.baseline),'actual MTD and prior MTD are not visible in date banner');
  if(typeof page==='function')for(const el of document.querySelectorAll('.page')){page(el.id);inspectTables(el.id)}
  if(typeof shops==='function'&&typeof PS==='number')for(p=0;p*PS<shopRows.length;p++){shops();inspectTables('seller page '+p,'#shopTable')}
  p=0;if(typeof shops==='function')shops();
  await ensureProductData();
  for(const seller of DATA.shops){
   const rows=PRODUCT_TOP5[seller.id];check(Array.isArray(rows),'Top Products missing exact seller key '+seller.id);if(!rows||!rows.length)continue;
   productSellers++;openShop(seller.id);renderTopProducts(seller.id);inspectTables('Top Products','.product-table');
   const t=document.querySelector('.product-table');check(t&&t.querySelectorAll('tbody tr').length===rows.length,'Top Products row count differs for '+seller.id);
   if(errors.length>150)break;
  }
  check(styles.size===1,'global table cells use inconsistent computed style signatures: '+[...styles].join(' | '));
  const external=performance.getEntriesByType('resource').filter(x=>/^https?:/i.test(x.name));check(external.length===0,'page requested external first-screen resources');
  if(window.__dashboardGateErrors)for(const e of window.__dashboardGateErrors)check(false,'browser JavaScript error: '+e);
 }catch(e){errors.push('browser test exception: '+e.stack)}
 const result={status:errors.length?'FAIL':'PASS',cells_checked:cells,tables:[...tables].sort(),style_signatures:[...styles],top_product_sellers_rendered:productSellers,errors};
 document.head.innerHTML='';document.body.innerHTML='<pre id="dashboard-browser-gate"></pre>';document.getElementById('dashboard-browser-gate').textContent=JSON.stringify(result);
})();
