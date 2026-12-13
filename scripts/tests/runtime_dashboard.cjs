/* Dependency-free regression tests of the real inline dashboard functions. */
const fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const root=path.resolve(__dirname,'../..'),file=process.argv[2]||path.join(root,'index.html');
const html=fs.readFileSync(file,'utf8');
const scripts=[...html.matchAll(/<script\b[^>]*>([\s\S]*?)<\/script>/gi)].map(m=>m[1]);
const errors=[],checks=[];const check=(ok,name)=>{checks.push(name);if(!ok)errors.push(name)};
const elements=new Map(),blobs=[];
function element(id){if(!elements.has(id))elements.set(id,{value:'',innerHTML:'',textContent:'',classList:{add(){},remove(){},toggle(){}},insertAdjacentHTML(){},remove(){},click(){this.clicked=true;if(this.onclick)this.onclick()},setAttribute(){},style:{},dataset:{}});return elements.get(id)}
const c={console,Intl,Uint8Array,ArrayBuffer,TextEncoder,TextDecoder,atob:s=>Buffer.from(s,'base64').toString('binary'),btoa:s=>Buffer.from(s,'binary').toString('base64'),Blob,URL:{createObjectURL:b=>{blobs.push(b);return 'blob:test'},revokeObjectURL(){}},setTimeout:()=>0,clearTimeout(){},scrollTo(){},document:{querySelector:element,querySelectorAll:()=>[],createElement:()=>element('download')}};c.window=c;vm.createContext(c);
function run(s){return vm.runInContext(s,c,{timeout:30000})}
function getRows(){return JSON.parse(run('JSON.stringify(shopRows)'))}
function csvParse(s){s=s.replace(/^\uFEFF/,'');let rows=[],r=[],v='',q=false;for(let i=0;i<s.length;i++){let x=s[i];if(x==='"'){if(q&&s[i+1]==='"'){v+='"';i++}else q=!q}else if(x===','&&!q){r.push(v);v=''}else if(x==='\n'&&!q){r.push(v);rows.push(r);r=[];v=''}else v+=x}r.push(v);rows.push(r);return rows}
(async()=>{
 try{
  check(scripts.length>0,'inline script present');for(const s of scripts)run(s.replace(/\bboot\(\);\s*$/,''));
  run('DATA=decodeGzipBase64(DASHBOARD_DATA_GZIP_BASE64);overview=renderCategories=renderMtdDailyCategoryGmv=renderAM=renderCM=applyCM=function(){};shops=function(){};init()');
  for(const id of ['#shopSearch','#mtdMin','#mtdMax'])check(typeof element(id).oninput==='function',id+' realtime input listener');
  for(const id of ['#amFilter','#risk'])check(typeof element(id).onchange==='function',id+' change listener');
  check(typeof element('#shopExport').onclick==='function','actual seller export button wired');
  const cases=[
   ['a','Alpha',0,-0.5,-0.7],['b','Alpha',10.25,-0.2,0.2],['c','Alpha',20.5,0.1,-0.1],['d','Beta',30.75,0.7,0.8],['e','Beta',20.5,-0.9,-0.4],['f','Alpha',10.25,0.3,0.5],['g','Alpha',null,null,null],['h','Beta',5,null,null],['i','Alpha',50,0,0]
  ].map(([id,am,mtd,w,m])=>({id:'99000000000000000'+id,am,mtdDgmv:mtd,l7dDgmv:mtd,l7dGrowth:w,momGrowth:m,current:{seller_id:'99000000000000000'+id,store_name:'Needle, "Shop" '+id,store_code:'CODE'+id,account_manager_name:am}}));
  function oracle(rows,f){let out=rows.filter(x=>{
   const search=[x.am,x.id,x.current.store_name,x.current.store_code].join(' ').toLowerCase();
   if(f.q&&!search.includes(f.q.trim().toLowerCase())||f.am&&x.am!==f.am)return false;
   if(f.min!==''&&(x.mtdDgmv==null||x.mtdDgmv<Number(f.min)))return false;
   if(f.max!==''&&(x.mtdDgmv==null||x.mtdDgmv>Number(f.max)))return false;
   const w=x.l7dGrowth,m=x.momGrowth;
   return !f.r||f.r==='down'&&w!=null&&w<0||f.r==='up'&&w!=null&&w>0||f.r==='monthDown'&&m!=null&&m<0||f.r==='monthUp'&&m!=null&&m>0||f.r==='zero'&&x.mtdDgmv===0;
  });const field=f.r==='down'||f.r==='up'?'l7dGrowth':f.r==='monthDown'||f.r==='monthUp'?'momGrowth':'mtdDgmv';const asc=['down','monthDown'].includes(f.r);
  return out.sort((a,b)=>{let av=a[field],bv=b[field];if(av==null&&bv==null)return 0;if(av==null)return 1;if(bv==null)return -1;return asc?av-bv:bv-av})}
  const filters=[{},{min:'10.25'},{max:'20.5'},{min:'10.25',max:'20.5'},{min:'20.5',max:'20.5'},{min:'0',max:'0'},{min:'30',max:'10'},{min:'-1'},{max:'-1'},{min:'0.01',max:'10.2499'},{am:'Alpha'},{q:'nEeDlE'},{q:'CODEc'},{q:cases[4].id}];
  for(const r of ['down','up','monthDown','monthUp','zero'])filters.push({r},{r,min:'0',max:'30.75',am:'Alpha',q:'needle'});
  function apply(rows,f){for(const [id,v]of Object.entries({'#shopSearch':f.q,'#amFilter':f.am,'#risk':f.r,'#mtdMin':f.min,'#mtdMax':f.max}))element(id).value=v||'';run('DATA.shops='+JSON.stringify(rows)+';p=3;apply()');check(run('p')===0,'filter resets pagination');return getRows()}
  for(let i=0;i<filters.length;i++){
   const f={q:'',am:'',r:'',min:'',max:'',...filters[i]},expected=oracle(cases,f),actual=apply(cases,f);
   check(JSON.stringify(actual.map(x=>x.id))===JSON.stringify(expected.map(x=>x.id)),'filter/sort case '+i+' '+JSON.stringify(f));
  }
  const many=Array.from({length:83},(_,i)=>({...cases[1],id:'990000000000000'+String(i).padStart(4,'0'),mtdDgmv:i/2,l7dDgmv:i/3,l7dGrowth:i%2?null:i/100,momGrowth:-i/100,current:{...cases[1].current,seller_id:'990000000000000'+String(i).padStart(4,'0')}}));
  for(const f0 of [{},{min:'2',max:'40',am:'Alpha',q:'needle'},{min:'8.5',max:'8.5'},{max:'-1'}]){
   const f={q:'',am:'',r:'',min:'',max:'',...f0},actual=apply(many,f);run('p=1');element('#shopExport').onclick();
   const rows=csvParse(await blobs.at(-1).text()),head=rows.shift();
   check(rows.length===actual.length,'CSV exports every filtered row (not just page) '+JSON.stringify(f));
   const names=['Seller ID','L7D DGMV','L7D WoW Growth','MTD DGMV','Monthly Growth'];check(names.every(x=>head.includes(x)),'CSV four core headers');check(!head.includes('GMV')&&!head.includes('Historical Period Change'),'CSV forbidden legacy headers absent');
   check(JSON.stringify(rows.map(r=>r[head.indexOf('Seller ID')]))===JSON.stringify(actual.map(x=>x.id)),'CSV exact filtered IDs/order');
   for(let i=0;i<rows.length;i++)for(const [key,label]of [['l7dDgmv','L7D DGMV'],['l7dGrowth','L7D WoW Growth'],['mtdDgmv','MTD DGMV'],['momGrowth','Monthly Growth']])check(rows[i][head.indexOf(label)]===(actual[i][key]==null?'':String(actual[i][key])),'CSV value '+label+' row '+i);
   if(rows.length)check(rows[0][head.indexOf('Shop')]==='Needle, "Shop" b','CSV quoting round trip');
  }
  check(run('rate(0.25)')==='25.0%','product percentage renders source fraction correctly');
  check(run('pct(0.125)')==='12.5%','seller percentage renders source fraction correctly');
  for(const fn of ['productMoney','rate','growth','num'])check(run(fn+'(null)')==='','Top Products null formatter '+fn);
  run('productDataState="ready";PRODUCT_TOP5={"test":[{product_id:"9900000000000000001",product_title:null,current_gmv:null,prior_gmv:null,current_orders:null,prior_orders:null,growth_rate:null,gmv_mix:null,impressions:null,page_views:null,clicks:null,ctr:null,click_to_order_rate:null,aov:null}]};renderTopProducts("test")');
  const rendered=element('#productPanel').innerHTML;check(!/Untitled product|\bnull\b|\bNaN\b/.test(rendered),'null product row contains no fabricated value');
  const tbody=(rendered.match(/<tbody>([\s\S]*?)<\/tbody>/)||[])[1]||'';const tds=[...tbody.matchAll(/<td\b[^>]*>([\s\S]*?)<\/td>/g)].map(m=>m[1].replace(/<[^>]+>/g,'').trim());check(tds.length===14,'Top Products required rendered columns');check(tds.slice(2).every(v=>v===''),'Top Products missing metrics all render blank');
 }catch(e){errors.push('runtime test exception: '+e.stack)}
 console.log(JSON.stringify({status:errors.length?'FAIL':'PASS',checks:checks.length,errors},null,2));process.exitCode=errors.length?1:0;
})();
