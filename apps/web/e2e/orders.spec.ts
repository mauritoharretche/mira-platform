import {expect, test, Page, Request, Route} from '@playwright/test';
import {constants,openSync,writeFileSync,closeSync} from 'node:fs';
import path from 'node:path';

async function searchCheckpoint(page:Page,phase:string,kind:'EACH'|'MASS',started:number){
 const state=await page.evaluate(()=>({
  searchDisabled:document.querySelector<HTMLButtonElement>('form[aria-label="Buscar productos para pedido"] button')?.disabled??null,
  paymentBusy:document.querySelector('[aria-label="Pagos simulados del pedido"]')?.getAttribute('aria-busy')==='true',
  financialPending:document.querySelector('[aria-label="Operación de pago pendiente"]')!==null,
  orderPending:document.querySelector('[aria-label="Operación de pedido pendiente"]')!==null,
 }));
 const elapsedMs=Math.round(performance.now()-started);
 console.log('MIRA_ORDERS_SEARCH='+JSON.stringify({phase,kind,elapsedMs,remainingMs:Math.max(0,test.info().timeout-elapsedMs),...state}));
}
function discoveryRequest(request:Request,sku:string){
 const url=new URL(request.url());
 return request.method()==='GET'&&url.pathname==='/api/v1/operator/orders/products'&&url.searchParams.get('search')===sku;
}
async function add(page:Page,sku:string,quantity:string,unit:'EACH'|'KG',started:number){
 const kind=unit==='EACH'?'EACH':'MASS';
 const search=page.getByLabel('SKU o comienzo del producto para pedido',{exact:true});
 const submit=page.getByRole('button',{name:'Buscar productos para pedido',exact:true});
 await searchCheckpoint(page,'before-readiness',kind,started);
 // A recorded payment projection may render before its awaited parent refresh
 // releases busy. Native implicit submission is suppressed by a disabled button.
 await expect(submit).toBeEnabled();
 await search.fill(sku);
 const [response]=await Promise.all([
  page.waitForResponse(response=>discoveryRequest(response.request(),sku)),
  search.press('Enter'),
 ]);
 expect(response.status()).toBe(200);
 expect(response.headers()['content-type']).toContain('application/json');
 const body=await response.json();
 const matches=body.items.filter((item:{sku:string})=>item.sku===sku);
 expect(matches.length).toBe(1);
 expect(matches[0].eligible).toBe(true);
 expect(matches[0].accounting_unit).toBe(unit==='EACH'?'EACH':'G');
 expect(BigInt(matches[0].available_base_quantity)).toBeGreaterThan(0n);
 await searchCheckpoint(page,'discovery-200-eligible-positive',kind,started);
 await page.getByRole('button',{name:`Elegir para pedido ${sku}`,exact:true}).click();
 const form=page.getByRole('form',{name:'Línea del pedido'});
 const selector=form.getByRole('combobox',{name:'Unidad solicitada',exact:true});
 await expect(selector).toHaveCount(1);
 await selector.selectOption(unit);
 await form.getByLabel('Cantidad solicitada',{exact:true}).fill(quantity);
 await form.getByRole('button',{name:'Agregar línea al pedido',exact:true}).click();
 await page.getByRole('button',{name:'Cotizar pedido',exact:true}).click();
 const quote=page.getByRole('region',{name:'Cotización de pedido del servidor'});
 await expect(quote).toBeVisible();
 return quote;
}
async function prepareAndFulfill(page:Page,mass=false,startVersion=1){
 const detail=page.getByRole('region',{name:'Detalle de pedido'});
 const form=detail.getByRole('form',{name:/^Preparar /});
 if(mass){
  await form.getByLabel(/^Masa ficticia verificada G /).fill('245.001');
  await form.getByRole('checkbox',{name:/^Verifiqué esta lectura ficticia/}).check();
  await form.getByRole('button',{name:/^Capturar lectura ficticia/}).click();
 }
 await form.getByRole('button',{name:/^Registrar preparación /}).click();
 await expect(detail.getByText('Versión registrada',{exact:true}).locator('..')).toContainText(String(startVersion+1));
 await detail.getByRole('button',{name:'Marcar pedido listo',exact:true}).click();
 await expect(detail.getByText('Versión registrada',{exact:true}).locator('..')).toContainText(String(startVersion+2));
 await detail.getByRole('button',{name:mass?'Registrar entrega ficticia sin cobro':'Registrar retiro ficticio sin cobro',exact:true}).click();
 await expect(detail.getByText('Registrado · Entrega ficticia registrada',{exact:true})).toBeVisible();
 await expect(detail.getByText('Versión registrada',{exact:true}).locator('..')).toContainText(String(startVersion+3));
 await expect(detail).toContainText('CONSUMED');
}
function privateBytes(name:string,bytes:Buffer|string){
 const fd=openSync(path.join(process.env.MIRA_E2E_ARTIFACT_DIR!,name),constants.O_WRONLY|constants.O_CREAT|constants.O_EXCL,0o600);
 try{writeFileSync(fd,bytes);}finally{closeSync(fd);}
}

