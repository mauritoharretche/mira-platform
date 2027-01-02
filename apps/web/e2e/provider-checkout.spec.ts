import {test,expect,type Page,type TestInfo} from '@playwright/test';
import {openSync,writeFileSync,closeSync,constants,existsSync} from 'node:fs';
import path from 'node:path';
import {randomUUID} from 'node:crypto';
function privateBytes(name:string,value:Buffer|string){const fd=openSync(path.join(process.env.MIRA_E2E_ARTIFACT_DIR!,name),constants.O_CREAT|constants.O_EXCL|constants.O_WRONLY,0o600);try{writeFileSync(fd,value);}finally{closeSync(fd);}}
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

async function control(action:'capture'|'expire',order_id:string){
 const nonce=randomUUID().replaceAll('-','');console.log('MIRA_PROVIDER_CONTROL='+JSON.stringify({action,order_id,nonce}));
 await expect.poll(()=>existsSync(path.join(process.env.MIRA_PROVIDER_CONTROL_DIR!,nonce+'.ack')),{timeout:8000}).toBe(true);
}
async function createOrder(page:Page,info:TestInfo,caseName:string){
 await page.goto('/tienda');const search=page.getByRole('searchbox',{name:'¿Qué sumamos a tu despensa?',exact:true});const query=`Proveedor ${info.project.name} ${caseName}`;expect(query.split(' ')).toHaveLength(3);
 const catalog=await page.request.get('/api/v1/storefront/catalog?'+new URLSearchParams({query}));expect(catalog.status()).toBe(200);const published=await catalog.json();expect(published.items).toHaveLength(1);expect(published.items[0].title).toBe(`Proveedor ficticio ${info.project.name} ${caseName}`);
 await search.fill(query);await search.press('Enter');
 const product=page.getByRole('heading',{level:3,name:`Proveedor ficticio ${info.project.name} ${caseName}`,exact:true});await expect(product).toBeVisible();await product.click();
 const mass=caseName==='recovery';const input=page.getByLabel(mass?'Cantidad solicitada en gramos':'Cantidad en unidades',{exact:true});await input.fill(mass?'250':'1');
 await page.getByRole('button',{name:'Consultar importe y disponibilidad',exact:true}).click();await expect(page.getByText('Importe del servidor',{exact:true})).toBeVisible();
 await page.getByRole('button',{name:'Agregar al carrito',exact:true}).click();await expect(page.getByRole('status')).toContainText('Cantidad agregada');
 await page.getByRole('main').getByRole('link',{name:'Revisar mi carrito',exact:true}).click();await page.getByRole('link',{name:'Revisar y cotizar',exact:true}).click();
 await expect(page.getByRole('button',{name:'Empezar sesión ficticia',exact:true})).toBeEnabled();await page.getByRole('button',{name:'Empezar sesión ficticia',exact:true}).click();
 await expect(page.getByRole('link',{name:'Elegir el recorrido del proveedor ficticio',exact:true})).toBeVisible();await page.getByRole('link',{name:'Elegir el recorrido del proveedor ficticio',exact:true}).click();
 const quote=page.getByRole('button',{name:'Solicitar cotización del servidor',exact:true});await expect(quote).toBeEnabled();await quote.click();await expect(page.getByRole('region',{name:'Cotización del servidor',exact:true})).toBeVisible();
 await page.getByRole('checkbox',{name:'Revisé esta cotización, sus cantidades y el carácter ficticio de la entrega',exact:true}).check();
 await page.getByRole('button',{name:'Confirmar pedido ficticio y reservar',exact:true}).click();const confirmed=page.getByRole('region',{name:'Pedido confirmado',exact:true});await expect(confirmed).toBeVisible();
 const href=await confirmed.getByRole('link',{name:'Ver mi pedido registrado',exact:true}).getAttribute('href');expect(href).toMatch(/^\/tienda\/pedidos\/[a-f0-9-]{36}$/);
 await capture(page,info,'provider-order-created-'+caseName,[320,390,768,1024,1280,1440]);
 await confirmed.getByRole('link',{name:'Ver mi pedido registrado',exact:true}).click();await page.getByRole('button',{name:'Consultar estado de mi pedido',exact:true}).click();
 await expect(page.getByRole('heading',{name:'Checkout y verificación de pago',exact:true})).toBeVisible();await page.getByRole('button',{name:'Consultar estado de checkout',exact:true}).click();
 await expect(page.getByRole('button',{name:'Iniciar checkout ficticio',exact:true})).toBeEnabled();return href!.split('/').at(-1)!;
}
const widths=[320,390,768,1024,1280,1440];
test('provider-checkout-journey',async({page},info)=>{
 test.setTimeout(60000);
 const id=await createOrder(page,info,'journey');let posts=0;page.on('request',r=>{if(r.method()==='POST'&&r.url().endsWith('/orders/'+id+'/checkout'))posts++;});
 const start=page.getByRole('button',{name:'Iniciar checkout ficticio',exact:true});await start.focus();await page.keyboard.press('Shift+Tab');await expect(page.getByRole('button',{name:'Consultar estado de checkout',exact:true})).toBeFocused();await page.keyboard.press('Tab');await expect(start).toBeFocused();
 await capture(page,info,'provider-required',widths);await start.press('Enter');await expect(page).toHaveURL(/\/tienda\/checkout-ficticio\/[a-f0-9-]{36}$/);await expect(page.getByRole('heading',{level:1,name:'Checkout ficticio',exact:true})).toBeVisible();await capture(page,info,'provider-local-arrival',widths);
 await page.getByRole('button',{name:'Consultar esta operación ficticia',exact:true}).click();await expect(page.getByRole('status')).toContainText('pendiente de verificación');
 await capture(page,info,'provider-fake-pending',widths);
 await page.getByRole('link',{name:'Volver a mi pedido',exact:true}).click();await page.getByRole('button',{name:'Consultar estado de mi pedido',exact:true}).click();await page.getByRole('button',{name:'Consultar estado de checkout',exact:true}).click();await expect(page.getByRole('status')).toContainText('pendiente de verificación');
 await capture(page,info,'provider-return-pending',widths);await control('capture',id);await page.getByRole('button',{name:'Consultar estado de checkout',exact:true}).click();await expect(page.getByRole('status')).toContainText('Pago ficticio acreditado. No autoriza la entrega.');
 await capture(page,info,'provider-credited',widths);expect(posts).toBe(1);await page.evaluate(id=>localStorage.removeItem('mira-pay03d:'+id),id);await page.reload();await page.getByRole('button',{name:'Consultar estado de mi pedido',exact:true}).click();await page.getByRole('button',{name:'Consultar estado de checkout',exact:true}).click();await expect(page.getByRole('status')).toContainText('acreditado');expect(posts).toBe(1);await expect(page.getByRole('button',{name:'Consultar operación de checkout',exact:true})).toHaveCount(0);await expect(page.getByRole('button',{name:'Iniciar checkout ficticio',exact:true})).toHaveCount(0);expect(await page.evaluate(id=>localStorage.getItem('mira-pay03d:'+id),id)).toBeNull();
 privateBytes(`provider-${info.project.name}-journey-results.json`,JSON.stringify({case:'journey',providerPosts:posts,credited:true}));
});
test('provider-checkout-recovery',async({page,context},info)=>{
 test.setTimeout(60000);const id=await createOrder(page,info,'recovery');let posts=0;
 await page.route('**/api/v1/storefront/orders/*/checkout',async route=>{if(route.request().method()!=='POST'){await route.continue();return;}posts++;const response=await route.fetch();expect(response.status()).toBe(200);await route.abort('failed');});
 await page.getByRole('button',{name:'Iniciar checkout ficticio',exact:true}).click();await expect(page.getByRole('main').getByRole('alert')).toBeVisible();
 await capture(page,info,'provider-lost-response',widths);await page.close();
 await control('capture',id);const reopened=await context.newPage();await reopened.goto('/tienda/pedidos/'+id);await reopened.getByRole('button',{name:'Consultar estado de mi pedido',exact:true}).click();await reopened.getByRole('button',{name:'Consultar estado de checkout',exact:true}).click();
 await expect(reopened.getByRole('status')).toContainText('acreditado');await reopened.getByRole('button',{name:'Consultar operación de checkout',exact:true}).click();await expect(reopened.getByRole('link',{name:'Ver la experiencia ficticia de esta operación',exact:true})).toBeVisible();expect(posts).toBe(1);
 await capture(reopened,info,'provider-recovered',widths);await control('expire',id);await reopened.getByRole('button',{name:'Consultar estado de checkout',exact:true}).click();await expect(reopened.getByRole('main').getByRole('alert')).toBeVisible();await expect(reopened.getByRole('button',{name:'Iniciar checkout ficticio',exact:true})).toHaveCount(0);
 await capture(reopened,info,'provider-expired-session',widths);expect(posts).toBe(1);
 privateBytes(`provider-${info.project.name}-recovery-results.json`,JSON.stringify({case:'recovery',providerPosts:posts,recoveredAfterClose:true,expiredAccessDenied:true}));
});
