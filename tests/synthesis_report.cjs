/* Scientific invariants + offline interaction and download checks for the HTML report.
   node tests/synthesis_report.cjs          numerical only
   node tests/synthesis_report.cjs --browser  also run Playwright Chromium */
'use strict';
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm'),assert=require('node:assert/strict');
const file=path.resolve('docs/Synthetic_Lunar_Terrain.html'),html=fs.readFileSync(file,'utf8');
const kernels=html.match(/<script id="model-kernels">([\s\S]*?)<\/script>/)[1],scope={};vm.createContext(scope);vm.runInContext(kernels,scope);const M=scope.LunarModels;
const results={report:'1.0.0',numeric:[],browser:[],errors:[]};const out=path.resolve('build/synthesis-report');fs.mkdirSync(out,{recursive:true});
function test(name,fn){fn();results.numeric.push(name);console.log('PASS',name)}
function near(a,b,tol){assert.ok(Math.abs(a-b)<=tol,`${a} != ${b} (tol ${tol})`)}
const rock={k:.0115,side:25,min:.06,max:1.5,beta:2.5,model:'exponential',seed:1742,layout:'uniform',exclusion:false};
test('Area-to-count conversion integrates to the correct truncated footprint coverage',()=>{
 for(const [k,min,max] of [[.0115,.06,1.5],[.0021,.08,.3],[.00179,.05,.5]])for(const model of ['exponential','power']){
  const p={...rock,k,min,max,model},bins=M.rockBins(p),area=bins.reduce((s,b)=>s+b.lambda*b.a,0);near(area/p.side**2,M.cfa(min,k)-M.cfa(max,k),1e-14);
  if(model==='exponential'){// Independent high-resolution midpoint quadrature of n(D).
   const q=.5648+.01258/k,N=100000,dx=(max-min)/N;let count=0;for(let i=0;i<N;i++){const d=min+(i+.5)*dx;count+=4*k*q*Math.exp(-q*d)/(Math.PI*d*d)*dx*p.side**2}const approx=bins.reduce((s,b)=>s+b.lambda,0);near(approx/count,1,.0002)}
 }
});
test('Poisson sampler has expected mean and variance, including large lambda splitting',()=>{
 for(const lambda of [.5,5,80]){const random=M.rng(42),N=20000;let sum=0,sum2=0;for(let i=0;i<N;i++){const x=M.poisson(lambda,random);sum+=x;sum2+=x*x}near(sum/N,lambda,5*Math.sqrt(lambda/N));near(sum2/N-(sum/N)**2,lambda,lambda*.055)}
});
test('Seeds reproduce fields and exclusion obeys the stated conservative clearance',()=>{
 const a=M.rockField({...rock,exclusion:true}),b=M.rockField({...rock,exclusion:true});assert.equal(JSON.stringify(a),JSON.stringify(b));assert.equal(a.rocks.length+a.rejected,a.drawn);
 for(let i=0;i<a.rocks.length;i++)for(let j=0;j<i;j++){const x=a.rocks[i],y=a.rocks[j];assert.ok(Math.hypot(x.x-y.x,x.y-y.y)>=.7*(x.d+y.d)-1e-12)}
 assert.notEqual(JSON.stringify(a.rocks),JSON.stringify(M.rockField({...rock,seed:1743,exclusion:true}).rocks));
});
test('Crater templates meet their rim datum; finite-volume diffusion conserves signed radial volume and smooths',()=>{
 for(const type of ['parabola','cosine','flat','concentric','complex']){const p={type,D:20,depth:.2,rim:.04,floor:.35,tau:.08};near(M.profileHeight(1,p),p.rim,1e-12);near(M.profileHeight(3,p),0,1e-12);const s=M.crater(p);near(s.volumeAfter,s.volumeBefore,1e-11);assert.ok(s.z.every(Number.isFinite));assert.ok(Math.min(...s.z)>=Math.min(...s.initial)-1e-12);assert.ok(Math.max(...s.z)<=Math.max(...s.initial)+1e-12)}
 const a=M.crater({type:'parabola',D:20,depth:.2,rim:.04,floor:.35,tau:0});assert.deepEqual(a.z,a.initial);
});
test('DEM conditioning preserves coarse elevations, while naive addition changes them',()=>{
 for(const step of [2,4,6,8,10]){const good=M.dem({step,strength:2,mode:'conditioned'}),bad=M.dem({step,strength:2,mode:'naive'});near(good.error,0,1e-10);assert.ok(bad.error>3)}
});
test('Solar disk geometry is bounded, symmetric, half visible at a tangent horizon',()=>{
 near(M.visibleDisk(0),.5,1e-12);near(M.visibleDisk(-1),0,1e-12);near(M.visibleDisk(1),1,1e-12);for(let i=0;i<=100;i++){const u=-2+i*.04,v=M.visibleDisk(u);assert.ok(v>=0&&v<=1);near(v+M.visibleDisk(-u),1,1e-12)}
 const dark=M.horizon({rim:100,distance:200,sun:0,sigma:1,az:90}),lit=M.horizon({rim:0,distance:5000,sun:6,sigma:1,az:90});assert.equal(dark.possible,0);assert.equal(lit.certain,1);
});
test('Memory estimate includes both triangles per grid cell',()=>{const s=M.budget(1,10,1);assert.equal(s.n,101);assert.equal(s.raster,40804);assert.equal(s.mesh,362412);assert.equal(s.samples,.1)});
test('All citations resolve to static references and no external assets are needed',()=>{
 const ids=[...html.matchAll(/\bid="([^"]+)"/g)].map(m=>m[1]);assert.equal(new Set(ids).size,ids.length);for(const m of html.matchAll(/href="#([^"]+)"/g))assert.ok(ids.includes(m[1]),'missing '+m[1]);assert.equal(ids.filter(id=>/^r\d+$/.test(id)).length,30);assert.ok(!/<(?:script|img|link)[^>]+(?:src|href)="https?:/i.test(html));for(const m of html.matchAll(/<script[^>]*>([\s\S]*?)<\/script>/g))new vm.Script(m[1]);
});
async function browserChecks(){const {chromium}=require('playwright');const browser=await chromium.launch({headless:true});try{
 const context=await browser.newContext({viewport:{width:1440,height:1000},acceptDownloads:true,offline:true});const page=await context.newPage();const errors=[],requests=[];page.on('pageerror',e=>errors.push(e.message));page.on('request',r=>{if(/^https?:/.test(r.url()))requests.push(r.url())});
 await page.goto('file://'+file);await page.waitForFunction(()=>window.SynthesisReport?.ready);assert.equal(errors.length,0);results.browser.push('Offline file load, all five laboratories initialized');
 await page.screenshot({path:path.join(out,'desktop-hero.png')});
 async function set(id,value){await page.locator('#'+id).evaluate((el,v)=>{el.value=String(v);el.dispatchEvent(new Event('input',{bubbles:true}));el.dispatchEvent(new Event('change',{bubbles:true}))},value);await page.evaluate(()=>new Promise(requestAnimationFrame))}
 async function download(id,name){const promise=page.waitForEvent('download');await page.locator('#'+id).click();const d=await promise;assert.equal(d.suggestedFilename(),name);const p=path.join(out,name);await d.saveAs(p);return fs.readFileSync(p,'utf8')}
 const expected={ce3:.0115,ce4:.0021,ce6:.00179};for(const site of Object.keys(expected)){await set('rock-site',site);const p=await page.evaluate(()=>SynthesisReport.rockParams);near(p.k,expected[site],1e-12)}results.browser.push('All three measured-site rock presets apply their published abundance');
 await set('rock-site','ce3');await set('rock-layout','ejecta');await page.locator('#rock-lab').screenshot({path:path.join(out,'desktop-rocks.png')});
 const csv=await download('rock-export','lunar_rocks.csv');assert.equal(csv.trim().split('\n').length-1,await page.evaluate(()=>SynthesisReport.rocks.rocks.length));assert.ok(csv.startsWith('x_m,y_m,equivalent_diameter_m'));
 const old=await page.evaluate(()=>SynthesisReport.rockParams.seed);await page.locator('#rock-new').click();assert.equal(await page.evaluate(()=>SynthesisReport.rockParams.seed),old+1);await set('rock-model','power');assert.equal(await page.locator('#rock-beta').isEnabled(),true);await set('rock-min',.8);await set('rock-max',.2);assert.match(await page.locator('#rock-warning').textContent(),/larger than/);await set('rock-site','ce4');results.browser.push('Rock model switch, new seed, diameter validation and CSV count');
 for(const type of ['parabola','cosine','flat','concentric','complex']){await set('crater-type',type);assert.ok(await page.evaluate(()=>SynthesisReport.crater.z.every(Number.isFinite)))}
 for(const preset of ['fresh','ce6','worn','large']){await set('crater-preset',preset);assert.ok(await page.evaluate(()=>SynthesisReport.crater.depth>0))}
 await set('crater-preset','ce6');await set('crater-tau',.015);await page.locator('#crater-controls').locator('..').locator('..').screenshot({path:path.join(out,'desktop-crater.png')});await set('crater-normalize','depth');assert.match(await page.locator('#crater-chart').textContent(),/initial depth/);const profile=await download('crater-export','lunar_crater_profile.csv');assert.equal(profile.trim().split('\n').length,241);results.browser.push('All five crater families, four parameter examples, normalization and profile CSV');
 await set('budget-width',1);await set('budget-step',10);assert.equal(await page.evaluate(()=>SynthesisReport.budget.vertices),10201);await set('budget-width',200);await set('budget-step',.01);assert.match(await page.locator('#budget-note').textContent(),/index range/);results.browser.push('Resolution calculator and uint32 overflow guidance');
 await set('shadow-rim',100);await set('shadow-distance',200);assert.equal(await page.evaluate(()=>SynthesisReport.shadow.possible),0);await set('shadow-rim',0);await set('shadow-distance',5000);await set('shadow-sun',6);assert.equal(await page.evaluate(()=>SynthesisReport.shadow.certain),1);await set('shadow-rim',40);await set('shadow-distance',1000);await set('shadow-sun',1.55);await page.locator('#shadow-controls').locator('..').locator('..').screenshot({path:path.join(out,'desktop-shadow.png')});results.browser.push('Horizon sensitivity updates between blocked and lit limiting cases');
 await set('dem-mode','naive');assert.ok(await page.evaluate(()=>SynthesisReport.dem.error>3));await set('dem-mode','conditioned');assert.ok(await page.evaluate(()=>SynthesisReport.dem.error<1e-10));await page.locator('#dem-controls').locator('..').locator('..').screenshot({path:path.join(out,'desktop-dem.png')});const settings=JSON.parse(await download('export-settings','lunar_synthesis_settings.json'));assert.equal(settings.controls['dem-mode'],'conditioned');results.browser.push('Naive versus constrained DEM residual and settings JSON download');
 assert.equal(await page.locator('#ref-list li').count(),30);assert.equal(await page.locator('.image-link').count(),6);
 await page.setViewportSize({width:390,height:844});await page.goto('file://'+file);await page.waitForFunction(()=>window.SynthesisReport?.ready);await page.screenshot({path:path.join(out,'mobile-hero.png')});await page.locator('#rock-lab').screenshot({path:path.join(out,'mobile-rocks.png')});assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),'mobile document overflows');results.browser.push('390 px mobile layout, complete bibliography and six original-image links');
 assert.deepEqual(errors,[]);assert.deepEqual(requests,[]);results.browser.push('No JavaScript errors and no network requests');await context.close();
 }finally{await browser.close()}}
(async()=>{try{if(process.argv.includes('--browser'))await browserChecks();results.passed=true}catch(e){results.passed=false;results.errors.push(e.stack);process.exitCode=1}finally{fs.writeFileSync(path.join(out,'validation.json'),JSON.stringify(results,null,2));console.log(JSON.stringify(results,null,2))}})();