async function paymentCapture(page:Page,project:string,orderId:string){
 const panel=page.getByRole('region',{name:'Pagos simulados del pedido',exact:true});
 await panel.getByRole('button',{name:'Consultar pago simulado vigente',exact:true}).click();
 await panel.getByRole('checkbox',{name:'Revisé el pedido, su versión y el importe original para esta simulación',exact:true}).check();
 await panel.getByRole('button',{name:'Crear intención de pago simulado',exact:true}).click();
 await expect(panel.getByText('Intención registrada:',{exact:false})).toBeVisible();
 await panel.getByRole('combobox',{name:'Resultado ficticio del próximo comando',exact:true}).selectOption('LOST');
 await panel.getByRole('button',{name:'Crear intento simulado',exact:true}).click();
 const command=panel.getByRole('list',{name:'Comandos de pago registrados'}).getByRole('listitem');
 await expect(command).toHaveCount(1);
 let posts=0;
 let finishDelivery!:()=>void;
 const delivered=new Promise<void>(resolve=>{finishDelivery=resolve;});
 await page.route('**/api/v1/operator/payments/commands',async route=>{
  const body=route.request().postDataJSON();
  if(body.action!=='dispatch'){await route.continue();return;}
  posts++;const response=await route.fetch({maxRetries:0});expect(response.status()).toBe(200);await route.abort('failed');finishDelivery();
 });
 try{
  await command.getByRole('button',{name:/^Ejecutar una vez /}).click();
  await delivered;
  await expect(panel.getByRole('alert')).toContainText('identidad pendiente');
  await expect(panel.getByRole('button',{name:'Consultar pago simulado vigente',exact:true})).toBeEnabled();
  await expect(panel.getByRole('region',{name:'Operación de pago pendiente'})).toContainText('Resultado incierto');
  await expect(panel.getByRole('button',{name:'Crear intento simulado',exact:true})).toBeDisabled();
  expect(posts).toBe(1);
 }finally{await page.unroute('**/api/v1/operator/payments/commands');}
 await page.reload();
 await expect(page.getByRole('button',{name:'Cotizar pedido',exact:true})).toBeDisabled();
 await page.getByRole('button',{name:'Consultar pedidos',exact:true}).click();
 await page.getByRole('region',{name:'Registro de pedidos'}).getByRole('button').filter({hasText:orderId}).click();
 const pending=panel.getByRole('region',{name:'Operación de pago pendiente'});
 await expect(pending).toBeVisible();
 await panel.getByRole('button',{name:'Consultar pago simulado vigente',exact:true}).click();
 await expect(pending).toBeVisible(); // An ordinary financial read never acknowledges this POST.
 await expect(command).toContainText('UNKNOWN');
 const recoverReceipt=panel.getByRole('button',{name:'Consultar recibo de pago pendiente',exact:true});
 await expect(recoverReceipt).toBeVisible();
 await recoverReceipt.click();
 await expect(pending).toHaveCount(0);
 await expect(panel.getByRole('button',{name:'Crear intento simulado',exact:true})).toBeDisabled();
 await command.getByRole('button',{name:/^Consultar evidencia sin reenviar /}).click();
 await expect(command).toContainText('CAPTURED');
 await expect(panel.getByText('Cobertura comercial registrada',{exact:true}).locator('..')).toContainText('COVERED');
 await command.getByRole('button',{name:/^Recibir notificación simulada /}).click();
 await expect(command.getByRole('button',{name:/^Recibir notificación simulada /})).toBeEnabled();
 await expect(command).toContainText('CAPTURED');
 expect(posts).toBe(1);
 const measurements=[];
 for(const width of [320,390,1280]){
  await page.setViewportSize({width,height:844});
  const observed=await panel.evaluate(root=>({width:innerWidth,scrollWidth:document.documentElement.scrollWidth,
   targets:[...root.querySelectorAll<HTMLElement>('button,input,select')].filter(e=>e.getBoundingClientRect().width>0).map((e,i)=>{const r=e.getBoundingClientRect();return {id:`payment-control-${i}`,width:r.width,height:r.height};})}));
  expect(observed.scrollWidth).toBeLessThanOrEqual(observed.width);
  for(const target of observed.targets){expect(target.width).toBeGreaterThanOrEqual(44);expect(target.height).toBeGreaterThanOrEqual(44);}
  measurements.push(observed);
 }
 privateBytes(`payments-${project}-fictional-capture.png`,await page.screenshot({fullPage:true}));
 privateBytes(`payments-${project}-layout-metrics.json`,JSON.stringify({method:'Native Chromium viewport; not actual browser zoom or VoiceOver',measurements}));
 const selector=panel.getByRole('combobox',{name:'Resultado ficticio del próximo comando',exact:true});
 await selector.focus();await page.keyboard.press('Tab');
 await expect(panel.getByRole('button',{name:/^Recibir notificación simulada /})).toBeFocused();
 await page.keyboard.press('Shift+Tab');await expect(selector).toBeFocused();
 expect(await panel.locator('code').evaluateAll(nodes=>nodes.every(n=>(n as HTMLElement).tabIndex<0))).toBe(true);
}

