
/* Independent UI regression gate. Synthetic fixtures exist only in this temporary browser. */
(async function uiInteractionsGate(){
 const errors=[]; let checks=0;
 const check=(ok,message)=>{checks++;if(!ok)errors.push(message)};
 const el=id=>document.getElementById(id);
 const event=(id,value)=>{el(id).value=value;el(id).dispatchEvent(new Event(el(id).tagName==='SELECT'?'change':'input',{bubbles:true}))};
 const ids=rows=>rows.map(x=>x.id);
 const equal=(a,b)=>JSON.stringify(a)===JSON.stringify(b);
 function csvParse(s){s=s.replace(/^\uFEFF/,'');const rows=[];let row=[],v='',quoted=false;for(let i=0;i<s.length;i++){const c=s[i];if(c==='"'){if(quoted&&s[i+1]==='"'){v+='"';i++}else quoted=!quoted}else if(c===','&&!quoted){row.push(v);v=''}else if(c==='\n'&&!quoted){row.push(v);rows.push(row);row=[];v=''}else v+=c}row.push(v);rows.push(row);return rows}
 function oracle(rows,f){
  const out=rows.filter(x=>{
   if(f.am&&x.am!==f.am)return false;
   if(f.q&&![x.am,x.id,x.current.store_name,x.current.store_code].join(' ').toLowerCase().includes(f.q.trim().toLowerCase()))return false;
   if(f.min!==''&&(x.mtdDgmv==null||x.mtdDgmv<Number(f.min)))return false;
   if(f.max!==''&&(x.mtdDgmv==null||x.mtdDgmv>Number(f.max)))return false;
   switch(f.r){case 'down':return x.l7dGrowth!=null&&x.l7dGrowth<0;case 'up':return x.l7dGrowth!=null&&x.l7dGrowth>0;case 'monthDown':return x.momGrowth!=null&&x.momGrowth<0;case 'monthUp':return x.momGrowth!=null&&x.momGrowth>0;case 'zero':return x.mtdDgmv===0;default:return true}
  });
  const field=['down','up'].includes(f.r)?'l7dGrowth':['monthDown','monthUp'].includes(f.r)?'momGrowth':'mtdDgmv',ascending=['down','monthDown'].includes(f.r);
  out.sort((a,b)=>{if(a[field]==null&&b[field]==null)return 0;if(a[field]==null)return 1;if(b[field]==null)return -1;return ascending?a[field]-b[field]:b[field]-a[field]});return out;
 }
 function setFilters(f){for(const [id,value]of Object.entries({shopSearch:f.q,amFilter:f.am,risk:f.r,mtdMin:f.min,mtdMax:f.max}))event(id,value)}
 let filterCases=0,csvCases=0;
 try{
  for(let i=0;i<200&&el('boot')&&!document.querySelector('#boot.error');i++)await new Promise(r=>setTimeout(r,50));
  check(!el('boot'),'loading overlay did not disappear before interaction tests');
  if(el('boot'))throw new Error('dashboard failed to boot');
  check(document.documentElement.lang==='en','HTML language must be en');
  const header=[...document.querySelectorAll('#shopTable th')].map(x=>x.textContent.trim());
  check(['L7D DGMV','L7D WoW Growth','MTD DGMV','Monthly Growth'].every(x=>header.includes(x)),'real Seller table must include all four core fields');
  check(!header.includes('GMV')&&!header.includes('Historical Period Change'),'legacy Seller main table columns must be absent');
  const expectedOptions=[['','All Sellers'],['down','L7D WoW Decline'],['up','L7D WoW Growth'],['monthDown','Monthly Growth Decline'],['monthUp','Monthly Growth Increase'],['zero','No Current Sales']];
  check(equal([...el('risk').options].map(x=>[x.value,x.textContent.trim()]),expectedOptions),'growth filter must expose exactly the six required choices');
  for(const [id,placeholder]of [['mtdMin','Min $'],['mtdMax','Max $']]){
   check(el(id).type==='number'&&el(id).placeholder===placeholder,'range input type/placeholder '+id);
   check(!el(id).required,'range endpoint must remain optional '+id);
   for(const value of ['10.25','0.0001']){
    event(id,value);
    check(el(id).value===value&&el(id).validity.valid,'decimal currency boundary must be a valid number '+id+' '+value);
   }
   event(id,'');
   check(el(id).value===''&&el(id).validity.valid,'cleared range endpoint must remain valid '+id);
  }
  for(const name of ['Alpha','Beta']){const option=document.createElement('option');option.value=name;option.textContent=name;el('amFilter').appendChild(option)}
  const fixtures=[['a','Alpha',0,-0.5,-0.7],['b','Alpha',10.25,-0.2,0.2],['c','Alpha',20.5,0.1,-0.1],['d','Beta',30.75,0.7,0.8],['e','Beta',20.5,-0.9,-0.4],['f','Alpha',10.25,0.3,0.5],['g','Alpha',null,null,null],['h','Beta',5,null,null],['i','Alpha',50,0,0]].map(([suffix,am,value,w,m])=>({id:'99000000000000000'+suffix,am,mtdDgmv:value,l7dDgmv:value,l7dGrowth:w,momGrowth:m,current:{seller_id:'99000000000000000'+suffix,store_name:'Needle, "Shop" '+suffix,store_code:'CODE'+suffix,account_manager_name:am}}));
  DATA.shops=fixtures;
  const ranges=[['',''],['10.25',''],['','20.5'],['10.25','20.5'],['20.5','20.5'],['0','0'],['30.75','30.75'],['30','10'],['0.01','10.2499']];
  for(const [min,max]of ranges)for(const [r]of expectedOptions)for(const am of ['','Alpha','Beta'])for(const q of ['',' nEeDlE ','CODEc']){
   const f={min,max,r,am,q},expected=oracle(fixtures,f);p=3;setFilters(f);filterCases++;
   check(p===0,'events reset pagination '+JSON.stringify(f));
   check(equal(ids(shopRows),ids(expected)),'event-driven combined filter/sort '+JSON.stringify(f));
   const visible=[...document.querySelectorAll('#shopTable tbody tr')].map(x=>x.querySelector('td').textContent.trim());
   check(equal(visible,ids(expected)),'rendered IDs follow filters and sorting '+JSON.stringify(f));
  }
  const stacked={min:'10.25',max:'20.5',r:'monthUp',am:'Alpha',q:'needle'};
  setFilters(stacked);event('mtdMin','');
  check(equal(ids(shopRows),ids(oracle(fixtures,{...stacked,min:''}))),'clearing Min keeps Max and AM/growth/search filters');
  check(el('mtdMax').value===stacked.max&&el('amFilter').value===stacked.am&&el('risk').value===stacked.r&&el('shopSearch').value===stacked.q,'clearing Min preserves other controls');
  setFilters(stacked);event('mtdMax','');
  check(equal(ids(shopRows),ids(oracle(fixtures,{...stacked,max:''}))),'clearing Max keeps Min and AM/growth/search filters');
  check(el('mtdMin').value===stacked.min&&el('amFilter').value===stacked.am&&el('risk').value===stacked.r&&el('shopSearch').value===stacked.q,'clearing Max preserves other controls');
  setFilters({min:'',max:'',r:'',am:'',q:''});event('shopSearch',fixtures[4].id);check(equal(ids(shopRows),[fixtures[4].id]),'search by full Seller ID');
  const many=Array.from({length:83},(_,i)=>({...fixtures[1],id:'990000000000000'+String(i).padStart(4,'0'),mtdDgmv:i/2,l7dDgmv:i/3,l7dGrowth:i%2?null:i/100,momGrowth:-i/100,current:{...fixtures[1].current,seller_id:'990000000000000'+String(i).padStart(4,'0')}}));
  DATA.shops=many;
  const blobs=[],originalCreate=URL.createObjectURL,originalClick=HTMLAnchorElement.prototype.click;
  URL.createObjectURL=blob=>{blobs.push(blob);return 'blob:ui-test'};HTMLAnchorElement.prototype.click=function(){};
  try{
   for(const partial of [{},{min:'2',max:'40',am:'Alpha',q:'needle'},{r:'monthDown',min:'2',max:'40',am:'Alpha',q:'needle'},{r:'up',min:'2',max:'40',am:'Alpha',q:'needle'},{min:'8.5',max:'8.5'},{max:'-1'}]){
    const f={q:'',am:'',r:'',min:'',max:'',...partial};setFilters(f);const expected=oracle(many,f);if(expected.length>PS)el('next').click();el('shopExport').click();csvCases++;
    check(blobs.length===csvCases,'actual export button captured Blob');
    const csv=csvParse(await blobs[blobs.length-1].text()),head=csv.shift();
    check(csv.length===expected.length,'CSV exports all filtered rows not current page '+JSON.stringify(f));
    check(equal(csv.map(x=>x[head.indexOf('Seller ID')]),ids(expected)),'CSV IDs/order match full filtered result '+JSON.stringify(f));
    check(!head.includes('GMV')&&!head.includes('Historical Period Change'),'CSV no forbidden legacy fields');
    for(const [key,label]of [['l7dDgmv','L7D DGMV'],['l7dGrowth','L7D WoW Growth'],['mtdDgmv','MTD DGMV'],['momGrowth','Monthly Growth']]){
     check(head.includes(label),'CSV header '+label);
     for(let i=0;i<expected.length;i++)check(csv[i][head.indexOf(label)]===(expected[i][key]==null?'':String(expected[i][key])),'CSV exact core value '+label+' row '+i);
    }
    if(csv.length)check(csv[0][head.indexOf('Shop')]==='Needle, "Shop" b','CSV escaped comma/quote round trip');
   }
  }finally{URL.createObjectURL=originalCreate;HTMLAnchorElement.prototype.click=originalClick}
  if(window.__uiAuditErrors)for(const error of window.__uiAuditErrors)check(false,'browser error '+error);
  check(performance.getEntriesByType('resource').filter(x=>/^https?:/i.test(x.name)).length===0,'first render must not make external resource requests');
 }catch(error){errors.push('interaction test exception: '+error.stack)}
 const result={status:errors.length?'FAIL':'PASS',checks,filter_cases:filterCases,csv_cases:csvCases,errors};
 document.head.innerHTML='';document.body.innerHTML='<pre id="ui-interactions-gate"></pre>';el('ui-interactions-gate').textContent=JSON.stringify(result);
})();

