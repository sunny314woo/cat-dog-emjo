const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync(require('node:path').join(__dirname, '../app.js'), 'utf8');
const monitor = source.slice(source.indexOf('let paddleReady,'), source.indexOf('function initPaddle()'));
const paddleInit = source.slice(source.indexOf('function initPaddle()'), source.indexOf('async function addPhotos'));
const checkout = source.slice(source.indexOf('async function checkout('), source.indexOf('async function refreshHistory()'));
const purchaseProducts = source.slice(source.indexOf('function purchaseProducts()'), source.indexOf('function taskButton('));
const refreshPrices = source.slice(source.indexOf('async function refreshPrices()'), source.indexOf('function inviteURL()'));
const packDifference = source.slice(source.indexOf('function recommendedPackDifference('), source.indexOf('function renderPackProducts('));
const orderHistory = source.slice(source.indexOf('function renderHistory('), source.indexOf("action('balance-unlock-button'"));
const product = (packs, amount) => ({id:`PACK_${packs}`,packs,usd_minor:amount,available:true,price_id:`price-${packs}`});
const catalog = () => ({min_purchase_packs:1,min_purchase_usd_minor:1000,paddle:{clientToken:'test'},products:[
  {...product(0,699),id:'FIRST_PACK_UNLOCK'}, product(1,1000), product(2,1899), product(3,1999), product(5,2999),
]});

function page(responses, storage = new Map([['emjo-order', 'order-1']])) {
  const status = {textContent: '', hidden: true};
  const timers = [];
  const calls = [];
  const context = vm.createContext({
    $: () => status,
    saved: (key, value) => value === undefined ? storage.get(key) : storage.set(key, value),
    setTimeout: callback => { timers.push(callback); return timers.length; },
    clearTimeout: () => {},
    api: async path => {
      calls.push(path);
      if (path === '/me') return {email: 'buyer@example.com', pack_balance: 3};
      if (path.startsWith('/generations/')) return {id: 'generation-1', unlocked: true};
      const response = responses.shift();
      if (response instanceof Error) throw response;
      return response;
    },
    renderMe: () => {}, refreshHistory: () => {}, restoreResult: () => {}, show: () => {}, renderResult: () => {}, toast: () => {},
  });
  vm.runInContext("let me={email:'buyer@example.com'},job;" + monitor, context);
  const settle = () => new Promise(resolve => setImmediate(resolve));
  return {status, storage, calls, timers, context, settle};
}

test('payment confirmation after more than 20 seconds still unlocks and follows mail retries', async () => {
  const pending = Array.from({length: 25}, () => ({state: 'PENDING'}));
  const paid = {state: 'PAID', generation_id: 'generation-1'};
  const p = page([...pending, {...paid, delivery_state: 'FAILED', delivery_attempts: 1}, {...paid, delivery_state: 'SENT'}]);
  vm.runInContext("monitorPayment('order-1')", p.context);
  await p.settle();
  for (let i = 0; i < 25; i++) { p.timers.shift()(); await p.settle(); }
  assert.match(p.status.textContent, /邮件暂未发送成功/);
  assert.equal(p.storage.get('emjo-job'), 'generation-1');
  assert.equal(p.storage.get('emjo-order'), 'order-1');
  p.timers.shift()(); await p.settle();
  assert.match(p.status.textContent, /邮件已提交发送/);
  assert.equal(p.storage.get('emjo-order'), '');
  assert.equal(p.calls.filter(path => path.startsWith('/generations/')).length, 1);
});

test('a refreshed page can confirm the persisted order and restore purchased credits', async () => {
  const storage = new Map([['emjo-order', 'order-1']]);
  const before = page([{state: 'PENDING'}], storage);
  vm.runInContext("monitorPayment('order-1')", before.context); await before.settle();
  const after = page([{state: 'PAID', generation_id: null}], storage);
  vm.runInContext("monitorPayment(saved('emjo-order'))", after.context); await after.settle();
  assert.match(after.status.textContent, /制作次数已到账/);
  assert.equal(storage.get('emjo-order'), '');
  assert.ok(after.calls.includes('/me'));
});

test('logout cancels an in-flight response before private order details render', async () => {
  const p = page([]); let complete;
  p.context.api = () => new Promise(resolve => { complete = resolve; });
  vm.runInContext("monitorPayment('order-1');stopPayment();", p.context);
  complete({state: 'PAID', generation_id: 'generation-1', delivery_state: 'SENT'});
  await p.settle();
  assert.equal(p.status.textContent, '');
  assert.equal(p.timers.length, 0);
  assert.equal(p.storage.get('emjo-job'), undefined);
});

