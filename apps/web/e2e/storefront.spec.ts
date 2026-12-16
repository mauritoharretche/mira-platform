import {test,expect,Page,Browser,TestInfo} from '@playwright/test';
import {openSync,writeFileSync,closeSync,constants} from 'node:fs';
import path from 'node:path';

function privateBytes(name:string,value:Buffer|string){const fd=openSync(path.join(process.env.MIRA_E2E_ARTIFACT_DIR!,name),constants.O_CREAT|constants.O_EXCL|constants.O_WRONLY,0o600);try{writeFileSync(fd,value);}finally{closeSync(fd);}}
const passed:string[]=[];
test.afterEach(async({},info)=>{if(info.status==='passed')passed.push(info.title);});
test.afterAll(async({browser},info)=>{
 privateBytes(`web-${info.project.name}-runtime.json`,JSON.stringify({browserVersion:browser.version(),engine:info.project.use.browserName??'chromium',channel:info.project.use.channel??'bundled',node:process.version,platform:process.platform,architecture:process.arch,viewport:info.project.use.viewport,workers:info.config.workers,retries:info.project.retries}));
 if(passed.length===2)privateBytes(`web-${info.project.name}-results.json`,JSON.stringify({project:info.project.name,cases:passed,workers:info.config.workers,retries:info.project.retries}));
});
async function contextFor(browser:Browser,info:TestInfo){return browser.newContext({baseURL:process.env.MIRA_E2E_BASE_URL,viewport:info.project.use.viewport,isMobile:info.project.use.isMobile,hasTouch:info.project.use.hasTouch});}
async function observations(page:Page){
 await page.addInitScript(()=>{
  const state={lcp:0,cls:0,shifts:[] as {value:number;nodes:{tag:string;classes:string;before:{x:number;y:number;width:number;height:number};after:{x:number;y:number;width:number;height:number}}[]}[],events:[] as {interaction:number;duration:number}[]};
  (window as unknown as {miraWebMetrics:typeof state}).miraWebMetrics=state;
  for(const kind of ['largest-contentful-paint','layout-shift','event'])try{
   const observer=new PerformanceObserver(list=>{for(const entry of list.getEntries()){
    const value=entry as PerformanceEntry&{value?:number;hadRecentInput?:boolean;interactionId?:number;sources?:{node?:Node;previousRect:DOMRectReadOnly;currentRect:DOMRectReadOnly}[]};
    if(kind==='largest-contentful-paint')state.lcp=entry.startTime;
    if(kind==='layout-shift'&&!value.hadRecentInput){state.cls+=value.value??0;if(state.shifts.length<20)state.shifts.push({value:value.value??0,nodes:(value.sources??[]).slice(0,5).map(source=>{const node=source.node instanceof Element?source.node:null;const rect=(r:DOMRectReadOnly)=>({x:r.x,y:r.y,width:r.width,height:r.height});return {tag:node?.tagName??'unavailable',classes:node?.getAttribute('class')?.slice(0,90)??'',before:rect(source.previousRect),after:rect(source.currentRect)};})});}
    if(kind==='event'&&value.interactionId&&state.events.length<100)state.events.push({interaction:value.interactionId,duration:entry.duration});
   }});observer.observe({type:kind,buffered:true,...(kind==='event'?{durationThreshold:16}:{})});
  }catch{/* Unsupported performance entry types are reported as not observed, never zero PASS. */}
 });
}
async function capture(page:Page,info:TestInfo,state:string,widths:number[]){
 const measurements=[];
 for(const width of widths){
  await page.setViewportSize({width,height:844});
  const data=await page.evaluate(()=>{
   function rgba(value:string){if(!/^rgba?\(/.test(value))throw new Error('Unsupported rendered color');const m=value.match(/[\d.]+/g)?.map(Number);return m&&m.length>=3?[m[0],m[1],m[2],m[3]??1]:[0,0,0,0];}
   function background(element:Element|null):number[]{if(!element)return [255,255,255];const c=rgba(getComputedStyle(element).backgroundColor);const underneath=background(element.parentElement);return c.slice(0,3).map((v,i)=>v*c[3]+underneath[i]*(1-c[3]));}
   function ratio(a:number[],b:number[]){const l=(v:number[])=>v.slice(0,3).reduce((sum,n,i)=>{const x=n/255;return sum+[.2126,.7152,.0722][i]*(x<=.04045?x/12.92:((x+.055)/1.055)**2.4);},0);return (Math.max(l(a),l(b))+.05)/(Math.min(l(a),l(b))+.05);}
   function domPath(element:Element){const parts:string[]=[];let e:Element|null=element;while(e&&!e.classList.contains('storefront')&&parts.length<8){const own:Element=e;const siblings:Element[]=own.parentElement?[...own.parentElement.children].filter(s=>s.tagName===own.tagName):[own];parts.unshift(own.tagName.toLowerCase()+':nth-of-type('+(siblings.indexOf(own)+1)+')');e=own.parentElement;}return '.storefront > '+parts.join(' > ');}
   const visible=(e:HTMLElement)=>{const r=e.getBoundingClientRect();return r.width>0&&r.height>0&&getComputedStyle(e).visibility!=='hidden';};
   const controls=[...document.querySelectorAll<HTMLElement>('.storefront button,.storefront input:not([type=hidden]),.storefront select,.storefront a')].filter(visible).map((e,i)=>{
    const box=e.getBoundingClientRect(),style=getComputedStyle(e);const target=e instanceof HTMLInputElement&&['checkbox','radio'].includes(e.type)?e.closest('label')??e:e;const rect=target.getBoundingClientRect();
    const color=rgba(style.color),bg=background(e),outside=background(e.parentElement),border=rgba(style.borderTopColor);
    const fg=color.slice(0,3).map((v,k)=>v*color[3]+bg[k]*(1-color[3]));
    return {id:`shop-control-${i}`,selector:domPath(e),tag:e.tagName,type:e instanceof HTMLInputElement?e.type:null,width:rect.width,height:rect.height,rawWidth:box.width,rawHeight:box.height,
     disabled:e.matches(':disabled'),textContrast:ratio(fg,bg),boundaryContrast:style.borderTopStyle!=='none'?ratio(border,outside):null,
     focused:e===document.activeElement,focusContrast:e===document.activeElement?ratio(rgba(style.outlineColor),outside):null};
   });
   const text=[...document.querySelectorAll<HTMLElement>('.storefront h1,.storefront h2,.storefront h3,.storefront p,.storefront dt,.storefront dd,.storefront label')].filter(visible).map((e,i)=>{const style=getComputedStyle(e);return {id:`shop-text-${i}`,selector:domPath(e),fontSize:parseFloat(style.fontSize),weight:parseInt(style.fontWeight)||400,contrast:ratio(rgba(style.color),background(e))};});
   const perf=(window as unknown as {miraWebMetrics?:{lcp:number;cls:number;events:{interaction:number;duration:number}[]}}).miraWebMetrics;
   return {viewport:{width:innerWidth,height:innerHeight,devicePixelRatio},scrollWidth:document.documentElement.scrollWidth,controls,text,performance:perf??null};
  });
  privateBytes(`web-${info.project.name}-${state}-${width}-metrics.json`,JSON.stringify({state,method:'Rendered computed colors and target rectangles; not real browser zoom',data}));
  expect(data.scrollWidth).toBeLessThanOrEqual(data.viewport.width);
  for(const control of data.controls){expect(control.width,control.id).toBeGreaterThanOrEqual(44);expect(control.height,control.id).toBeGreaterThanOrEqual(44);if(!control.disabled){expect(control.textContrast,control.id).toBeGreaterThanOrEqual(4.5);if(control.boundaryContrast!==null)expect(control.boundaryContrast,control.id).toBeGreaterThanOrEqual(3);if(control.focusContrast!==null)expect(control.focusContrast,control.id).toBeGreaterThanOrEqual(3);}}
  for(const item of data.text){const large=item.fontSize>=24||item.fontSize>=18.66&&item.weight>=700;expect(item.contrast,item.id).toBeGreaterThanOrEqual(large?3:4.5);}
  measurements.push(data);
  if([320,390,1280].includes(width))privateBytes(`web-${info.project.name}-${state}-${width}.png`,await page.screenshot({fullPage:true}));
 }
 privateBytes(`web-${info.project.name}-${state}-metrics.json`,JSON.stringify({state,method:'Native Chromium viewport, rendered computed colors, associated-label effective targets; not real Chrome zoom or full WCAG assessment',privacy:'Structured metrics contain bounded structural IDs and numeric measurements. Screenshots contain only fictional product/quantity/quote values; no credentials or private browser diagnostics.',measurements}));
}
async function openProduct(page:Page,project:string,scenario:string,suffix:'EACH'|'MASS',info?:TestInfo){
 await page.goto('/tienda');
 await expect(page.getByRole('heading',{level:1})).toContainText('Mirá lo bueno');
 const input=page.getByRole('searchbox',{name:'¿Qué sumamos a tu despensa?',exact:true});
 await input.fill(`${project} ${scenario} ${suffix}`);await input.press('Enter');
 const title=`${suffix==='MASS'?'Semillas':'Avena'} ficticias ${project} ${scenario} ${suffix}`;
 if(info)await capture(page,info,'listing-'+suffix.toLowerCase(),[320,390,1280]);
 await page.getByRole('heading',{level:3,name:title,exact:true}).click();
 await expect(page.getByRole('heading',{level:1,name:title,exact:true})).toBeVisible();
 const published=await page.request.get('/api/v1/storefront/catalog?'+new URLSearchParams({query:`${project} ${scenario} ${suffix}`}));expect(published.status()).toBe(200);
 const body=await published.json();expect(body.items).toHaveLength(1);
 return body.items[0] as {slug:string;id:string;variants:{id:string;price_revision_id:string}[]};
}
async function addSelected(page:Page,quantity:string,unit:'EACH'|'G'|'KG',info?:TestInfo){
 const input=page.getByLabel(unit==='EACH'?'Cantidad en unidades':unit==='KG'?'Cantidad solicitada en kilogramos':'Cantidad solicitada en gramos',{exact:true});
 if(unit==='EACH'){
  await input.fill('11');await page.getByRole('button',{name:'Consultar importe y disponibilidad',exact:true}).click();
  const alert=page.getByRole('main').getByRole('alert');await expect(alert).toHaveCount(1);await expect(alert).toContainText('Revisá la cantidad solicitada y su unidad');
  await expect(input).toHaveValue('11');await expect(input).toHaveAttribute('aria-invalid','true');
  const description=await input.getAttribute('aria-describedby');expect(description).toBeTruthy();
  expect(await alert.locator('..').getAttribute('id')).toBe(description);
  await expect(page.getByRole('button',{name:'Agregar al carrito',exact:true})).toHaveCount(0);
 }
 await input.fill(quantity);await expect(input).not.toHaveAttribute('aria-invalid','true');
 await input.focus();await page.keyboard.press('Tab');await expect(page.getByRole('button',{name:'Aumentar cantidad',exact:true})).toBeFocused();await page.keyboard.press('Shift+Tab');await expect(input).toBeFocused();
 const focus=await input.evaluate(e=>({selector:'Quantity input after Tab and Shift+Tab',visible:e.matches(':focus-visible'),outline:getComputedStyle(e).outlineStyle,width:getComputedStyle(e).outlineWidth}));expect(focus.visible).toBe(true);expect(focus.outline).toBe('solid');expect(parseFloat(focus.width)).toBeGreaterThanOrEqual(3);
 if(info)privateBytes(`web-${info.project.name}-quantity-focus-${unit}.json`,JSON.stringify(focus));
 await page.getByRole('button',{name:'Consultar importe y disponibilidad',exact:true}).click();
 await expect(page.getByText('Importe del servidor',{exact:true})).toBeVisible();
 if(info&&unit==='KG')await capture(page,info,'product-mass',[320,390,1280]);
 await page.getByRole('button',{name:'Agregar al carrito',exact:true}).click();
 await expect(page.getByRole('status')).toContainText('Cantidad agregada');
 await page.getByRole('main').getByRole('link',{name:'Revisar mi carrito',exact:true}).click();
 if(info)await capture(page,info,'cart-'+unit.toLowerCase(),[320,390,1280]);
 await page.getByRole('link',{name:'Revisar y cotizar',exact:true}).click();
 const start=page.getByRole('button',{name:'Empezar sesión ficticia',exact:true});
 await expect(page.getByRole('button',{name:'Solicitar cotización del servidor',exact:true}).or(page.getByRole('button',{name:'Empezar sesión ficticia',exact:true,disabled:false}))).toBeVisible();
 // Session discovery is a read. An existing cookie is never replaced automatically.
 if(await start.isVisible()){await expect(start).toBeEnabled();await start.click();}
 await expect(page.getByRole('button',{name:'Solicitar cotización del servidor',exact:true})).toBeEnabled();
}
async function quoteAndReview(page:Page){await page.getByRole('button',{name:'Solicitar cotización del servidor',exact:true}).click();const quote=page.getByRole('region',{name:'Cotización del servidor',exact:true});await expect(quote).toBeVisible();await expect(page.getByRole('button',{name:'Confirmar pedido ficticio y reservar',exact:true})).toBeDisabled();await page.getByRole('checkbox',{name:'Revisé esta cotización, sus cantidades y el carácter ficticio de la entrega',exact:true}).check();return quote;}
async function confirmedId(page:Page){const region=page.getByRole('region',{name:'Pedido confirmado',exact:true});await expect(region).toBeVisible();const href=await region.getByRole('link',{name:'Ver mi pedido registrado',exact:true}).getAttribute('href');expect(href).toMatch(/^\/tienda\/pedidos\/[a-f0-9-]{36}$/);return href!.split('/').at(-1)!;}
async function loginStaff(browser:Browser,info:TestInfo,scenario:string){
 const context=await contextFor(browser,info);const page=await context.newPage();await page.goto('/login');await page.getByLabel('Usuario',{exact:true}).fill(`fictional-${info.project.name}-storefront-${scenario}`);await page.getByLabel('Contraseña',{exact:true}).fill(process.env.MIRA_E2E_PASSWORD!);await page.getByRole('button',{name:'Iniciar sesión',exact:true}).click();await expect(page).toHaveURL(/\/operations\/catalog$/);await page.getByRole('link',{name:'Tienda ficticia',exact:true}).click();await expect(page.getByRole('heading',{name:'Pedidos de clientes ficticios',exact:true})).toBeVisible();expect((await page.request.get('/api/v1/operator/pos/sales')).status()).toBe(403);return {context,page};
}
async function fulfill(page:Page,id:string,mass=false,info?:TestInfo){
 await page.getByLabel('Identidad del pedido de cliente',{exact:true}).fill(id);await page.getByRole('button',{name:'Abrir pedido de cliente',exact:true}).click();
 const detail=page.getByRole('region',{name:'Detalle de pedido de cliente',exact:true});await expect(detail.getByRole('heading',{name:'Reservado',exact:true})).toBeVisible();
 const form=detail.getByRole('form',{name:/^Preparar /});
 if(info)privateBytes(`web-${info.project.name}-staff-${mass?'mass':'each'}.png`,await page.screenshot({fullPage:true}));
 if(mass){await form.getByLabel(/^Masa ficticia verificada G /).fill('125.001');await form.getByRole('checkbox',{name:/^Verifiqué esta lectura ficticia/}).check();await form.getByRole('button',{name:/^Capturar lectura ficticia/}).click();}
 await form.getByRole('button',{name:/^Registrar preparación /}).click();await expect(detail.getByRole('heading',{name:'En preparación',exact:true})).toBeVisible();
 await detail.getByRole('button',{name:'Marcar pedido de cliente listo',exact:true}).click();await expect(detail.getByRole('heading',{name:'Listo',exact:true})).toBeVisible();
 await detail.getByRole('button',{name:'Registrar entrega ficticia de cliente sin cobro',exact:true}).click();await expect(detail.getByRole('heading',{name:'Entrega ficticia registrada',exact:true})).toBeVisible();
}

async function navigationPerformance(page:Page,info:TestInfo,slug:string){
 const samples=[];
 await page.bringToFront();
 await page.setViewportSize(info.project.use.viewport??{width:1280,height:800});
 for(const [view,url] of [['home','/tienda'],['catalog','/tienda/buscar'],['product','/tienda/productos/'+slug]]){
  for(let sample=0;sample<3;sample++){
   await page.goto(url);await expect(page.getByRole('heading',{level:1})).toBeVisible();
   await page.waitForFunction(()=>[...document.images].filter(image=>{const r=image.getBoundingClientRect();return r.bottom>0&&r.top<innerHeight&&r.right>0&&r.left<innerWidth;}).every(image=>image.complete&&image.naturalWidth>0),undefined,{polling:100,timeout:10000});
   await page.evaluate(()=>document.fonts.ready);
   const metrics=await page.evaluate(()=>{
    const n=performance.getEntriesByType('navigation')[0] as PerformanceNavigationTiming;
    const value=(window as unknown as {miraWebMetrics?:{lcp:number;cls:number;shifts:unknown[];events:{interaction:number;duration:number}[]}}).miraWebMetrics;
    return {viewport:{width:innerWidth,height:innerHeight,devicePixelRatio},ttfb_ms:n.responseStart-n.requestStart,
     document_ready_ms:n.domContentLoadedEventEnd,lcp_ms:value?.lcp||null,cls:value?.cls??null,layout_shift_sources:value?.shifts??[],
     observed_interaction_durations_ms:value?.events.map(e=>e.duration)??[],dom_nodes:document.getElementsByTagName('*').length};
   });
   samples.push({view,sample,...metrics});
  }
 }
 privateBytes(`web-${info.project.name}-navigation-performance.json`,JSON.stringify({browser:info.project.use.browserName??'chromium',
  method:'3 full document navigations per representative route; current-viewport images only (lazy offscreen images excluded); default native CPU and loopback network, warm local assets, no network/CPU throttling; 8 fictional products; not real-user field p75 or production capacity',
  inp:'NOT VERIFIED: navigation samples do not establish INP; available event timings are reported separately',samples}));
}

async function interceptedWrite(page:Page,pattern:string,mode:'lost'|'malformed',count:()=>void,submit:()=>Promise<unknown>){
 let resolve!:()=>void,reject!:(error:unknown)=>void;
 const completion=new Promise<void>((yes,no)=>{resolve=yes;reject=no;});
 await page.route(pattern,async route=>{
  if(route.request().method()!=='POST'){await route.continue();return;}
  count();
  try{
   const response=await route.fetch({maxRetries:0,maxRedirects:0});expect(response.status()).toBe(200);
   if(mode==='lost')await route.abort('failed');
   else await route.fulfill({response,contentType:'application/json',body:JSON.stringify({unsupported:true})});
   resolve();
  }catch(error){reject(error);}
 });
 try{await Promise.all([completion,submit()]);}
 finally{await page.unroute(pattern);}
 // A durable pending record exists before transmission; it is not evidence that
 // a retained route has finished. Wait for actual handler completion above.
 await expect(page.getByRole('complementary',{name:'Operación pendiente',exact:true})).toBeVisible();
}

test('storefront-purchase',async({page,browser},info)=>{
 test.setTimeout(60000); // Two complete owner/staff workflows plus six-width evidence, not a retry allowance.
 const project=info.project.name;await observations(page);const staff=await loginStaff(browser,info,'compra');
 try{
  await page.goto('/tienda');await expect(page.getByRole('heading',{level:1})).toContainText('Mirá lo bueno');
  await capture(page,info,'home',[320,390,768,1024,1280,1440]);
  await page.getByRole('navigation',{name:'Categorías publicadas',exact:true}).getByRole('link',{name:'Despensa ficticia',exact:true}).click();
  await expect(page.getByRole('heading',{level:1,name:'Despensa ficticia',exact:true})).toBeVisible();
  await expect(page.getByRole('heading',{level:3})).toHaveCount(4);
  await capture(page,info,'category',[320,390,1280]);
  await openProduct(page,project,'compra','EACH',info);
  await capture(page,info,'product-each',[320,390,768,1024,1280,1440]);
  await addSelected(page,'2','EACH',info);await quoteAndReview(page);
  await capture(page,info,'quote-each',[320,390,1280]);
  await page.getByRole('button',{name:'Confirmar pedido ficticio y reservar',exact:true}).click();const each=await confirmedId(page);
  await fulfill(staff.page,each,false,info);
  await page.getByRole('link',{name:'Ver mi pedido registrado',exact:true}).click();await page.getByRole('button',{name:'Consultar estado de mi pedido',exact:true}).click();await expect(page.getByRole('heading',{name:'Entrega ficticia registrada',exact:true})).toBeVisible();
  await capture(page,info,'fulfilled-each',[320,390,1280]);
  const bulkProduct=await openProduct(page,project,'compra','MASS',info);privateBytes(`web-${project}-mass-control-structure.json`,JSON.stringify(await page.locator('main select').evaluateAll(elements=>elements.map(e=>{const s=e as HTMLSelectElement;return {tag:s.tagName,unit:s.value,labels:[...s.labels??[]].map(l=>l.textContent?.slice(0,100)),options:[...s.options].map(o=>o.value)};}))));const units=page.getByLabel('Unidad de la cantidad solicitada',{exact:true});await expect(units).toHaveCount(1);await units.selectOption('KG');if(project==='desktop'){await page.bringToFront();expect(await page.evaluate(()=>document.hasFocus())).toBe(true);await units.focus();await page.keyboard.press('g');await expect(units).toHaveValue('G');await page.keyboard.press('Tab');await expect(page.getByRole('button',{name:'Reducir cantidad',exact:true})).toBeFocused();await page.keyboard.press('Shift+Tab');await expect(units).toBeFocused();await page.keyboard.press('k');await expect(units).toHaveValue('KG');}await addSelected(page,'0.125001','KG',info);const bulk=await quoteAndReview(page);await expect(bulk).toContainText('ARS 12,50');
  await capture(page,info,'quote-mass',[320,390,1280]);
  await page.getByRole('button',{name:'Confirmar pedido ficticio y reservar',exact:true}).click();const mass=await confirmedId(page);await fulfill(staff.page,mass,true,info);
  await page.getByRole('link',{name:'Ver mi pedido registrado',exact:true}).click();await page.getByRole('button',{name:'Consultar estado de mi pedido',exact:true}).click();await expect(page.getByRole('heading',{name:'Entrega ficticia registrada',exact:true})).toBeVisible();
  await capture(page,info,'fulfilled-mass',[320,390,1280]);
  await navigationPerformance(page,info,bulkProduct.slug);
 }finally{await staff.context.close();}
});

test('storefront-recovery',async({page,browser,context},info)=>{
 test.setTimeout(60000);
 const project=info.project.name;const staff=await loginStaff(browser,info,'recuperacion');let posts=0,quotePosts=0;
 try{
  const product=await openProduct(page,project,'recuperacion','EACH');await addSelected(page,'1','EACH');
  await interceptedWrite(page,'**/api/v1/storefront/quotes','lost',()=>quotePosts++,()=>page.getByRole('button',{name:'Solicitar cotización del servidor',exact:true}).click());
  await page.reload();await page.getByRole('button',{name:'Consultar operación pendiente',exact:true}).click();
  await expect(page.getByRole('region',{name:'Cotización del servidor',exact:true})).toBeVisible();expect(quotePosts).toBe(1);
  await page.getByRole('checkbox',{name:'Revisé esta cotización, sus cantidades y el carácter ficticio de la entrega',exact:true}).check();
  const price=await staff.page.request.get(`/api/v1/operator/catalog/variants/${product.variants[0].id}/price`);expect(price.status()).toBe(200);const body=await price.json();
  const csrf=await staff.page.request.get('/api/v1/operator/auth/csrf');
  const changed=await staff.page.request.post(`/api/v1/operator/catalog/variants/${product.variants[0].id}/price`,{headers:{'X-CSRFToken':(await csrf.json()).csrf_token},data:{amount:'101.00',currency:'ARS',expected_revision_id:body.price.revision_id,price_basis:'PER_VARIANT'}});expect(changed.status()).toBe(200);
  await page.getByRole('button',{name:'Confirmar pedido ficticio y reservar',exact:true}).click();await expect(page.getByRole('status')).toContainText('registró el rechazo');await expect(page.getByRole('region',{name:'Pedido confirmado',exact:true})).toHaveCount(0);
  await page.getByRole('button',{name:'Volver a consultar el carrito',exact:true}).click();await expect(page.getByRole('button',{name:'Revisé este precio y esta cantidad',exact:true})).toBeVisible();await expect(page.getByRole('button',{name:'Solicitar cotización del servidor',exact:true})).toBeDisabled();
  await capture(page,info,'price-conflict',[320,390,1280]);
  await page.getByRole('button',{name:'Revisé este precio y esta cantidad',exact:true}).click();
  await interceptedWrite(page,'**/api/v1/storefront/quotes','malformed',()=>quotePosts++,()=>page.getByRole('button',{name:'Solicitar cotización del servidor',exact:true}).click());
  await expect(page.getByRole('region',{name:'Cotización del servidor',exact:true})).toHaveCount(0);
  await page.reload();await page.getByRole('button',{name:'Consultar operación pendiente',exact:true}).click();
  await expect(page.getByRole('region',{name:'Cotización del servidor',exact:true})).toBeVisible();expect(quotePosts).toBe(2);
  await page.getByRole('checkbox',{name:'Revisé esta cotización, sus cantidades y el carácter ficticio de la entrega',exact:true}).check();
  await interceptedWrite(page,'**/api/v1/storefront/orders','lost',()=>posts++,()=>page.getByRole('button',{name:'Confirmar pedido ficticio y reservar',exact:true}).click());
  await expect(page.getByRole('button',{name:'Solicitar cotización del servidor',exact:true})).toBeDisabled();
  await page.reload();await expect(page.getByRole('button',{name:'Consultar operación pendiente',exact:true})).toBeEnabled();
  const second=await context.newPage();try{await second.goto('/tienda/checkout');await expect(second.getByRole('button',{name:'Solicitar cotización del servidor',exact:true})).toBeDisabled();}finally{await second.close();}
  await capture(page,info,'uncertain-create',[320,390,1280]);
  await page.getByRole('button',{name:'Consultar operación pendiente',exact:true}).click();const order=await confirmedId(page);expect(posts).toBe(1);
  const independent=await contextFor(browser,info);try{const stranger=await independent.newPage();await stranger.goto('/tienda/checkout');await stranger.getByRole('button',{name:'Empezar sesión ficticia',exact:true}).click();await expect(stranger.getByText(/^Sesión ficticia vigente hasta /)).toBeVisible();const denied=await stranger.request.get('/api/v1/storefront/orders/'+order);expect(denied.status()).toBe(404);expect(denied.headers()['cache-control']).toBe('no-store');}finally{await independent.close();}
  await page.getByRole('link',{name:'Ver mi pedido registrado',exact:true}).click();await page.getByRole('button',{name:'Consultar estado de mi pedido',exact:true}).click();await expect(page.getByRole('heading',{name:'Reservado',exact:true})).toBeVisible();expect(posts).toBe(1);
 }finally{await staff.context.close();}
});