async function paymentRefund(page:Page,orderId:string,project:string,started:number){
 const panel=page.getByRole('region',{name:'Pagos simulados del pedido',exact:true});
 await panel.getByRole('combobox',{name:'Resultado ficticio del próximo comando',exact:true}).selectOption('LOST');
 await panel.getByLabel('Importe del reembolso ARS',{exact:true}).fill('201.00');
 await panel.getByLabel('Motivo ficticio del reembolso',{exact:true}).fill('Fictional post-fulfillment refund');
 await panel.getByRole('button',{name:'Solicitar reembolso simulado',exact:true}).click();
 const conflict=panel.getByRole('region',{name:'Operación de pago pendiente'});
 await expect(conflict).toContainText('Conflicto pendiente');
 await expect(panel.getByLabel('Importe del reembolso ARS',{exact:true})).toHaveValue('201.00');
 await panel.getByRole('button',{name:'Consultar pago simulado vigente',exact:true}).click();
 await expect(conflict).toBeVisible();
 await expect(panel.getByRole('button',{name:'Solicitar reembolso simulado',exact:true})).toBeDisabled();
 await panel.getByRole('button',{name:'Revisar rechazo de pago y conservar borrador',exact:true}).click();
 await expect(conflict).toHaveCount(0);
 await expect(panel.getByLabel('Importe del reembolso ARS',{exact:true})).toHaveValue('201.00');
 await expect(panel.getByLabel('Motivo ficticio del reembolso',{exact:true})).toHaveValue('Fictional post-fulfillment refund');
 await panel.getByLabel('Importe del reembolso ARS',{exact:true}).fill('20.00');
 await panel.getByRole('button',{name:'Solicitar reembolso simulado',exact:true}).click();
 const row=panel.getByRole('list',{name:'Comandos de pago registrados'}).getByRole('listitem').filter({hasText:'Reembolso simulado'});
 let posts=0;
 let finishDelivery!:()=>void;
 const delivered=new Promise<void>(resolve=>{finishDelivery=resolve;});
 await page.route('**/api/v1/operator/payments/commands',async route=>{
  if(route.request().postDataJSON().action!=='dispatch'){await route.continue();return;}
  posts++;const response=await route.fetch({maxRetries:0});expect(response.status()).toBe(200);
  await route.fulfill({status:200,contentType:'application/json',body:JSON.stringify({command_outcome:'ACCEPTED',result:{financial_result:'CAPTURED'}})});
  finishDelivery();
 });
 try{
  await row.getByRole('button',{name:/^Ejecutar una vez /}).click();
  await delivered;
  await expect(panel.getByRole('alert')).toContainText('identidad pendiente');
  await expect(panel.getByRole('button',{name:'Consultar pago simulado vigente',exact:true})).toBeEnabled();
  await expect(panel.getByRole('region',{name:'Operación de pago pendiente'})).toBeVisible();
  await expect(panel.getByRole('button',{name:'Solicitar reembolso simulado',exact:true})).toBeDisabled();
  expect(posts).toBe(1);
 }finally{await page.unroute('**/api/v1/operator/payments/commands');}
 await panel.getByRole('button',{name:'Consultar pago simulado vigente',exact:true}).click();
 await expect(panel.getByText('Cupo retenido por reembolsos pendientes',{exact:true}).locator('..')).toContainText('ARS 20,00');
 await expect(panel.getByRole('region',{name:'Operación de pago pendiente'})).toBeVisible();
 await panel.getByRole('button',{name:'Consultar recibo de pago pendiente',exact:true}).click();
 await expect(panel.getByRole('region',{name:'Operación de pago pendiente'})).toHaveCount(0);
 await row.getByRole('button',{name:/^Consultar evidencia sin reenviar /}).click();
 await expect(row).toContainText('REFUNDED');
 await expect(panel.getByText('Reembolso simulado observado',{exact:true}).locator('..')).toContainText('ARS 20,00');
 const orderDetail=`**/api/v1/operator/orders/${orderId}`;
 let refreshWasStarted=false;
 let releaseRefresh!:()=>void;let markRefresh!:()=>void;let finishRefresh!:()=>void;
 const held=new Promise<void>(resolve=>{releaseRefresh=resolve;});
 const refreshStarted=new Promise<void>(resolve=>{markRefresh=resolve;});
 const refreshFinished=new Promise<void>(resolve=>{finishRefresh=resolve;});
 const holdOrderRefresh=async(route:Route)=>{
  if(route.request().method()!=='GET'){await route.continue();return;}
  refreshWasStarted=true;
  try{
   const response=await route.fetch({maxRetries:0});expect(response.status()).toBe(200);
   markRefresh();await held;await route.fulfill({response});
  }finally{finishRefresh();}
 };
 const sku=`ORDERS-${project}-MASS`;
 let searchesWhileHeld=0;
 const countSearch=(request:Request)=>{if(discoveryRequest(request,sku))searchesWhileHeld++;};
 await page.route(orderDetail,holdOrderRefresh);
 page.on('request',countSearch);
 const searchForm=page.getByRole('form',{name:'Buscar productos para pedido',exact:true});
 const submitProbe=await searchForm.evaluateHandle(form=>{
  const state={submits:0};const count=()=>{state.submits++;};
  form.addEventListener('submit',count);
  return {state,cleanup:()=>form.removeEventListener('submit',count)};
 });
 try{
  await panel.getByRole('button',{name:'Registrar conciliación simulada',exact:true}).click();
  await refreshStarted;
  await expect(panel.getByRole('list',{name:'Conciliaciones de pago'})).toContainText('Evidencia comparada coincidente');
  await expect(panel).toHaveAttribute('aria-busy','true');
  await expect(panel.getByRole('region',{name:'Operación de pago pendiente'})).toBeVisible();
  await expect(page.getByRole('button',{name:'Buscar productos para pedido',exact:true})).toBeDisabled();
  // Reproduce the old key sequence during this exact post-refund window.
  const search=page.getByLabel('SKU o comienzo del producto para pedido',{exact:true});
  await search.fill(sku);await search.press('Enter');
  expect(await submitProbe.evaluate(probe=>probe.state.submits)).toBe(0);
  expect(searchesWhileHeld).toBe(0);
  await searchCheckpoint(page,'legacy-enter-suppressed-during-refund-refresh','MASS',started);
 }finally{
  releaseRefresh();
  try{if(refreshWasStarted)await refreshFinished;}
  finally{
   page.off('request',countSearch);
   await page.unroute(orderDetail,holdOrderRefresh);
   await submitProbe.evaluate(probe=>probe.cleanup());await submitProbe.dispose();
  }
 }
 expect(posts).toBe(1);
}