test('Paddle initialization failures reject visibly and can be retried', async () => {
  let script;
  const context = vm.createContext({
    catalog: {paddle: {clientToken: 'test-token', environment: 'live'}},
    window: {},
    document: {createElement: () => (script = {}), head: {append: item => { script = item; }}},
    paymentStatus: () => {}, saved: () => '', monitorPayment: () => {},
    Error, Promise,
  });
  vm.runInContext('let paddleReady;' + paddleInit, context);
  const pending = vm.runInContext('initPaddle()', context);
  script.onload();
  await assert.rejects(pending, /支付组件没有正确加载/);
  assert.equal(vm.runInContext('paddleReady', context), null);
});

test('checkout errors retain a visible recovery message', () => {
  assert.match(source, /paymentStatus\(e\.message\|\|'结账暂时无法启动，请稍后重试'\)/);
  assert.match(source, /e\.status===409\)\{\$\('account-dialog'\)\.showModal\(\);refreshHistory\(\)\}/);
});

test('payment review stops checkout polling and visibly warns against duplicate payment', async () => {
  const p=page([{state:'PENDING',payment_state:'REVIEW'}]);
  vm.runInContext("monitorPayment('order-1')",p.context);await p.settle();
  assert.match(p.status.textContent,/付款核验异常/);
  assert.match(p.status.textContent,/请勿重复付款/);
  assert.equal(p.timers.length,0);
});

test('an extra charge on a paid order remains a visible review issue', async () => {
  const p=page([{state:'PAID',generation_id:'generation-1',payment_review_required:true,payment_issues:['duplicate_order_transaction']}]);
  vm.runInContext("monitorPayment('order-1')",p.context);await p.settle();
  assert.match(p.status.textContent,/额外付款需要人工核对/);
  assert.match(p.status.textContent,/请勿重复付款/);
  assert.equal(p.storage.get('emjo-order'),'');
  assert.equal(p.storage.get('emjo-job'),undefined);
  assert.equal(p.timers.length,0);
});

test('a verified below-minimum payment is not reported as a duplicate charge', async () => {
  const p=page([{state:'PAID',payment_review_required:true,payment_issues:['below_purchase_minimum']}]);
  vm.runInContext("monitorPayment('order-1')",p.context);await p.settle();
  assert.match(p.status.textContent,/付款金额需要核对/);
  assert.match(p.status.textContent,/请勿重复付款/);
  assert.doesNotMatch(p.status.textContent,/额外付款/);
});

test('an already unlocked target reports retained quota instead of another consumption', async () => {
  const p=page([{state:'PAID',generation_id:'generation-1',fulfillment:'ALREADY_UNLOCKED',delivery_state:'SENT'}]);
  vm.runInContext("monitorPayment('order-1')",p.context);await p.settle();
  assert.match(p.status.textContent,/购买额度已全部存入账户/);
  assert.match(p.status.textContent,/没有重复消耗/);
  assert.equal(p.storage.get('emjo-order'),'');
});

function checkoutPage(workflow){
  const calls=[];
  const paddle=[];
  const context=vm.createContext({
    me:{email:'buyer@example.com'},catalog:{...catalog(),order_workflow:workflow},
    localizedPrices:new Map([['PACK_1',{label:'$10.00'}],['PACK_2',{label:'$18.99'}],['PACK_3',{label:'$19.99'}],['PACK_5',{label:'$29.99'}]]),
    api:async(path,body)=>{calls.push({path,body});return {order_id:'order-1',items:[],customData:{},customer:{}}},
    $:()=>({close:()=>{},showModal:()=>{}}),saved:()=>{},initPaddle:async()=>{},
    Paddle:{Checkout:{open:options=>paddle.push(options)}},paymentStatus:()=>{},refreshHistory:()=>{},
    document:{documentElement:{lang:'zh-CN'}},
  });
  vm.runInContext(purchaseProducts+checkout,context);
  return {calls,context,paddle};
}

test('work-bound purchases are blocked before sending to an older backend', async()=>{
  const p=checkoutPage(undefined);
  await assert.rejects(vm.runInContext("checkout('PACK_3','work-1')",p.context),/解锁服务更新中/);
  assert.equal(p.calls.length,0);
});

test('work-bound purchases keep the explicit target while account top-ups have none', async()=>{
  const p=checkoutPage('work_bound_packs_v1');
  await vm.runInContext("checkout('PACK_3','work-1')",p.context);
  await vm.runInContext("checkout('PACK_1')",p.context);
  assert.equal(p.calls[0].body.generation_id,'work-1');
  assert.equal(p.calls[1].body.generation_id,null);
  assert.equal(p.calls[0].body.product,'PACK_3');
  assert.equal(p.calls[1].body.product,'PACK_1');
  assert.equal(p.paddle[0].settings.showAddDiscounts,false);
});

