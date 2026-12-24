
/* Independent rendered-cell oracle; injected only into a temporary test page. */
(async function renderedFieldMappingGate(){
 const errors=[];let checks=0,sellerRows=0,productRows=0,productSellers=0,descendants=0;
 const check=(ok,message)=>{checks++;if(!ok&&errors.length<100)errors.push(message)};
 const currency=(value,digits,missing)=>value==null?missing:new Intl.NumberFormat('en-US',{style:'currency',currency:'USD',maximumFractionDigits:digits}).format(Number(value));
 const percent=(value,missing,signed=false)=>value==null?missing:(signed&&value>=0?'+':'')+(Number(value)*100).toFixed(1)+'%';
 const count=value=>value==null?'':Math.round(value).toLocaleString('en-US');
 function inspectDescendants(table,label){
  if(!table)return;
  for(const cell of table.querySelectorAll('th,td')){
   const expected=getComputedStyle(cell);
   for(const child of cell.querySelectorAll('*')){
    descendants++;const actual=getComputedStyle(child);
    check(actual.fontFamily===expected.fontFamily&&actual.fontSize==='11px'&&actual.lineHeight===expected.lineHeight,label+' nested text typography');
    if(child.tagName==='DIV')check(actual.textAlign==='center',label+' nested block text alignment');
   }
  }
 }
 function inspectProducts(seller,source){
  renderTopProducts(seller.id);
  const panel=document.getElementById('productPanel');
  check(panel.textContent.includes(DATA.productTop5Meta.current)&&panel.textContent.includes(DATA.productTop5Meta.baseline),'product comparison intervals '+seller.id);
  const table=panel.querySelector('.product-table');
  if(!source.length){check(!table,'empty seller must not fabricate products '+seller.id);check(panel.textContent.includes('No current-ranked product rows'),'empty seller precise status '+seller.id);return}
  productSellers++;
  const rendered=[...table.querySelectorAll('tbody tr')];
  check(rendered.length===source.length&&rendered.length<=5,'rendered product maximum/coverage '+seller.id);
  check(JSON.stringify(rendered.map(row=>row.querySelector('.product-id').textContent))===JSON.stringify(source.map(row=>row.product_id)),'rendered product IDs/order '+seller.id);
  let last=Infinity;
  for(let i=0;i<rendered.length;i++){
   productRows++;const row=source[i],cells=[...rendered[i].querySelectorAll('td')];
   check(cells.length===14,'rendered product columns '+seller.id);
   check(cells[0].textContent.trim()===String(i+1),'product rank '+seller.id+'/'+row.product_id);
   check(cells[1].querySelector('.product-name').textContent===(row.product_title||''),'product title '+seller.id+'/'+row.product_id);
   const value=row.current_gmv==null?-Infinity:row.current_gmv;
   check(value<=last,'rendered product GMV descending '+seller.id);last=value;
   const expected=[currency(row.current_gmv,2,''),currency(row.prior_gmv,2,''),percent(row.growth_rate,'',true),percent(row.gmv_mix,''),count(row.current_orders),count(row.prior_orders),count(row.impressions),count(row.page_views),count(row.clicks),percent(row.ctr,''),percent(row.click_to_order_rate,''),currency(row.aov,2,'')];
   const keys=['current_gmv','prior_gmv','growth_rate','gmv_mix','current_orders','prior_orders','impressions','page_views','clicks','ctr','click_to_order_rate','aov'];
   for(let j=0;j<expected.length;j++)check(cells[j+2].textContent.trim()===expected[j],'product field '+keys[j]+' '+seller.id+'/'+row.product_id);
  }
  inspectDescendants(table,'product '+seller.id);
 }
 try{
  for(let i=0;i<200&&document.getElementById('boot')&&!document.querySelector('#boot.error');i++)await new Promise(resolve=>setTimeout(resolve,50));
  check(!document.getElementById('boot'),'loading overlay must disappear');
  if(document.getElementById('boot'))throw Error('cannot audit an incomplete boot');
  for(const id of ['shopSearch','amFilter','risk','mtdMin','mtdMax'])document.getElementById(id).value='';
  apply();
  check(shopRows.length===DATA.shops.length,'full seller roster without filters');
  for(p=0;p*PS<shopRows.length;p++){
   shops();const table=document.getElementById('shopTable');
   const header=[...table.querySelectorAll('th')].map(cell=>cell.textContent.trim());
   const core=[['l7dDgmv','L7D DGMV'],['l7dGrowth','L7D WoW Growth'],['mtdDgmv','MTD DGMV'],['momGrowth','Monthly Growth']];
   const rows=[...table.querySelectorAll('tbody tr')];
   for(let i=0;i<rows.length;i++){
    sellerRows++;const seller=shopRows[p*PS+i],cells=[...rows[i].querySelectorAll('td')];
    check(cells[0].textContent.trim()===seller.id,'rendered seller identity '+seller.id);
    for(const [key,label]of core){const expected=key.endsWith('Growth')?percent(seller[key],'—',true):currency(seller[key],0,'—');check(cells[header.indexOf(label)].textContent.trim()===expected,'seller core field '+key+' '+seller.id)}
   }
   inspectDescendants(table,'seller table');
  }
  p=0;shops();await ensureProductData();
  check(JSON.stringify(Object.keys(PRODUCT_TOP5).sort())===JSON.stringify(DATA.shops.map(row=>row.id).sort()),'exact product/seller population');
  for(const seller of DATA.shops){openShop(seller.id);inspectProducts(seller,PRODUCT_TOP5[seller.id]);}
  const seller=DATA.shops[0],saved=PRODUCT_TOP5[seller.id];
  try{
   PRODUCT_TOP5[seller.id]=[{product_id:'990000000000000001',product_title:'Zero & <literal>',current_gmv:0,prior_gmv:0,growth_rate:null,gmv_mix:0,current_orders:0,prior_orders:0,impressions:0,page_views:0,clicks:0,ctr:null,click_to_order_rate:null,aov:null},{product_id:'990000000000000002',product_title:null,current_gmv:null,prior_gmv:null,growth_rate:null,gmv_mix:null,current_orders:null,prior_orders:null,impressions:null,page_views:null,clicks:null,ctr:null,click_to_order_rate:null,aov:null}];
   inspectProducts(seller,PRODUCT_TOP5[seller.id]);
   check(!document.getElementById('productPanel').textContent.includes('Untitled product'),'no fabricated product title');
  }finally{PRODUCT_TOP5[seller.id]=saved;}
  for(const error of window.__mappingAuditErrors||[])check(false,'browser error '+error);
  check(performance.getEntriesByType('resource').filter(resource=>/^https?:/i.test(resource.name)).length===0,'rendered audit must use embedded data only');
 }catch(error){errors.push('mapping test exception: '+error.stack)}
 const result={status:errors.length?'FAIL':'PASS',checks,seller_rows_checked:sellerRows,product_rows_checked_including_two_fixtures:productRows,product_sellers_checked_including_fixture:productSellers,nested_elements_checked:descendants,errors};
 document.head.innerHTML='';document.body.innerHTML='<pre id="rendered-field-mapping-gate"></pre>';document.getElementById('rendered-field-mapping-gate').textContent=JSON.stringify(result);
})();