test('orders-journey',async({page,context},info)=>{
 // This existing journey also covers payment capture/refund/recovery. Keep its
 // total work bounded without extending any assertion, login or runner deadline.
 test.setTimeout(60_000);
 const journeyStarted=performance.now();
 const project=info.project.name;
 await page.goto('/login');
 await page.getByLabel('Usuario',{exact:true}).fill(`fictional-${project}-orders-journey`);
 await page.getByLabel('Contraseña',{exact:true}).fill(process.env.MIRA_E2E_PASSWORD!);
 await page.getByRole('button',{name:'Iniciar sesión',exact:true}).click();
 await expect(page).toHaveURL(/\/operations\/catalog$/);
 await page.getByRole('link',{name:'Pedidos',exact:true}).click();
 await expect(page.getByRole('heading',{name:'Pedidos de demostración',exact:true})).toBeVisible();
 expect((await page.request.get('/api/v1/operator/pos/sales')).status()).toBe(403);
 let q=await add(page,`ORDERS-${project}-EACH`,'2','EACH',journeyStarted);
 await expect(q.getByText('ARS 200,00',{exact:true})).toBeVisible();
 await expect(q.getByRole('button',{name:'Confirmar pedido y reservar',exact:true})).toBeDisabled();
 await q.getByRole('checkbox').check();
 let posts=0;let createdId='';
 await page.route('**/api/v1/operator/orders',async route=>{
  if(route.request().method()!=='POST'){await route.continue();return;}
  posts++;const response=await route.fetch();
  try{expect(response.status()).toBe(200);const body=await response.json();createdId=body.result.id;}
  finally{await route.abort('failed');}
 });
 try{
  await q.getByRole('button',{name:'Confirmar pedido y reservar',exact:true}).click();
  await expect(page.getByRole('main').getByRole('alert')).toContainText('Resultado incierto');
  await expect(q.getByRole('button',{name:'Confirmar pedido y reservar',exact:true})).toBeDisabled();
  expect(posts).toBe(1);
 }finally{await page.unroute('**/api/v1/operator/orders');}
 await page.reload();
 const pending=page.getByRole('region',{name:'Operación de pedido pendiente'});
 await expect(pending).toBeVisible();
 expect((await page.request.get(`/api/v1/operator/orders/${createdId}`)).status()).toBe(200);
 await expect(pending).toBeVisible(); // Ordinary GET never confirms an uncertain command.
 const second=await context.newPage();
 try{
  await second.goto('/operations/orders');
  await expect(second.getByRole('region',{name:'Operación de pedido pendiente'})).toBeVisible();
  await expect(second.getByRole('button',{name:'Cotizar pedido',exact:true})).toBeDisabled();
  await page.getByRole('button',{name:'Consultar operación pendiente',exact:true}).click();
  await expect(pending).toHaveCount(0);
  await expect(page.getByRole('region',{name:'Detalle de pedido'})).toContainText(createdId);
  await expect(second.getByRole('region',{name:'Operación de pedido pendiente'})).toHaveCount(0);
  await second.getByRole('button',{name:'Consultar pedidos',exact:true}).click();
  await second.getByRole('region',{name:'Registro de pedidos'}).getByRole('button').filter({hasText:createdId}).click();
  await second.getByRole('button',{name:'Conciliar vigencia del pedido',exact:true}).click();
  await expect(second.getByText('Versión registrada',{exact:true}).locator('..')).toContainText('2');
 }finally{await second.close();}
 expect(posts).toBe(1);
 // The other tab advanced the order. Preserve the current preparation draft on 409.
 await page.getByRole('region',{name:'Detalle de pedido'}).getByRole('button',{name:/^Registrar preparación /}).click();
 await expect(page.getByRole('main').getByRole('alert')).toContainText('Conservamos el borrador');
 await expect(page.getByRole('region',{name:'Operación de pedido pendiente'})).toContainText('Rechazo registrado');
 await expect(page.getByRole('button',{name:/^Registrar preparación /})).toBeDisabled();
 await page.getByRole('button',{name:'Revisar rechazo y conservar borrador',exact:true}).click();
 await expect(page.getByRole('region',{name:'Operación de pedido pendiente'})).toHaveCount(0);
 await expect(page.getByLabel(/^Cantidad preparada /)).toHaveValue('2');
 await paymentCapture(page,project,createdId);
 await prepareAndFulfill(page,false,4);
 await paymentRefund(page,createdId,project,journeyStarted);

 q=await add(page,`ORDERS-${project}-MASS`,'0.245001','KG',journeyStarted);
 await expect(q.getByText('ARS 24,50',{exact:true})).toBeVisible();
 await q.getByRole('combobox',{name:'Método de entrega ficticia',exact:true}).selectOption('DELIVERY');
 await q.getByRole('checkbox').check();
 await q.getByRole('button',{name:'Confirmar pedido y reservar',exact:true}).click();
 const detail=page.getByRole('region',{name:'Detalle de pedido'});
 await expect(detail.getByRole('heading',{name:'Pedido · Entrega ficticia',exact:true})).toBeVisible();
 await expect(detail.getByRole('button',{name:'Marcar pedido listo',exact:true})).toBeDisabled();
 await expect(detail.getByRole('button',{name:/^Registrar preparación /})).toBeDisabled();
 const metrics=[];
 for(const width of [320,390,768,1024,1280,1440]){
  await page.setViewportSize({width,height:844});
  const measured=await page.evaluate(()=>({width:innerWidth,scrollWidth:document.documentElement.scrollWidth,
   targets:[...document.querySelectorAll<HTMLElement>('main button,main select,main input')].filter(e=>e.getBoundingClientRect().width>0).map((e,i)=>{
    const target=e instanceof HTMLInputElement&&e.type==='checkbox'?e.closest('label')??e:e;const r=target.getBoundingClientRect();return {id:`orders-control-${i}`,width:r.width,height:r.height};})}));
  expect(measured.scrollWidth).toBeLessThanOrEqual(measured.width);
  for(const t of measured.targets){expect(t.width).toBeGreaterThanOrEqual(44);expect(t.height).toBeGreaterThanOrEqual(44);}
  metrics.push(measured);
 }
 privateBytes(`orders-${project}-layout-metrics.json`,JSON.stringify({method:'Native Chromium viewport; not real Chrome zoom',metrics}));
 privateBytes(`orders-${project}-fictional-detail.png`,await page.screenshot({fullPage:true}));
 const search=page.getByLabel('SKU o comienzo del producto para pedido',{exact:true});
 await search.focus();await page.keyboard.press('Tab');
 await expect(page.getByRole('button',{name:'Buscar productos para pedido',exact:true})).toBeFocused();
 await page.keyboard.press('Shift+Tab');await expect(search).toBeFocused();
 await prepareAndFulfill(page,true);
 await page.getByRole('button',{name:'Consultar pedidos',exact:true}).click();
 await expect(page.getByRole('region',{name:'Registro de pedidos'}).getByRole('listitem')).toHaveCount(2);
});