test('the legacy one-work and five-pack offers cannot start a new checkout', async()=>{
  const p=checkoutPage('work_bound_packs_v1');
  await assert.rejects(vm.runInContext("checkout('PACK_5')",p.context),/套餐当前无法购买/);
  await assert.rejects(vm.runInContext("checkout('FIRST_PACK_UNLOCK','work-1')",p.context),/套餐当前无法购买/);
  assert.equal(p.calls.length,0);
  assert.equal(p.paddle.length,0);
});

function samplePrice(packs, amount, total, label){
  return {price:{id:`price-${packs}`,unitPrice:{amount,currencyCode:'USD'}},totals:{total},formattedTotals:{total:label}};
}

async function preview(currencyCode,lineItems){
  let requested;
  const localizedPrices=new Map();
  const context=vm.createContext({catalog:catalog(),me:{email:'buyer@example.com'},accountHistory:null,localizedPrices,
    initPaddle:async()=>{},renderMe:()=>{},Paddle:{PricePreview:async offer=>{
      requested=offer.items.map(item=>item.priceId);
      return {data:{currencyCode,details:{lineItems}}};
    }},
  });
  await vm.runInContext(purchaseProducts+refreshPrices+'refreshPrices()',context);
  return {localizedPrices, requested:Array.from(requested)};
}

test('price preview requests 3, 2 and 1 in display order and suppresses an old USD base or a sub-$10 quote', async()=>{
  const p=await preview('USD',[
    samplePrice(1,'1000','999','$9.99'),samplePrice(2,'1299','1299','$12.99'),samplePrice(3,'1999','2048','$20.48'),
  ]);
  assert.deepEqual(p.requested,['price-3','price-2','price-1']);
  assert.deepEqual({...p.localizedPrices.get('PACK_3')},{label:'$20.48',currency:'USD',total:2048});
  assert.equal(p.localizedPrices.size,1);
  const exact=await preview('USD',[samplePrice(1,'1000','1000','$10.00')]);
  assert.equal(exact.localizedPrices.get('PACK_1').label,'$10.00');
});

test('price preview keeps the provider-formatted amount in a local currency', async()=>{
  const p=await preview('GBP',[samplePrice(1,'1000','849','£8.49')]);
  assert.equal(p.localizedPrices.get('PACK_1').label,'£8.49');
});

test('recommendation only states a price difference when current USD quotes support it', async()=>{
  const two=samplePrice(2,'1899','1899','$18.99');
  const three=samplePrice(3,'1999','1999','$19.99');
  const context=vm.createContext({catalog:catalog(),localizedPrices:(await preview('USD',[two,three])).localizedPrices});
  vm.runInContext(purchaseProducts+packDifference,context);
  const label=()=>vm.runInContext('recommendedPackDifference(availablePackProducts())',context);
  assert.equal(label(),'比 2 套多 $1，多 1 套');
  context.localizedPrices.set('PACK_3',{label:'$20.03',currency:'USD',total:2003});
  assert.equal(label(),'比 2 套多 $1.04，多 1 套');
  context.localizedPrices.set('PACK_3',{label:'£15.99',currency:'GBP',total:1599});
  assert.equal(label(),'');
  context.localizedPrices.delete('PACK_3');
  assert.equal(label(),'');
});

test('a retired pending order offers its work and refresh rather than reopening checkout',()=>{
  const element=(tag,text,className)=>({tag,text,className,childNodes:[],append(...children){this.childNodes.push(...children)},replaceChildren(){this.childNodes=[]}});
  const lists={'order-list':element('div'),'work-list':element('div')};
  const context=vm.createContext({catalog:catalog(), localizedPrices:new Map([['PACK_1','$10.00']]),
    $:id=>lists[id],node:element,taskButton:(label,action)=>({label,action}),shortId:id=>id.slice(0,8),
    orderAmount:item=>item.amount===699?'USD 6.99':'',priceLabel:()=>'$10.00',
  });
  vm.runInContext(purchaseProducts+orderHistory+"renderHistory({jobs:[],orders:[{id:'old-1',product:'PACK_1',state:'PENDING',amount:699,created:0,generation_id:'work-1',can_resume_checkout:false},{id:'new-1',product:'PACK_1',state:'PENDING',created:0,can_resume_checkout:true}]})",context);
  const [retired,active]=lists['order-list'].childNodes;
  const children=retired.childNodes.flatMap(el=>el.childNodes);
  assert.ok(children.some(el=>el.text==='原订单金额 USD 6.99'));
  assert.ok(children.some(el=>el.label==='查看作品的解锁方式'));
  assert.ok(children.some(el=>el.label==='刷新状态'));
  assert.ok(!children.some(el=>el.label==='继续付款'));
  assert.ok(active.childNodes.flatMap(el=>el.childNodes).some(el=>el.label==='继续付款'));
});
